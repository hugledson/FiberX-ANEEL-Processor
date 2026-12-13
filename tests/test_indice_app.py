"""Índice no formato do FiberX. python -m unittest tests/test_indice_app.py"""
import json
import unittest

from test_auditor import R2Falso, gerar_indices, pa

PACOTE = pa.serializar({"total_postes": 7})


def manual(uf, codigo):
    return {"uf": uf, "municipio": codigo, "nome": "X",
            "formato": "json_pacote_gzip", "postes": None,
            "pacote": f"AUDITOR/{uf}/{codigo}/postes.json.gz",
            "status": "pendente"}


class Testes(unittest.TestCase):
    def setUp(self):
        self.r2 = R2Falso()
        self.ce = json.dumps({"total_postes": 1,
                              "arquivos": [manual("CE", "2300101")]}).encode()
        self.r2.objetos = {
            "AUDITOR/CE/municipios.json": self.ce,
            "AUDITOR/CE/2300101/postes.json.gz": PACOTE,
            "AUDITOR/SC/municipios.json": json.dumps({"uf": "SC", "arquivos": [
                {"municipio": "4211058", "nome": "Monte Carlo"}]}).encode(),
            "AUDITOR/SC/4211058/postes.json.gz": PACOTE,
        }

    def sc(self):
        return json.loads(self.r2.objetos["AUDITOR/SC/municipios.json"])

    def test_converte_antigo_sem_tocar_no_que_funciona(self):
        gerar_indices.gerar(self.r2, "b", "AUDITOR", {})
        self.assertEqual(self.r2.objetos["AUDITOR/CE/municipios.json"], self.ce)
        item = self.sc()["arquivos"][0]
        self.assertEqual(
            (item["formato"], item["pacote"], item["postes"], item["status"]),
            ("json_pacote_gzip", "AUDITOR/SC/4211058/postes.json.gz", 7,
             "disponivel"))

    def test_filtro_por_uf_e_segunda_execucao(self):
        antes = self.r2.objetos["AUDITOR/SC/municipios.json"]
        gerar_indices.gerar(self.r2, "b", "AUDITOR", {}, ufs={"CE"})
        self.assertEqual(self.r2.objetos["AUDITOR/SC/municipios.json"], antes)
        gerar_indices.gerar(self.r2, "b", "AUDITOR", {}, ufs={"SC"})
        depois = dict(self.r2.objetos)
        gerar_indices.gerar(self.r2, "b", "AUDITOR", {})
        self.assertEqual(self.r2.objetos, depois)

    def test_uf_sem_pacote_mantem_indice(self):
        antigo = b'{"uf": "SP", "arquivos": [{"municipio": "3550308"}]}'
        self.r2.objetos["AUDITOR/SP/municipios.json"] = antigo
        gerar_indices.gerar(self.r2, "b", "AUDITOR", {})
        self.assertEqual(self.r2.objetos["AUDITOR/SP/municipios.json"], antigo)


if __name__ == "__main__":
    unittest.main()
