
import argparse
import gzip
import json
from pathlib import Path

import pyogrio


CAMADA_POSTES = "PONNOT"
CAMPO_MUNICIPIO = "MUN"


def localizar_geodatabases(pasta):
    return sorted(
        p for p in Path(pasta).rglob("*.gdb")
        if p.is_dir()
    )


def processar(gdb, saida, bloco):
    print(f"Base: {gdb.name}")

    info = pyogrio.read_info(
        str(gdb),
        layer=CAMADA_POSTES
    )

    campos = list(info["fields"])

    if CAMPO_MUNICIPIO not in campos:
        raise RuntimeError("Campo MUN não encontrado.")

    total_registros = info["features"]
    pasta_estado = saida / "CE"
    pasta_estado.mkdir(parents=True, exist_ok=True)

    arquivos = {}
    total = 0

    for inicio in range(0, total_registros, bloco):
        print(f"Lendo registros {inicio} até {inicio + bloco}")

        gdf = pyogrio.read_dataframe(
            str(gdb),
            layer=CAMADA_POSTES,
            columns=campos,
            skip_features=inicio,
            max_features=bloco,
            use_arrow=True
        )

        if gdf.crs is None:
            raise RuntimeError("Base sem sistema de coordenadas.")

        gdf = gdf.to_crs("EPSG:4326")
        gdf = gdf.dropna(subset=[CAMPO_MUNICIPIO])

        for municipio, grupo in gdf.groupby(CAMPO_MUNICIPIO):
            codigo = str(municipio).strip()

            if codigo.endswith(".0"):
                codigo = codigo[:-2]

            if not codigo.isdigit():
                continue

            pasta = pasta_estado / codigo
            pasta.mkdir(parents=True, exist_ok=True)

            caminho = pasta / f"{gdb.stem}.geojson.gz"

            primeiro = codigo not in arquivos

            if primeiro:
                with gzip.open(caminho, "wt", encoding="utf-8") as f:
                    f.write('{"type":"FeatureCollection","features":[')

                arquivos[codigo] = {
                    "arquivo": f"CE/{codigo}/{gdb.stem}.geojson.gz",
                    "quantidade": 0
                }

            with gzip.open(caminho, "at", encoding="utf-8") as f:
                for feature in grupo.iterfeatures():
                    if arquivos[codigo]["quantidade"] > 0:
                        f.write(",")

                    f.write(json.dumps(
                        feature,
                        ensure_ascii=False,
                        default=str
                    ))

                    arquivos[codigo]["quantidade"] += 1
                    total += 1

    for codigo, dados in arquivos.items():
        caminho = pasta_estado / codigo / f"{gdb.stem}.geojson.gz"

        with gzip.open(caminho, "at", encoding="utf-8") as f:
            f.write("]}")

    indice = {
        "uf": "CE",
        "fonte": gdb.stem,
        "total_postes": total,
        "total_municipios": len(arquivos),
        "arquivos": arquivos
    }

    (pasta_estado / "municipios.json").write_text(
        json.dumps(indice, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print("================================")
    print(f"Municípios: {len(arquivos)}")
    print(f"Postes processados: {total}")
    print("Processamento concluído.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--entrada", required=True)
    parser.add_argument("--saida", required=True)
    parser.add_argument("--bloco", type=int, default=20000)
    args = parser.parse_args()

    bases = localizar_geodatabases(args.entrada)

    if len(bases) != 1:
        raise RuntimeError(
            f"Esperada uma GDB, encontradas: {len(bases)}"
        )

    processar(bases[0], Path(args.saida), args.bloco)


if __name__ == "__main__":
    main()
