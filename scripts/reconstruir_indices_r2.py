import json
import os
import re
from collections import defaultdict

import boto3
from botocore.exceptions import ClientError

UFS_VALIDAS = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES",
    "GO", "MA", "MT", "MS", "MG", "PA", "PB", "PR",
    "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC",
    "SP", "SE", "TO"
}

PADRAO_OBJETO = re.compile(
    r"^([A-Z]{2})/(\d{7})/(.+\.geojson\.gz)$",
    re.IGNORECASE
)


def criar_cliente_r2():
    obrigatorias = [
        "R2_ACCESS_KEY_ID",
        "R2_SECRET_ACCESS_KEY",
        "R2_ENDPOINT",
        "R2_BUCKET_NAME",
    ]
    faltando = [nome for nome in obrigatorias if not os.getenv(nome)]
    if faltando:
        raise RuntimeError("Secrets ausentes: " + ", ".join(faltando))

    return boto3.client(
        "s3",
        endpoint_url=os.environ["R2_ENDPOINT"],
        aws_access_key_id=os.environ["R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["R2_SECRET_ACCESS_KEY"],
        region_name="auto",
    )


def ler_indice_existente(cliente, bucket, uf):
    """Lê contagens antigas apenas para preservá-las; não confia nos caminhos antigos."""
    chaves = [f"{uf}/municipios.json"]
    if uf == "SE":
        chaves.append("Sulgipe/municipios.json")

    contagens = {}
    nomes = {}

    for chave in chaves:
        try:
            resposta = cliente.get_object(Bucket=bucket, Key=chave)
            indice = json.loads(resposta["Body"].read().decode("utf-8"))
        except ClientError as erro:
            codigo = erro.response.get("Error", {}).get("Code")
            if codigo in ("NoSuchKey", "404", "NotFound"):
                continue
            raise
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue

        if not isinstance(indice, dict):
            continue

        linhas = indice.get("arquivos")
        if not isinstance(linhas, list):
            linhas = indice.get("municipios")
        if not isinstance(linhas, list):
            continue

        for item in linhas:
            if not isinstance(item, dict):
                continue
            codigo = str(
                item.get("municipio")
                or item.get("codigo_ibge")
                or item.get("cod_ibge")
                or item.get("ibge")
                or ""
            ).strip()
            if not re.fullmatch(r"\d{7}", codigo):
                continue

            quantidade = item.get("postes", item.get("total_postes", 0))
            try:
                quantidade = max(0, int(quantidade or 0))
            except (TypeError, ValueError):
                quantidade = 0

            contagens[codigo] = max(contagens.get(codigo, 0), quantidade)
            nome = str(
                item.get("nome")
                or item.get("nome_municipio")
                or item.get("cidade")
                or ""
            ).strip()
            if nome:
                nomes[codigo] = nome

    return contagens, nomes


def listar_objetos_geojson(cliente, bucket):
    """Descobre os arquivos existentes no R2 e mantém o caminho completo do objeto."""
    por_estado = defaultdict(list)
    paginador = cliente.get_paginator("list_objects_v2")

    for pagina in paginador.paginate(Bucket=bucket):
        for objeto in pagina.get("Contents", []):
            chave = objeto.get("Key", "")
            correspondencia = PADRAO_OBJETO.fullmatch(chave)
            if not correspondencia:
                continue

            uf, municipio, _ = correspondencia.groups()
            uf = uf.upper()
            if uf not in UFS_VALIDAS:
                continue

            por_estado[uf].append({
                "uf": uf,
                "municipio": municipio,
                "arquivo": chave,
                "postes": 0,
            })

    return por_estado


def publicar_indices(cliente, bucket, por_estado):
    total_estados = 0
    total_municipios = 0
    total_postes = 0

    for uf in sorted(por_estado):
        contagens, nomes = ler_indice_existente(cliente, bucket, uf)
        linhas = []
        codigos = set()

        for item in sorted(
            por_estado[uf],
            key=lambda x: (x["municipio"], x["arquivo"])
        ):
            codigo = item["municipio"]
            item["postes"] = contagens.get(codigo, 0)
            if codigo in nomes:
                item["nome"] = nomes[codigo]
            linhas.append(item)
            codigos.add(codigo)

        quantidade_postes = sum(contagens.get(codigo, 0) for codigo in codigos)
        indice = {
            "projeto": "FiberX ANEEL",
            "versao": 2,
            "uf_processada": uf,
            "total_municipios": len(codigos),
            "total_arquivos": len(linhas),
            "total_postes": quantidade_postes,
            "arquivos": linhas,
        }

        destino = f"{uf}/municipios.json"
        cliente.put_object(
            Bucket=bucket,
            Key=destino,
            Body=json.dumps(indice, ensure_ascii=False, indent=2).encode("utf-8"),
            ContentType="application/json; charset=utf-8",
            CacheControl="no-cache, no-store, must-revalidate",
        )

        print(
            f"PUBLICADO {destino}: {len(codigos)} municípios, "
            f"{len(linhas)} arquivos, {quantidade_postes} postes "
            "(contagens preservadas quando disponíveis)"
        )

        total_estados += 1
        total_municipios += len(codigos)
        total_postes += quantidade_postes

    print("\n========== RESUMO ==========")
    print(f"Estados com arquivos: {total_estados}")
    print(f"Municípios: {total_municipios}")
    print(f"Postes contabilizados: {total_postes}")
    print("Índices publicados no padrão UF/municipios.json")
    print("Caminhos GeoJSON preservados no padrão UF/IBGE/arquivo.geojson.gz")


def main():
    cliente = criar_cliente_r2()
    bucket = os.environ["R2_BUCKET_NAME"]

    print(f"Analisando objetos do bucket: {bucket}")
    por_estado = listar_objetos_geojson(cliente, bucket)

    if not por_estado:
        raise RuntimeError(
            "Nenhum GeoJSON no padrão UF/IBGE/arquivo.geojson.gz foi encontrado. "
            "Nenhum índice foi alterado."
        )

    print(
        "Estados encontrados: "
        + ", ".join(
            f"{uf} ({len(arquivos)} arquivos)"
            for uf, arquivos in sorted(por_estado.items())
        )
    )

    publicar_indices(cliente, bucket, por_estado)


if __name__ == "__main__":
    main()
