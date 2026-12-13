"""
Testes sem rede: R2 simulado em memória e postes reais de dados/CE.
Redes MT/BT são sintéticas (o repositório não tem as Geodatabases).

    python -m unittest tests/test_auditor.py -v
"""
import datetime
import gzip
import hashlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))


class ClientError(Exception):
    def __init__(self, codigo):
        super().__init__(codigo)
        self.response = {"Error": {"Code": codigo}}


# Substitutos usados somente quando a biblioteca não está instalada
try:
    from botocore.exceptions import ClientError  # noqa: F811
except ImportError:
    botocore = types.ModuleType("botocore")
    botocore.exceptions = types.ModuleType("botocore.exceptions")
    botocore.exceptions.ClientError = ClientError
    sys.modules["botocore"] = botocore
    sys.modules["botocore.exceptions"] = botocore.exceptions
else:
    def ClientError(codigo, _real=ClientError):
        return _real({"Error": {"Code": codigo}}, "teste")

for nome in ("boto3", "pyogrio"):
    try:
        __import__(nome)
    except ImportError:
        sys.modules[nome] = types.ModuleType(nome)

import pandas as pd  # noqa: E402

import gerar_indices  # noqa: E402
import lista_existentes  # noqa: E402
import pacotes_auditor as pa  # noqa: E402
import processar_municipios as pm  # noqa: E402
import publicar_pacotes as pp  # noqa: E402


class R2Falso:
    def __init__(self):
        self.objetos, self.meta = {}, {}
        self.antes_de_gravar = None

    def _etag(self, chave):
        return '"%s"' % hashlib.md5(self.objetos[chave]).hexdigest()

    def put_object(self, Bucket, Key, Body, IfMatch=None, IfNoneMatch=None,
                   Metadata=None, **_):
        if self.antes_de_gravar and Key.endswith("postes.json.gz") \
                and "_BACKUP" not in Key:
            gancho, self.antes_de_gravar = self.antes_de_gravar, None
            gancho()
        if (IfNoneMatch and Key in self.objetos) or (
                IfMatch and self._etag(Key) != IfMatch):
            raise ClientError("PreconditionFailed")
        self.objetos[Key], self.meta[Key] = Body, Metadata or {}

    def get_object(self, Bucket, Key, Range=None):
        if Key not in self.objetos:
            raise ClientError("NoSuchKey")
        corpo = self.objetos[Key]
        if Range:
            fim = int(Range.split("-")[1])
            corpo = corpo[:fim + 1]
        return {"Body": io.BytesIO(corpo), "ETag": self._etag(Key)}

    def head_object(self, Bucket, Key):
        return {"Metadata": self.meta.get(Key, {})}

    def get_paginator(self, _):
        falso = self

        class Paginas:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [
                    {"Key": k, "Size": len(v), "ETag": falso._etag(k),
                     "LastModified": datetime.datetime(2026, 1, 1)}
                    for k, v in sorted(falso.objetos.items())
                    if k.startswith(Prefix)
                ]}

        return Paginas()


class Ponto:
    geom_type, is_empty = "Point", False

    def __init__(self, x, y):
        self.x, self.y = x, y


class Linha:
    geom_type, is_empty = "LineString", False

    def __init__(self, *coords):
        self.coords = coords


MUN = "2311306"
CHAVE = f"AUDITOR/CE/{MUN}/postes.json.gz"


def pacote_real(distribuidora, dist, data="2026-01-01T00:00:00Z", limite=None):
    """Passa pelas funções ORIGINAIS montar_fichas e salvar_resultados."""
    with gzip.open(RAIZ / f"dados/CE/{MUN}.geojson.gz", "rt") as arquivo:
        feicoes = json.load(arquivo)["features"][:limite]
    postes = pd.DataFrame([
        {**f["properties"], "DIST": dist,
         "geometry": Ponto(*f["geometry"]["coordinates"])}
        for f in feicoes
    ])
    codigos = postes["COD_ID"].tolist()
    mt = pd.DataFrame([
        {"COD_ID": f"SEG{i}", "PN_CON_1": a, "PN_CON_2": b,
         "PAC_1": f"P{a}", "PAC_2": f"P{b}",
         "geometry": Linha((0.0, 0.0), (1.0, 1.0))}
        for i, (a, b) in enumerate(zip(codigos[:200], codigos[1:201]))
    ])
    fichas, indices = pm.montar_fichas(postes, mt, mt.iloc[:50], MUN, "Teste")
    with tempfile.TemporaryDirectory() as pasta:
        pm.SAIDA_RAIZ, pm.DISTRIBUIDORA = Path(pasta), distribuidora
        os.environ["FONTE_ISO"] = data
        pm.salvar_resultados(fichas, indices, MUN)
        return (Path(pasta) / "CE" / MUN / "postes.json.gz").read_bytes()


def publicar(falso, dados, **opcoes):
    return pp.publicar(falso, "b", "AUDITOR", "CE", MUN, dados, **opcoes)


