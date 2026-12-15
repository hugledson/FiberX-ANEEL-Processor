import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from indice_postes_uf import juntar_origens, montar_indice  # noqa: E402


def arquivo(mun, nome, dist, postes, modificado="2026-01-01"):
    return {"chave": f"SE/{mun}/{nome}.geojson.gz", "municipio": mun,
            "dist": dist, "postes": postes, "modificado": modificado}


class Indice(unittest.TestCase):
    def test_duas_distribuidoras_contam_separado(self):
        indice, fora = montar_indice("SE", [
            arquivo("2800308", "energisa", "6587", 10),
            arquivo("2800308", "sulgipe", "46", 3),
        ], None, {"2800308": "Aracaju"})
        self.assertEqual([i["postes"] for i in indice["arquivos"]], [10, 3])
        self.assertEqual(indice["total_postes"], 13)
        self.assertEqual(indice["total_municipios"], 1)
        self.assertEqual(fora, [])

    def test_versao_nova_substitui_e_preserva_campos(self):
        anterior = {"versao": 2, "arquivos": [{
            "municipio": "2800308", "nome": "Aracaju", "extra": 1,
            "arquivo": "SE/2800308/nova.geojson.gz", "postes": 99}]}
        indice, fora = montar_indice("SE", [
            arquivo("2800308", "velha", "46", 3, "2026-01-01"),
            arquivo("2800308", "nova", "46", 4, "2026-12-01"),
        ], anterior, {})
        self.assertEqual(fora, ["SE/2800308/velha.geojson.gz"])
        self.assertEqual(indice["total_postes"], 4)
        item = indice["arquivos"][0]
        self.assertEqual((item["extra"], item["nome"], item["postes"]),
                         (1, "Aracaju", 4))

    def test_sem_dist_nunca_descarta(self):
        _, fora = montar_indice("SE", [
            arquivo("2800308", "a", None, 1),
            arquivo("2800308", "b", None, 1),
        ], None, {})
        self.assertEqual(fora, [])

    def test_origens_somadas(self):
        def origem(gdb, n):
            return {"uf": "SE", "sem_municipio_valido": 1, "geodatabases": [
                {"geodatabase": gdb, "registros_gdb": n}]}
        junta = juntar_origens("SE", origem("a.gdb", 10),
                               [origem("a.gdb", 12), origem("b.gdb", 5)])
        self.assertEqual(junta["total_registros_gdb"], 17)
        self.assertEqual(junta["sem_municipio_valido"], 2)


if __name__ == "__main__":
    unittest.main()


class Apagar(unittest.TestCase):
    def test_so_apaga_se_novo_nao_for_bem_menor(self):
        from indice_postes_uf import apagaveis
        a = [arquivo("1", "v1", "46", 100, "2026-01-01"),
             arquivo("1", "v2", "46", 90, "2026-12-01"),
             arquivo("2", "v1", "46", 100, "2026-01-01"),
             arquivo("2", "v2", "46", 10, "2026-12-01")]
        velhos = ["SE/1/v1.geojson.gz", "SE/2/v1.geojson.gz"]
        self.assertEqual(apagaveis(a, velhos), ["SE/1/v1.geojson.gz"])
