import json
import gzip
import traceback
import os
from pathlib import Path
from collections import defaultdict

import pandas as pd
import pyogrio
import numpy as np
from scipy.spatial import cKDTree


# ============================================================
# FIBERX AUDITOR ANEEL - PROCESSAMENTO DE TODOS OS MUNICIPIOS CE
# Gera um pacote postes.json.gz por municipio.
# Mantem o formato compativel com o FiberX V36.
# ============================================================

PROJETO = "FiberX Auditor Inteligente ANEEL"

# Caminhos configuráveis para execução local ou no GitHub Actions.
# No GitHub, o workflow define GDB_PATH após extrair o ZIP do Google Drive.
GDB = Path(os.environ.get("GDB_PATH", "entrada"))
SAIDA_BASE = Path(os.environ.get("SAIDA_BASE", "saida/CE"))

# Teste inicial: Abaiara (IBGE 2300101). Para liberar todos os municípios,
# o workflow poderá definir SOMENTE_MUNICIPIO vazio após validar o pacote.
SOMENTE_MUNICIPIO = os.environ.get("SOMENTE_MUNICIPIO", "2300101").strip() or None

# Equipamentos e respectivas tabelas de dados tecnicos.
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


def coordenada(geometria):
    if geometria is None or geometria.is_empty:
        return None
    ponto = geometria if geometria.geom_type == "Point" else geometria.representative_point()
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
        pontos = [[float(x), float(y)] for x, y, *resto in parte.coords]
        if pontos:
            resultado.append(pontos)
    return resultado


def carregar_nomes_municipios():
    indice = SAIDA_BASE / "municipios.json"
    nomes = {}
    if indice.exists():
        try:
            dados = json.loads(indice.read_text(encoding="utf-8"))
            for item in dados.get("arquivos", []):
                codigo = str(item.get("municipio", ""))
                nome = item.get("nome")
                if codigo and nome:
                    nomes[codigo] = nome
        except Exception as erro:
            print("Aviso: nao foi possivel ler nomes do municipios.json:", erro)
    return nomes


def carregar_base():
    global GDB
    if not GDB.exists():
        raise FileNotFoundError(f"Geodatabase não encontrada: {GDB}")
    if GDB.is_dir() and GDB.suffix.lower() != ".gdb":
        geodatabases = list(GDB.rglob("*.gdb"))
        if len(geodatabases) != 1:
            raise RuntimeError(
                f"Esperada exatamente uma pasta .gdb dentro de {GDB}; encontradas: {len(geodatabases)}"
            )
        GDB = geodatabases[0]
    print(f"\nGeodatabase: {GDB}")
    print("\n=== CARREGANDO POSTES DE TODOS OS MUNICIPIOS ===")
    postes = ler("PONNOT")
    if postes.empty:
        raise RuntimeError("A camada PONNOT nao retornou postes.")
    if "MUN" not in postes.columns:
        raise RuntimeError("A camada PONNOT nao possui o campo MUN.")

    postes["MUN"] = postes["MUN"].astype(str).str.replace(r"\.0$", "", regex=True)
    municipios = sorted(postes["MUN"].dropna().unique().tolist())

    if SOMENTE_MUNICIPIO:
        codigo = str(SOMENTE_MUNICIPIO)
        postes = postes[postes["MUN"] == codigo].copy()
        municipios = [codigo] if not postes.empty else []

    print("Municipios encontrados:", len(municipios))
    print("Postes carregados:", len(postes))

    # Camadas de equipamentos sao carregadas uma vez para evitar reler
    # a mesma camada em cada um dos municipios.
    equipamentos = {}
    tecnicos = {}
    for tipo, (camada_un, camada_eq) in CAMADAS_EQUIPAMENTOS.items():
        print(f"\nCarregando camada de cadastro: {camada_un}")
        cadastro = ler(camada_un)
        if "MUN" in cadastro.columns:
            cadastro["MUN"] = cadastro["MUN"].astype(str).str.replace(r"\.0$", "", regex=True)
        equipamentos[tipo] = cadastro

        print(f"Carregando camada tecnica: {camada_eq}")
        tecnicos[tipo] = ler(camada_eq)

    return postes, municipios, equipamentos, tecnicos


