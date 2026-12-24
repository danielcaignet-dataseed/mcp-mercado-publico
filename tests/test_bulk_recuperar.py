"""Comillas sin escapar, con la forma de lic-da/2026-3 y sin sus datos: se recupera sin tocar lo ya leido."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import duckdb  # noqa: E402

from mp_mcp import bulk  # noqa: E402

COLS = ["Codigo", "Link", "CodigoExterno", "CodigoOrganismo", "Codigoitem", "RutProveedor", "texto", "NombreProveedor",
        "MontoUnitarioOferta", "Cantidad Ofertada", "FechaEnvioOferta"]


def registro(n, texto, proveedor="p", rut=None):
    return (f'{n};"http://www.mercadopublico.cl/fichaLicitacion.html?idLicitacion={n}-1-LE26";'
            f'"{n}-1-LE26";"7";1;"{rut or f"r{n}"}";{texto};"{proveedor}{n}";100;2;"2026-03-01"\r\n')


class Recuperar(unittest.TestCase):
    def test_agrega_lo_que_falta_sin_tocar_lo_leido(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "a.csv"
            ruta.write_bytes((";".join(f'"{c}"' for c in COLS) + "\r\n"
                              + registro(1, '"ya leido"')
                              + registro(2, '"a"aaa aaaaa aa 999"')
                              + registro(3, '"aaaa "aaaaaaa";"de mas"')   # no calza en columnas: fuera
                              + registro(4, '"dos\r\nlineas y 2" de largo"')
                              + registro(1, '"la misma oferta"', rut="otro")).encode("utf-8"))
            con = duckdb.connect()
            con.execute("CREATE TABLE cruda AS SELECT " + ", ".join(
                f"'{v}' AS \"{c}\"" for c, v in zip(COLS, ["1", "x", "1-1-LE26", "7", "1", "r1", "como estaba",
                                                              "p1", "100", "2", "2026-03-01"])))
            self.assertEqual(bulk._recuperar_lic(con, ruta), 2)
            filas = con.execute('SELECT "Codigo", texto FROM cruda ORDER BY 1').fetchall()
            con.close()
        self.assertEqual(filas, [("1", "como estaba"), ("2", 'a"aaa aaaaa aa 999'),
                                 ("4", 'dos\r\nlineas y 2" de largo')])


if __name__ == "__main__":
    unittest.main()
