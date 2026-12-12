
import os
import sys
import json
import traceback
import importlib.util
from pathlib import Path

# ============================================================
# FIBERX AUDITOR ANEEL
# MOTOR GERAL NACIONAL - V1
# ============================================================

RAIZ = Path(__file__).resolve().parent
PASTA_SAIDA = RAIZ / "saida"

ADAPTADORES = {
    "CE": {
        "arquivo": "processar_todos_municipios_CE_v3_otimizado.py",
        "gdb_env": "GDB_CE",
    },

    "PR": {
        "arquivo": "processar_todos_municipios_PR_Copel_v2.py",
        "gdb_env": "GDB_PR",
    },
}


def carregar_adaptador(uf, configuracao):
    arquivo = RAIZ / configuracao["arquivo"]

    if not arquivo.is_file():
        raise FileNotFoundError(
            f"Adaptador {uf} não encontrado: {arquivo}"
        )

    nome_modulo = f"adaptador_aneel_{uf.lower()}"

    spec = importlib.util.spec_from_file_location(
        nome_modulo,
        arquivo
    )

    if spec is None or spec.loader is None:
        raise RuntimeError(
            f"Não foi possível carregar o adaptador {uf}."
        )

    modulo = importlib.util.module_from_spec(spec)
    sys.modules[nome_modulo] = modulo
    spec.loader.exec_module(modulo)

    return modulo


def processar_estado(uf):
    configuracao = ADAPTADORES[uf]

    print("\n" + "=" * 65)
    print(f"INICIANDO PROCESSAMENTO DO ESTADO: {uf}")
    print("=" * 65)

    caminho_gdb = os.environ.get(
        configuracao["gdb_env"],
        ""
    ).strip()

    if not caminho_gdb:
        raise RuntimeError(
            f"Variável {configuracao['gdb_env']} não configurada."
        )

    gdb = Path(caminho_gdb)

    if not gdb.exists():
        raise FileNotFoundError(
            f"Geodatabase não encontrada: {gdb}"
        )

    modulo = carregar_adaptador(
        uf,
        configuracao
    )

    # Configuração da geodatabase
    modulo.GDB = gdb

    # Pasta de saída independente por estado
    modulo.SAIDA_BASE = PASTA_SAIDA / uf

    # Processar todos os municípios
    modulo.SOMENTE_MUNICIPIO = None

    # Por segurança, preservar pacotes existentes.
    # Só ativaremos a atualização após implementar
    # a verificação da versão da base ANEEL.
    modulo.REPROCESSAR_EXISTENTES = False

    modulo.main()


def main():
    solicitados = os.environ.get(
        "ESTADOS",
        "PR"
    ).upper()

    estados = [
        uf.strip()
        for uf in solicitados.split(",")
        if uf.strip()
    ]

    desconhecidos = [
        uf for uf in estados
        if uf not in ADAPTADORES
    ]

    if desconhecidos:
        raise RuntimeError(
            f"Estados sem adaptador cadastrado: {desconhecidos}"
        )

    resultados = []

    print("=" * 65)
    print("FIBERX AUDITOR ANEEL - MOTOR GERAL NACIONAL")
    print("Estados solicitados:", estados)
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
                f"\nFalha no estado {uf}. "
                "Os próximos estados não serão executados."
            )
            break

    PASTA_SAIDA.mkdir(
        parents=True,
        exist_ok=True
    )

    arquivo_resumo = (
        PASTA_SAIDA / "resumo_geral_aneel.json"
    )

    with open(
        arquivo_resumo,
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
    print("RESUMO GERAL")
    print("=" * 65)

    for item in resultados:
        print(item)

    print("\nArquivo de resumo:", arquivo_resumo)

    if any(
        item["status"] != "SUCESSO"
        for item in resultados
    ):
        raise RuntimeError(
            "O processamento geral terminou com erro."
        )

    print("\nPROCESSAMENTO GERAL CONCLUÍDO.")


if __name__ == "__main__":
    main()
