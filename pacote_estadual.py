"""
Auditoria dos GeoJSON municipais e pacote único por estado.

Lê    <UF>/...geojson.gz e <UF>/municipios.json   (nunca altera)
Grava <DESTINO>/<UF>/<UF>_COMPLETO.zip, manifesto.json,
      municipios.json e relatorio_processamento.json

No ZIP, cada arquivo mantém o caminho relativo à UF, sem recompressão:
  CE: 2300101.geojson.gz
  AL: 2700102/<base>.geojson.gz

Uso no R2:       python pacote_estadual.py          (UFS, DESTINO, FORCAR)
Uso sem rede:    python pacote_estadual.py --local dados --saida pacotes

Auditoria reprovada não gera pacote; o pacote já publicado é mantido.
"""
import argparse
import datetime
import gzip
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import zipfile
import zlib
from pathlib import Path

from pacotes_auditor import UF_POR_CODIGO

UFS = sorted(set(UF_POR_CODIGO.values()))
SUFIXO = ".geojson.gz"
INDICE, ORIGEM = "municipios.json", "origem_gdb.json"
CAIXA_BRASIL = (-75.0, -35.0, -28.0, 6.5)  # lon mín, lat mín, lon máx, lat máx
EXEMPLOS = 20


def codigo_do_nome(nome):
    """Código IBGE de '<IBGE>.geojson.gz' ou '<IBGE>/<base>.geojson.gz'."""
    achou = re.fullmatch(r"(\d{7})(?:/[^/]+)?\.geojson\.gz", nome)
    return achou.group(1) if achou else None


def linhas_do_indice(indice):
    if not isinstance(indice, dict):
        return []
    for campo in ("arquivos", "municipios"):
        if isinstance(indice.get(campo), list):
            return [i for i in indice[campo] if isinstance(i, dict)]
    return []


def codigo_da_linha(item):
    return str(item.get("municipio") or item.get("codigo_ibge") or "")


def nome_no_indice(item, uf):
    arquivo = str(item.get("arquivo") or "")
    return arquivo[len(uf) + 1:] if arquivo.startswith(f"{uf}/") else arquivo


def conferir_arquivo(caminho, vistos):
    """Lê um GeoJSON.gz. Erro de leitura levanta ValueError."""
    try:
        dados = json.loads(gzip.decompress(caminho.read_bytes()))
    except (OSError, EOFError, zlib.error, UnicodeDecodeError) as erro:
        raise ValueError(f"GZIP ilegível: {erro}") from erro
    if not isinstance(dados, dict) or dados.get("type") != "FeatureCollection" \
            or not isinstance(dados.get("features"), list):
        raise ValueError("não é um FeatureCollection GeoJSON")

    contagem = {"postes": 0, "sem_cod_id": 0, "cod_id_duplicado": 0,
                "sem_coordenada": 0, "coordenada_fora_do_brasil": 0}
    oeste, sul, leste, norte = CAIXA_BRASIL
    for feicao in dados["features"]:
        contagem["postes"] += 1
        propriedades = feicao.get("properties") or {}
        codigo = propriedades.get("COD_ID")
        if codigo is None or str(codigo).strip() == "":
            contagem["sem_cod_id"] += 1
        else:
            # COD_ID só é único dentro de uma distribuidora
            marca = hashlib.blake2b(
                f"{propriedades.get('DIST')}|{codigo}".encode(), digest_size=8
            ).digest()
            if marca in vistos:
                contagem["cod_id_duplicado"] += 1
            vistos.add(marca)

        geometria = feicao.get("geometry") or {}
        ponto = geometria.get("coordinates")
        try:
            lon, lat = float(ponto[0]), float(ponto[1])
            if not (math.isfinite(lon) and math.isfinite(lat)):
                raise ValueError
        except (TypeError, ValueError, IndexError):
            contagem["sem_coordenada"] += 1
            continue
        if not (oeste <= lon <= leste and sul <= lat <= norte):
            contagem["coordenada_fora_do_brasil"] += 1
    return contagem


