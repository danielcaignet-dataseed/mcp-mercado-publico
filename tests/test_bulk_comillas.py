"""La fuente trae comillas sin escapar dentro de campos citados: la forma es la de lic-da/2026-3, sin sus datos."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from mp_mcp import bulk  # noqa: E402

CRUDO = ('"id";"texto";"n";"otro"\r\n'
         '"1";"a"aaa aaaaa aa 999";9;"x"\r\n'
         '"2";"aaaaaaaa aaaaaaaaaa "aaaaaaaaaaaaaa";;""\r\n'
         '"3";"dos\r\nlineas; con ""comillas"" bien puestas y 2""";9;"x"\r\n'
         '"4";"ambiguo "; aqui adentro";9;"x"\r\n'
         '"5";"despues del ambiguo";9;"x"\r\n')


class ComillasSinEscapar(unittest.TestCase):
    def test_se_recupera_sin_adivinar(self):
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "a.csv"
            ruta.write_bytes(CRUDO.encode("utf-8"))
            self.assertEqual(bulk._reescribir(ruta), 1)  # el ambiguo queda fuera, y solo el
            with open(ruta, encoding="utf-8", newline="") as f:
                filas = list(csv.reader(f, delimiter=";"))
        self.assertEqual(filas[1:], [
            ["1", 'a"aaa aaaaa aa 999', "9", "x"],
            ["2", 'aaaaaaaa aaaaaaaaaa "aaaaaaaaaaaaaa', "", ""],
            ["3", 'dos\r\nlineas; con "comillas" bien puestas y 2"', "9", "x"],
            ["5", "despues del ambiguo", "9", "x"],
        ])


if __name__ == "__main__":
    unittest.main()
