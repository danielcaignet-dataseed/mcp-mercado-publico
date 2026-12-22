"""Respaldo OCDS: entra sólo lo que dio 500, con su origen, sin inventar, y la API gana cuando responde."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx  # noqa: E402

from mp_mcp import ocds, sync  # noqa: E402
from mp_mcp.cli import _upsert_licitacion  # noqa: E402
from mp_mcp.config import Config  # noqa: E402
from mp_mcp.store import Store  # noqa: E402


def release(codigo):
    return {
        "buyer": {"name": "MUNICIPALIDAD X | UNIDAD", "id": "CL-MP-99"},
        "parties": [{"roles": ["procuringEntity"], "address": {"region": "Región del Ñuble"}}],
        "tender": {
            "id": codigo, "title": "Limpieza de fosas", "statusDetails": "5-Publicada",
            "procurementMethodDetails": "Licitación Pública (LE)",
            "tenderPeriod": {"startDate": "2026-12-22T09:00:00Z", "endDate": "2027-01-05T15:00:00Z"},
            "items": [{"description": "Servicios / Limpieza / Fosas", "quantity": "2.0",
                       "unit": {"name": "Global"}, "classification": {"id": "81141807"}}],
        },
    }


def responder(peticion):
    codigo = peticion.url.path.rsplit("/", 1)[1]
    if codigo == "1-1-LE26":
        return httpx.Response(200, json={"records": [{"compiledRelease": release(codigo)}]})
    if codigo == "3-3-LE26":
        return httpx.Response(200, json={"records": []})
    return httpx.Response(503)


class RespaldoOcds(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory()
        raiz = Path(self.carpeta.name)
        self.store = Store(Config(db_path=raiz / "mp.duckdb", catalog_path=raiz / "c.duckdb",
                                  data_dir=raiz, usar_agent_vault=False, _ticket=None))
        self.http = httpx.Client(transport=httpx.MockTransport(responder))

    def tearDown(self):
        self.http.close()
        self.store.close()
        self.carpeta.cleanup()

    def fila(self, codigo):
        return self.store.con.execute(
            "SELECT _procedencia, CAST(fecha_cierre AS VARCHAR), organismo_nombre, organismo_codigo, "
            "monto_estimado, comuna_comprador, tipo, estado FROM licitacion WHERE codigo = ?",
            [codigo]).fetchall()

    def test_escribe_con_origen_y_deja_vacio_lo_que_ocds_no_trae(self):
        out = ocds.respaldar(self.store, {"1-1-LE26": "2027-01-09T15:00:00", "2-2-LE26": None, "3-3-LE26": None},
                             log=lambda *_: None, http=self.http)
        self.assertEqual(out["cubiertas"], {"1-1-LE26"})
        self.assertEqual(self.fila("1-1-LE26"), [(
            "ocds-record", "2027-01-09", "MUNICIPALIDAD X", None, None, None, "LE", "Publicada")])
        self.assertEqual(self.store.con.execute(
            "SELECT unspsc_commodity, categoria_texto, nombre_producto, cantidad, _procedencia "
            "FROM licitacion_item").fetchall(),
            [("81141807", "Servicios / Limpieza", "Fosas", 2.0, "ocds-record")])

    def test_la_api_gana_sin_duplicar_y_no_se_pisa(self):
        ocds.respaldar(self.store, {"1-1-LE26": None}, log=lambda *_: None, http=self.http)
        _upsert_licitacion(self.store, {"CodigoExterno": "1-1-LE26", "Nombre": "de la API", "Estado": "Publicada"})
        out = ocds.respaldar(self.store, {"1-1-LE26": None}, log=lambda *_: None, http=self.http)
        self.assertEqual(out["pedidas"], 0)
        self.assertEqual(out["cubiertas"], set())
        self.assertEqual([f[0] for f in self.fila("1-1-LE26")], ["api-live"])

    def test_ocds_caido_corta_y_los_errores_siguen(self):
        pendientes = {f"9-{n}-LE26": None for n in range(20)}
        out = ocds.respaldar(self.store, pendientes, log=lambda *_: None, http=self.http)
        self.assertEqual((out["pedidas"], out["cubiertas"]), (ocds.TOPE_FALLOS_SEGUIDOS, set()))

    def test_solo_las_que_tampoco_estan_en_ocds_quedan_como_omision(self):
        informe = {"api": {"errores": ["1-1-LE26: HTTP 500", "3-3-LE26: HTTP 500"],
                           "con_500": {"1-1-LE26": None, "3-3-LE26": None}}}
        original = ocds.httpx.Client
        ocds.httpx.Client = lambda **_: original(transport=httpx.MockTransport(responder))
        try:
            sync.respaldar_con_ocds(self.store, informe, log=lambda *_: None)
        finally:
            ocds.httpx.Client = original
        self.assertEqual(informe["api"], {"errores": ["3-3-LE26: HTTP 500"]})


if __name__ == "__main__":
    unittest.main()
