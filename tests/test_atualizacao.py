import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from planejar_atualizacao import classificar  # noqa: E402
from organizar_por_uf import organizar  # noqa: E402


def m(cod, item, base="2026-01-01"):
    return {"codigo": cod, "arcgis_item": item, "base": base}


class Planejar(unittest.TestCase):
    def test_classifica(self):
        registro = {"1": {"arcgis_item": "a"}, "2": {"arcgis_item": "b"}}
        novas, em_dia, sem = classificar(
            [m("1", "a"), m("2", "x"), m("3", "c")], registro, False)
        self.assertEqual([n["codigo"] for n in novas], ["2"])
        self.assertEqual([e["codigo"] for e in em_dia], ["1"])
        self.assertEqual([s["codigo"] for s in sem], ["3"])

    def test_explicito_processa_sem_registro(self):
        novas, _, sem = classificar([m("3", "c")], {}, True)
        self.assertEqual(len(novas), 1)
        self.assertEqual(sem, [])


class Organizar(unittest.TestCase):
    def test_divide_por_uf_e_ajusta_total(self):
        with tempfile.TemporaryDirectory() as t:
            def gz(caminho, n):
                caminho.parent.mkdir(parents=True, exist_ok=True)
                with gzip.open(caminho, "wt") as f:
                    json.dump({"features": [{}] * n}, f)
            gz(Path(t, "s/SP/3550308/a.geojson.gz"), 5)
            gz(Path(t, "s/SP/4100103/a.geojson.gz"), 2)  # município do PR
            Path(t, "s/SP/origem_gdb.json").write_text(json.dumps({
                "uf": "SP", "total_registros_gdb": 8, "sem_municipio_valido": 1,
                "geodatabases": [{"geodatabase": "a.gdb", "registros_gdb": 8}]}))
            r = organizar(Path(t, "s"), "SP", Path(t, "d"))
            self.assertEqual(r, {"SP": 1, "PR": 1})
            info = json.loads(Path(t, "d/SP/origem_gdb.json").read_text())
            self.assertEqual(info["total_registros_gdb"], 6)
            self.assertTrue(Path(t, "d/PR/4100103/a.geojson.gz").exists())


if __name__ == "__main__":
    unittest.main()
