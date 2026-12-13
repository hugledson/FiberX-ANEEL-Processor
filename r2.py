"""Acesso ao Cloudflare R2 (API compatível com S3)."""
import os
import re

import boto3
from botocore.exceptions import ClientError

PADRAO_PACOTE = re.compile(r"^([A-Z]{2})/(\d{7})/postes\.json\.gz$")


def cliente_e_bucket():
    obrigatorias = (
        "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY",
        "R2_ENDPOINT", "R2_BUCKET",
    )
    faltando = [nome for nome in obrigatorias if not os.environ.get(nome)]
    if faltando:
        raise RuntimeError("Variáveis ausentes: " + ", ".join(faltando))

    # O R2 não precisa dos checksums extras que o boto3 passou a enviar
    os.environ.setdefault("AWS_REQUEST_CHECKSUM_CALCULATION", "when_required")
    os.environ.setdefault("AWS_RESPONSE_CHECKSUM_VALIDATION", "when_required")
    cliente = boto3.client(
        "s3", endpoint_url=os.environ["R2_ENDPOINT"], region_name="auto"
    )
    return cliente, os.environ["R2_BUCKET"]


def codigo_erro(erro):
    return str(erro.response.get("Error", {}).get("Code", ""))


def obter(cliente, bucket, chave):
    """(bytes, etag) ou (None, None) se o objeto não existe."""
    try:
        resposta = cliente.get_object(Bucket=bucket, Key=chave)
    except ClientError as erro:
        if codigo_erro(erro) in ("NoSuchKey", "404", "NotFound"):
            return None, None
        raise
    return resposta["Body"].read(), resposta["ETag"]


def listar(cliente, bucket, prefixo):
    """Todos os objetos do prefixo. Qualquer falha interrompe a execução."""
    paginador = cliente.get_paginator("list_objects_v2")
    for pagina in paginador.paginate(Bucket=bucket, Prefix=prefixo):
        yield from pagina.get("Contents", [])


def listar_pacotes(cliente, bucket, prefixo):
    """Gera (uf, municipio, objeto) para cada pacote não vazio."""
    for objeto in listar(cliente, bucket, f"{prefixo}/"):
        achou = PADRAO_PACOTE.match(objeto["Key"][len(prefixo) + 1:])
        if achou and objeto.get("Size", 0) > 0:
            yield achou.group(1), achou.group(2), objeto
