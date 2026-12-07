
import gzip
import json
import os
import re
from pathlib import Path

import boto3

PASTA_CE = Path("dados/CE")
ARQUIVO_R2 = "Enel_CE_39_2025-12-31_V11_20260826-0043.geojson.gz"
PADRAO = re.compile(r"^(\d{7})\.geojson\.gz$")


def contar_postes(caminho):
    with gzip.open(caminho, "rt", encoding="utf-8") as arquivo:
        dados = json.load(arquivo)

    if dados.get("type") != "FeatureCollection":
        raise RuntimeError(f"GeoJSON inválido: {caminho.name}")

    features = dados.get("features")
    if not isinstance(features, list) or not features:
        raise RuntimeError(f"Sem postes: {caminho.name}")

    return len(features)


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


def main():
    if not PASTA_CE.is_dir():
        raise RuntimeError("A pasta dados/CE não foi encontrada.")

    arquivos = sorted(PASTA_CE.glob("*.geojson.gz"))
    municipios = []

    for caminho in arquivos:
        correspondencia = PADRAO.fullmatch(caminho.name)
        if not correspondencia:
            raise RuntimeError(f"Nome fora do padrão: {caminho.name}")

        codigo = correspondencia.group(1)
        quantidade = contar_postes(caminho)

        municipios.append({
            "codigo_ibge": codigo,
            "arquivo": ARQUIVO_R2,
            "total_postes": quantidade,
        })

        print(f"CE - {codigo}: {quantidade} postes")

    if len(municipios) != 184:
        raise RuntimeError(
            f"Esperados 184 municípios; encontrados {len(municipios)}. "
            "Índice não publicado."
        )

    indice = {"municipios": municipios}

    cliente = criar_cliente_r2()

    cliente.put_object(
        Bucket=os.environ["R2_BUCKET_NAME"],
        Key="CE/municipios.json",
        Body=json.dumps(
            indice,
            ensure_ascii=False,
            indent=2
        ).encode("utf-8"),
        ContentType="application/json",
        CacheControl="no-cache",
    )

    total = sum(item["total_postes"] for item in municipios)

    print("======================================")
    print("ÍNDICE DO CEARÁ PUBLICADO")
    print(f"Municípios: {len(municipios)}")
    print(f"Postes contabilizados: {total}")
    print("Destino: CE/municipios.json")
    print("Nenhum outro estado foi alterado.")
    print("======================================")


if __name__ == "__main__":
    main()
