"""
Grava em EXISTENTES_ARQ ('UF/IBGE' por linha) os municípios cujo pacote no R2
já contém a DISTRIBUIDORA atual na base FONTE_ISO ou mais nova. Só esses são
pulados pelo processador.

Se o R2 não puder ser consultado, o script falha em vez de assumir que não
há nada publicado.
"""
import json
import os
import re
import zlib
from concurrent.futures import ThreadPoolExecutor

import r2


def fontes_publicadas(cliente, bucket, chave):
    metadados = cliente.head_object(Bucket=bucket, Key=chave).get(
        "Metadata", {}
    )
    if "fontes" in metadados:
        return json.loads(metadados["fontes"])

    # Pacote publicado antes desta versão: lê só o começo do GZIP
    inicio = cliente.get_object(
        Bucket=bucket, Key=chave, Range="bytes=0-8191"
    )["Body"].read()
    return fontes_do_cabecalho(inicio)


def fontes_do_cabecalho(inicio):
    try:
        texto = zlib.decompressobj(wbits=31).decompress(inicio)
    except zlib.error:
        return {}
    cabecalho = texto.decode("utf-8", "ignore").split('"postes":', 1)[0]

    def campo(nome):
        achou = re.search(rf'"{nome}":\s*("(?:[^"\\]|\\.)*")', cabecalho)
        return json.loads(achou.group(1)) if achou else ""

    nome = campo("distribuidora")
    return {nome: campo("base_atualizada_em")} if nome else {}


def esta_atualizado(fontes, distribuidora, fonte_iso):
    base = fontes.get(distribuidora, "")
    # datas ISO no mesmo formato podem ser comparadas como texto
    return bool(base) and base >= fonte_iso


def main():
    distribuidora = os.environ["DISTRIBUIDORA"].strip()
    fonte_iso = os.environ["FONTE_ISO"]
    prefixo = os.environ.get("PREFIXO_R2", "AUDITOR")
    destino = os.environ["EXISTENTES_ARQ"]
    cliente, bucket = r2.cliente_e_bucket()

    pacotes = [
        (f"{uf}/{municipio}", objeto["Key"])
        for uf, municipio, objeto in r2.listar_pacotes(cliente, bucket, prefixo)
    ]

    with ThreadPoolExecutor(max_workers=8) as executor:
        fontes = list(executor.map(
            lambda item: fontes_publicadas(cliente, bucket, item[1]), pacotes
        ))

    atualizados = sorted(
        codigo for (codigo, _), publicadas in zip(pacotes, fontes)
        if esta_atualizado(publicadas, distribuidora, fonte_iso)
    )

    with open(destino, "w", encoding="utf-8") as arquivo:
        arquivo.writelines(codigo + "\n" for codigo in atualizados)

    print(f"Pacotes no R2: {len(pacotes)}")
    print(f"Já atualizados para {distribuidora}: {len(atualizados)}")


if __name__ == "__main__":
    main()
