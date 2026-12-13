
"""
Identifica todos os pacotes de municípios existentes no R2.

PACOTES_ARQ: recebe a lista completa de pacotes encontrados.
Saída padrão: recebe apenas pacotes atualizados, para evitar reprocessamento.
"""
import calendar
import os
import re
import sys
import time

desde = int(float(os.environ.get("DESDE_EPOCH", "0") or 0))
prefixo = os.environ.get("PREFIXO_R2", "AUDITOR")

padrao = re.compile(
    rf"^{re.escape(prefixo)}/([A-Z]{{2}})/(\d+)/postes\.json\.gz$"
)

arquivo_pacotes = os.environ.get("PACOTES_ARQ")
pacotes = set()
atualizados = set()

for linha in sys.stdin:
    partes = linha.split()

    if len(partes) < 4:
        continue

    data, hora, _, chave = partes[0], partes[1], partes[2], partes[3]
    achou = padrao.match(chave)

    if not achou:
        continue

    uf = achou.group(1)
    municipio = achou.group(2)
    codigo = f"{uf}/{municipio}"

    pacotes.add(codigo)

    try:
        quando = calendar.timegm(
            time.strptime(f"{data} {hora}", "%Y-%m-%d %H:%M:%S")
        )
    except ValueError:
        quando = 0

    if quando >= desde:
        atualizados.add(codigo)

if arquivo_pacotes:
    with open(arquivo_pacotes, "w", encoding="utf-8") as arquivo:
        for codigo in sorted(pacotes):
            arquivo.write(codigo + "\n")

for codigo in sorted(atualizados):
    print(codigo)
