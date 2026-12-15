"""
Reorganiza a saída do processar_nacional por UF real do município.

Uma distribuidora pode atender municípios de mais de um estado; o processador
grava tudo sob uma UF só. Aqui cada pasta <IBGE> vai para a UF do seu código.
Uso: organizar_por_uf.py <pasta_saida> <UF_usada> <pasta_destino>
Grava <destino>/ufs.txt com as UFs encontradas.
"""
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pacotes_auditor import UF_POR_CODIGO  # noqa: E402


def organizar(saida, uf_usada, destino):
    origem = Path(saida, uf_usada)
    contagem = {}
    for pasta in sorted(p for p in origem.iterdir() if p.is_dir()):
        uf = UF_POR_CODIGO.get(pasta.name[:2]) if pasta.name.isdigit() \
            and len(pasta.name) == 7 else None
        if uf is None:
            continue
        alvo = Path(destino, uf, pasta.name)
        shutil.copytree(pasta, alvo, dirs_exist_ok=True)
        contagem[uf] = contagem.get(uf, 0) + sum(
            1 for _ in alvo.glob("*.geojson.gz"))

    info_arq = origem / "origem_gdb.json"
    if info_arq.exists() and contagem:
        info = json.loads(info_arq.read_text("utf-8"))
        # a UF que recebe o total é a que tem mais arquivos
        principal = max(contagem, key=contagem.get)
        # os postes de outras UFs saem do total para a auditoria fechar
        fora = 0
        for uf in contagem:
            if uf == principal:
                continue
            fora += _postes(Path(destino, uf))
        info["uf"] = principal
        info["total_registros_gdb"] -= fora
        info["geodatabases"][0]["registros_gdb"] -= fora if len(
            info["geodatabases"]) == 1 else 0
        Path(destino, principal).mkdir(parents=True, exist_ok=True)
        Path(destino, principal, "origem_gdb.json").write_text(
            json.dumps(info, indent=2, ensure_ascii=False), encoding="utf-8")
    Path(destino).mkdir(parents=True, exist_ok=True)
    Path(destino, "ufs.txt").write_text(",".join(sorted(contagem)), "utf-8")
    return contagem


def _postes(pasta):
    import gzip
    total = 0
    for arquivo in pasta.rglob("*.geojson.gz"):
        with gzip.open(arquivo, "rt", encoding="utf-8") as f:
            total += len(json.load(f)["features"])
    return total


if __name__ == "__main__":
    print(organizar(*sys.argv[1:4]))
