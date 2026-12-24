"""Una fila del archivo de licitaciones con las columnas corridas no se guarda, y queda contada.

La fila corrida copia la que hay en el almacén (2026-12-24): en la columna del código llegó el Link, en la del
organismo llegó el Estado y en la del nombre del organismo, su código.
"""
import contextlib
import csv
import io
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mp_mcp import bulk  # noqa: E402
from mp_mcp.config import Config  # noqa: E402
from mp_mcp.store import Store  # noqa: E402

COLUMNAS = bulk.COLS_LIC + ["Nombre de la Oferta"]
BUENA = {"CodigoExterno": "3413-4-LE26", "Nombre": "Materiales de construccion", "Estado": "Adjudicada",
         "CodigoOrganismo": "111870", "NombreOrganismo": "DIVISION LOGISTICA", "Codigoitem": "1", "Correlativo": "1"}
CORRIDA = {"CodigoExterno": "http://www.mercadopublico.cl/fichaLicitacion.html?idLicitacion=3413-4-",
           "Nombre": "3413-4-LE26", "Estado": "8", "CodigoOrganismo": "Adjudicada", "NombreOrganismo": "111870",
           "Codigoitem": "2", "Correlativo": "2"}
SIN_ORGANISMO = {**BUENA, "CodigoExterno": "5-5-LE26", "CodigoOrganismo": ""}


class FilasCorridas(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        raiz = Path(self.carpeta.name)
        self.store = Store(Config(db_path=raiz / "mp.duckdb", catalog_path=raiz / "c.duckdb", data_dir=raiz,
                                  usar_agent_vault=False, _ticket=None))
        self.ruta = raiz / "lic.csv"
        with open(self.ruta, "w", encoding="utf-8", newline="") as f:
            columnas = list(dict.fromkeys(COLUMNAS + ["Correlativo", "Descripcion", "Rubro3",
                                                      "Nombre producto genrico", "Descripcion linea Adquisicion",
                                                      "Descripcion", "Obras", "TomaRazon", "SubContratacion",
                                                      "ExtensionPlazo", "VisibilidadMonto", "Estimacion",
                                                      "Moneda Adquisicion", "Link"]))
            w = csv.DictWriter(f, columnas, delimiter=";", quoting=csv.QUOTE_ALL, restval="")
            w.writeheader()
            w.writerows([BUENA, CORRIDA, SIN_ORGANISMO])
            f.write('"a";"linea cortada"\r\n')

    def tearDown(self):
        self.store.close()
        self.carpeta.cleanup()

    def test_no_se_guarda_corrida_ni_se_pierde_en_silencio(self):
        log = io.StringIO()
        with contextlib.redirect_stdout(log):
            salida = bulk.cargar_lic(self.store.con, self.ruta, "2026-3")
        self.assertIn("lic-da 2026-3: 1 filas con las columnas corridas apartadas, 1 registros del archivo sin leer",
                      log.getvalue())
        codigos = sorted(c for (c,) in self.store.con.execute("SELECT codigo FROM licitacion").fetchall())
        self.assertEqual(codigos, ["3413-4-LE26", "5-5-LE26"])
        self.assertEqual(self.store.con.execute(
            "SELECT count(*) FROM licitacion_item WHERE codigo_licitacion LIKE 'http%'").fetchone()[0], 0)
        self.assertEqual((salida["filas_apartadas"], salida["filas_ilegibles"]), (1, 1))


if __name__ == "__main__":
    unittest.main()
