"""mp_comprador_perfil cuenta proveedores por RUT, no por nombre: dos personas homónimas son dos proveedores y una
empresa escrita de dos formas es uno (RQ-C07-001 de Publica; medido 2026-12-24 sobre 10 organismos)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import duckdb  # noqa: E402

from mp_mcp import analisis  # noqa: E402


class Almacen:
    def __init__(self):
        self.con = duckdb.connect()
        self.con.execute("create table orden_compra (codigo varchar, organismo_codigo varchar, organismo_nombre varchar, "
                         "rut_proveedor varchar, nombre_proveedor varchar, total_clp double, fecha_envio date, "
                         "excluida_por_fuente boolean)")
        self.con.execute("create table oferta (organismo_codigo varchar, organismo_nombre varchar)")  # la lee el resolver
        filas = [("1", "11.111.111-1", "JUAN PEREZ", 100.0, "2026-10-01"),
                 ("2", "12.222.222-2", "JUAN PEREZ", 200.0, "2026-10-02"),
                 ("3", "76.000.000-0", "ACME SPA", 300.0, "2026-10-03"),
                 ("4", "76.000.000-0", "Acme Limitada", 400.0, "2026-10-04")]
        for codigo, rut, nombre, total, fecha in filas:
            self.con.execute("insert into orden_compra values (?, '7', 'MUNICIPALIDAD X', ?, ?, ?, ?, false)",
                             [codigo, rut, nombre, total, fecha])
        # otra unidad con el mismo nombre, y una orden sin monto en pesos
        self.con.execute("insert into orden_compra values ('5', '8', 'MUNICIPALIDAD X', '13.333.333-3', 'OTRO', 900, "
                         "'2026-10-04', false), ('6', '7', 'MUNICIPALIDAD X', '14.444.444-4', 'SIN MONTO', null, "
                         "'2026-10-04', false)")

    def rows(self, sql, params=None):
        cur = self.con.execute(sql, params or [])
        return [d[0] for d in cur.description], cur.fetchall()

    def one(self, sql, params=None):
        return self.con.execute(sql, params or []).fetchone()

    def as_of(self):
        return "2026-10-04"


class ProveedoresPorRut(unittest.TestCase):
    def test_homonimos_son_dos_y_dos_nombres_de_un_rut_son_uno(self):
        r = analisis.mp_comprador_perfil(Almacen(), "7")
        self.assertEqual(r["resumen"]["proveedores_distintos"], 3)
        self.assertEqual([(f["proveedor"], f["ordenes"], f["monto_clp"]) for f in r["data"]],
                         [("Acme Limitada", 2, 700.0), ("JUAN PEREZ", 1, 200.0), ("JUAN PEREZ", 1, 100.0)])


class Periodo(unittest.TestCase):
    def almacen(self):
        a = Almacen()
        a.con.execute("insert into orden_compra values ('0', '7', 'MUNICIPALIDAD X', '15.555.555-5', 'ANTIGUO', 50, "
                      "'2025-01-01', false)")
        return a

    def test_sin_periodo_suma_todo_el_almacen_como_antes(self):
        r = analisis.mp_comprador_perfil(self.almacen(), "7")
        self.assertEqual((r["resumen"]["ordenes"], r["resumen"]["proveedores_distintos"], r["resumen"]["desde"]),
                         (6, 4, "2025-01-01"))
        self.assertEqual(r["resumen"]["periodo"], {"desde": None, "hasta": None})

    def test_con_periodo_solo_cuenta_lo_de_adentro_con_los_bordes(self):
        r = analisis.mp_comprador_perfil(self.almacen(), "7", desde="2026-10-02", hasta="2026-10-03")
        self.assertEqual((r["resumen"]["ordenes"], r["resumen"]["proveedores_distintos"]), (2, 2))
        self.assertEqual([f["monto_clp"] for f in r["data"]], [300.0, 200.0])
        self.assertEqual(r["resumen"]["periodo"], {"desde": "2026-10-02", "hasta": "2026-10-03"})

    def test_un_periodo_sin_ordenes_lo_dice_y_una_fecha_mala_falla(self):
        r = analisis.mp_comprador_perfil(self.almacen(), "7", desde="2027-01-01")
        self.assertIn("no tiene ordenes entre 2027-01-01", r["nota"])
        with self.assertRaises(ValueError):
            analisis.mp_comprador_perfil(self.almacen(), "7", desde="ayer")


if __name__ == "__main__":
    unittest.main()
