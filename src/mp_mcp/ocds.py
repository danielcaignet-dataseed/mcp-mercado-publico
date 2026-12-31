"""Respaldo OCDS para las licitaciones cuyo detalle normal responde HTTP 500.

Sin ticket ni cuota. Lo que OCDS no trae queda NULL: no se infiere.

[MEDIDO 2026-12-22, 30 licitaciones en ambas fuentes] Iguales 30/30: nombre, descripción, estado, región,
publicación, tipo, número de ítems y cantidades; monto: falta en OCDS sólo cuando tampoco lo da la API.
No trae comuna ni código de organismo (el suyo es el de la unidad). El cierre es el ORIGINAL: difirió en 7/30
por aplazamientos, y el listado normal de activas coincidió 30/30; por eso manda el del listado.
"""

from __future__ import annotations

import time

import httpx

URL = "https://api.mercadopublico.cl/APISOCDS/OCDS/record/"
PROCEDENCIA = "ocds-record"
TOPE_PEDIDOS = 300          # por corrida
TOPE_SEGUNDOS = 240         # por corrida
TOPE_FALLOS_SEGUIDOS = 5    # OCDS caído: se deja de insistir


CENSO = "https://api.mercadopublico.cl/APISOCDS/OCDS/listaOCDSAgnoMes/{}/{}/{}/1000"


def censo(meses: list[tuple[int, int]], log=print, http=None) -> list[str]:
    """Todos los codigos publicados en esos meses (desiertas, revocadas y readjudicaciones tambien). Publico, sin ticket
    ni cuota. Si un mes no responde entero, se omite y se dice: la ingesta sigue."""
    cli = http or httpx.Client(timeout=60.0, headers={"User-Agent": "Mozilla/5.0"})
    codigos: list[str] = []
    try:
        for a, m in meses:
            del_mes, desde, total = [], 0, 1
            try:
                while desde < total:
                    r = cli.get(CENSO.format(a, m, desde))
                    r.raise_for_status()
                    cuerpo = r.json()
                    total, desde = cuerpo["pagination"]["total"], desde + 1000
                    del_mes += [x["ocid"].split("-", 2)[2] for x in cuerpo.get("data") or []]
                codigos += del_mes
            except Exception as exc:                          # noqa: BLE001
                log("  censo %d-%02d: no se pudo leer: %s" % (a, m, str(exc)[:120]))
    finally:
        if http is None:
            cli.close()
    return codigos


def _a_detalle(cr: dict, cierre: str | None) -> dict:
    """compiledRelease -> la forma del detalle de la API, para reusar su upsert."""
    t = cr["tender"]
    unidad = next((p for p in cr.get("parties") or [] if "procuringEntity" in (p.get("roles") or [])), {})
    items = []
    for n, it in enumerate(t.get("items") or [], 1):
        categoria, sep, producto = (it.get("description") or "").rpartition(" / ")
        rubro = str((it.get("classification") or {}).get("id") or "")
        items.append({
            "Correlativo": n,
            "CodigoProducto": rubro if len(rubro) == 8 else None,   # a veces llegan 9 dígitos
            "Categoria": categoria if sep else None,
            "NombreProducto": producto or None,
            "UnidadMedida": (it.get("unit") or {}).get("name"),
            "Cantidad": it.get("quantity"),
        })
    modalidad = t.get("procurementMethodDetails") or ""
    valor = t.get("value") or {}
    return {
        "CodigoExterno": t["id"],
        "Nombre": t.get("title"),
        "Descripcion": t.get("description"),
        "Estado": (t.get("statusDetails") or "").partition("-")[2] or None,
        "Tipo": modalidad.rsplit("(", 1)[1].rstrip(") ") if "(" in modalidad else None,
        "Moneda": valor.get("currency"),
        "MontoEstimado": valor.get("amount"),
        "Comprador": {
            "NombreOrganismo": ((cr.get("buyer") or {}).get("name") or "").split("|")[0].strip() or None,
            "RegionUnidad": (unidad.get("address") or {}).get("region"),
        },
        "Fechas": {
            "FechaPublicacion": (t.get("tenderPeriod") or {}).get("startDate"),
            "FechaCierre": cierre or (t.get("tenderPeriod") or {}).get("endDate"),
            "FechaAdjudicacion": (t.get("awardPeriod") or {}).get("endDate"),
        },
        "Items": {"Listado": items},
    }


