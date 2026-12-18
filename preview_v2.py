# -*- coding: utf-8 -*-
"""Genera las vistas previas locales (no toca producción).

Lee los JSON de ``salida/`` y escribe en dos carpetas:

* ``salida/calendario_evaluaciones.html`` — con nube ficticia: es el que
  usan las pruebas (ninguna petición sale).
* ``vista_v2/calendario_evaluaciones.html`` — con la nube real en modo
  lectura, para comparar la interfaz completa.

Uso:  python preview_v2.py
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from edufacil.ediciones import ConfigNube
from edufacil.informacion_local import CHILE
from edufacil.noticias_liston import aplicar_noticias_y_liston
from edufacil.pagina import a_html
from edufacil.semana import resumenes_semanales

RAIZ = Path(__file__).resolve().parent
SALIDA = RAIZ / "salida"
VISTA = RAIZ / "vista_v2"

NUBE_FALSA = {"url": "https://ejemplo.supabase.co",
              "key": "sb_publishable_prueba"}
# Sólo para que test_pagina.mjs vea el campo; no sirve para enviar avisos.
VAPID_DE_PRUEBA = "BDeS_prueba000000000000000000000000000000000000000000000000000000000000000000000000000000"


def _leer(nombre: str):
    with open(SALIDA / nombre, encoding="utf-8") as fh:
        return json.load(fh)


def generar(registros: list[dict], datos: dict, noticias: dict,
            carpeta: Path, nube: dict | None,
            vapid: str | None = None) -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    with open(carpeta / "informacion_local.json", "w", encoding="utf-8") as fh:
        json.dump(datos, fh, ensure_ascii=False)
    cfg = ConfigNube(nube["url"], nube["key"]) if nube else None
    ruta = a_html(registros, carpeta / "calendario_evaluaciones.html",
                  nube=cfg, avisos_clave=vapid)
    html = ruta.read_text(encoding="utf-8")
    ruta.write_text(aplicar_noticias_y_liston(html, datos, noticias),
                    encoding="utf-8")
    return ruta


def main() -> int:
    calendario = _leer("calendario_evaluaciones.json")
    eventos = calendario["registros"]
    registros = eventos + resumenes_semanales(eventos)
    datos = _leer("informacion_local.json")
    noticias = _leer("noticias_scuola.json")

    pruebas = generar(registros, datos, noticias, SALIDA, NUBE_FALSA,
                      vapid=VAPID_DE_PRUEBA)
    vista = generar(registros, datos, noticias, VISTA, noticias.get("nube"))

    print(f"pruebas : {pruebas}")
    print(f"vista   : {vista}")
    print(f"registros: {len(registros)} ({len(eventos)} + "
          f"{len(registros) - len(eventos)} resúmenes)  ·  "
          f"{datetime.now(CHILE):%d/%m/%Y %H:%M}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
