"""Al guardar desde OCDS se copia el codigo de organismo de la misma unidad, solo sin dudas; la API manda despues."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mp_mcp import ocds  # noqa: E402
from mp_mcp.cli import _upsert_licitacion  # noqa: E402
from mp_mcp.store import Store  # noqa: E402


def detalle(codigo, nombre="MUNICIPALIDAD X", org=None, comuna=None):
    return {"CodigoExterno": codigo, "Nombre": "Algo", "Estado": "Publicada",
            "Comprador": {"CodigoOrganismo": org, "NombreOrganismo": nombre, "ComunaUnidad": comuna},
            "Items": {"Listado": [{"Correlativo": 1, "NombreProducto": "cosa"}]}}


class OrganismoDeOcds(unittest.TestCase):
    def setUp(self):
        carpeta = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(carpeta.cleanup)
        self.s = Store(SimpleNamespace(db_path=Path(carpeta.name) / "mp.duckdb",
                                       catalog_path=Path(carpeta.name) / "c.duckdb"))
        self.addCleanup(self.s.close)

    def real(self, codigo, org, nombre="Municipalidad X", comuna="Recoleta"):
        _upsert_licitacion(self.s, detalle(codigo, nombre, org, comuna))

    def fila(self, codigo, tabla="licitacion", clave="codigo"):
        return self.s.con.execute(f"SELECT organismo_codigo, comuna_comprador, _procedencia FROM {tabla} "
                                  f"WHERE {clave} = ?", [codigo]).fetchone()

    def test_unidad_con_un_solo_organismo_copia_codigo_y_comuna(self):
        self.real("5-1-LE26", "70")
        self.real("5-2-LE26", "70")
        self.assertEqual(ocds._guardar(self.s, detalle("5-9-LE26")), "organismo_copiado")
        self.assertEqual(self.fila("5-9-LE26"), ("70", "Recoleta", ocds.PROCEDENCIA))
        self.assertEqual(self.s.con.execute("SELECT organismo_codigo FROM licitacion_item "
                                            "WHERE codigo_licitacion = '5-9-LE26'").fetchone(), ("70",))

    def test_comunas_distintas_no_se_adivina_la_comuna(self):
        self.real("5-1-LE26", "70")
        self.real("5-2-LE26", "70", comuna="Otra")
        ocds._guardar(self.s, detalle("5-9-LE26"))
        self.assertEqual(self.fila("5-9-LE26")[:2], ("70", None))

    def test_unidad_ambigua_nombre_distinto_o_desconocida_quedan_vacias(self):
        self.real("5-1-LE26", "70")
        self.real("5-2-LE26", "71")
        self.real("6-1-LE26", "80", nombre="Otro organismo")
        self.real("55-1-LE26", "90")  # otra unidad que empieza igual
        for codigo in ("5-9-LE26", "6-9-LE26", "7-9-LE26"):
            self.assertEqual(ocds._guardar(self.s, detalle(codigo)), "sin_organismo")
            self.assertEqual(self.fila(codigo)[:2], (None, None))

    def test_no_se_copia_de_otra_copia_y_el_detalle_real_manda(self):
        self.real("5-1-LE26", "70")
        ocds._guardar(self.s, detalle("5-8-LE26"))
        self.s.con.execute("DELETE FROM licitacion WHERE codigo = '5-1-LE26'")
        self.assertEqual(ocds._guardar(self.s, detalle("5-9-LE26")), "sin_organismo")
        _upsert_licitacion(self.s, detalle("5-8-LE26", org="99", comuna="Nueva"))
        self.assertEqual(self.fila("5-8-LE26"), ("99", "Nueva", "api-live"))


if __name__ == "__main__":
    unittest.main()
