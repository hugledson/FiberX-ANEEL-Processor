
import json
import gzip
import traceback
import os
import gc
import time
from pathlib import Path
from collections import defaultdict

import pandas as pd
import pyogrio
import numpy as np
from scipy.spatial import cKDTree


# ============================================================
# FIBERX AUDITOR ANEEL - BRASIL INTEIRO (QUALQUER DISTRIBUIDORA) V4
# Processamento municipal com controle de atualizacao.
# Compativel com FiberX V36 (a logica de fichas e a mesma da V2).
# A UF de cada municipio vem dos 2 primeiros digitos do codigo IBGE,
# entao uma distribuidora que atende varios estados sai organizada
# certo: <SAIDA_RAIZ>/<UF>/<municipio>/postes.json.gz
# Parametros por variavel de ambiente: DISTRIBUIDORA, GDB_PATH,
# SAIDA_RAIZ, IBGE_ARQ, EXISTENTES_ARQ, SOMENTE_MUNICIPIO,
# REPROCESSAR_EXISTENTES, MAX_MINUTOS.
# ============================================================

PROJETO = "FiberX Auditor Inteligente ANEEL"
UF_POR_CODIGO = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA",
    "16": "AP", "17": "TO", "21": "MA", "22": "PI", "23": "CE",
    "24": "RN", "25": "PB", "26": "PE", "27": "AL", "28": "SE",
    "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP",
    "41": "PR", "42": "SC", "43": "RS", "50": "MS", "51": "MT",
    "52": "GO", "53": "DF",
}
DISTRIBUIDORA = os.environ.get("DISTRIBUIDORA", "").strip()

# Tempo maximo (minutos) para iniciar novos municipios. Ao estourar,
# o script para de forma limpa e o workflow ainda consegue enviar o
# que ja foi gerado. Na proxima execucao ele continua de onde parou.
MAX_MINUTOS = float(os.environ.get("MAX_MINUTOS", "0") or 0)
INICIO = time.monotonic()

GDB = Path(os.environ.get("GDB_PATH", "entrada"))
SAIDA_RAIZ = Path(os.environ.get("SAIDA_RAIZ", "saida"))
IBGE_ARQ = os.environ.get("IBGE_ARQ", "").strip()
EXISTENTES_ARQ = os.environ.get("EXISTENTES_ARQ", "").strip()

SOMENTE_MUNICIPIO = (
    os.environ.get("SOMENTE_MUNICIPIO", "").strip() or None
)

# 0 = preservar pacotes existentes
# 1 = reprocessar e atualizar pacotes existentes
REPROCESSAR_EXISTENTES = (
    os.environ.get("REPROCESSAR_EXISTENTES", "0").strip() == "1"
)

CAMADAS_EQUIPAMENTOS = {
    "transformador": ("UNTRMT", "EQTRMT"),
    "chave": ("UNSEMT", "EQSE"),
    "religador": ("UNREMT", "EQRE"),
    "capacitor": ("UNCRMT", "EQCR"),
}


def limpar(valor):
    if valor is None:
        return None
    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(valor, "item"):
        try:
            return valor.item()
        except Exception:
            pass
    return valor


def registro(linha):
    return {
        str(campo): limpar(valor)
        for campo, valor in linha.items()
        if campo != "geometry"
    }


def ler(camada, **opcoes):
    print(f"  Lendo camada: {camada}", flush=True)
    return pyogrio.read_dataframe(str(GDB), layer=camada, **opcoes)


def exigir_campos(tabela, camada, campos):
    ausentes = [campo for campo in campos if campo not in tabela.columns]
    if ausentes:
        raise RuntimeError(
            f"A camada {camada} não contém os campos obrigatórios {ausentes}. "
            f"Campos encontrados: {list(tabela.columns)}"
        )


def coordenada(geometria):
    if geometria is None or geometria.is_empty:
        return None
    ponto = (
        geometria if geometria.geom_type == "Point"
        else geometria.representative_point()
    )
    return [float(ponto.x), float(ponto.y)]


def coordenadas_linha(geometria):
    if geometria is None or geometria.is_empty:
        return []

    if geometria.geom_type == "LineString":
        partes = [geometria]
    elif geometria.geom_type == "MultiLineString":
        partes = list(geometria.geoms)
    else:
        return []

    resultado = []
    for parte in partes:
        pontos = [
            [float(x), float(y)]
            for x, y, *resto in parte.coords
        ]
        if pontos:
            resultado.append(pontos)

    return resultado


