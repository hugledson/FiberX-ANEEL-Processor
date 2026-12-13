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
import pacotes_auditor as pa
from pacotes_auditor import UF_POR_CODIGO


def nomes_ibge():
    caminho = os.environ.get("IBGE_ARQ", "")
    if not caminho:
        return {}
    dados = json.loads(Path(caminho).read_text(encoding="utf-8"))
    return {str(item["id"]): item["nome"] for item in dados}


FORMATO_APP = "json_pacote_gzip"


def no_formato_do_app(item):
    return item.get("formato") == FORMATO_APP and bool(item.get("pacote"))


def montar_indice(uf, pacotes, nomes, prefixo, anterior=None, contar=None):
    """
    Formato que o FiberX lê: formato, pacote, pasta, postes e status.
    Itens que já estão nesse formato e não foram gerados aqui (sem "hash")
    são mantidos exatamente como estão.
    """
    anterior = anterior if isinstance(anterior, dict) else {}
    antigos = {
        i["municipio"]: i for i in anterior.get("arquivos", [])
        if isinstance(i, dict) and i.get("municipio") and no_formato_do_app(i)
    }
    itens = dict(antigos)

    for codigo, objeto in pacotes.items():
        marca = objeto["ETag"].strip('"')
        antigo = antigos.get(codigo)
        if antigo and antigo.get("hash") in (None, marca):
            continue
        itens[codigo] = {
            "uf": uf,
            "municipio": codigo,
            "nome": nomes.get(codigo, codigo),
            "formato": FORMATO_APP,
            "pasta": f"{uf}/{codigo}/",
            "postes": contar(codigo) if contar else None,
            "pacote": f"{prefixo}/{uf}/{codigo}/postes.json.gz",
            "status": "disponivel",
            "arquivo": f"{codigo}/postes.json.gz",
            "bytes": objeto["Size"],
            "atualizado_em": objeto["LastModified"].strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "hash": marca,
        }

    # Mantém a ordem do índice atual (o do CE é por nome); novos vão ao fim
    ordem = [
        i.get("municipio") for i in anterior.get("arquivos", [])
        if antigos and isinstance(i, dict) and i.get("municipio") in itens
    ]
    ordem += sorted(set(itens) - set(ordem))
    arquivos = [itens[codigo] for codigo in dict.fromkeys(ordem)]
    if arquivos == anterior.get("arquivos"):
        return anterior
    return {
        **anterior,
        "projeto": anterior.get("projeto", "FiberX Auditor Inteligente ANEEL"),
        "versao": anterior.get("versao", 1),
        "uf": uf,
        "uf_processada": uf,
        "total_municipios": len(arquivos),
        "total_arquivos": len(arquivos),
        "total_postes": sum(i.get("postes") or 0 for i in arquivos),
        "arquivos": arquivos,
    }


def gerar(cliente, bucket, prefixo, nomes, simular=False, ufs=None):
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
        if ufs and uf not in ufs:
            continue
        chave = f"{prefixo}/{uf}/municipios.json"
        atual, etag = r2.obter(cliente, bucket, chave)
        nomes_uf = dict(nomes)
        anterior = None

        if atual is not None:
            try:
                anterior = json.loads(atual)
                for item in anterior.get("arquivos", []):
                    if item.get("nome"):
                        nomes_uf.setdefault(item["municipio"], item["nome"])
            except (ValueError, AttributeError, KeyError, TypeError):
                anterior = None
                print(f"AVISO: {chave} atual é ilegível.")

        def contar(codigo, uf=uf):
            dados, _ = r2.obter(
                cliente, bucket, f"{prefixo}/{uf}/{codigo}/postes.json.gz")
            try:
                return pa.ler_pacote(dados).get("total_postes")
            except (pa.PacoteInvalido, TypeError, AttributeError):
                print(f"AVISO: pacote de {codigo} é ilegível.")
                return None

        indice = montar_indice(
            uf, por_uf[uf], nomes_uf, prefixo, anterior,
            None if simular else contar)
        if not indice["arquivos"] and atual is not None:
            print(f"{chave}: nenhum pacote; índice atual mantido")
            continue
        print(f"{chave}: {len(indice['arquivos'])} municípios"
              + (" (sem alteração)" if indice == anterior else ""))

        if simular or indice == anterior:
            continue
        corpo = json.dumps(indice, ensure_ascii=False, indent=2).encode()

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
    ufs = {
        u.strip().upper() for u in os.environ.get("UFS", "").split(",")
        if u.strip() and u.strip().upper() != "TODOS"
    }
    gerar(
        cliente, bucket, os.environ.get("PREFIXO_R2", "AUDITOR"),
        nomes_ibge(), simular, ufs,
    )
    if simular:
        print("SIMULAÇÃO: nada foi gravado.")


if __name__ == "__main__":
    main()
