"""
Atualiza <UF>/municipios.json (camada de postes do mapa) das UFs pedidas.

Conta os postes arquivo por arquivo. Se, num município, houver dois arquivos
da mesma distribuidora (campo DIST), só o mais recente entra no índice, para
o mapa não mostrar o mesmo poste duas vezes. Nada é apagado do R2.

Variáveis: UFS (ex.: "SP,SE"), IBGE_ARQ (nomes), ORIGENS (pasta com os
origem_gdb.json de cada distribuidora), além das credenciais do R2.
"""
import gzip
import json
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def ler_arquivo(caminho):
    """(quantidade de postes, código DIST do primeiro poste que o tiver)."""
    quantidade, dist = 0, None
    with gzip.open(caminho, "rb") as entrada:
        try:
            import ijson
            feicoes = ijson.items(entrada, "features.item")
        except ImportError:
            feicoes = json.load(entrada)["features"]
        for feicao in feicoes:
            quantidade += 1
            if dist is None:
                valor = (feicao.get("properties") or {}).get("DIST")
                if valor not in (None, ""):
                    dist = str(valor).strip()
    return quantidade, dist


def montar_indice(uf, arquivos, anterior, nomes):
    """
    arquivos: [{chave, municipio, postes, dist, modificado}]
    Devolve (indice, chaves substituídas). Campos já existentes são mantidos.
    """
    linhas = (anterior or {}).get("arquivos") or []
    antigas = {i.get("arquivo"): i for i in linhas if isinstance(i, dict)}
    nomes_antigos = {
        str(i.get("municipio")): i["nome"]
        for i in linhas if isinstance(i, dict) and i.get("nome")
    }

    recentes = {}
    for a in sorted(arquivos, key=lambda a: (a["modificado"], a["chave"])):
        if a["dist"]:
            recentes[(a["municipio"], a["dist"])] = a["chave"]

    itens, substituidos = [], []
    for a in sorted(arquivos, key=lambda a: (a["municipio"], a["chave"])):
        if a["dist"] and recentes[(a["municipio"], a["dist"])] != a["chave"]:
            substituidos.append(a["chave"])
            continue
        item = dict(antigas.get(a["chave"]) or {})
        item.update(uf=uf, municipio=a["municipio"], arquivo=a["chave"],
                    postes=a["postes"])
        nome = nomes.get(a["municipio"]) or nomes_antigos.get(a["municipio"])
        if nome:
            item.setdefault("nome", nome)
        itens.append(item)

    indice = dict(anterior or {})
    indice.pop("municipios", None)
    indice.update(
        projeto="FiberX ANEEL", uf_processada=uf,
        total_municipios=len({i["municipio"] for i in itens}),
        total_arquivos=len(itens),
        total_postes=sum(i["postes"] for i in itens),
        arquivos=itens,
    )
    indice.setdefault("versao", 2)
    return indice, substituidos


def apagaveis(arquivos, substituidos):
    """Antigos que podem ser apagados: o novo tem ao menos metade dos postes."""
    por_chave = {a["chave"]: a for a in arquivos}
    novo = {}
    for a in sorted(arquivos, key=lambda a: (a["modificado"], a["chave"])):
        if a["dist"] and a["chave"] not in substituidos:
            novo[(a["municipio"], a["dist"])] = a
    seguros = []
    for chave in substituidos:
        velho = por_chave[chave]
        atual = novo.get((velho["municipio"], velho["dist"]))
        if atual and atual["postes"] * 2 >= velho["postes"]:
            seguros.append(chave)
        else:
            print(f"AVISO: {chave} mantido (versão nova bem menor).")
    return seguros


