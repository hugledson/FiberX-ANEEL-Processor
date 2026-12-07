
import argparse
import json
from pathlib import Path

import pyogrio


def localizar_geodatabases(pasta):
    return sorted(
        p for p in Path(pasta).rglob("*.gdb")
        if p.is_dir()
    )


def diagnosticar(gdb):
    print("\n======================================")
    print(" FIBERX - DIAGNOSTICO DA BASE ENEL CE")
    print("======================================")
    print(f"Geodatabase: {gdb.name}")

    camadas = pyogrio.list_layers(str(gdb))
    diagnostico = []

    for item in camadas:
        nome = str(item[0])

        print("\n--------------------------------------")
        print(f"CAMADA: {nome}")

        info = pyogrio.read_info(
            str(gdb),
            layer=nome
        )

        campos = list(info["fields"])

        print(f"Registros: {info.get('features')}")
        print(f"Geometria: {info.get('geometry_type')}")
        print(f"CRS: {info.get('crs')}")
        print("CAMPOS:")

        for campo, tipo in zip(
            campos,
            info.get("dtypes", [])
        ):
            print(f" - {campo}: {tipo}")

        diagnostico.append({
            "camada": nome,
            "registros": info.get("features"),
            "geometria": info.get("geometry_type"),
            "crs": str(info.get("crs")),
            "campos": campos
        })

    Path("diagnostico_ce.json").write_text(
        json.dumps(
            diagnostico,
            indent=2,
            ensure_ascii=False,
            default=str
        ),
        encoding="utf-8"
    )

    print("\nDiagnóstico salvo em diagnostico_ce.json")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--entrada", required=True)
    args = parser.parse_args()

    geodatabases = localizar_geodatabases(args.entrada)

    if not geodatabases:
        raise SystemExit(
            "ERRO: Nenhuma Geodatabase encontrada."
        )

    for gdb in geodatabases:
        diagnosticar(gdb)


if __name__ == "__main__":
    main()
