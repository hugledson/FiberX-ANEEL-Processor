
import argparse
import json
from pathlib import Path

import geopandas as gpd
import pyogrio


CAMADA_POSTES = "PONNOT"
CAMPO_MUNICIPIO = "MUN"


def localizar_geodatabases(pasta):
    return sorted(
        p for p in Path(pasta).rglob("*.gdb")
        if p.is_dir()
    )


def processar(gdb, saida, bloco):
    print(f"\nBase: {gdb.name}")

    camadas = pyogrio.list_layers(str(gdb))
    nomes = [str(item[0]) for item in camadas]

    if CAMADA_POSTES not in nomes:
        raise RuntimeError("Camada PONNOT não encontrada.")

    info = pyogrio.read_info(
        str(gdb),
        layer=CAMADA_POSTES
    )

    campos = list(info["fields"])

    if CAMPO_MUNICIPIO not in campos:
        raise RuntimeError("Campo MUN não encontrado.")

    pasta_estado = saida / "CE"
    pasta_estado.mkdir(parents=True, exist_ok=True)

    arquivos = {}
    total = 0

    for gdf in pyogrio.read_dataframe(
        str(gdb),
        layer=CAMADA_POSTES,
        columns=campos,
        read_geometry=True,
        use_arrow=True,
        max_features=-1,
    ).pipe(lambda df: [df.iloc[i:i + bloco] for i in range(0, len(df), bloco)]):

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

            pasta_municipio = pasta_estado / codigo
            pasta_municipio.mkdir(parents=True, exist_ok=True)

            arquivo = pasta_municipio / f"{gdb.stem}.geojson.gz"

            modo = "at" if codigo in arquivos else "wt"

            with arquivo.open(modo, encoding="utf-8") as f:
                grupo.to_json(
                    f,
                    orient="records",
                    force_ascii=False
                )

            arquivos.setdefault(codigo, {
                "arquivo": f"CE/{codigo}/{gdb.stem}.geojson.gz",
                "quantidade": 0
            })

            arquivos[codigo]["quantidade"] += len(grupo)
            total += len(grupo)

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

    print(f"Municípios: {len(arquivos)}")
    print(f"Postes processados: {total}")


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
