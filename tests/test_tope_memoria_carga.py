"""La carga y la guarda de disco escriben con la memoria acotada; el servidor MCP (solo lectura) no cambia."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import duckdb  # noqa: E402

from mp_mcp import store, sync  # noqa: E402

LIMITE = "select current_setting('memory_limit')"


class TopeDeMemoria(unittest.TestCase):
    def test_carga_y_guarda_de_disco(self):
        with tempfile.TemporaryDirectory() as carpeta:
            cfg = SimpleNamespace(db_path=Path(carpeta) / "mp.duckdb", catalog_path=Path(carpeta) / "c.duckdb")
            escritor = store.Store(cfg)
            self.assertEqual(escritor.con.execute(LIMITE).fetchone()[0], "953.6 MiB")
            escritor.con.close()

            real, pedidos = duckdb.connect, []

            def espia(*args, **kwargs):
                if args:
                    pedidos.append(kwargs.get("config"))
                return real(*args, **kwargs)

            with mock.patch.object(sync.duckdb, "connect", espia), \
                    mock.patch.object(sync, "compactar", lambda *a, **k: {}):
                sync.guarda_disco(cfg.db_path, techo=0, log=lambda *_: None)
            self.assertEqual(pedidos, [store.TOPE_ESCRITURA])

            lector = store.Store(cfg, read_only=True)
            self.assertEqual(lector.con.execute(LIMITE).fetchone()[0],
                             real().execute(LIMITE).fetchone()[0])
            lector.con.close()


if __name__ == "__main__":
    unittest.main()