def uf_do_municipio(municipio):
    return UF_POR_CODIGO.get(str(municipio)[:2], "XX")


def pasta_municipio(municipio):
    return SAIDA_RAIZ / uf_do_municipio(municipio) / str(municipio)


def carregar_existentes():
    """Municipios que ja estao no R2 (lista 'UF/codigo' por linha)."""
    if not EXISTENTES_ARQ or not Path(EXISTENTES_ARQ).exists():
        return set()
    linhas = Path(EXISTENTES_ARQ).read_text(encoding="utf-8").split()
    return {linha.strip() for linha in linhas if linha.strip()}


EXISTENTES = carregar_existentes()


def ja_existe(municipio):
    chave = f"{uf_do_municipio(municipio)}/{municipio}"
    return (
        chave in EXISTENTES
        or (pasta_municipio(municipio) / "postes.json.gz").exists()
    )


def carregar_nomes_municipios():
    nomes = {}

    if IBGE_ARQ and Path(IBGE_ARQ).exists():
        try:
            dados = json.loads(
                Path(IBGE_ARQ).read_text(encoding="utf-8")
            )
            for item in dados:
                nomes[str(item["id"])] = item["nome"]
        except Exception as erro:
            print("Aviso ao ler lista do IBGE:", erro)

    return nomes


def gravar_indices_por_uf(nomes, municipios_processados):
    """Cria <UF>/municipios.json (lista completa da UF, formato antigo)."""
    ufs = {uf_do_municipio(m) for m in municipios_processados}
    for uf in sorted(ufs):
        if uf == "XX":
            continue
        arquivos = [
            {"municipio": codigo, "nome": nome}
            for codigo, nome in sorted(nomes.items())
            if UF_POR_CODIGO.get(codigo[:2]) == uf
        ]
        if not arquivos:
            continue
        pasta = SAIDA_RAIZ / uf
        pasta.mkdir(parents=True, exist_ok=True)
        (pasta / "municipios.json").write_text(
            json.dumps(
                {"uf": uf, "arquivos": arquivos},
                ensure_ascii=False,
                indent=2
            ),
            encoding="utf-8"
        )


def localizar_gdb():
    global GDB

    if not GDB.exists():
        raise FileNotFoundError(
            f"Geodatabase não encontrada: {GDB}"
        )

    if GDB.is_dir() and GDB.suffix.lower() != ".gdb":
        geodatabases = list(GDB.rglob("*.gdb"))

        if len(geodatabases) != 1:
            raise RuntimeError(
                f"Esperada exatamente uma pasta .gdb dentro de {GDB}; "
                f"encontradas: {len(geodatabases)}"
            )

        GDB = geodatabases[0]

    if not GDB.is_dir() or GDB.suffix.lower() != ".gdb":
        raise RuntimeError(
            f"O caminho encontrado não é uma geodatabase .gdb: {GDB}"
        )

    print(f"\nGeodatabase: {GDB}", flush=True)


def normalizar_codigo(serie):
    return serie.astype(str).str.replace(r"\.0$", "", regex=True)


def carregar_municipios_disponiveis():
    if SOMENTE_MUNICIPIO:
        return [str(SOMENTE_MUNICIPIO)]

    print("Lendo códigos municipais da camada PONNOT...", flush=True)

    codigos = pyogrio.read_dataframe(
        str(GDB),
        layer="PONNOT",
        columns=["MUN"],
        read_geometry=False
    )["MUN"]

    municipios = sorted(
        normalizar_codigo(codigos.dropna()).unique().tolist()
    )

    return [
        codigo for codigo in municipios
        if codigo and codigo.lower() != "nan"
    ]


def carregar_postes_municipio(municipio):
    print(
        f"\nCarregando postes do município {municipio}...",
        flush=True
    )

    postes = ler("PONNOT", where=f"MUN = '{municipio}'")

    if postes.empty:
        print("Nenhum poste encontrado para o município.")
        return postes

    exigir_campos(postes, "PONNOT", ["COD_ID", "MUN"])

    postes["MUN"] = normalizar_codigo(postes["MUN"])
    postes = postes[postes["MUN"] == str(municipio)].copy()

    print("Postes carregados:", len(postes), flush=True)
    return postes


