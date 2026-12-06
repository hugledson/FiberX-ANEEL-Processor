import argparse
import gzip
import json
import re
import shutil
from collections import defaultdict
from pathlib import Path

import pandas as pd
import pyogrio
from shapely.geometry import mapping


CAMADA_POSTES = "PONNOT"
CAMPO_MUNICIPIO = "MUN"

UF_IBGE = {
    "11": "RO", "12": "AC", "13": "AM", "14": "RR",
    "15": "PA", "16": "AP", "17": "TO",
    "21": "MA", "22": "PI", "23": "CE", "24": "RN",
    "25": "PB", "26": "PE", "27": "AL", "28": "SE",
    "29": "BA",
    "31": "MG", "32": "ES", "33": "RJ", "35": "SP",
    "41": "PR", "42": "SC", "43": "RS",
    "50": "MS", "51": "MT", "52": "GO", "53": "DF",
}


def valor_json(valor):
    if valor is None:
        return None

    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        pass

    if hasattr(valor, "item"):
        valor = valor.item()

    if isinstance(valor, (str, int, float, bool)):
        return valor

    return str(valor)


def codigo_municipio(valor):
    if valor is None:
        return None

    try:
        if pd.isna(valor):
            return None
    except (TypeError, ValueError):
        return None

    texto = str(valor).strip()

    if not texto:
        return None

    if texto.endswith(".0"):
        texto = texto[:-2]

    codigo = re.sub(r"\D", "", texto)

    if len(codigo) != 7:
        return None

    if codigo[:2] not in UF_IBGE:
        return None

    return codigo


def localizar_geodatabases(entrada):
    return sorted(Path(entrada).rglob("*.gdb"))


def processar_geodatabase(gdb, saida, distribuidora, bloco):
    print(f"\nProcessando: {gdb}")

    camadas = pyogrio.list_layers(gdb)
    nomes_camadas = [str(item[0]) for item in camadas]

    if CAMADA_POSTES not in nomes_camadas:
        print(f"Camada {CAMADA_POSTES} não encontrada. Ignorando.")
        return []

    info = pyogrio.read_info(gdb, layer=CAMADA_POSTES)
    campos = info.get("fields", [])

    if CAMPO_MUNICIPIO not in campos:
        raise ValueError(
            f"Campo {CAMPO_MUNICIPIO} não encontrado em {gdb}"
        )

    total = info.get("features", 0)

    if total is None or total < 0:
        raise ValueError("Não foi possível identificar o total de registros.")

    if not info.get("crs"):
        raise ValueError(f"CRS não identificado em {gdb}")

    print(f"Registros informados pela base: {total}")
    print(f"CRS original: {info.get('crs')}")

    nome_fonte = re.sub(
        r"[^A-Za-z0-9_-]+",
        "_",
        distribuidora.strip()
    )

    temporarios = saida / "_temporarios" / nome_fonte
    temporarios.mkdir(parents=True, exist_ok=True)

    contagens = defaultdict(int)
    arquivos_temp = {}

    processados = 0
    ignorados = 0

    try:
        for inicio in range(0, total, bloco):
            quantidade = min(bloco, total - inicio)

            print(
                f"\nLendo registros {inicio + 1} "
                f"até {inicio + quantidade} de {total}"
            )

            dados = pyogrio.read_dataframe(
                gdb,
                layer=CAMADA_POSTES,
                skip_features=inicio,
                max_features=quantidade
            )

            if dados.empty:
                continue

            dados = dados.to_crs("EPSG:4326")

            grupos = defaultdict(list)

            for _, linha in dados.iterrows():
                codigo = codigo_municipio(
                    linha[CAMPO_MUNICIPIO]
                )

                if codigo is None:
                    ignorados += 1
                    continue

                uf = UF_IBGE[codigo[:2]]

                geometria = linha.geometry

                feature = {
                    "type": "Feature",
                    "geometry": (
                        mapping(geometria)
                        if geometria is not None
                        else None
                    ),
                    "properties": {
                        campo: valor_json(linha[campo])
                        for campo in dados.columns
                        if campo != dados.geometry.name
                    }
                }

                grupos[(uf, codigo)].append(
                    json.dumps(
                        feature,
                        ensure_ascii=False,
                        allow_nan=False
                    )
                )

            # Grava cada município uma vez por bloco.
            for chave, features in grupos.items():
                uf, codigo = chave

                if codigo not in arquivos_temp:
                    arquivos_temp[codigo] = (
                        temporarios / f"{codigo}.jsonl"
                    )

                with open(
                    arquivos_temp[codigo],
                    "a",
                    encoding="utf-8"
                ) as arquivo:
                    arquivo.write("\n".join(features) + "\n")

                contagens[chave] += len(features)
                processados += len(features)

            print(f"Postes válidos processados: {processados}")
            print(f"Registros ignorados: {ignorados}")

        manifestos = []

        for (uf, codigo), quantidade in sorted(contagens.items()):
            pasta = saida / uf / codigo
            pasta.mkdir(parents=True, exist_ok=True)

            destino = pasta / f"{nome_fonte}.geojson.gz"
            temporario = arquivos_temp[codigo]

            with gzip.open(
                destino,
                "wt",
                encoding="utf-8"
            ) as arquivo_saida:
                arquivo_saida.write(
                    '{"type":"FeatureCollection","features":[\n'
                )

                primeiro = True

                with open(
                    temporario,
                    "r",
                    encoding="utf-8"
                ) as arquivo_entrada:
                    for linha in arquivo_entrada:
                        linha = linha.strip()

                        if not linha:
                            continue

                        if not primeiro:
                            arquivo_saida.write(",\n")

                        arquivo_saida.write(linha)
                        primeiro = False

                arquivo_saida.write("\n]}")

            manifestos.append({
                "uf": uf,
                "municipio": codigo,
                "distribuidora": distribuidora,
                "arquivo": str(destino.relative_to(saida)),
                "postes": quantidade
            })

        print("\nRESUMO DA DISTRIBUIDORA")
        print(f"Distribuidora: {distribuidora}")
        print(f"Total informado: {total}")
        print(f"Postes processados: {processados}")
        print(f"Registros ignorados: {ignorados}")
        print(f"Municípios encontrados: {len(contagens)}")

        return manifestos

    finally:
        shutil.rmtree(temporarios, ignore_errors=True)


