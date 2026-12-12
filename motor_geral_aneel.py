
import os
import sys
import traceback
import importlib.util
from pathlib import Path

# ============================================================
# FIBERX AUDITOR ANEEL - MOTOR GERAL
# Orquestra os adaptadores estaduais sequencialmente.
# ============================================================

RAIZ = Path(__file__).resolve().parent

ADAPTADORES = {
    "CE": {
        "arquivo": "processar_todos_municipios_CE_v3_otimizado.py",
        "gdb_env": "GDB_CE",
    },
    "PR": {
        "arquivo": "processar_todos_municipios_PR_Copel_v1.py",
        "gdb_env": "GDB_PR",
    },
}


def carregar_adaptador(uf, configuracao):
    arquivo = RAIZ / configuracao["arquivo"]

    if not arquivo.is_file():
        raise FileNotFoundError(
            f"Adaptador de {uf} não encontrado: {arquivo}"
        )

    spec = importlib.util.spec_from_file_location(
        f"adaptador_{uf.lower()}",
        arquivo
    )

    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)

    return modulo


def processar_estado(uf):
    print("\n" + "=" * 65)
    print(f"FIBERX ANEEL - INICIANDO ESTADO: {uf}")
    print("=" * 65, flush=True)

    configuracao = ADAPTADORES[uf]
    caminho_gdb = os.environ.get(configuracao["gdb_env"], "").strip()

    if not caminho_gdb:
        raise RuntimeError(
            f"Variável {configuracao['gdb_env']} não foi configurada."
        )

    gdb = Path(caminho_gdb)

    if not gdb.exists():
        raise FileNotFoundError(
            f"Geodatabase de {uf} não encontrada: {gdb}"
        )

    modulo = carregar_adaptador(uf, configuracao)

    # Configuração central do adaptador.
    modulo.GDB = gdb
    modulo.SAIDA_BASE = Path("saida") / uf
    modulo.SOMENTE_MUNICIPIO = None

    # Garante processamento de todos os municípios.
    modulo.main()

    print(f"\nESTADO {uf} FINALIZADO COM SUCESSO.", flush=True)


def main():
    solicitados = os.environ.get("ESTADOS", "PR").upper()
    estados = [
        uf.strip()
        for uf in solicitados.split(",")
        if uf.strip()
    ]

    desconhecidos = [
        uf for uf in estados if uf not in ADAPTADORES
    ]

    if desconhecidos:
        raise RuntimeError(
            f"Adaptadores ainda não cadastrados: {desconhecidos}"
        )

    resultados = []

    print("=" * 65)
    print("FIBERX AUDITOR ANEEL - MOTOR GERAL")
    print("ESTADOS NA FILA:", ", ".join(estados))
    print("=" * 65)

    for uf in estados:
        try:
            processar_estado(uf)
            resultados.append({
                "uf": uf,
                "status": "SUCESSO"
            })

        except Exception as erro:
            traceback.print_exc()
            resultados.append({
                "uf": uf,
                "status": "ERRO",
                "mensagem": str(erro)
            })

            print(
                f"\nERRO NO ESTADO {uf}. "
                "Os próximos estados não serão executados.",
                flush=True
            )
            break

    Path("saida").mkdir(exist_ok=True)

    import json
    with open(
        "saida/resumo_geral_aneel.json",
        "w",
        encoding="utf-8"
    ) as arquivo:
        json.dump(
            resultados,
            arquivo,
            ensure_ascii=False,
            indent=2
        )

    print("\nRESUMO GERAL:")
    print(json.dumps(resultados, ensure_ascii=False, indent=2))

    if any(item["status"] != "SUCESSO" for item in resultados):
        raise RuntimeError("O processamento geral não foi concluído.")


if __name__ == "__main__":
    main()