def carregar_equipamentos_tecnicos(postes, municipio):
    equipamentos = {}
    tecnicos = {}

    limites = postes.total_bounds
    margem = 0.02

    bbox = (
        limites[0] - margem,
        limites[1] - margem,
        limites[2] + margem,
        limites[3] + margem
    )

    for tipo, (camada_un, camada_eq) in CAMADAS_EQUIPAMENTOS.items():
        print(
            f"\nCarregando cadastro municipal: {camada_un}",
            flush=True
        )

        info = pyogrio.read_info(str(GDB), layer=camada_un)
        campos = set(info.get("fields", []))

        if "MUN" in campos:
            cadastro = ler(
                camada_un,
                where=f"MUN = '{municipio}'"
            )
            if "MUN" in cadastro.columns:
                cadastro["MUN"] = normalizar_codigo(
                    cadastro["MUN"]
                )
        else:
            cadastro = ler(camada_un, bbox=bbox)

        equipamentos[tipo] = cadastro

        ids = (
            cadastro["COD_ID"].dropna().astype(str).unique().tolist()
            if "COD_ID" in cadastro.columns else []
        )

        print("  Equipamentos encontrados:", len(ids), flush=True)

        partes = []

        for inicio in range(0, len(ids), 400):
            lote = ids[inicio:inicio + 400]

            valores = ",".join(
                "'" + str(v).replace("'", "''") + "'"
                for v in lote
            )

            consulta = ler(
                camada_eq,
                where=f"COD_ID IN ({valores})"
            )

            if not consulta.empty:
                partes.append(consulta)

        tecnicos[tipo] = (
            pd.concat(partes, ignore_index=True)
            if partes else pd.DataFrame()
        )

        print(
            "  Registros técnicos encontrados:",
            len(tecnicos[tipo]),
            flush=True
        )

    return equipamentos, tecnicos


def carregar_redes_municipio(postes):
    codigos = set(postes["COD_ID"].dropna().astype(str))

    limites = postes.total_bounds
    margem = 0.02

    bbox = (
        limites[0] - margem,
        limites[1] - margem,
        limites[2] + margem,
        limites[3] + margem
    )

    print("  Carregando rede MT...")
    mt = ler("SSDMT", bbox=bbox)

    exigir_campos(
        mt,
        "SSDMT",
        ["COD_ID", "PN_CON_1", "PN_CON_2"]
    )

    mt = mt[
        mt["PN_CON_1"].astype(str).isin(codigos)
        | mt["PN_CON_2"].astype(str).isin(codigos)
    ].copy()

    print("  Segmentos MT relacionados:", len(mt))

    print("  Carregando rede BT...")
    bt = ler("SSDBT", bbox=bbox)

    exigir_campos(
        bt,
        "SSDBT",
        ["COD_ID", "PN_CON_1", "PN_CON_2"]
    )

    bt = bt[
        bt["PN_CON_1"].astype(str).isin(codigos)
        | bt["PN_CON_2"].astype(str).isin(codigos)
    ].copy()

    print("  Segmentos BT relacionados:", len(bt))

    return mt, bt


def escolher_crs_metrico(postes):
    validos = postes[
        postes.geometry.notna()
        & ~postes.geometry.is_empty
    ]

    if validos.empty:
        raise RuntimeError(
            "Não há geometria válida nos postes para escolher a projeção UTM."
        )

    centro = validos.geometry.union_all().centroid

    longitude = float(centro.x)
    latitude = float(centro.y)

    zona = int(np.floor((longitude + 180.0) / 6.0) + 1)
    zona = max(1, min(60, zona))

    epsg = (32700 if latitude < 0 else 32600) + zona
    crs = f"EPSG:{epsg}"

    print(
        f"  Projeção métrica municipal: {crs} "
        f"(longitude {longitude:.4f}, latitude {latitude:.4f})",
        flush=True
    )

    return crs