class Testes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = pacote_real("Enel_CE", 39)
        cls.b = pacote_real("Coop_X", 999, limite=300)

    def test_geracao_leitura_e_envio_sem_alterar_bytes(self):
        pacote = pa.ler_pacote(self.a)
        pa.validar(pacote, "CE", MUN)
        self.assertEqual(pacote["total_postes"], len(pacote["postes"]))
        falso = R2Falso()
        self.assertEqual(publicar(falso, self.a), "ENVIADO")
        self.assertEqual(falso.objetos[CHAVE], self.a)
        self.assertEqual(publicar(falso, self.a), "IGUAL")

    def test_indices_reconstruidos_iguais_aos_originais(self):
        pacote = pa.ler_pacote(self.a)
        self.assertEqual(
            pa.montar_indices(pacote["postes"], MUN), pacote["indices_rede"])

    def test_arquivo_truncado_nao_substitui(self):
        falso = R2Falso()
        publicar(falso, self.a)
        with self.assertRaises(pa.PacoteInvalido):
            publicar(falso, self.a[:len(self.a) // 2])
        self.assertEqual(falso.objetos[CHAVE], self.a)

    def test_base_muito_menor_e_recusada(self):
        falso = R2Falso()
        publicar(falso, self.a)
        pequeno = pacote_real("Enel_CE", 39, limite=100)
        with self.assertRaises(pa.PacoteInvalido):
            publicar(falso, pequeno)
        self.assertEqual(falso.objetos[CHAVE], self.a)
        publicar(falso, pequeno, permitir_reducao=True)
        backups = [v for k, v in falso.objetos.items() if "_BACKUP" in k]
        self.assertEqual(backups, [self.a])

    def test_duas_distribuidoras_e_atualizacao_de_uma(self):
        falso = R2Falso()
        publicar(falso, self.a)
        publicar(falso, self.b)
        unido = pa.ler_pacote(falso.objetos[CHAVE])
        pa.validar(unido, "CE", MUN)
        total_a = pa.ler_pacote(self.a)["total_postes"]
        self.assertEqual(unido["total_postes"], total_a + 300)
        self.assertEqual(len(unido["fontes"]), 2)

        publicar(falso, pacote_real("Coop_X", 999, "2026-06-01T00:00:00Z", 250))
        novo = pa.ler_pacote(falso.objetos[CHAVE])
        self.assertEqual(novo["total_postes"], total_a + 250)

    def test_gravacao_simultanea_nao_perde_postes(self):
        falso = R2Falso()
        falso.antes_de_gravar = lambda: publicar(falso, self.b)
        publicar(falso, self.a)
        total = pa.ler_pacote(falso.objetos[CHAVE])["total_postes"]
        self.assertEqual(total, pa.ler_pacote(self.a)["total_postes"] + 300)

    def test_quem_ja_esta_atualizado(self):
        falso = R2Falso()
        publicar(falso, self.a)
        for legado in (False, True):
            if legado:
                falso.meta.clear()  # pacote antigo: sem metadados
            fontes = lista_existentes.fontes_publicadas(falso, "b", CHAVE)
            ok = lista_existentes.esta_atualizado
            self.assertTrue(ok(fontes, "Enel_CE", "2026-01-01T00:00:00Z"))
            self.assertFalse(ok(fontes, "Enel_CE", "2026-02-01T00:00:00Z"))
            self.assertFalse(ok(fontes, "Coop_X", "2025-01-01T00:00:00Z"))

    def test_indice_so_lista_pacotes_e_preserva_antigos(self):
        falso = R2Falso()
        publicar(falso, self.a)
        antigos = {
            "CE/municipios.json": b"{}",
            f"CE/{MUN}/base.geojson.gz": b"x",
            "AUDITOR/CE/municipios.json": json.dumps({"arquivos": [
                {"municipio": MUN, "nome": "Nome Antigo"},
                {"municipio": "2300101", "nome": "Sem pacote"}]}).encode(),
            "AUDITOR/CE/2309201/postes.json.gz": self.a,  # preservado
        }
        falso.objetos.update(antigos)

        antes = dict(falso.objetos)
        gerar_indices.gerar(falso, "b", "AUDITOR", {}, simular=True)
        self.assertEqual(falso.objetos, antes)

        gerar_indices.gerar(falso, "b", "AUDITOR", {})
        indice = json.loads(falso.objetos["AUDITOR/CE/municipios.json"])
        self.assertEqual(
            [i["municipio"] for i in indice["arquivos"]], ["2309201", MUN])
        self.assertEqual(indice["arquivos"][1]["nome"], "Nome Antigo")
        for chave, valor in antigos.items():
            if chave != "AUDITOR/CE/municipios.json":
                self.assertEqual(falso.objetos[chave], valor)
        self.assertIn(antigos["AUDITOR/CE/municipios.json"], [
            v for k, v in falso.objetos.items() if "_BACKUP" in k])

    def test_r2_vazio_nao_grava_indice(self):
        falso = R2Falso()
        with self.assertRaises(RuntimeError):
            gerar_indices.gerar(falso, "b", "AUDITOR", {})
        self.assertEqual(falso.objetos, {})


if __name__ == "__main__":
    unittest.main()