def carregar_redes_municipio(postes):
    codigos = set(postes["COD_ID"].dropna().astype(str))
    limites = postes.total_bounds
    margem = 0.02
    bbox = (
        limites[0] - margem,
        limites[1] - margem,
        limites[2] + margem,
        limites[3] + margem,
    )

    print("  Carregando rede MT...")
    mt = ler("SSDMT", bbox=bbox)
    mt = mt[
        mt["PN_CON_1"].astype(str).isin(codigos)
        | mt["PN_CON_2"].astype(str).isin(codigos)
    ].copy()

    print("  Segmentos MT relacionados:", len(mt))

    print("  Carregando rede BT...")
    bt = ler("SSDBT", bbox=bbox)
    bt = bt[
        bt["PN_CON_1"].astype(str).isin(codigos)
        | bt["PN_CON_2"].astype(str).isin(codigos)
    ].copy()

    print("  Segmentos BT relacionados:", len(bt))
    return mt, bt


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
            dados["coordenadas"] = coordenadas_linha(trecho.geometry)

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


def associar_equipamentos(fichas, postes, mt, bt, equipamentos, tecnicos, municipio):
    print("  Preparando associacao de equipamentos...")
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

    # Índice espacial em metros: criado uma única vez por município.
    # cKDTree evita comparar cada equipamento com todos os postes.
    postes_m = postes.to_crs("EPSG:31984").reset_index(drop=True)
    postes_validos = postes_m[
        postes_m.geometry.notna() & ~postes_m.geometry.is_empty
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
            tabela = tabela_estado[tabela_estado["MUN"] == municipio].copy()
        else:
            # Sem campo municipal, nao associar objetos de outros municipios
            # por aproximacao geografica. Usa apenas os que caem na area local.
            limites = postes.total_bounds
            margem = 0.02
            bbox = (limites[0] - margem, limites[1] - margem,
                    limites[2] + margem, limites[3] + margem)
            tabela = tabela_estado.cx[bbox[0]:bbox[2], bbox[1]:bbox[3]].copy()

        codigos = set(tabela["COD_ID"].dropna().astype(str))
        tecnicos_municipio = tecnicos[tipo]
        tecnicos_municipio = tecnicos_municipio[
            tecnicos_municipio["COD_ID"].astype(str).isin(codigos)
        ]

        tecnicos_por_codigo = defaultdict(list)
        for _, tecnico in tecnicos_municipio.iterrows():
            tecnicos_por_codigo[str(tecnico["COD_ID"])].append(registro(tecnico))

        tabela_m = tabela.to_crs("EPSG:31984")
        associados = 0
        sem_vinculo_pac = 0
        fora_limite = 0

        for _, equipamento in tabela_m.iterrows():
            if equipamento.geometry is None:
                continue

            cadastro = registro(equipamento)
            codigo_equip = str(cadastro["COD_ID"])

            geometria = equipamento.geometry
            if geometria.geom_type != "Point":
                geometria = geometria.representative_point()
            ponto_equipamento = [float(geometria.x), float(geometria.y)]
            distancia, indice = arvore_postes.query(ponto_equipamento, k=1)
            distancia = float(distancia)
            indice = int(indice)
            if distancia > 30:
                fora_limite += 1
                continue

            codigo_poste = str(postes_validos.iloc[indice]["COD_ID"])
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
                "segmento_id": relacao["segmento_id"] if relacao else None,
                "rede": relacao["rede"] if relacao else None,
                "ponta": relacao["ponta"] if relacao else None,
                "distancia_poste_m": round(distancia, 2),
                "cadastro": cadastro,
                "dados_tecnicos": tecnicos_por_codigo.get(codigo_equip, []),
            })
            associados += 1

        print("    Associados:", associados,
              "| Sem vinculo PAC:", sem_vinculo_pac,
              "| Acima de 30 m:", fora_limite)


