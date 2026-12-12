
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ARQUIVO_CATALOGO = Path("catalogo_aneel.json")
ARQUIVO_CANDIDATOS = Path("catalogo_aneel_candidatos.json")

ARCgis_SEARCH = "https://www.arcgis.com/sharing/rest/search"

CONSULTAS = [
    'BDGD ANEEL',
    '"Base de Dados Geográfica da Distribuidora"',
    'ANEEL distribuição energia GDB',
    'ANEEL distribuidora postes geodatabase',
    'ANEEL permissionária distribuição BDGD'
]

PALAVRAS_RELEVANTES = [
    "bdgd", "aneel", "copel", "enel",
    "neoenergia", "energisa", "equatorial",
    "cemig", "cpfl", "edp", "rge",
    "celesc", "light", "amazonas energia",
    "sulgipe", "certrel", "cooperativa"
]

TIPOS_GDB = [
    "file geodatabase",
    "geodatabase",
    "gdb"
]


def requisitar_json(url):
    requisicao = urllib.request.Request(
        url,
        headers={"User-Agent": "FiberX-Auditor-ANEEL/2.0"}
    )

    with urllib.request.urlopen(requisicao, timeout=90) as resposta:
        return json.loads(resposta.read().decode("utf-8"))


def consultar_arcgis(consulta, pagina):
    parametros = {
        "q": consulta,
        "num": 100,
        "start": pagina,
        "sortField": "modified",
        "sortOrder": "desc",
        "f": "json"
    }

    url = ARCgis_SEARCH + "?" + urllib.parse.urlencode(parametros)
    return requisitar_json(url)


def identificar_versao(titulo):
    data = re.search(r"(20\d{2}-\d{2}-\d{2})", titulo)
    versao = re.search(r"\bV(\d+)\b", titulo, re.IGNORECASE)

    return {
        "data_referencia": data.group(1) if data else None,
        "versao": "V" + versao.group(1) if versao else None
    }


def validar_download(item_id):
    url = (
        "https://www.arcgis.com/sharing/rest/content/"
        f"items/{item_id}/data"
    )

    try:
        requisicao = urllib.request.Request(
            url,
            method="HEAD",
            headers={"User-Agent": "FiberX-Auditor-ANEEL/2.0"}
        )

        with urllib.request.urlopen(requisicao, timeout=30) as resposta:
            tipo = resposta.headers.get("Content-Type", "")
            tamanho = resposta.headers.get("Content-Length")

            return {
                "url_download": url,
                "http": resposta.status,
                "content_type": tipo,
                "tamanho_bytes": int(tamanho) if tamanho else None,
                "validado": resposta.status == 200
            }

    except Exception as erro:
        return {
            "url_download": url,
            "validado": False,
            "erro": str(erro)
        }


def carregar_catalogo():
    if ARQUIVO_CATALOGO.exists():
        with open(ARQUIVO_CATALOGO, encoding="utf-8") as arquivo:
            return json.load(arquivo)

    return {
        "projeto": "FiberX Auditor ANEEL",
        "versao_catalogo": 1,
        "fonte": "ANEEL - BDGD",
        "estados": {}
    }


def buscar_candidatos():
    encontrados = {}

    for consulta in CONSULTAS:
        print("\nConsulta:", consulta)

        pagina = 1

        while pagina <= 901:
            try:
                resultado = consultar_arcgis(consulta, pagina)
            except Exception as erro:
                print("Erro na consulta:", erro)
                break

            itens = resultado.get("results", [])

            if not itens:
                break

            for item in itens:
                titulo = item.get("title", "")
                item_id = item.get("id", "")
                tipo = item.get("type", "")

                if not item_id or not titulo:
                    continue

                texto = titulo.lower()
                tipo_lower = tipo.lower()

                relevante = any(
                    palavra in texto
                    for palavra in PALAVRAS_RELEVANTES
                )

                tipo_gdb = any(
                    palavra in tipo_lower
                    for palavra in TIPOS_GDB
                )

                if not relevante:
                    continue

                if not tipo_gdb and not any(
                    extensao in texto
                    for extensao in [".gdb", ".zip", "geodatabase"]
                ):
                    continue

                versao = identificar_versao(titulo)

                encontrados[item_id] = {
                    "nome": titulo,
                    "item_arcgis": item_id,
                    "url_item": (
                        "https://www.arcgis.com/home/item.html?id="
                        + item_id
                    ),
                    "formato_arcgis": tipo,
                    "data_referencia": versao["data_referencia"],
                    "versao": versao["versao"],
                    "modificado": item.get("modified"),
                    "proprietario": item.get("owner"),
                    "status": "pendente_validacao"
                }

            total = resultado.get("total", 0)

            print(
                f"Página {pagina}: {len(itens)} itens; "
                f"total informado: {total}"
            )

            if pagina + 100 > total or len(itens) < 100:
                break

            pagina += 100
            time.sleep(0.3)

    return encontrados


def principal():
    print("=" * 65)
    print("FIBERX AUDITOR ANEEL - DESCOBERTA GERAL DE BASES")
    print("=" * 65)

    catalogo = carregar_catalogo()

    encontrados = buscar_candidatos()

    candidatos = sorted(
        encontrados.values(),
        key=lambda item: item.get("modificado") or 0,
        reverse=True
    )

    print("\nValidando links dos candidatos...")

    for indice, item in enumerate(candidatos, 1):
        resultado = validar_download(item["item_arcgis"])

        item.update(resultado)

        print(
            f"{indice}/{len(candidatos)} - "
            f"{item['nome']} - "
            f"válido: {item.get('validado', False)}"
        )

        time.sleep(0.2)

    documento = {
        "projeto": "FiberX Auditor ANEEL",
        "versao": 2,
        "gerado_em": datetime.now(timezone.utc).isoformat(),
        "fonte": "ArcGIS público",
        "total_candidatos": len(candidatos),
        "total_links_validos": sum(
            1 for item in candidatos
            if item.get("validado")
        ),
        "observacao": (
            "Candidatos descobertos automaticamente. "
            "A UF, concessionária e estrutura da GDB "
            "ainda precisam ser confirmadas antes da publicação."
        ),
        "candidatos": candidatos
    }

    with open(ARQUIVO_CANDIDATOS, "w", encoding="utf-8") as arquivo:
        json.dump(documento, arquivo, ensure_ascii=False, indent=2)

    with open(ARQUIVO_CATALOGO, "w", encoding="utf-8") as arquivo:
        json.dump(catalogo, arquivo, ensure_ascii=False, indent=2)

    print("\n" + "=" * 65)
    print("DESCOBERTA CONCLUÍDA")
    print("Candidatos:", len(candidatos))
    print("Links válidos:", documento["total_links_validos"])
    print("Catálogo oficial preservado.")
    print("Arquivo gerado:", ARQUIVO_CANDIDATOS)
    print("=" * 65)


if __name__ == "__main__":
    principal()
