"""Lo publicado en el mes que no esta en "activas" (las R) se pide igual, una sola vez y con tope."""
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mp_mcp import ocds, sync  # noqa: E402
from mp_mcp.store import Store  # noqa: E402


class Respuesta:
    def __init__(self, cuerpo):
        self.cuerpo = cuerpo

    def raise_for_status(self):
        if self.cuerpo is None:
            raise RuntimeError("HTTP 500")

    def json(self):
        return self.cuerpo


def pagina(total, codigos):
    return {"pagination": {"total": total}, "data": [{"ocid": "ocds-70d2nz-" + c} for c in codigos]}


class Api:
    """activas solo trae una LE; el detalle de la R dos no existe en la API."""
    pedidos = []

    def __init__(self, *a):
        pass

    def licitaciones_por_estado(self, *a, **k):
        return {"Listado": [{"CodigoExterno": "1-1-LE26", "CodigoEstado": 5}]}

    def licitacion(self, codigo, **k):
        Api.pedidos.append(codigo)
        if codigo == "3-1-R126":
            return {"Listado": []}
        return {"Listado": [{"CodigoExterno": codigo, "Nombre": codigo, "Estado": "Publicada"}]}

    def close(self):
        pass


class Censo(unittest.TestCase):
    def test_pagina_entera_y_un_mes_caido_no_deja_medio_mes(self):
        respuestas = [pagina(1001, ["1-1-LE26"]), pagina(1001, ["2-1-R126"]), pagina(2000, ["9-9-LE26"]), None]
        http = SimpleNamespace(get=lambda url: Respuesta(respuestas.pop(0)))
        self.assertEqual(ocds.censo([(2026, 12), (2026, 11)], log=lambda *_: None, http=http),
                         ["1-1-LE26", "2-1-R126"])

    def test_la_readjudicacion_no_se_cuenta_como_otra(self):
        with mock.patch.object(sync.ocds, "censo", lambda meses, log=None: ["1-1-LE26", "1-1-R126"] if meses else []), \
                mock.patch.dict(sync.os.environ, {}, clear=True):
            self.assertEqual(sync.censar(date(2026, 12, 20)), (["1-1-LE26"], []))

    def test_el_relleno_esta_apagado_salvo_que_se_pida(self):
        with mock.patch.object(sync.ocds, "censo", lambda meses, log=None: [f"{a}-{m}" for a, m in meses]), \
                mock.patch.dict(sync.os.environ, {}, clear=True):
            self.assertEqual(sync.censar(date(2026, 12, 20)), (["2026-12"], []))
            self.assertEqual(sync.censar(date(2027, 1, 3))[0], ["2027-1", "2026-12"])
            sync.os.environ["MP_RELLENO_DESDE"] = "2026-10"
            self.assertEqual(sync.censar(date(2026, 12, 20))[1], ["2026-11", "2026-10"])

    def test_pide_lo_que_activas_no_trae_con_tope_y_sin_detalle_va_a_ocds(self):
        Api.pedidos = []
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as carpeta, \
                mock.patch.object(sync, "ClienteAPI", Api), \
                mock.patch.object(sync, "Cuota", lambda s: SimpleNamespace(usados_24h=lambda: 0)), \
                mock.patch.object(sync.Config, "from_env", lambda: None), \
                mock.patch.object(sync, "TOPE_CENSO", 2), \
                mock.patch.object(sync.random, "sample", lambda x, n: x[:n]):
            s = Store(SimpleNamespace(db_path=Path(carpeta) / "mp.duckdb", catalog_path=Path(carpeta) / "c.duckdb"))
            out = sync.refrescar_api(s, s.con, log=lambda *_: None,
                                     censo=["1-1-LE26", "2-1-R126", "3-1-R126", "4-1-R126"])
            guardadas = sorted(c for (c,) in s.con.execute("SELECT codigo FROM licitacion").fetchall())
            s.close()
        self.assertEqual(Api.pedidos, ["1-1-LE26", "2-1-R126", "3-1-R126"])  # la cuarta queda para la proxima
        self.assertEqual(guardadas, ["1-1-LE26", "2-1-R126"])
        self.assertEqual((out["del_censo"], list(out["con_500"])), (3, ["3-1-R126"]))


if __name__ == "__main__":
    unittest.main()