def auditar(uf, arquivos, indice, origem=None, nomes=None):
    """
    arquivos: {nome relativo à UF: Path}
    Devolve (relatorio, detalhes por arquivo aprovado).
    """
    nomes = nomes or {}
    erros, avisos, problemas, detalhes = [], [], [], {}
    fora_do_padrao, vistos = [], set()
    totais = {}

    for nome in sorted(arquivos):
        codigo = codigo_do_nome(nome)
        if codigo is None or codigo[:2] not in UF_POR_CODIGO:
            fora_do_padrao.append(f"{uf}/{nome}")
            continue
        try:
            contagem = conferir_arquivo(arquivos[nome], vistos)
        except (ValueError, AttributeError) as erro:
            problemas.append({"arquivo": f"{uf}/{nome}", "problema": str(erro)})
            continue
        detalhes[nome] = {"municipio": codigo, **contagem}
        for chave, valor in contagem.items():
            totais[chave] = totais.get(chave, 0) + valor

    if problemas:
        erros.append(f"{len(problemas)} arquivo(s) corrompido(s) ou ilegível(is)")
    if not detalhes:
        erros.append("nenhum arquivo municipal válido")

    linhas = linhas_do_indice(indice)
    if not linhas:
        avisos.append("municipios.json ausente ou sem lista: "
                      "não foi possível conferir se falta algum arquivo")
    faltando, diferentes, indexados = [], [], set()
    for item in linhas:
        nome = nome_no_indice(item, uf)
        indexados.add(nome)
        codigo = codigo_do_nome(nome)
        if codigo is None or codigo[:2] not in UF_POR_CODIGO:
            continue
        if nome not in arquivos:
            faltando.append(f"{uf}/{nome}")
            continue
        esperado = item.get("postes", item.get("total_postes")) or 0
        if nome in detalhes and esperado and esperado != detalhes[nome]["postes"]:
            diferentes.append({"arquivo": f"{uf}/{nome}", "indice": esperado,
                               "arquivo_tem": detalhes[nome]["postes"]})
    if faltando:
        erros.append(f"{len(faltando)} arquivo(s) do índice não encontrado(s)")
    if diferentes:
        erros.append(f"{len(diferentes)} arquivo(s) com contagem diferente do índice")
    sobrando = sorted(f"{uf}/{n}" for n in detalhes if linhas and n not in indexados)
    if sobrando:
        avisos.append(f"{len(sobrando)} arquivo(s) fora do índice (incluídos no pacote)")

    repetidos = {}
    for nome, d in detalhes.items():
        repetidos.setdefault(d["municipio"], []).append(nome)
    repetidos = {m: n for m, n in repetidos.items() if len(n) > 1}
    if repetidos:
        avisos.append(f"{len(repetidos)} município(s) com mais de um arquivo")

    if fora_do_padrao:
        avisos.append(f"{len(fora_do_padrao)} arquivo(s) sem código IBGE válido "
                      "(fora do pacote)")
    outra_uf = sorted({d["municipio"] for d in detalhes.values()
                       if UF_POR_CODIGO[d["municipio"][:2]] != uf})
    if outra_uf:
        avisos.append("município(s) de outra UF atendido(s) por esta base "
                      "(incluídos no pacote): " + ", ".join(outra_uf))
    for chave, texto in (
        ("sem_cod_id", "poste(s) sem COD_ID"),
        ("cod_id_duplicado", "COD_ID repetido(s) na mesma distribuidora"),
        ("sem_coordenada", "poste(s) sem coordenada"),
        ("coordenada_fora_do_brasil", "coordenada(s) fora do Brasil"),
    ):
        if totais.get(chave):
            avisos.append(f"{totais[chave]} {texto}")

    presentes = {d["municipio"] for d in detalhes.values()}
    ausentes = None
    if nomes:
        ausentes = sorted(c for c in nomes
                          if UF_POR_CODIGO.get(c[:2]) == uf and c not in presentes)
        if ausentes:
            avisos.append(f"{len(ausentes)} município(s) do IBGE sem arquivo")

    original = origem.get("total_registros_gdb") if isinstance(origem, dict) else None
    exportados = totais.get("postes", 0)
    # origem_gdb.json vale só para as bases do último processamento. Em UF com
    # mais de uma distribuidora (ex.: RS), compara apenas os arquivos delas.
    bases = {
        re.sub(r"[^a-zA-Z0-9_-]", "_", Path(g["geodatabase"]).stem)
        for g in (origem.get("geodatabases", []) if original is not None else [])
    }
    da_origem = [d["postes"] for n, d in detalhes.items()
                 if not bases or n.rsplit("/", 1)[-1][:-len(SUFIXO)] in bases]
    comparaveis = sum(da_origem)
    if original is not None and len(da_origem) < len(detalhes):
        avisos.append(f"{len(detalhes) - len(da_origem)} arquivo(s) de outra "
                      "base, sem total de GDB para comparar")
    if original is None:
        avisos.append("total original da GDB não registrado: "
                      "comparação com a origem não realizada")
    elif original != comparaveis + origem.get("sem_municipio_valido", 0):
        erros.append(
            f"GDB tem {original} registros; exportados {comparaveis} + "
            f"{origem.get('sem_municipio_valido', 0)} sem município válido"
        )

    relatorio = {
        "estado": uf,
        "data_processamento": agora(),
        "quantidade_original_gdb": original,
        "quantidade_exportada": exportados,
        "quantidade_municipios": len(presentes),
        "resultado_auditoria": "REPROVADO" if erros else
                               "APROVADO_COM_AVISOS" if avisos else "APROVADO",
        "divergencias": {
            "erros": erros,
            "avisos": avisos,
            "contagem_diferente": diferentes,
            "arquivos_faltando": faltando,
            "municipios_ausentes": ausentes,
            "fora_do_padrao": fora_do_padrao[:EXEMPLOS],
            "fora_do_indice": sobrando[:EXEMPLOS],
        },
        "arquivos_com_problemas": problemas,
        "totais": totais,
    }
    return relatorio, detalhes


