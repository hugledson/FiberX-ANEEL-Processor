"""
Procura no ArcGIS Online os itens da BDGD (Geodatabase por distribuidora)
e grava descobertas_arcgis.csv para voce conferir e copiar para o
distribuidoras.json. Nao altera nada sozinho.

Variaveis: QUERY (padrao "BDGD"), OWNER (opcional: usuario/conta da ANEEL).
"""
import csv
import json
import os
import urllib.parse
import urllib.request

QUERY = os.environ.get("QUERY", "BDGD").strip()
OWNER = os.environ.get("OWNER", "").strip()

q = QUERY + (f' AND owner:"{OWNER}"' if OWNER else "")
inicio, linhas = 1, []

while inicio > 0:
    params = urllib.parse.urlencode({
        "q": q, "num": 100, "start": inicio, "f": "json",
        "sortField": "modified", "sortOrder": "desc",
    })
    url = f"https://www.arcgis.com/sharing/rest/search?{params}"
    with urllib.request.urlopen(url, timeout=60) as r:
        dados = json.load(r)
    for item in dados.get("results", []):
        linhas.append({
            "id": item.get("id"),
            "titulo": item.get("title"),
            "tipo": item.get("type"),
            "dono": item.get("owner"),
            "tamanho_mb": round((item.get("size") or 0) / 1024 / 1024, 1),
            "atualizado": __import__("datetime").datetime.utcfromtimestamp((item.get("modified") or 0)/1000).strftime("%Y-%m-%d"),
        })
    inicio = dados.get("nextStart", -1)

with open("descobertas_arcgis.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=list(linhas[0].keys()) if linhas else ["id"])
    w.writeheader()
    w.writerows(linhas)

print(f"{len(linhas)} itens encontrados para a busca: {q}")
for l in linhas[:60]:
    print(l["id"], "|", l["tipo"], "|", l["dono"], "|", l["titulo"], "|", l["tamanho_mb"], "MB |", l["atualizado"])
