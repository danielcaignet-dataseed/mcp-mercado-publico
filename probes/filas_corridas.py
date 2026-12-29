"""Diagnóstico de las filas que entran con las columnas corridas: baja un mes del bulk de licitaciones, lo lee como el
cargador, muestra las líneas originales de 3 filas corridas y cuenta cuántas líneas se pierden. Borra lo bajado.

    python probes/filas_corridas.py 2026 3

En un contenedor desechable (descarga lic-da/AAAA-M.zip de ChileCompra, unos 17 MB; el CSV ocupa mucho más):
    docker run --rm --memory 1g -v $PWD:/w:ro -e PYTHONPATH=/w/src --entrypoint python mp-mcp:0.5.4 \
        /w/probes/filas_corridas.py 2026 3
"""
import csv
import sys
import tempfile
from pathlib import Path

import duckdb

from mp_mcp import bulk

CODIGO = "[0-9A-Za-z]+-[0-9A-Za-z]+-[0-9A-Za-z]+"
LEER = ("read_csv(?, delim=';', header=true, quote='\"', all_varchar=true, ignore_errors=true, strict_mode=false,"
        " sample_size=-1{})")


def contar(con, ruta, extra):
    con.execute("drop table if exists cruda")
    con.execute("create table cruda as select * from " + LEER.format(extra), [str(ruta)])
    filas = con.execute("select count(*) from cruda").fetchone()[0]
    corridas = con.execute('select count(*) from cruda where "CodigoExterno" is not null and not '
                           'regexp_full_match("CodigoExterno", ?)', [CODIGO]).fetchone()[0]
    return filas, corridas


def main(anio, mes):
    with tempfile.TemporaryDirectory() as carpeta:  # se borra al salir, también si algo falla
        zp, ruta = Path(carpeta) / "lic.zip", Path(carpeta) / "lic.csv"
        print("zip", bulk.descargar(bulk.url_mes(bulk.CONTENEDOR_LIC, anio, mes), zp), "bytes")
        bulk.transcodificar(zp, ruta)
        zp.unlink()
        with open(ruta, encoding="utf-8", newline="") as f:
            fisicas = sum(1 for _ in f)
        csv.field_size_limit(10**8)
        with open(ruta, encoding="utf-8", newline="") as f:
            registros = sum(1 for _ in csv.reader(f, delimiter=";", quotechar='"')) - 1
        print(f"csv {ruta.stat().st_size} bytes, {fisicas} lineas fisicas, {registros} registros segun el modulo csv")
        con = duckdb.connect(str(Path(carpeta) / "d.duckdb"))
        print("duckdb", duckdb.__version__)
        for nombre, extra in (("como el cargador", ""), ("sin paralelo", ", parallel=false")):
            filas, corridas = contar(con, ruta, extra)
            print(f"{nombre}: filas={filas} corridas={corridas} sin leer={registros - filas}")
        contar(con, ruta, "")
        malas = con.execute('select "CodigoExterno", "Nombre" from cruda where "CodigoExterno" is not null and not '
                            'regexp_full_match("CodigoExterno", ?) limit 3', [CODIGO]).fetchall()
        for codigo, nombre in malas:
            # La aguja es el valor corrido: se busca en el archivo original y se muestran esa línea y la anterior.
            aguja = max((codigo or "", nombre or ""), key=len).strip()[:40]
            print(f"\n== fila leida: codigo={codigo!r} nombre={(nombre or '')[:60]!r} (se busca {aguja!r})")
            anterior = ""
            with open(ruta, encoding="utf-8", newline="") as f:
                for n, linea in enumerate(f, 1):
                    if aguja in linea:
                        print(f"linea {n - 1}: {anterior[-300:]!r}\nlinea {n}: {linea[:600]!r}")
                        break
                    anterior = linea
        con.close()


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
