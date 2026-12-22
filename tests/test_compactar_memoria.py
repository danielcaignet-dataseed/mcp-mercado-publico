"""La compactación corre con la memoria acotada: comparte el contenedor con el servidor MCP."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import duckdb  # noqa: E402

from mp_mcp import sync  # noqa: E402


class CompactarConMemoriaAcotada(unittest.TestCase):
    def test_tope_de_memoria_y_datos_intactos(self):
        real = duckdb.connect
        topes = []

        def espia(*args, **kwargs):
            con = real(*args, **kwargs)
            topes.append(con.execute("select current_setting('memory_limit')").fetchone()[0])
            return con

        with tempfile.TemporaryDirectory() as carpeta:
            db = Path(carpeta) / "mp.duckdb"
            con = real(str(db))
            con.execute("create table t as select range as i from range(1000)")
            con.close()
            with mock.patch.object(sync.duckdb, "connect", espia):
                sync.compactar(db, log=lambda *_: None)
            con = real(str(db), read_only=True)
            filas = con.execute("select count(*) from t").fetchone()[0]
            con.close()

        # "1000MB" se lee como "953.6 MiB". El omisión de DuckDB depende de la máquina (80 % de la RAM), por eso
        # se exige la franja y no solo un máximo.
        valor, unidad = topes[0].split()
        mib = float(valor) * {"MiB": 1, "GiB": 1024}[unidad]
        self.assertTrue(900 <= mib <= 954, topes[0])
        self.assertEqual(filas, 1000)


if __name__ == "__main__":
    unittest.main()
