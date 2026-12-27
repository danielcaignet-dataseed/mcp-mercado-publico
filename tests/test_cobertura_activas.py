"""Lo que ChileCompra lista y no quedo guardado se cuenta: un dia cortado se ve, uno con todo cargado da cero."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mp_mcp import sync  # noqa: E402
from mp_mcp.store import Store  # noqa: E402


class CoberturaDeAbiertas(unittest.TestCase):
    def test_cuenta_lo_que_falta_y_lo_deja_escrito(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta:
            s = Store(SimpleNamespace(db_path=Path(carpeta) / "mp.duckdb", catalog_path=Path(carpeta) / "c.duckdb"))
            s.con.execute("INSERT INTO licitacion (codigo) SELECT i || '-1-LE26' FROM range(100) t(i)")
            listado = [f"{i}-1-LE26" for i in range(150)]  # la fuente lista 150 y la carga quedo en 100
            self.assertEqual(sync.medir_cobertura(s, s.con, listado, log=lambda *_: None), 50)
            self.assertEqual(sync.medir_cobertura(s, s.con, listado[:100], log=lambda *_: None), 0)
            filas = s.con.execute("SELECT detalle, filas FROM ingesta_log WHERE fuente = 'cobertura-activas' "
                                  "ORDER BY ts").fetchall()
            s.close()
        self.assertEqual(filas, [("150", 50), ("100", 0)])


if __name__ == "__main__":
    unittest.main()
