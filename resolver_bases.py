"""
Descobre, a cada execucao, o item MAIS RECENTE da BDGD de cada
distribuidora no ArcGIS da ANEEL e monta a matriz do workflow.

A ANEEL publica um item novo por distribuidora a cada data-base, com
titulo no formato:  Nome_<codigo>_<data-base>_V<versao>_<AAAAMMDD-HHMM>
Aqui a gente agrupa pelo <codigo> e fica com a data-base mais nova.

Entradas (variaveis de ambiente):
  FILTRO   "TODOS" ou codigos separados por virgula (ex.: 2866,5697)
  GITHUB_OUTPUT  (opcional) onde gravar matriz=...
"""
import json
import os
import re
import sys
import urllib.parse
import urllib.request

DONO = "aneel_aneel"
TIPO = "File Geodatabase"
PADRAO = re.compile(
    r"^(?P<nome>.+)_(?P<cod>\d+)_(?P<base>\d{4}-\d{2}-\d{2})"
    r"_[VM](?P<ver>\d+)_(?P<ts>\d{8}-\d{4})$"
)


def buscar_itens(consulta="BDGD"):
    itens, inicio = [], 1
    while inicio > 0:
        params = urllib.parse.urlencode({
            "q": consulta, "num": 100, "start": inicio, "f": "json",
        })
        url = f"https://www.arcgis.com/sharing/rest/search?{params}"
        with urllib.request.urlopen(url, timeout=90) as r:
            dados = json.load(r)
        itens.extend(dados.get("results", []))
        inicio = dados.get("nextStart", -1)
    return itens


def escolher_mais_recentes(itens):
    """{codigo: {id, titulo, nome, base, ts}} com a data-base mais nova."""
    melhores = {}
    for item in itens:
        if item.get("owner") != DONO or item.get("type") != TIPO:
            continue
        m = PADRAO.match(item.get("title", ""))
        if not m:
            continue
        chave = (m["base"], m["ts"])
        atual = melhores.get(m["cod"])
        if atual is None or chave > atual["chave"]:
            melhores[m["cod"]] = {
                "chave": chave,
                "id": item["id"],
                "titulo": item["title"],
                "nome": m["nome"],
                "base": m["base"],
            }
    return melhores


def montar_matriz(config, melhores, filtro):
    pedidos = None
    if filtro.strip().upper() != "TODOS":
        pedidos = {c.strip() for c in filtro.split(",") if c.strip()}

    matriz, avisos = [], []
    for entrada in config:
        codigo = str(entrada["codigo"])
        if pedidos is not None and codigo not in pedidos:
            continue
        # Desativada so vale para "TODOS"; pedido explicito sempre roda.
        if pedidos is None and not entrada.get("ativo", True):
            continue
        achado = melhores.get(codigo)
        if not achado:
            avisos.append(f"Sem item no ArcGIS para o codigo {codigo} "
                          f"({entrada.get('nome')})")
            continue
        nome = entrada.get("nome") or achado["nome"]
        seguro = re.sub(r"[^A-Za-z0-9_-]", "_", nome)
        matriz.append({
            "id": f"{seguro}_{codigo}",
            "codigo": codigo,
            "distribuidora": nome,
            "arcgis_item": achado["id"],
            "base": achado["base"],
        })

    if pedidos is not None:
        conhecidos = {str(e["codigo"]) for e in config}
        for c in sorted(pedidos - conhecidos):
            avisos.append(f"Codigo {c} nao esta no distribuidoras.json")
    return matriz, avisos


def main():
    filtro = os.environ.get("FILTRO", "TODOS")
    with open("distribuidoras.json", encoding="utf-8") as f:
        config = json.load(f)

    melhores = escolher_mais_recentes(buscar_itens())
    print(f"Distribuidoras encontradas no ArcGIS: {len(melhores)}")

    novas = sorted(
        set(melhores) - {str(e["codigo"]) for e in config}
    )
    for c in novas:
        print(f"AVISO: codigo {c} ({melhores[c]['nome']}) existe no "
              "ArcGIS mas nao esta no distribuidoras.json")

    matriz, avisos = montar_matriz(config, melhores, filtro)
    for a in avisos:
        print("AVISO:", a)
    for m in matriz:
        print(f"  {m['codigo']:>5} | {m['distribuidora']:<28} | "
              f"base {m['base']} | item {m['arcgis_item']}")

    if not matriz:
        print("ERRO: nenhuma distribuidora selecionada.")
        sys.exit(1)

    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8") as f:
            f.write("matriz=" + json.dumps(matriz, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
