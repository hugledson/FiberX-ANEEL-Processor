"""
Gera <PREFIXO_R2>/<UF>/municipios.json a partir dos pacotes que EXISTEM no R2,
e não da execução atual. Uma execução parcial não remove municípios.

SIMULAR=1 mostra o que seria gravado, sem gravar.
"""
import json
import os
from collections import defaultdict
from pathlib import Path

import r2
from pacotes_auditor import UF_POR_CODIGO


def nomes_ibge():
    caminho = os.environ.get("IBGE_ARQ", "")
    if not caminho:
        return {}
    dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    return {str(item["id"]): item["nome"] for item in dados}


def montar_indice(uf, pacotes, nomes):
    arquivos = [
        {
            "municipio": codigo,
            "nome": nomes.get(codigo, codigo),
            "arquivo": f"{codigo}/postes.json.gz",
            "bytes": objeto["Size"],
            "atualizado_em": objeto["LastModified"].strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "hash": objeto["ETag"].strip('"'),
        }
        for codigo, objeto in sorted(pacotes.items())
    ]
    return {"uf": uf, "total_municipios": len(arquivos), "arquivos": arquivos}


def gerar(cliente, bucket, prefixo, nomes, simular=False):
    por_uf = defaultdict(dict)
    for uf, codigo, objeto in r2.listar_pacotes(cliente, bucket, prefixo):
        if UF_POR_CODIGO.get(codigo[:2]) == uf:
            por_uf[uf][codigo] = objeto

    if not por_uf:
        raise RuntimeError(
            f"Nenhum pacote em {prefixo}/. Nenhum índice foi alterado."
        )

    # UFs que têm índice antigo mas nenhum pacote também são corrigidas
    for uf in set(UF_POR_CODIGO.values()):
        if uf not in por_uf:
            if r2.obter(cliente, bucket, f"{prefixo}/{uf}/municipios.json")[0]:
                por_uf[uf] = {}

    for uf in sorted(por_uf):
        chave = f"{prefixo}/{uf}/municipios.json"
        atual, etag = r2.obter(cliente, bucket, chave)
        nomes_uf = dict(nomes)

        if atual is not None:
            try:
                for item in json.loads(atual).get("arquivos", []):
                    if item.get("nome"):
                        nomes_uf.setdefault(item["municipio"], item["nome"])
            except (ValueError, AttributeError, KeyError, TypeError):
                print(f"AVISO: {chave} atual é ilegível.")

        indice = montar_indice(uf, por_uf[uf], nomes_uf)
        corpo = json.dumps(indice, ensure_ascii=False, indent=2).encode()
        print(f"{chave}: {indice['total_municipios']} municípios")

        if simular or corpo == atual:
            continue

        if atual is not None:
            marca = etag.strip('"')
            cliente.put_object(
                Bucket=bucket,
                Key=f"{prefixo}_BACKUP/{uf}/municipios-{marca}.json",
                Body=atual,
                ContentType="application/json",
            )

        cliente.put_object(
            Bucket=bucket,
            Key=chave,
            Body=corpo,
            ContentType="application/json",
            CacheControl="no-cache",
        )


def main():
    cliente, bucket = r2.cliente_e_bucket()
    simular = os.environ.get("SIMULAR") == "1"
    gerar(
        cliente, bucket, os.environ.get("PREFIXO_R2", "AUDITOR"),
        nomes_ibge(), simular,
    )
    if simular:
        print("SIMULAÇÃO: nada foi gravado.")


if __name__ == "__main__":
    main()