def juntar_origens(uf, atual, novas):
    """Soma os origem_gdb.json das distribuidoras (usado pela auditoria)."""
    bases = {}
    for origem in [atual, *novas]:
        if isinstance(origem, dict) and origem.get("uf") == uf:
            gdbs = origem.get("geodatabases") or []
            if len(gdbs) == 1:
                bases[gdbs[0]["geodatabase"]] = (
                    gdbs[0], origem.get("sem_municipio_valido", 0))
            elif gdbs:
                bases[" ".join(g["geodatabase"] for g in gdbs)] = (
                    gdbs, origem.get("sem_municipio_valido", 0))
    if not bases:
        return None
    lista = []
    for gdb, _ in bases.values():
        lista.extend(gdb if isinstance(gdb, list) else [gdb])
    return {
        "uf": uf,
        "total_registros_gdb": sum(g["registros_gdb"] for g in lista),
        "sem_municipio_valido": sum(s for _, s in bases.values()),
        "geodatabases": lista,
    }


def atualizar_uf(cliente, bucket, uf, nomes, origens):
    import r2
    padrao = re.compile(rf"^{uf}/(\d{{7}})/[^/]+\.geojson\.gz$")
    arquivos = []
    with tempfile.TemporaryDirectory() as pasta:
        for objeto in r2.listar(cliente, bucket, f"{uf}/"):
            achou = padrao.match(objeto["Key"])
            if not achou:
                continue
            local = Path(pasta, "atual.geojson.gz")
            cliente.download_file(bucket, objeto["Key"], str(local))
            postes, dist = ler_arquivo(local)
            print(f"{objeto['Key']}: {postes} postes (DIST {dist})")
            arquivos.append({
                "chave": objeto["Key"], "municipio": achou.group(1),
                "postes": postes, "dist": dist,
                "modificado": str(objeto.get("LastModified", "")),
            })
    if not arquivos:
        print(f"{uf}: nenhum arquivo de postes; índice não alterado.")
        return None

    corpo, _ = r2.obter(cliente, bucket, f"{uf}/municipios.json")
    anterior = None
    if corpo is not None:
        Path(f"indice_anterior_{uf}.json").write_bytes(corpo)
        anterior = json.loads(corpo)
    indice, substituidos = montar_indice(uf, arquivos, anterior, nomes)

    def gravar(chave, dados):
        cliente.put_object(
            Bucket=bucket, Key=chave,
            Body=json.dumps(dados, ensure_ascii=False, indent=2).encode(),
            ContentType="application/json; charset=utf-8",
            CacheControl="no-cache")

    gravar(f"{uf}/municipios.json", indice)
    if origens:
        atual, _ = r2.obter(cliente, bucket, f"{uf}/origem_gdb.json")
        junta = juntar_origens(
            uf, json.loads(atual) if atual else None, origens)
        if junta:
            gravar(f"{uf}/origem_gdb.json", junta)

    if os.environ.get("REMOVER_ANTIGOS") == "1":
        for chave in apagaveis(arquivos, substituidos):
            cliente.delete_object(Bucket=bucket, Key=chave)
            print(f"Removido (substituído por versão mais nova): {chave}")
        substituidos = [c for c in substituidos if c not in set(
            apagaveis(arquivos, substituidos))]
    for chave in substituidos:
        print(f"Fora do índice (há versão mais nova, arquivo mantido): {chave}")
    print(f"{uf}: {indice['total_municipios']} municípios, "
          f"{indice['total_arquivos']} arquivos, "
          f"{indice['total_postes']} postes")
    return indice


def main():
    import r2
    ufs = [u.strip().upper() for u in os.environ["UFS"].split(",") if u.strip()]
    nomes = {}
    try:
        dados = json.loads(Path(os.environ["IBGE_ARQ"]).read_text("utf-8"))
        nomes = {str(i["id"]): i["nome"] for i in dados}
    except (KeyError, OSError, ValueError):
        print("AVISO: sem lista do IBGE; municípios novos ficam sem nome.")
    origens = [json.loads(p.read_text("utf-8"))
               for p in Path(os.environ.get("ORIGENS") or "sem-origens")
               .rglob("origem_gdb.json")]
    cliente, bucket = r2.cliente_e_bucket()
    for uf in ufs:
        atualizar_uf(cliente, bucket, uf, nomes, origens)


if __name__ == "__main__":
    main()
