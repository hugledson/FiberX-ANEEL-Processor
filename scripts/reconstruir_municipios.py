
import os
import re
import json
import gzip
import boto3
from pathlib import Path
from collections import defaultdict

# Configurações
DADOS_DIR = Path("dados")
UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES",
    "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR",
    "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO"
}

def abrir_geojson(caminho):
    if str(caminho).endswith(".gz"):
        with gzip.open(caminho, "rt", encoding="utf-8") as arquivo:
            return json.load(arquivo)

    with open(caminho, "r", encoding="utf-8") as arquivo:
        return json.load(arquivo)

def contar_postes(caminho):
    dados = abrir_geojson(caminho)
    return len(dados.get("features", []))

def identificar_municipio(caminho):
    partes = caminho.parts

    # Procura código IBGE no nome ou nas pastas
    candidatos = [caminho.stem] + list(reversed(partes[:-1]))

    for item in candidatos:
        encontrado = re.search(r"(?<!\d)(\d{7})(?!\d)", str(item))
        if encontrado:
            return encontrado.group(1)

    # Tenta identificar pelo conteúdo do GeoJSON
    dados = abrir_geojson(caminho)

    for feature in dados.get("features", []):
        propriedades = feature.get("properties", {}) or {}

        for chave in (
            "codigo_ibge", "CD_MUN", "CD_MUNICIPIO",
            "cod_ibge", "municipio_codigo"
        ):
            valor = propriedades.get(chave)
            if valor is not None:
                codigo = re.sub(r"\D", "", str(valor))
                if len(codigo) == 7:
                    return codigo

    return None

def identificar_estado(caminho):
    partes = [str(p).upper() for p in caminho.parts]

    if "SULGIPE" in partes or "SE" in partes:
        return "SE"

    for parte in partes:
        if parte in UFS_VALIDAS:
            return parte

    return None

def criar_cliente_r2():
    obrigatorias = [
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY",
        "R2_ENDPOINT",
        "R2_BUCKET_NAME"
    ]

    faltando = [nome for nome in obrigatorias if not os.getenv(nome)]
    if faltando:
        raise RuntimeError(
            "Secrets ausentes: " + ", ".join(faltando)
        )

    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto"
    )

def chave_arquivo(caminho, uf, codigo):
    nome = caminho.name

    if uf == "SE":
        return f"Sulgipe/SE/{codigo}/{nome}"

    return f"{uf}/{nome}"

def main():
    if not DADOS_DIR.exists():
        raise RuntimeError("A pasta dados/ não foi encontrada.")

    municipios = defaultdict(dict)

    arquivos = list(DADOS_DIR.rglob("*.geojson"))
    arquivos += list(DADOS_DIR.rglob("*.geojson.gz"))

    if not arquivos:
        raise RuntimeError("Nenhum arquivo GeoJSON encontrado em dados/.")

    print(f"GeoJSONs encontrados: {len(arquivos)}")

    for caminho in arquivos:
        uf = identificar_estado(caminho)
        codigo = identificar_municipio(caminho)

        if not uf or not codigo:
            print(f"Ignorado (estado ou código não identificado): {caminho}")
            continue

        try:
            quantidade = contar_postes(caminho)

            if quantidade <= 0:
                print(f"Ignorado (sem postes): {caminho}")
                continue

            municipios[uf][codigo] = {
                "codigo_ibge": codigo,
                "arquivo": chave_arquivo(caminho, uf, codigo),
                "total_postes": quantidade
            }

            print(f"{uf} - {codigo}: {quantidade} postes")

        except Exception as erro:
            print(f"Erro ao ler {caminho}: {erro}")

    cliente = criar_cliente_r2()
    bucket = os.environ["R2_BUCKET_NAME"]

    total_geral = 0

    for uf, cidades in municipios.items():
        if not cidades:
            continue

        lista = sorted(
            cidades.values(),
            key=lambda item: item["codigo_ibge"]
        )

        total_postes = sum(
            item["total_postes"] for item in lista
        )

        indice = {
            "projeto": "FiberX",
            "camada": "PONNOT",
            "crs": "EPSG:4674",
            "total_postes": total_postes,
            "total_municipios": len(lista),
            "municipios": lista
        }

        caminho_indice = (
            "Sulgipe/municipios.json"
            if uf == "SE"
            else f"{uf}/municipios.json"
        )

        cliente.put_object(
            Bucket=bucket,
            Key=caminho_indice,
            Body=json.dumps(
                indice, ensure_ascii=False, indent=2
            ).encode("utf-8"),
            ContentType="application/json",
            CacheControl="no-cache"
        )

        print(
            f"Índice publicado: {caminho_indice} "
            f"| {len(lista)} municípios | {total_postes} postes"
        )

        total_geral += total_postes

    if not municipios:
        raise RuntimeError(
            "Nenhum município válido foi identificado. "
            "Nenhum índice foi publicado."
        )

    print(f"Concluído. Total de postes processados: {total_geral}")

if __name__ == "__main__":
    main()