def _completar_comprador(store, det: dict) -> str:
    """OCDS no trae el codigo del organismo. Se copia de las licitaciones de la misma unidad (primer tramo del codigo)
    que vinieron de ChileCompra, solo si todas apuntan al mismo y el nombre coincide; la comuna, solo si es una.
    Con cualquier duda queda vacio. Devuelve la cuenta que corresponde sumar."""
    comprador = det["Comprador"]
    filas = store.con.execute(
        "SELECT organismo_codigo, lower(trim(organismo_nombre)), comuna_comprador FROM licitacion "
        "WHERE codigo LIKE ? AND organismo_codigo IS NOT NULL AND _procedencia <> ?",
        [det["CodigoExterno"].split("-")[0] + "-%", PROCEDENCIA]).fetchall()
    codigos = {f[0] for f in filas}
    if len(codigos) != 1 or (comprador.get("NombreOrganismo") or "").strip().lower() not in {f[1] for f in filas}:
        return "sin_organismo"
    comprador["CodigoOrganismo"] = codigos.pop()
    comunas = {f[2] for f in filas}
    if len(comunas) == 1:
        comprador["ComunaUnidad"] = comunas.pop()
    return "organismo_copiado"


def _guardar(store, det: dict) -> str:
    from .cli import _upsert_licitacion

    cuenta = _completar_comprador(store, det)
    _upsert_licitacion(store, det)
    for tabla, clave in (("licitacion", "codigo"), ("licitacion_item", "codigo_licitacion")):
        store.con.execute(f"UPDATE {tabla} SET _procedencia = ? WHERE {clave} = ?",
                          [PROCEDENCIA, det["CodigoExterno"]])
    return cuenta


def respaldar(store, pendientes: dict, log=print, http=None) -> dict:
    """`pendientes`: {codigo: cierre según el listado normal, o None}.

    `cubiertas` son las que no faltan en el almacén por estar en OCDS. Una fila que ya vino de la API
    no se pisa con OCDS. Nada de aquí puede tumbar la ingesta.
    """
    out = {"pendientes": len(pendientes), "pedidas": 0, "escritas": 0, "cubiertas": set(), "cortado": None,
           "organismo_copiado": 0, "sin_organismo": 0}
    if not pendientes:
        return out
    cli = http or httpx.Client(timeout=10.0, headers={"User-Agent": "Mozilla/5.0"})
    inicio, seguidos = time.monotonic(), 0
    try:
        for codigo, cierre in pendientes.items():
            previa = store.con.execute(
                "SELECT _procedencia, CAST(fecha_cierre AS VARCHAR) FROM licitacion WHERE codigo = ?",
                [codigo]).fetchone()
            if previa and previa[0] != PROCEDENCIA:
                continue
            if previa:
                out["cubiertas"].add(codigo)
            if out["pedidas"] >= TOPE_PEDIDOS or time.monotonic() - inicio > TOPE_SEGUNDOS:
                out["cortado"] = "tope de pedidos o de tiempo"
                break
            if seguidos >= TOPE_FALLOS_SEGUIDOS:
                out["cortado"] = "OCDS no responde"
                break
            out["pedidas"] += 1
            try:
                r = cli.get(URL + codigo)
                r.raise_for_status()
                registros = r.json().get("records") or []
                seguidos = 0
                cr = registros[0]["compiledRelease"] if registros else {}
                if (cr.get("tender") or {}).get("id") != codigo:
                    continue
                out[_guardar(store, _a_detalle(cr, cierre or (previa and previa[1])))] += 1
                out["escritas"] += 1
                out["cubiertas"].add(codigo)
            except Exception as exc:                          # noqa: BLE001
                seguidos += 1
                log("  ocds %s: %s" % (codigo, str(exc)[:120]))
    finally:
        if http is None:
            cli.close()
    return out