def montar_fichas(postes, mt, bt, municipio, nome_municipio):
    print("  Preparando fichas...")
    fichas = {}

    for _, poste in postes.iterrows():
        codigo = str(poste["COD_ID"])

        fichas[codigo] = {
            "projeto": PROJETO,
            "versao": 1,
            "municipio": nome_municipio,
            "poste": registro(poste),
            "coordenadas": coordenada(poste.geometry),
            "rede": {"MT": [], "BT": []},
            "equipamentos_relacionados": [],
        }

    indices = {
        "municipio": municipio,
        "postes_MT": {},
        "postes_BT": {},
        "PAC_MT": {},
        "PAC_BT": {},
    }

    print("  Relacionando segmentos MT e BT...")

    for nome_rede, tabela in [("MT", mt), ("BT", bt)]:
        for _, trecho in tabela.iterrows():
            codigo_trecho = str(trecho["COD_ID"])
            dados = registro(trecho)
            dados["coordenadas"] = coordenadas_linha(
                trecho.geometry
            )

            for campo in ("PN_CON_1", "PN_CON_2"):
                poste_id = trecho.get(campo)

                if pd.isna(poste_id):
                    continue

                poste_id = str(poste_id)

                if poste_id in fichas:
                    fichas[poste_id]["rede"][nome_rede].append(dados)

                    chave = f"postes_{nome_rede}"
                    indices[chave].setdefault(poste_id, [])

                    if codigo_trecho not in indices[chave][poste_id]:
                        indices[chave][poste_id].append(codigo_trecho)

            for campo in ("PAC_1", "PAC_2"):
                pac = trecho.get(campo)

                if pd.isna(pac):
                    continue

                chave = f"PAC_{nome_rede}"
                pac = str(pac)

                indices[chave].setdefault(pac, [])

                if codigo_trecho not in indices[chave][pac]:
                    indices[chave][pac].append(codigo_trecho)

    print("  Indices MT:", len(indices["postes_MT"]))
    print("  Indices BT:", len(indices["postes_BT"]))
    print("  Indices PAC MT:", len(indices["PAC_MT"]))
    print("  Indices PAC BT:", len(indices["PAC_BT"]))

    return fichas, indices


def associar_equipamentos(
    fichas, postes, mt, bt,
    equipamentos, tecnicos, municipio
):
    print("  Preparando associação de equipamentos...")

    segmentos_por_pac = defaultdict(list)

    for rede, tabela in [("MT", mt), ("BT", bt)]:
        for _, trecho in tabela.iterrows():
            for numero in ("1", "2"):
                pac = trecho.get(f"PAC_{numero}")
                poste = trecho.get(f"PN_CON_{numero}")

                if pd.isna(pac) or pd.isna(poste):
                    continue

                segmentos_por_pac[str(pac)].append({
                    "segmento_id": str(trecho["COD_ID"]),
                    "rede": rede,
                    "ponta": numero,
                    "poste": str(poste),
                })

    crs_metrico = escolher_crs_metrico(postes)

    postes_m = postes.to_crs(crs_metrico).reset_index(drop=True)

    postes_validos = postes_m[
        postes_m.geometry.notna()
        & ~postes_m.geometry.is_empty
    ].copy().reset_index(drop=True)

    if postes_validos.empty:
        print("  Nenhum poste com geometria válida para associação.")
        return

    pontos_postes = np.column_stack((
        postes_validos.geometry.x.to_numpy(),
        postes_validos.geometry.y.to_numpy()
    ))

    arvore_postes = cKDTree(pontos_postes)

    for tipo, tabela_estado in equipamentos.items():
        print(f"  Associando {tipo}...")

        if "MUN" in tabela_estado.columns:
            tabela = tabela_estado[
                normalizar_codigo(tabela_estado["MUN"]) == municipio
            ].copy()
        else:
            tabela = tabela_estado.copy()

        if tabela.empty:
            print("    Nenhum equipamento nesta camada.")
            continue

        if "COD_ID" not in tabela.columns:
            print(
                f"    AVISO: camada {tipo} sem campo COD_ID; "
                "associação ignorada."
            )
            continue

        codigos = set(
            tabela["COD_ID"].dropna().astype(str)
        )

        tecnicos_municipio = tecnicos[tipo]

        if "COD_ID" in tecnicos_municipio.columns:
            tecnicos_municipio = tecnicos_municipio[
                tecnicos_municipio["COD_ID"].astype(str).isin(codigos)
            ]
        else:
            print(f"    Sem dados técnicos disponíveis para {tipo}.")
            tecnicos_municipio = pd.DataFrame(
                columns=["COD_ID"]
            )

        tecnicos_por_codigo = defaultdict(list)

        for _, tecnico in tecnicos_municipio.iterrows():
            tecnicos_por_codigo[
                str(tecnico["COD_ID"])
            ].append(registro(tecnico))

        tabela_m = tabela.to_crs(crs_metrico)

        associados = 0
        sem_vinculo_pac = 0
        fora_limite = 0

        for _, equipamento in tabela_m.iterrows():
            if (
                equipamento.geometry is None
                or equipamento.geometry.is_empty
            ):
                continue

            cadastro = registro(equipamento)
            codigo_equip = str(cadastro["COD_ID"])

            geometria = equipamento.geometry

            if geometria.geom_type != "Point":
                geometria = geometria.representative_point()

            ponto_equipamento = [
                float(geometria.x),
                float(geometria.y)
            ]

            distancia, indice = arvore_postes.query(
                ponto_equipamento,
                k=1
            )

            distancia = float(distancia)
            indice = int(indice)

            if distancia > 30:
                fora_limite += 1
                continue

            codigo_poste = str(
                postes_validos.iloc[indice]["COD_ID"]
            )

            if codigo_poste not in fichas:
                continue

            candidatos = []

            for campo in ("PAC_1", "PAC_2"):
                pac = cadastro.get(campo)

                if pac is None or pd.isna(pac):
                    continue

                for relacao in segmentos_por_pac.get(str(pac), []):
                    if relacao["poste"] == codigo_poste:
                        candidatos.append(relacao)

            relacao = candidatos[0] if candidatos else None

            if relacao is None:
                sem_vinculo_pac += 1

            fichas[codigo_poste]["equipamentos_relacionados"].append({
                "tipo": tipo,
                "COD_ID": codigo_equip,
                "segmento_id": (
                    relacao["segmento_id"] if relacao else None
                ),
                "rede": relacao["rede"] if relacao else None,
                "ponta": relacao["ponta"] if relacao else None,
                "distancia_poste_m": round(distancia, 2),
                "cadastro": cadastro,
                "dados_tecnicos": tecnicos_por_codigo.get(
                    codigo_equip, []
                ),
            })

            associados += 1

        print(
            "    Associados:", associados,
            "| Sem vínculo PAC:", sem_vinculo_pac,
            "| Acima de 30 m:", fora_limite
        )


