"""
Formato do pacote AUDITOR/<UF>/<IBGE>/postes.json.gz: leitura, validação e
união de distribuidoras que atendem o mesmo município.

Só usa a biblioteca padrão.
"""
import gzip
import json
import math
import re
import zlib

UF_POR_CODIGO = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA",
    "16": "AP", "17": "TO", "21": "MA", "22": "PI", "23": "CE",
    "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE",
    "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP",
    "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT",
    "52": "GO", "53": "DF",
}

INDICES = ("postes_MT", "postes_BT", "PAC_MT", "PAC_BT")


class PacoteInvalido(ValueError):
    pass


def ler_pacote(dados):
    """Descompacta e interpreta. Um GZIP truncado ou corrompido gera erro."""
    try:
        return json.loads(gzip.decompress(dados).decode("utf-8"))
    except (OSError, EOFError, zlib.error, UnicodeDecodeError,
            json.JSONDecodeError) as erro:
        raise PacoteInvalido(f"GZIP/JSON ilegível: {erro}") from erro


def serializar(pacote):
    texto = json.dumps(pacote, ensure_ascii=False, separators=(",", ":"))
    return gzip.compress(texto.encode("utf-8"), compresslevel=6, mtime=0)


def validar(pacote, uf, municipio):
    """Levanta PacoteInvalido se o pacote não puder ser publicado."""
    if not isinstance(pacote, dict):
        raise PacoteInvalido("o conteúdo não é um objeto JSON")

    for campo in ("projeto", "versao", "uf", "municipio",
                  "total_postes", "postes", "indices_rede"):
        if campo not in pacote:
            raise PacoteInvalido(f"campo ausente: {campo}")

    if str(pacote["municipio"]) != municipio:
        raise PacoteInvalido(
            f"município do pacote ({pacote['municipio']}) "
            f"difere do caminho ({municipio})"
        )

    if pacote["uf"] != uf or UF_POR_CODIGO.get(municipio[:2]) != uf:
        raise PacoteInvalido(f"UF incoerente para o município {municipio}")

    postes = pacote["postes"]
    if not isinstance(postes, dict) or not postes:
        raise PacoteInvalido("pacote sem postes")

    if pacote["total_postes"] != len(postes):
        raise PacoteInvalido(
            f"total_postes={pacote['total_postes']} mas há {len(postes)}"
        )

    for nome in INDICES:
        if not isinstance(pacote["indices_rede"].get(nome), dict):
            raise PacoteInvalido(f"índice ausente: {nome}")

    com_coordenada = 0
    for chave, ficha in postes.items():
        if ficha.get("poste", {}).get("COD_ID") is None:
            raise PacoteInvalido(f"poste {chave} sem COD_ID")
        ponto = ficha.get("coordenadas")
        if ponto is None:
            continue
        if len(ponto) != 2 or not all(math.isfinite(v) for v in ponto):
            raise PacoteInvalido(f"coordenada inválida no poste {chave}")
        com_coordenada += 1

    if not com_coordenada:
        raise PacoteInvalido("nenhum poste tem coordenada")


def _fonte_da_ficha(ficha, padrao):
    """Identifica a distribuidora pelo campo DIST da própria ANEEL."""
    valor = ficha.get("poste", {}).get("DIST")
    if valor is None:
        valor = ficha.get("fonte") or padrao
    return re.sub(r"\.0$", "", str(valor or "").strip())


def separar_por_fonte(pacote):
    """{fonte: {"distribuidora", "base_atualizada_em", "fichas": [..]}}"""
    padrao = pacote.get("distribuidora", "")
    descricoes = {
        item["id"]: item for item in pacote.get("fontes", [])
    }
    fontes = {}

    for ficha in pacote["postes"].values():
        fonte = _fonte_da_ficha(ficha, padrao)
        if fonte not in fontes:
            descricao = descricoes.get(fonte, pacote)
            fontes[fonte] = {
                "distribuidora": descricao.get("distribuidora", ""),
                "base_atualizada_em": descricao.get("base_atualizada_em", ""),
                "fichas": [],
            }
        fontes[fonte]["fichas"].append(ficha)

    return fontes


def montar_indices(postes, municipio):
    """Mesma regra de montar_fichas() em processar_municipios.py."""
    indices = {"municipio": municipio}
    indices.update({nome: {} for nome in INDICES})

    def incluir(nome, chave, segmento):
        lista = indices[nome].setdefault(chave, [])
        if segmento not in lista:
            lista.append(segmento)

    for chave, ficha in postes.items():
        for rede in ("MT", "BT"):
            for trecho in ficha.get("rede", {}).get(rede, []):
                segmento = str(trecho["COD_ID"])
                incluir(f"postes_{rede}", chave, segmento)
                for campo in ("PAC_1", "PAC_2"):
                    if trecho.get(campo) is not None:
                        incluir(f"PAC_{rede}", str(trecho[campo]), segmento)

    return indices


def unir(existente, novo):
    """
    Devolve (pacote_final, houve_uniao).

    Os postes das distribuidoras presentes em `novo` são substituídos pelos
    novos. Postes de OUTRAS distribuidoras já publicados são preservados.
    Sem outra distribuidora, devolve `novo` sem nenhuma alteração.
    """
    novas = separar_por_fonte(novo)
    antigas = separar_por_fonte(existente)
    preservadas = {
        fonte: dados for fonte, dados in antigas.items()
        # fonte vazia = pacote antigo sem identificação: é substituído
        if fonte and fonte not in novas
        and dados["distribuidora"] != novo.get("distribuidora")
    }

    if not preservadas:
        return novo, False

    todas = {**preservadas, **novas}
    postes = {}
    fontes = []

    for fonte in sorted(todas):
        dados = todas[fonte]
        for ficha in dados["fichas"]:
            codigo = str(ficha["poste"]["COD_ID"])
            chave = codigo
            # COD_ID só é único dentro de uma distribuidora
            if chave in postes:
                chave = f"{codigo}@{fonte}"
            postes[chave] = {**ficha, "fonte": fonte}
        fontes.append({
            "id": fonte,
            "distribuidora": dados["distribuidora"],
            "base_atualizada_em": dados["base_atualizada_em"],
            "total_postes": len(dados["fichas"]),
        })

    final = {
        **novo,
        "distribuidora": "; ".join(
            f["distribuidora"] for f in fontes if f["distribuidora"]
        ),
        "base_atualizada_em": max(f["base_atualizada_em"] for f in fontes),
        "fontes": fontes,
        "total_postes": len(postes),
        "postes": postes,
        "indices_rede": montar_indices(postes, str(novo["municipio"])),
    }

    return final, True


def fontes_do_pacote(pacote):
    """{distribuidora: data da base}, gravado nos metadados do objeto R2."""
    if pacote.get("fontes"):
        return {
            f["distribuidora"]: f["base_atualizada_em"]
            for f in pacote["fontes"]
        }
    return {
        pacote.get("distribuidora", ""): pacote.get("base_atualizada_em", "")
    }
