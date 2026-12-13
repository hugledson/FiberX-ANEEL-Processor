
import os
import sys
import json
import traceback
import importlib.util
from pathlib import Path


# ============================================================
# FIBERX AUDITOR INTELIGENTE ANEEL
# MOTOR GERAL DE PROCESSAMENTO
# ============================================================

RAIZ = Path(__file__).resolve().parent
PASTA_SAIDA = RAIZ / "saida"


# ============================================================
# ADAPTADORES POR ESTADO
# ============================================================

ADAPTADORES = {
    "CE": {
        "arquivo": "processar_todos_municipios_CE_v4.py",
        "gdb_env": "GDB_CE",
    },

    "PR": {
        "arquivo": "processar_todos_municipios_PR_Copel_v2.py",
        "gdb_env": "GDB_PR",
    },
}


# ============================================================
# CARREGAR ADAPTADOR
# ============================================================

def carregar_adaptador(uf, configuracao):

    arquivo = RAIZ / configuracao["arquivo"]

    if not arquivo.is_file():
        raise FileNotFoundError(
            f"Adaptador não encontrado: {arquivo}"
        )

    nome_modulo = f"adaptador_aneel_{uf.lower()}"

    spec = importlib.util.spec_from_file_location(
        nome_modulo,
        arquivo
    )

    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"Não foi possível carregar o adaptador {uf}"
        )

    modulo = importlib.util.module_from_spec(spec)

    sys.modules[nome_modulo] = modulo

    spec.loader.exec_module(modulo)

    return modulo


# ============================================================
# PROCESSAR ESTADO
# ============================================================

def processar_estado(uf):

    configuracao = ADAPTADORES[uf]

    variavel_gdb = configuracao["gdb_env"]

    caminho_gdb = os.environ.get(
        variavel_gdb,
        ""
    ).strip()

    if not caminho_gdb:
        raise RuntimeError(
            f"Variável {variavel_gdb} não configurada."
        )

    gdb = Path(caminho_gdb)

    if not gdb.exists():
        raise FileNotFoundError(
            f"Geodatabase não encontrada: {gdb}"
        )

    print("\n" + "=" * 65)
    print(f"FIBERX ANEEL - PROCESSANDO ESTADO {uf}")
    print("=" * 65)

    modulo = carregar_adaptador(
        uf,
        configuracao
    )

    # Configura o adaptador sem alterar seu código interno.
    modulo.GDB = gdb

    modulo.SAIDA_BASE = PASTA_SAIDA / uf

    # O motor geral processa todos os municípios.
    modulo.SOMENTE_MUNICIPIO = None

    # Preserva pacotes existentes por padrão.
    modulo.REPROCESSAR_EXISTENTES = False

    # Executa o adaptador.
    modulo.main()


# ============================================================
# EXECUÇÃO GERAL
# ============================================================

def main():

    solicitados = os.environ.get(
        "ESTADOS",
        "CE,PR"
    ).upper()

    estados = list(dict.fromkeys(
        uf.strip()
        for uf in solicitados.split(",")
        if uf.strip()
    ))

    if not estados:
        raise RuntimeError(
            "Nenhum estado informado na variável ESTADOS."
        )

    desconhecidos = [
        uf
        for uf in estados
        if uf not in ADAPTADORES
    ]

    if desconhecidos:
        raise RuntimeError(
            "Estados sem adaptador cadastrado: "
            + ", ".join(desconhecidos)
        )

    resultados = []

    print("\nFIBERX AUDITOR INTELIGENTE ANEEL")
    print("Estados solicitados:", ", ".join(estados))

    for uf in estados:

        print("\n" + "#" * 65)
        print(f"INICIANDO ESTADO: {uf}")
        print("#" * 65)

        try:

            processar_estado(uf)

            resultados.append({
                "uf": uf,
                "status": "SUCESSO"
            })

            print(
                f"\nEstado {uf} concluído."
            )

        except Exception as erro:

            traceback.print_exc()

            resultados.append({
                "uf": uf,
                "status": "ERRO",
                "mensagem": str(erro)
            })

            print(
                f"\nFalha no estado {uf}. "
                "Os próximos estados não serão executados."
            )

            break

    # ========================================================
    # SALVAR RELATÓRIO GERAL
    # ========================================================

    PASTA_SAIDA.mkdir(
        parents=True,
        exist_ok=True
    )

    arquivo_resultado = (
        PASTA_SAIDA / "resultado_motor_geral.json"
    )

    with open(
        arquivo_resultado,
        "w",
        encoding="utf-8"
    ) as arquivo:

        json.dump(
            resultados,
            arquivo,
            ensure_ascii=False,
            indent=2
        )

    print("\n" + "=" * 65)
    print("RESUMO DO MOTOR GERAL")
    print("=" * 65)

    for resultado in resultados:

        print(
            resultado["uf"],
            "=>",
            resultado["status"]
        )

    print(
        "\nRelatório salvo em:",
        arquivo_resultado
    )

    if any(
        item["status"] != "SUCESSO"
        for item in resultados
    ):

        raise RuntimeError(
            "O processamento geral terminou com falha."
        )

    print("\nMOTOR GERAL FINALIZADO.")


# ============================================================
# INÍCIO
# ============================================================

if __name__ == "__main__":
    main()