def salvar_resultados(fichas, indices, municipio):
    pasta = pasta_municipio(municipio)
    pasta.mkdir(parents=True, exist_ok=True)

    pacote = {
        "projeto": PROJETO,
        "versao": 1,
        "uf": uf_do_municipio(municipio),
        "distribuidora": DISTRIBUIDORA,
        "base_atualizada_em": os.environ.get("FONTE_ISO", ""),
        "municipio": municipio,
        "total_postes": len(fichas),
        "postes": fichas,
        "indices_rede": indices,
    }

    arquivo_saida = pasta / "postes.json.gz"
    arquivo_temporario = pasta / "postes.json.gz.tmp"

    with gzip.open(
        arquivo_temporario,
        "wt",
        encoding="utf-8",
        compresslevel=6
    ) as arquivo:
        json.dump(
            pacote,
            arquivo,
            ensure_ascii=False,
            separators=(",", ":")
        )

    arquivo_temporario.replace(arquivo_saida)

    tamanho = arquivo_saida.stat().st_size / 1024 / 1024

    print(f"  PACOTE CONCLUÍDO: {arquivo_saida}")
    print(
        f"  Postes: {len(fichas)} | Tamanho: {tamanho:.2f} MB"
    )


def main():
    print("=" * 65)
    print(f"FIBERX - AUDITOR INTELIGENTE ANEEL - {DISTRIBUIDORA}")
    print("PROCESSAMENTO DE TODOS OS MUNICÍPIOS")
    print(
        "REPROCESSAR EXISTENTES:",
        REPROCESSAR_EXISTENTES
    )
    print("=" * 65)

    try:
        localizar_gdb()

        exigir_campos(
            pyogrio.read_dataframe(
                str(GDB),
                layer="PONNOT",
                columns=["COD_ID", "MUN"],
                read_geometry=False
            ),
            "PONNOT",
            ["COD_ID", "MUN"]
        )

        municipios = carregar_municipios_disponiveis()
        nomes_municipios = carregar_nomes_municipios()

        resumo = []

        print(
            "Municípios na fila:",
            len(municipios),
            flush=True
        )

        for numero, municipio in enumerate(municipios, start=1):
            print("\n" + "=" * 60)
            print(
                f"MUNICÍPIO {numero}/{len(municipios)}: {municipio}",
                flush=True
            )

            existe = ja_existe(municipio)

            if (
                MAX_MINUTOS
                and (time.monotonic() - INICIO) / 60 > MAX_MINUTOS
                and not (
                    existe
                    and not REPROCESSAR_EXISTENTES
                )
            ):
                print(
                    "Tempo limite interno atingido. "
                    "Municipio adiado para a proxima execucao."
                )
                resumo.append({
                    "municipio": municipio,
                    "status": "ADIADO"
                })
                continue

            if (
                existe
                and not REPROCESSAR_EXISTENTES
            ):
                print(
                    "Pacote existente na pasta de saída. Preservando."
                )

                resumo.append({
                    "municipio": municipio,
                    "status": "PRESERVADO"
                })

                continue

            if (
                existe
                and REPROCESSAR_EXISTENTES
            ):
                print(
                    "Atualização autorizada. "
                    "O pacote antigo será substituído somente "
                    "após a geração do novo."
                )

            try:
                postes = carregar_postes_municipio(municipio)

                if postes.empty:
                    resumo.append({
                        "municipio": municipio,
                        "postes": 0,
                        "status": "SEM POSTES"
                    })
                    continue

                equipamentos, tecnicos = (
                    carregar_equipamentos_tecnicos(
                        postes,
                        municipio
                    )
                )

                mt, bt = carregar_redes_municipio(postes)

                nome_municipio = nomes_municipios.get(
                    municipio,
                    municipio
                )

                fichas, indices = montar_fichas(
                    postes,
                    mt,
                    bt,
                    municipio,
                    nome_municipio
                )

                associar_equipamentos(
                    fichas,
                    postes,
                    mt,
                    bt,
                    equipamentos,
                    tecnicos,
                    municipio
                )

                salvar_resultados(
                    fichas,
                    indices,
                    municipio
                )

                resumo.append({
                    "municipio": municipio,
                    "postes": len(fichas),
                    "status": "OK"
                })

                del postes
                del equipamentos
                del tecnicos
                del mt
                del bt
                del fichas
                del indices

                gc.collect()

            except Exception as erro:
                print(
                    f"ERRO NO MUNICÍPIO {municipio}: {erro}",
                    flush=True
                )

                traceback.print_exc()

                resumo.append({
                    "municipio": municipio,
                    "status": f"ERRO: {erro}"
                })

        gravar_indices_por_uf(
            nomes_municipios,
            [
                item["municipio"] for item in resumo
                if item.get("status") == "OK"
            ]
        )

        pasta_resumo = SAIDA_RAIZ / "_resumos"
        pasta_resumo.mkdir(parents=True, exist_ok=True)

        nome_arquivo = (
            DISTRIBUIDORA.replace(" ", "_").replace("/", "-")
            or "geral"
        )
        arquivo_resumo = (
            pasta_resumo / f"resumo_{nome_arquivo}.json"
        )

        with open(
            arquivo_resumo,
            "w",
            encoding="utf-8"
        ) as arquivo:
            json.dump(
                resumo,
                arquivo,
                ensure_ascii=False,
                indent=2
            )

        concluidos = sum(
            1 for item in resumo
            if item["status"] == "OK"
        )

        preservados = sum(
            1 for item in resumo
            if item["status"] == "PRESERVADO"
        )

        erros = [
            item for item in resumo
            if str(item.get("status", "")).startswith("ERRO")
        ]

        print("\nPROCESSAMENTO ENCERRADO.")
        print(
            "Municípios processados com sucesso:",
            concluidos
        )
        print("Pacotes preservados:", preservados)
        adiados = sum(
            1 for item in resumo
            if item["status"] == "ADIADO"
        )
        print("Municípios adiados (tempo):", adiados)
        print("Municípios com erro:", len(erros))
        print("Resumo:", arquivo_resumo)

        if erros:
            raise RuntimeError(
                "Um ou mais municípios falharam. "
                "Consulte o resumo e o log acima."
            )

    except Exception:
        print("\nERRO GERAL NO PROCESSAMENTO:")
        traceback.print_exc()
        raise


if __name__ == "__main__":
    main()
