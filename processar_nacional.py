
import argparse
import gzip
import json
import re
import shutil
from pathlib import Path
from collections import defaultdict

import pyogrio
import pandas as pd
from shapely.geometry import mapping


CAMADA_POSTES = "PONNOT"
CAMPO_MUNICIPIO = "MUN"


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

    if hasattr(valor, "isoformat"):
        return valor.isoformat()

    return valor


def localizar_geodatabases(pasta):
    return sorted(
        p for p in Path(pasta).rglob("*.gdb")
        if p.is_dir()
    )


def processar_geodatabase(gdb, uf, destino, tamanho_bloco, origem=None):
    print(f"\nProcessando: {gdb.name}")

    camadas = pyogrio.list_layers(str(gdb))
    nomes = [str(item[0]) for item in camadas]

    camada = next(
        (n for n in nomes if n.upper() == CAMADA_POSTES),
        None
    )

    if camada is None:
        print("Camada PONNOT não encontrada. Ignorando.")
        return []

    info = pyogrio.read_info(str(gdb), layer=camada)
    campos = list(info["fields"])

    campo_mun = next(
        (c for c in campos if c.upper() == CAMPO_MUNICIPIO),
        None
    )

    if campo_mun is None:
        print("Campo MUN não encontrado. Ignorando.")
        return []

    total = info.get("features", 0)
    crs = info.get("crs")

    print(f"Camada: {camada}")
    print(f"Registros informados: {total}")
    print(f"Município: {campo_mun}")
    print(f"CRS original: {crs}")

    nome_fonte = re.sub(
        r"[^a-zA-Z0-9_-]", "_", gdb.stem
    )

    temporarios = defaultdict(Path)
    quantidades = defaultdict(int)

    pasta_temp = destino / "_temporarios" / nome_fonte
    pasta_temp.mkdir(parents=True, exist_ok=True)

    inicio = 0

    try:
        while True:
            bloco = pyogrio.read_dataframe(
                str(gdb),
                layer=camada,
                skip_features=inicio,
                max_features=tamanho_bloco
            )

            if bloco.empty:
                break

            if bloco.crs is not None:
                bloco = bloco.to_crs("EPSG:4326")

            for _, registro in bloco.iterrows():
                municipio = registro[campo_mun]

                if pd.isna(municipio):
                    municipio = "SEM_CODIGO"
                else:
                    municipio = str(municipio).strip()

                municipio = re.sub(
                    r"[^a-zA-Z0-9_-]", "_", municipio
                )

                chave = municipio

                if chave not in temporarios:
                    temporarios[chave] = (
                        pasta_temp / f"{chave}.jsonpart"
                    )

                propriedades = {
                    campo: valor_json(registro[campo])
                    for campo in campos
                }

                geometria = registro.geometry

                feature = {
                    "type": "Feature",
                    "geometry": (
                        mapping(geometria)
                        if geometria is not None
                        else None
                    ),
                    "properties": propriedades
                }

                with temporarios[chave].open(
                    "a", encoding="utf-8"
                ) as arquivo:
                    if quantidades[chave] > 0:
                        arquivo.write(",")

                    json.dump(
                        feature,
                        arquivo,
                        ensure_ascii=False,
                        default=str
                    )

                quantidades[chave] += 1

            inicio += len(bloco)

            print(f"Registros lidos: {inicio}")

            del bloco

        if origem is not None:
            origem.append({
                "geodatabase": gdb.name,
                "registros_gdb": total,
                "registros_lidos": inicio
            })

        resultados = []

        for municipio, arquivo_temp in temporarios.items():
            pasta_municipio = destino / uf / municipio
            pasta_municipio.mkdir(
                parents=True, exist_ok=True
            )

            arquivo_saida = (
                pasta_municipio /
                f"{nome_fonte}.geojson.gz"
            )

            with gzip.open(
                arquivo_saida, "wt", encoding="utf-8"
            ) as saida:
                saida.write(
                    '{"type":"FeatureCollection","features":['
                )

                with arquivo_temp.open(
                    "r", encoding="utf-8"
                ) as entrada:
                    shutil.copyfileobj(entrada, saida)

                saida.write("]}")

            resultados.append({
                "uf": uf,
                "municipio": municipio,
                "fonte": nome_fonte,
                "arquivo": str(arquivo_saida.relative_to(destino)),
                "postes": quantidades[municipio]
            })

            print(
                f"Município {municipio}: "
                f"{quantidades[municipio]} postes"
            )

        return resultados

    finally:
        shutil.rmtree(pasta_temp, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(
        description="FiberX - Processador Nacional ANEEL"
    )

    parser.add_argument(
        "--entrada",
        required=True,
        help="Pasta contendo as Geodatabases"
    )

    parser.add_argument(
        "--uf",
        required=True,
        help="UF das Geodatabases desta execução. Ex.: SE"
    )

    parser.add_argument(
        "--saida",
        default="dados",
        help="Pasta de destino"
    )

    parser.add_argument(
        "--bloco",
        type=int,
        default=50000,
        help="Quantidade de registros por leitura"
    )

    args = parser.parse_args()

    uf = args.uf.upper()

    if not re.fullmatch(r"[A-Z]{2}", uf):
        parser.error("Informe uma UF válida, como CE ou SE.")

    entrada = Path(args.entrada)
    destino = Path(args.saida)

    if not entrada.exists():
        parser.error(f"Pasta não encontrada: {entrada}")

    geodatabases = localizar_geodatabases(entrada)

    if not geodatabases:
        parser.error("Nenhuma pasta .gdb encontrada.")

    print("\n====================================")
    print(" FIBERX - PROCESSADOR NACIONAL ANEEL")
    print("====================================")
    print(f"Estado: {uf}")
    print(f"Geodatabases encontradas: {len(geodatabases)}")

    todos_resultados = []
    origem = []

    for gdb in geodatabases:
        resultado = processar_geodatabase(
            gdb,
            uf,
            destino,
            args.bloco,
            origem
        )

        todos_resultados.extend(resultado)

    # Totais da GDB original, usados pela auditoria (pacote_estadual.py)
    validos = sum(
        r["postes"] for r in todos_resultados
        if re.fullmatch(r"\d{7}", r["municipio"])
    )
    total_gdb = sum(o["registros_gdb"] for o in origem)
    # Sem resultados a pasta não é criada: os workflows dependem disso
    if todos_resultados:
        (destino / uf).mkdir(parents=True, exist_ok=True)
        (destino / uf / "origem_gdb.json").write_text(
            json.dumps({
                "uf": uf,
                "total_registros_gdb": total_gdb,
                "sem_municipio_valido":
                    sum(o["registros_lidos"] for o in origem) - validos,
                "geodatabases": origem
            }, indent=2, ensure_ascii=False),
            encoding="utf-8"
        )

    indice = destino / "municipios.json"

    dados = {
        "projeto": "FiberX ANEEL",
        "versao": 1,
        "uf_processada": uf,
        "total_geodatabases": len(geodatabases),
        "total_municipios": len(
            set(r["municipio"] for r in todos_resultados)
        ),
        "total_postes": sum(
            r["postes"] for r in todos_resultados
        ),
        "arquivos": todos_resultados
    }

    destino.mkdir(parents=True, exist_ok=True)

    indice.write_text(
        json.dumps(
            dados,
            indent=2,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    print("\n====================================")
    print(" PROCESSAMENTO CONCLUÍDO")
    print("====================================")
    print(f"Geodatabases: {len(geodatabases)}")
    print(f"Municípios: {dados['total_municipios']}")
    print(f"Postes: {dados['total_postes']}")
    print(f"Índice: {indice}")


if __name__ == "__main__":
    main()
