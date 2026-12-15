"""
Decide quais distribuidoras têm base NOVA no ArcGIS da ANEEL.

Compara o item mais recente de cada distribuidora com o registro guardado em
controle/bases.json (no R2): cada data-base nova é um item novo, com outro id.

Modos (MODO): verificar (só mostra), atualizar, registrar (grava a base atual
como ponto de partida, sem processar nada).
Entradas: FILTRO (códigos ou TODOS), MODO, REGISTRO_ARQ (JSON baixado do R2,
pode não existir), GITHUB_OUTPUT.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from resolver_bases import buscar_itens, escolher_mais_recentes, montar_matriz  # noqa: E402


def classificar(matriz, registro, explicitos):
    """Devolve (para_atualizar, em_dia, sem_registro)."""
    novas, em_dia, sem = [], [], []
    for m in matriz:
        antigo = registro.get(m["codigo"])
        if antigo is None:
            (novas if explicitos else sem).append(m)
        elif antigo.get("arcgis_item") != m["arcgis_item"]:
            novas.append({**m, "base_anterior": antigo.get("base")})
        else:
            em_dia.append(m)
    return novas, em_dia, sem


def main():
    filtro = os.environ.get("FILTRO", "TODOS")
    modo = os.environ.get("MODO", "verificar")
    arq = os.environ.get("REGISTRO_ARQ", "")
    registro = {}
    if arq and Path(arq).exists():
        registro = json.loads(Path(arq).read_text("utf-8")).get("distribuidoras", {})

    config = json.loads(Path("distribuidoras.json").read_text("utf-8"))
    melhores = escolher_mais_recentes(buscar_itens())
    matriz, avisos = montar_matriz(config, melhores, filtro)
    for aviso in avisos:
        print("AVISO:", aviso)
    explicitos = filtro.strip().upper() != "TODOS"
    novas, em_dia, sem = classificar(matriz, registro, explicitos)

    print(f"\nCom base NOVA ({len(novas)}):")
    for m in novas:
        print(f"  {m['codigo']:>5} {m['distribuidora']:<26} "
              f"{m.get('base_anterior') or 'sem registro'} -> {m['base']}")
    print(f"Em dia ({len(em_dia)}): " + ", ".join(m["codigo"] for m in em_dia))
    if sem:
        print(f"Sem registro, NAO processadas ({len(sem)}): "
              + ", ".join(f"{m['codigo']} {m['distribuidora']}" for m in sem))
        print("  -> informe os codigos para processar, ou use o modo "
              "'registrar' se a base atual ja estiver no R2.")

    alvo = matriz if modo == "registrar" else novas
    if modo != "atualizar":
        alvo_processar = []
    else:
        alvo_processar = novas
    saida = os.environ.get("GITHUB_OUTPUT")
    if saida:
        with open(saida, "a", encoding="utf-8") as f:
            f.write("matriz=" + json.dumps(alvo_processar) + "\n")
            f.write(f"total={len(alvo_processar)}\n")
            f.write("registrar=" + json.dumps(
                [{"codigo": m["codigo"], "arcgis_item": m["arcgis_item"],
                  "base": m["base"]} for m in alvo]
                if modo == "registrar" else []) + "\n")


if __name__ == "__main__":
    main()
