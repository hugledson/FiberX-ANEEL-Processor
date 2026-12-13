"""
Le a saida de `aws s3 ls --recursive` (stdin) e imprime 'UF/municipio'
dos pacotes que estao ATUALIZADOS em relacao a base do ArcGIS.

DESDE_EPOCH > 0: so conta pacotes gravados no R2 a partir desse instante
(data da ultima atualizacao da base no ArcGIS). Pacotes mais antigos
sao tratados como inexistentes e serao refeitos.
DESDE_EPOCH = 0 ou vazio: conta todos os pacotes.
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

for linha in sys.stdin:
    partes = linha.split()
    if len(partes) < 4:
        continue
    data, hora, _, chave = partes[0], partes[1], partes[2], partes[3]
    achou = padrao.match(chave)
    if not achou:
        continue
    try:
        quando = calendar.timegm(time.strptime(f"{data} {hora}", "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        quando = 0
    if quando >= desde:
        print(f"{achou.group(1)}/{achou.group(2)}")
