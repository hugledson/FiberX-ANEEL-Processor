"""Testes sem rede: R2 simulado em memória. python -m unittest tests/test_pacote_estadual.py"""
import gzip
import hashlib
import io
import json
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    import boto3  # noqa: F401
    from botocore.exceptions import ClientError
except ImportError:
    class ClientError(Exception):
        def __init__(self, response, operacao):
            super().__init__(operacao)
            self.response = response
    sys.modules["boto3"] = types.ModuleType("boto3")
    sys.modules["botocore"] = types.ModuleType("botocore")
    sys.modules["botocore.exceptions"] = types.ModuleType("botocore.exceptions")
    sys.modules["botocore.exceptions"].ClientError = ClientError

import pacote_estadual as pe  # noqa: E402


class R2Falso:
    def __init__(self):
        self.o = {}

    def get_object(self, Bucket, Key):
        if Key not in self.o:
            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "get")
        return {"Body": io.BytesIO(self.o[Key]), "ETag": "x"}

    def get_paginator(self, _):
        o = self.o

        class P:
            def paginate(self, Bucket, Prefix):
                yield {"Contents": [
                    {"Key": k, "Size": len(v), "ETag": hashlib.md5(v).hexdigest()}
                    for k, v in o.items() if k.startswith(Prefix)]}
        return P()

    def download_file(self, bucket, chave, destino):
        Path(destino).write_bytes(self.o[chave])

    def upload_file(self, origem, bucket, chave, ExtraArgs=None):
        self.o[chave] = Path(origem).read_bytes()


def geo(*codigos):
    return gzip.compress(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"COD_ID": c, "DIST": "1"},
         "geometry": {"type": "Point", "coordinates": [-39.0, -5.0]}}
        for c in codigos]}).encode(), mtime=0)


def estado(r2, uf, municipios):
    linhas = []
    for codigo, postes in municipios.items():
        chave = f"{uf}/{codigo}/base.geojson.gz"
        r2.o[chave] = geo(*postes)
        linhas.append({"municipio": codigo, "arquivo": chave,
                       "postes": len(postes), "extra": "mantido"})
    r2.o[f"{uf}/municipios.json"] = json.dumps(
        {"projeto": "FiberX ANEEL", "arquivos": linhas}).encode()


class Testes(unittest.TestCase):
    def setUp(self):
        self.r2 = R2Falso()
        estado(self.r2, "CE", {"2300101": ["a", "b"], "2300200": ["c"]})
        estado(self.r2, "PI", {"2200053": ["d"]})

    def publicar(self, uf="CE", **kw):
        return pe.publicar_uf(self.r2, "b", uf, "dados",
                              {"2300101": "Abaiara"}, **kw)

    def test_pacote_manifesto_indice(self):
        antes = dict(self.r2.o)
        resultado, m = self.publicar()
        self.assertEqual(resultado, "PUBLICADO")
        corpo = self.r2.o["dados/CE/CE_COMPLETO.zip"]
        self.assertEqual(m["sha256"], hashlib.sha256(corpo).hexdigest())
        self.assertEqual(m["tamanho_bytes"], len(corpo))
        self.assertEqual((m["total_postes"], m["total_municipios"]), (3, 2))
        with zipfile.ZipFile(io.BytesIO(corpo)) as z:
            self.assertEqual(z.namelist(), ["2300101/base.geojson.gz",
                                            "2300200/base.geojson.gz"])
            self.assertEqual(z.read(z.namelist()[0]),
                             antes["CE/2300101/base.geojson.gz"])
        item = json.loads(self.r2.o["dados/CE/municipios.json"])["arquivos"][0]
        self.assertEqual((item["nome"], item["extra"]), ("Abaiara", "mantido"))
        # originais e outros estados intactos
        self.assertEqual({k: self.r2.o[k] for k in antes}, antes)
        self.assertFalse([k for k in self.r2.o if k.startswith("dados/PI")])

    def test_incremental_e_versao(self):
        self.publicar()
        self.assertEqual(self.publicar()[0], "IGUAL")
        self.assertEqual(self.publicar(forcar=True)[1]["versao"], 2)

    def test_atualizar_um_estado_nao_afeta_outro(self):
        self.publicar()
        self.publicar("PI")
        pi = {k: v for k, v in self.r2.o.items() if "PI" in k}
        estado(self.r2, "CE", {"2300101": ["a", "b", "z"], "2300200": ["c"]})
        self.assertEqual(self.publicar()[1]["total_postes"], 4)
        self.assertEqual({k: v for k, v in self.r2.o.items() if "PI" in k}, pi)

    def reprova(self):
        self.publicar()
        bom = self.r2.o["dados/CE/CE_COMPLETO.zip"]
        manifesto = self.r2.o["dados/CE/manifesto.json"]
        yield
        resultado, relatorio = self.publicar(forcar=True)
        self.assertEqual(resultado, "REPROVADO")
        self.assertEqual(self.r2.o["dados/CE/CE_COMPLETO.zip"], bom)
        self.assertEqual(self.r2.o["dados/CE/manifesto.json"], manifesto)

    def test_corrompido(self):
        for _ in self.reprova():
            self.r2.o["CE/2300200/base.geojson.gz"] = geo("c")[:20]

    def test_faltando(self):
        for _ in self.reprova():
            del self.r2.o["CE/2300200/base.geojson.gz"]

    def test_divergencia_com_gdb(self):
        for _ in self.reprova():
            self.r2.o["CE/origem_gdb.json"] = json.dumps(
                {"total_registros_gdb": 4, "sem_municipio_valido": 0}).encode()

    def test_duas_distribuidoras(self):
        origem = {"total_registros_gdb": 2, "sem_municipio_valido": 0,
                  "geodatabases": [{"geodatabase": "rge.gdb"}]}
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t, "a"), Path(t, "b")
            a.write_bytes(geo("1", "2"))
            b.write_bytes(geo("3"))
            arquivos = {"4300034/rge.geojson.gz": a,
                        "4300059/ceee.geojson.gz": b}
            r, _ = pe.auditar("RS", arquivos, None, origem)
            self.assertEqual(r["resultado_auditoria"], "APROVADO_COM_AVISOS")
            origem["total_registros_gdb"] = 5
            r, _ = pe.auditar("RS", arquivos, None, origem)
            self.assertEqual(r["resultado_auditoria"], "REPROVADO")

    def test_avisos(self):
        with tempfile.TemporaryDirectory() as t:
            a = Path(t, "a")
            a.write_bytes(geo("1", "1"))
            r, _ = pe.auditar("PE", {"2511202/x.geojson.gz": a,
                                     "solto.geojson.gz": a}, None)
        self.assertEqual(r["resultado_auditoria"], "APROVADO_COM_AVISOS")
        self.assertEqual(r["totais"]["cod_id_duplicado"], 1)
        self.assertEqual(r["divergencias"]["fora_do_padrao"],
                         ["PE/solto.geojson.gz"])
        self.assertEqual(r["quantidade_exportada"], 2)


if __name__ == "__main__":
    unittest.main()
