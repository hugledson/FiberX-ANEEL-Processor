"""
Valida e publica os pacotes de SAIDA_RAIZ em <PREFIXO_R2>/<UF>/<IBGE>/.

- Pacote inválido não é enviado.
- Antes de substituir, o pacote atual é copiado para <PREFIXO_R2>_BACKUP/.
- Postes de outra distribuidora no mesmo município são preservados.
- A gravação é condicional (If-Match): se outro job gravar o mesmo
  município ao mesmo tempo, a união é refeita em cima da versão dele.
- Nenhum objeto é apagado.

PERMITIR_REDUCAO=1 libera substituir uma base por outra com menos da
metade dos postes (por padrão isso é recusado).
"""
import json
import os
import sys
from pathlib import Path

from botocore.exceptions import ClientError

import pacotes_auditor as pa
import r2

TENTATIVAS = 6


def publicar(cliente, bucket, prefixo, uf, municipio, dados,
             permitir_reducao=False):
    novo = pa.ler_pacote(dados)
    pa.validar(novo, uf, municipio)
    chave = f"{prefixo}/{uf}/{municipio}/postes.json.gz"

    for _ in range(TENTATIVAS):
        atual, etag = r2.obter(cliente, bucket, chave)
        final, corpo = novo, dados

        if atual is not None:
            try:
                antigo = pa.ler_pacote(atual)
                pa.validar(antigo, uf, municipio)
            except pa.PacoteInvalido as erro:
                print(f"AVISO {chave}: pacote atual inválido ({erro}); "
                      "será guardado no backup e substituído.")
                antigo = None

            if antigo is not None:
                conferir_reducao(antigo, novo, permitir_reducao)
                final, uniu = pa.unir(antigo, novo)
                if uniu:
                    pa.validar(final, uf, municipio)
                    corpo = pa.serializar(final)

            if corpo == atual:
                return "IGUAL"

            marca = etag.strip('"')
            cliente.put_object(
                Bucket=bucket,
                Key=f"{prefixo}_BACKUP/{uf}/{municipio}/{marca}.json.gz",
                Body=atual,
                ContentType="application/json",
            )

        condicao = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        try:
            cliente.put_object(
                Bucket=bucket,
                Key=chave,
                Body=corpo,
                # Sem Content-Encoding: o app recebe o GZIP como está
                ContentType="application/json",
                Metadata={"fontes": json.dumps(pa.fontes_do_pacote(final))},
                **condicao,
            )
            return "ENVIADO"
        except ClientError as erro:
            if r2.codigo_erro(erro) not in (
                "PreconditionFailed", "ConditionalRequestConflict", "412"
            ):
                raise
            print(f"{chave} mudou durante o envio; refazendo.")

    raise RuntimeError(f"Não foi possível gravar {chave}")


def conferir_reducao(antigo, novo, permitir):
    if permitir:
        return
    antigas = pa.separar_por_fonte(antigo)
    for fonte, dados in pa.separar_por_fonte(novo).items():
        antes = len(antigas.get(fonte, {}).get("fichas", []))
        depois = len(dados["fichas"])
        if depois * 2 < antes:
            raise pa.PacoteInvalido(
                f"a base caiu de {antes} para {depois} postes; "
                "use PERMITIR_REDUCAO=1 se isso estiver correto"
            )


def main():
    raiz = Path(os.environ.get("SAIDA_RAIZ", "saida"))
    prefixo = os.environ.get("PREFIXO_R2", "AUDITOR")
    permitir = os.environ.get("PERMITIR_REDUCAO") == "1"
    # Menores primeiro: se um pacote enorme derrubar o servidor, os demais
    # já terão sido enviados
    arquivos = sorted(
        raiz.glob("*/*/postes.json.gz"),
        key=lambda p: (p.stat().st_size, p.as_posix()),
    )

    if not arquivos:
        print("Nenhum pacote novo para publicar.")
        return

    cliente, bucket = r2.cliente_e_bucket()
    falhas = []

    for arquivo in arquivos:
        uf, municipio = arquivo.parts[-3], arquivo.parts[-2]
        tamanho = arquivo.stat().st_size / 1024 / 1024
        print(f"Enviando {uf}/{municipio} ({tamanho:.1f} MB)", flush=True)
        try:
            resultado = publicar(
                cliente, bucket, prefixo, uf, municipio,
                arquivo.read_bytes(), permitir,
            )
            print(f"{resultado}: {prefixo}/{uf}/{municipio}")
        except Exception as erro:
            print(f"FALHA {uf}/{municipio}: {erro}")
            falhas.append(f"{uf}/{municipio}")

    print(f"Pacotes: {len(arquivos)} | Falhas: {len(falhas)}")
    if falhas:
        sys.exit(1)


if __name__ == "__main__":
    main()