def atualizar_indice(saida, novos_registros):
    indice = saida / "municipios.json"

    existentes = {}

    if indice.exists():
        with open(indice, "r", encoding="utf-8") as arquivo:
            dados = json.load(arquivo)

        for item in dados:
            chave = (
                item["uf"],
                item["municipio"],
                item["distribuidora"]
            )
            existentes[chave] = item

    for item in novos_registros:
        chave = (
            item["uf"],
            item["municipio"],
            item["distribuidora"]
        )
        existentes[chave] = item

    saida.mkdir(parents=True, exist_ok=True)

    with open(indice, "w", encoding="utf-8") as arquivo:
        json.dump(
            list(existentes.values()),
            arquivo,
            ensure_ascii=False,
            indent=2
        )

    print(f"\nÍndice atualizado: {indice}")
    print(f"Entradas no índice: {len(existentes)}")


def main():
    parser = argparse.ArgumentParser(
        description="Processador de postes ANEEL para FiberX"
    )

    parser.add_argument("--entrada", required=True)
    parser.add_argument("--saida", default="saida")
    parser.add_argument("--distribuidora", required=True)
    parser.add_argument("--bloco", type=int, default=10000)

    args = parser.parse_args()

    if args.bloco <= 0:
        parser.error("--bloco precisa ser maior que zero")

    entrada = Path(args.entrada)
    saida = Path(args.saida)

    if not entrada.exists():
        raise FileNotFoundError(
            f"Pasta de entrada não encontrada: {entrada}"
        )

    geodatabases = localizar_geodatabases(entrada)

    if not geodatabases:
        raise FileNotFoundError(
            "Nenhuma Geodatabase (.gdb) encontrada na entrada."
        )

    todos_registros = []

    for gdb in geodatabases:
        registros = processar_geodatabase(
            gdb,
            saida,
            args.distribuidora,
            args.bloco
        )
        todos_registros.extend(registros)

    atualizar_indice(saida, todos_registros)

    print("\nPROCESSAMENTO FINALIZADO COM SUCESSO!")


if __name__ == "__main__":
    main()