def agora():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def sha256(caminho):
    resumo = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for parte in iter(lambda: arquivo.read(1 << 20), b""):
            resumo.update(parte)
    return resumo.hexdigest()


def empacotar(arquivos, nomes_no_zip, destino):
    """ZIP sem recompressão (os arquivos já são GZIP) e reproduzível."""
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        for nome in sorted(nomes_no_zip):
            info = zipfile.ZipInfo(nome, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            z.writestr(info, arquivos[nome].read_bytes())

    with zipfile.ZipFile(destino) as z:
        if sorted(z.namelist()) != sorted(nomes_no_zip) or z.testzip():
            raise RuntimeError(f"ZIP inconsistente: {destino}")
        for nome in nomes_no_zip:
            if z.read(nome) != arquivos[nome].read_bytes():
                raise RuntimeError(f"Conteúdo alterado no ZIP: {nome}")


def completar_indice(uf, indice, detalhes, nomes):
    """Mantém todos os campos existentes; só acrescenta o que faltar."""
    if not linhas_do_indice(indice):
        indice = {
            "projeto": "FiberX ANEEL", "uf_processada": uf,
            "total_municipios": len({d["municipio"] for d in detalhes.values()}),
            "total_postes": sum(d["postes"] for d in detalhes.values()),
            "arquivos": [
                {"uf": uf, "municipio": d["municipio"],
                 "arquivo": f"{uf}/{n}", "postes": d["postes"]}
                for n, d in sorted(detalhes.items())
            ],
        }
    for item in linhas_do_indice(indice):
        codigo = codigo_da_linha(item)
        if codigo in nomes:
            item.setdefault("nome", nomes[codigo])
        detalhe = detalhes.get(nome_no_indice(item, uf))
        campo = "total_postes" if "total_postes" in item else "postes"
        if detalhe and not item.get(campo):
            item[campo] = detalhe["postes"]
    return indice


def gerar_pacote(uf, arquivos, indice, origem, nomes, pasta, versao=1):
    """Grava os quatro arquivos em `pasta`. Devolve (relatorio, manifesto|None)."""
    pasta.mkdir(parents=True, exist_ok=True)
    relatorio, detalhes = auditar(uf, arquivos, indice, origem, nomes)
    salvar_json(pasta / "relatorio_processamento.json", relatorio)
    if relatorio["resultado_auditoria"] == "REPROVADO":
        return relatorio, None

    pacote = pasta / f"{uf}_COMPLETO.zip"
    empacotar(arquivos, list(detalhes), pacote)
    salvar_json(pasta / INDICE, completar_indice(uf, indice, detalhes, nomes))
    manifesto = {
        "uf": uf,
        "versao": versao,
        "data_geracao": agora(),
        "arquivo": pacote.name,
        "tamanho_bytes": pacote.stat().st_size,
        "sha256": sha256(pacote),
        "total_arquivos": len(detalhes),
        "total_municipios": relatorio["quantidade_municipios"],
        "total_postes": relatorio["quantidade_exportada"],
        "resultado_auditoria": relatorio["resultado_auditoria"],
    }
    salvar_json(pasta / "manifesto.json", manifesto)
    return relatorio, manifesto


def salvar_json(caminho, dados):
    caminho.write_text(json.dumps(dados, ensure_ascii=False, indent=2),
                       encoding="utf-8")


def ler_json(caminho):
    try:
        return json.loads(Path(caminho).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def nomes_ibge():
    dados = ler_json(os.environ.get("IBGE_ARQ") or "") or []
    return {str(i["id"]): i["nome"] for i in dados}


# ---------------------------------------------------------------- R2

def json_do_r2(cliente, bucket, chave):
    import r2
    corpo, _ = r2.obter(cliente, bucket, chave)
    if corpo is None:
        return None
    try:
        return json.loads(corpo)
    except ValueError:
        print(f"AVISO: {chave} é ilegível.")
        return None


def publicar_uf(cliente, bucket, uf, destino, nomes, forcar=False):
    """Devolve SEM_DADOS, IGUAL, REPROVADO ou PUBLICADO."""
    import r2
    objetos = {o["Key"][len(uf) + 1:]: o
               for o in r2.listar(cliente, bucket, f"{uf}/")}
    municipais = sorted(n for n in objetos if n.endswith(SUFIXO))
    if not municipais:
        return "SEM_DADOS", None

    base = f"{destino}/{uf}" if destino else uf
    impressao = hashlib.sha256(json.dumps([
        (n, objetos[n]["ETag"], objetos[n]["Size"])
        for n in sorted(objetos) if n in municipais or n in (INDICE, ORIGEM)
        # com DESTINO vazio o índice é regravado aqui: não conta como mudança
        if destino or n != INDICE
    ]).encode()).hexdigest()

    anterior = json_do_r2(cliente, bucket, f"{base}/manifesto.json") or {}
    pacote_publicado = any(
        o["Key"] == f"{base}/{uf}_COMPLETO.zip"
        and o["Size"] == anterior.get("tamanho_bytes")
        for o in r2.listar(cliente, bucket, f"{base}/{uf}_COMPLETO.zip"))
    if not forcar and pacote_publicado \
            and anterior.get("impressao_origem") == impressao:
        return "IGUAL", anterior

    with tempfile.TemporaryDirectory() as temporaria:
        entrada, saida = Path(temporaria, "entrada"), Path(temporaria, "saida")
        arquivos = {}
        for nome in municipais:
            local = entrada / nome
            if not local.resolve().is_relative_to(entrada.resolve()):
                raise RuntimeError(f"Chave suspeita no R2: {uf}/{nome}")
            local.parent.mkdir(parents=True, exist_ok=True)
            cliente.download_file(bucket, f"{uf}/{nome}", str(local))
            if local.stat().st_size != objetos[nome]["Size"]:
                raise RuntimeError(f"Download incompleto: {uf}/{nome}")
            arquivos[nome] = local

        relatorio, manifesto = gerar_pacote(
            uf, arquivos, json_do_r2(cliente, bucket, f"{uf}/{INDICE}"),
            json_do_r2(cliente, bucket, f"{uf}/{ORIGEM}"), nomes, saida,
            versao=int(anterior.get("versao", 0)) + 1)

        def enviar(nome, tipo):
            cliente.upload_file(
                str(saida / nome), bucket, f"{base}/{nome}",
                ExtraArgs={"ContentType": tipo, "CacheControl": "no-cache"})

        if manifesto is None:
            enviar("relatorio_processamento.json", "application/json")
            return "REPROVADO", relatorio

        pacote = f"{uf}_COMPLETO.zip"
        enviar(pacote, "application/zip")
        conferido = Path(temporaria, "conferido.zip")
        cliente.download_file(bucket, f"{base}/{pacote}", str(conferido))
        if sha256(conferido) != manifesto["sha256"]:
            raise RuntimeError(f"SHA-256 difere após o envio de {base}/{pacote}")

        manifesto["impressao_origem"] = impressao
        salvar_json(saida / "manifesto.json", manifesto)
        enviar(INDICE, "application/json")
        enviar("relatorio_processamento.json", "application/json")
        enviar("manifesto.json", "application/json")  # sempre por último
        return "PUBLICADO", manifesto


# ---------------------------------------------------------------- execução

def arquivos_locais(pasta):
    return {p.relative_to(pasta).as_posix(): p
            for p in sorted(pasta.rglob(f"*{SUFIXO}"))}


def escolher_ufs(texto):
    pedido = [u.strip().upper() for u in (texto or "TODOS").split(",") if u.strip()]
    if pedido == ["TODOS"]:
        return UFS
    invalidas = sorted(set(pedido) - set(UFS))
    if invalidas:
        raise SystemExit("UF inválida: " + ", ".join(invalidas))
    return pedido


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", help="pasta com <UF>/ em vez do R2")
    parser.add_argument("--saida", default="pacotes")
    args = parser.parse_args()
    ufs = escolher_ufs(os.environ.get("UFS"))
    nomes = nomes_ibge()
    falhas = []

    if not args.local:
        import r2
        cliente, bucket = r2.cliente_e_bucket()
    destino = os.environ.get("DESTINO", "dados").strip("/")

    for uf in ufs:
        try:
            if args.local:
                pasta = Path(args.local, uf)
                arquivos = arquivos_locais(pasta) if pasta.is_dir() else {}
                if not arquivos:
                    continue
                relatorio, manifesto = gerar_pacote(
                    uf, arquivos, ler_json(pasta / INDICE),
                    ler_json(pasta / ORIGEM), nomes, Path(args.saida, uf))
                resultado = "GERADO" if manifesto else "REPROVADO"
                info = manifesto or relatorio
            else:
                resultado, info = publicar_uf(
                    cliente, bucket, uf, destino, nomes,
                    os.environ.get("FORCAR") == "1")
            if resultado == "SEM_DADOS":
                continue
            resumo = {k: info[k] for k in (
                "total_municipios", "total_postes", "tamanho_bytes",
                "resultado_auditoria", "divergencias") if k in info}
            print(f"{uf}: {resultado} {json.dumps(resumo, ensure_ascii=False)}")
            if resultado == "REPROVADO":
                falhas.append(uf)
        except Exception as erro:  # uma UF não interrompe as outras
            print(f"{uf}: FALHA {erro}")
            falhas.append(uf)

    if falhas:
        sys.exit("Estados com falha ou reprovados: " + ", ".join(falhas))


if __name__ == "__main__":
    main()