def salvar_resultados(fichas, indices, municipio):
    pasta = SAIDA_BASE / municipio
    pasta.mkdir(parents=True, exist_ok=True)

    pacote = {
        "projeto": PROJETO,
        "versao": 1,
        "uf": "CE",
        "municipio": municipio,
        "total_postes": len(fichas),
        "postes": fichas,
        "indices_rede": indices,
    }

    arquivo_saida = pasta / "postes.json.gz"
    arquivo_temporario = pasta / "postes.json.gz.tmp"

    with gzip.open(arquivo_temporario, "wt", encoding="utf-8", compresslevel=6) as arquivo:
        json.dump(pacote, arquivo, ensure_ascii=False, separators=(",", ":"))

    arquivo_temporario.replace(arquivo_saida)
    tamanho = arquivo_saida.stat().st_size / 1024 / 1024
    print(f"  PACOTE CONCLUIDO: {arquivo_saida}")
    print(f"  Postes: {len(fichas)} | Tamanho: {tamanho:.2f} MB")


def main():
    print("=" * 65)
    print("FIBERX - AUDITOR INTELIGENTE ANEEL")
    print("PROCESSAMENTO DE PACOTES MUNICIPAIS - CEARA (SciPy cKDTree)")
    print("=" * 65)

    try:
        postes_estado, municipios, equipamentos, tecnicos = carregar_base()

        nomes_municipios = carregar_nomes_municipios()
        resumo = []
        for numero, municipio in enumerate(municipios, start=1):
            print("\n" + "=" * 60)
            print(f"MUNICIPIO {numero}/{len(municipios)}: {municipio}")

            postes = postes_estado[postes_estado["MUN"] == municipio].copy()
            if postes.empty:
                print("Sem postes. Pulando.")
                continue

            pasta_existente = SAIDA_BASE / municipio
            pacote_existente = pasta_existente / "postes.json.gz"
            # Preserva os dois pacotes ja validados no FiberX.
            if municipio in {"2301307", "2309201"} and pacote_existente.exists():
                print("Pacote ja validado existe. Preservando sem sobrescrever.")
                resumo.append({
                    "municipio": municipio,
                    "postes": len(postes),
                    "status": "PRESERVADO - pacote ja validado",
                })
                continue

            nome_municipio = nomes_municipios.get(municipio, municipio)

            try:
                mt, bt = carregar_redes_municipio(postes)
                fichas, indices = montar_fichas(
                    postes, mt, bt, municipio, nome_municipio
                )
                associar_equipamentos(
                    fichas, postes, mt, bt,
                    equipamentos, tecnicos, municipio
                )
                salvar_resultados(fichas, indices, municipio)
                resumo.append({
                    "municipio": municipio,
                    "postes": len(fichas),
                    "status": "OK",
                })
            except Exception as erro:
                print(f"ERRO NO MUNICIPIO {municipio}: {erro}")
                traceback.print_exc()
                resumo.append({
                    "municipio": municipio,
                    "postes": len(postes),
                    "status": f"ERRO: {erro}",
                })

        arquivo_resumo = SAIDA_BASE / "resumo_processamento_CE.json"
        SAIDA_BASE.mkdir(parents=True, exist_ok=True)
        with open(arquivo_resumo, "w", encoding="utf-8") as arquivo:
            json.dump(resumo, arquivo, ensure_ascii=False, indent=2)

        concluidos = sum(1 for item in resumo if item["status"] == "OK")
        print("\nPROCESSAMENTO ENCERRADO.")
        print("Municipios processados com sucesso:", concluidos)
        print("Municipios com erro:", len(resumo) - concluidos)
        print("Resumo:", arquivo_resumo)

    except Exception:
        print("\nERRO GERAL NO PROCESSAMENTO:")
        traceback.print_exc()


if __name__ == "__main__":
    main()
