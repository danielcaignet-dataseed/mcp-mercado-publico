"""Un ZIP mensual se acepta por lo que trae, no por lo que pesa.

A comienzo de mes el archivo del mes en curso pesa pocos KB y es valido (medido 2027-01-02: oc-da/2027-1.zip, 7.311
bytes con 190 lineas; lic-da/2027-1.zip, 870 bytes con solo la cabecera).
"""
import contextlib
import csv
import io
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import httpx  # noqa: E402

from mp_mcp import bulk, sync  # noqa: E402
from mp_mcp.config import Config  # noqa: E402
from mp_mcp.store import Store  # noqa: E402

HOY = date.today()
EN_CURSO = (HOY.year, HOY.month)
CERRADO = (HOY.year, HOY.month - 1) if HOY.month > 1 else (HOY.year - 1, 12)
COLUMNAS = {
    "oc-da": bulk.COLS_OC + ["CodigoAbreviadoTipoOC"],
    "lic-da": list(dict.fromkeys(bulk.COLS_LIC + [
        "Nombre de la Oferta", "Correlativo", "Descripcion", "Rubro3", "Nombre producto genrico",
        "Descripcion linea Adquisicion", "Obras", "TomaRazon", "SubContratacion", "ExtensionPlazo",
        "VisibilidadMonto", "Estimacion", "Moneda Adquisicion", "Link"])),
}


def filas(contenedor: str, n: int) -> list[dict]:
    if contenedor == "oc-da":
        return [{"Codigo": f"100-{i}-SE27", "IDItem": str(i), "CodigoOrganismoPublico": "7"} for i in range(1, n + 1)]
    return [{"CodigoExterno": f"200-{i}-LE27", "Codigoitem": "1", "Correlativo": "1", "CodigoOrganismo": "7",
             "RutProveedor": "1-9"} for i in range(1, n + 1)]


def zip_de(contenedor: str, n: int) -> bytes:
    texto = io.StringIO()
    w = csv.DictWriter(texto, COLUMNAS[contenedor], delimiter=";", quoting=csv.QUOTE_ALL, restval="")
    w.writeheader()
    w.writerows(filas(contenedor, n))
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{contenedor}.csv", texto.getvalue().encode("cp1252"))
    return salida.getvalue()


class ZipPorContenido(unittest.TestCase):
    def setUp(self):
        self.carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.raiz = Path(self.carpeta.name)
        self.store = Store(Config(db_path=self.raiz / "mp.duckdb", catalog_path=self.raiz / "c.duckdb",
                                  data_dir=self.raiz, usar_agent_vault=False, _ticket=None))
        self.con = self.store.con

    def tearDown(self):
        self.store.close()
        self.carpeta.cleanup()

    def cargar(self, mes, lic: bytes, oc: bytes) -> dict:
        """sincronizar_bulk con la red reemplazada: cada fuente recibe los bytes dados."""
        @contextlib.contextmanager
        def flujo(_metodo, url, **_):
            cuerpo = lic if "/lic-da/" in url else oc
            yield mock.Mock(status_code=200, iter_bytes=lambda _: [cuerpo])

        with mock.patch.object(httpx, "stream", flujo), \
                mock.patch.object(httpx, "get", lambda *a, **k: mock.Mock(content=b"")), \
                mock.patch.object(bulk, "cargar_paridad", lambda *a: {}), \
                mock.patch.object(bulk, "cargar_excluidas", lambda *a: {}):
            return sync.sincronizar_bulk(self.con, self.raiz / "tmp", [mes], log=lambda *_: None)

    def codigos(self, tabla: str, columna: str = "codigo") -> list[str]:
        return sorted(c for (c,) in self.con.execute(f"SELECT {columna} FROM {tabla}").fetchall())

    def por_api(self):
        self.con.execute("INSERT INTO licitacion (codigo, _procedencia) VALUES ('999-1-LE27', 'api-live')")

    def test_parcial_con_filas_no_borra_la_api_ni_duplica_al_crecer(self):
        self.por_api()
        res = self.cargar(EN_CURSO, zip_de("lic-da", 3), zip_de("oc-da", 3))
        self.assertEqual(res["errores"], [])
        self.assertEqual(len(self.codigos("orden_compra")), 3)
        res = self.cargar(EN_CURSO, zip_de("lic-da", 5), zip_de("oc-da", 5))
        self.assertEqual(res["errores"], [])
        self.assertEqual(self.codigos("orden_compra"), [f"100-{i}-SE27" for i in range(1, 6)])
        self.assertEqual(len(self.codigos("orden_compra_item", "item_id")), 5)
        self.assertEqual(self.codigos("licitacion"), [f"200-{i}-LE27" for i in range(1, 6)] + ["999-1-LE27"])
        self.assertEqual(len(self.codigos("oferta", "oferta_id")), 5)

    def test_solo_cabecera_en_el_mes_en_curso_no_es_error_ni_borra(self):
        self.cargar(EN_CURSO, zip_de("lic-da", 2), zip_de("oc-da", 2))
        res = self.cargar(EN_CURSO, zip_de("lic-da", 0), zip_de("oc-da", 0))
        self.assertEqual(res["errores"], [])
        self.assertTrue(res["meses"]["%d-%d" % EN_CURSO]["oc-da"]["sin_datos"])
        self.assertEqual((len(self.codigos("orden_compra")), len(self.codigos("licitacion"))), (2, 2))

    def test_solo_cabecera_en_un_mes_cerrado_es_falla(self):
        res = self.cargar(CERRADO, zip_de("lic-da", 0), zip_de("oc-da", 0))
        self.assertEqual(len(res["errores"]), 2)
        self.assertIn("solo la cabecera", res["errores"][0])

    def test_html_es_falla(self):
        pagina = b"<!doctype html><title>ChileCompra</title>" + b" " * 200_000
        res = self.cargar(EN_CURSO, pagina, pagina)
        self.assertEqual(len(res["errores"]), 2)
        self.assertIn("no abren como ZIP", res["errores"][0])

    def test_zip_cortado_es_falla(self):
        cortado = zip_de("oc-da", 50)[:-40]
        res = self.cargar(EN_CURSO, cortado, cortado)
        self.assertEqual(len(res["errores"]), 2)
        self.assertIn("no abren como ZIP", res["errores"][0])
        self.assertEqual(self.codigos("orden_compra"), [])

    def test_un_archivo_mucho_mas_corto_no_reemplaza_el_mes(self):
        self.cargar(CERRADO, zip_de("lic-da", 10), zip_de("oc-da", 10))
        res = self.cargar(CERRADO, zip_de("lic-da", 2), zip_de("oc-da", 2))
        self.assertEqual(len(res["errores"]), 2)
        self.assertIn("no se reemplaza el mes", res["errores"][0])
        self.assertEqual((len(self.codigos("orden_compra")), len(self.codigos("licitacion"))), (10, 10))


if __name__ == "__main__":
    unittest.main()
