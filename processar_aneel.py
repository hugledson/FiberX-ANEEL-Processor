
import sys
import json
from pathlib import Path
import pyogrio

def analisar_geodatabase(caminho):
    pasta = Path(caminho)

    if not pasta.exists():
        raise FileNotFoundError(f"Geodatabase não encontrada: {pasta}")

    print("\n================================")
    print(" FIBERX - ANALISADOR ANEEL")
    print("================================\n")

    camadas = pyogrio.list_layers(str(pasta))
    resultado = []

    print(f"Camadas encontradas: {len(camadas)}\n")

    for nome, geometria in camadas:
        nome = str(nome)
        print(f"\nCAMADA: {nome}")
        print(f"GEOMETRIA: {geometria}")

        info = pyogrio.read_info(
            str(pasta),
            layer=nome
        )

        campos = list(info["fields"])

        print("CAMPOS:")
        for campo in campos:
            print(f" - {campo}")

        item = {
            "camada": nome,
            "geometria": str(geometria),
            "campos": campos
        }

        # Examina somente algumas linhas das
        # camadas importantes, sem carregar tudo.
        if nome.upper() in ("PONNOT", "TPONNOT"):
            amostra = pyogrio.read_dataframe(
                str(pasta),
                layer=nome,
                max_features=5
            )

            item["amostra"] = json.loads(
                amostra.head(5).to_json()
            )

            print("\nAMOSTRA:")
            print(amostra.head(5).to_string())

        resultado.append(item)

    Path("relatorio_aneel.json").write_text(
        json.dumps(resultado, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print("\nRelatório salvo: relatorio_aneel.json")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Uso: python processar_aneel.py caminho.gdb")
        sys.exit(1)

    analisar_geodatabase(sys.argv[1])
