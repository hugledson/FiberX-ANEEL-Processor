"""
Mostra quanto cada pasta ocupa no R2. SOMENTE LEITURA: só lista os objetos,
não baixa, grava nem apaga nada.
"""
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import r2  # noqa: E402

GB = 1024 ** 3


def tipo(chave):
    if chave.endswith("postes.json.gz"):
        return "Pacote do Auditor (postes.json.gz)"
    if chave.endswith(".geojson.gz"):
        return "Postes simples (.geojson.gz)"
    if chave.endswith(".zip"):
        return "ZIP estadual"
    if "_BACKUP/" in chave:
        return "Cópias de segurança"
    return "Outros arquivos " + (Path(chave).suffix or "(sem extensão)")


def pasta(chave):
    """'AUDITOR/SP', 'AUDITOR_BACKUP/SP', 'dados/SP', 'SP' ou '(raiz)'."""
    partes = chave.split("/")[:-1]
    if not partes:
        return "(raiz)"
    if len(partes) > 1 and re.fullmatch(r"[A-Z]{2}", partes[1]):
        return "/".join(partes[:2])
    return partes[0]


def somar(objetos):
    grupos = {"raiz": {}, "pasta": {}, "tipo": {}}
    maiores, total, quantidade = [], 0, 0
    for objeto in objetos:
        chave, tamanho = objeto["Key"], objeto.get("Size", 0)
        total += tamanho
        quantidade += 1
        primeiro = chave.split("/")[0] + "/" if "/" in chave else "(raiz)"
        for nome, rotulo in (("raiz", primeiro), ("pasta", pasta(chave)),
                             ("tipo", tipo(chave))):
            item = grupos[nome].setdefault(rotulo, [0, 0])
            item[0] += 1
            item[1] += tamanho
        maiores.append((tamanho, chave))
        if len(maiores) > 1000:
            maiores = sorted(maiores, reverse=True)[:15]
    return grupos, sorted(maiores, reverse=True)[:15], total, quantidade


def tabela(titulo, dados, limite=60):
    linhas = [f"\n## {titulo}\n", "| Nome | Arquivos | GB |", "|---|---:|---:|"]
    ordenado = sorted(dados.items(), key=lambda i: -i[1][1])
    linhas += [f"| {n} | {q} | {t / GB:.3f} |" for n, (q, t) in ordenado[:limite]]
    return "\n".join(linhas)


def relatorio(objetos):
    grupos, maiores, total, quantidade = somar(objetos)
    texto = [
        "# Uso do R2",
        f"\n**Total: {total / GB:.2f} GB ({total / 1e9:.2f} GB decimais) "
        f"em {quantidade} arquivos**",
        tabela("Por pasta principal", grupos["raiz"]),
        tabela("Por tipo de arquivo", grupos["tipo"]),
        tabela("Por pasta e estado", grupos["pasta"]),
        "\n## 15 maiores arquivos\n\n| Arquivo | MB |\n|---|---:|",
    ]
    texto += [f"| {c} | {t / 1024 ** 2:.1f} |" for t, c in maiores]
    return "\n".join(texto)


def main():
    cliente, bucket = r2.cliente_e_bucket()
    texto = relatorio(r2.listar(cliente, bucket, ""))
    print(texto)
    resumo = os.environ.get("GITHUB_STEP_SUMMARY")
    if resumo:
        with open(resumo, "a", encoding="utf-8") as arquivo:
            arquivo.write(texto + "\n")


if __name__ == "__main__":
    main()
