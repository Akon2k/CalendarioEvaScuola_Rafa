# -*- coding: utf-8 -*-
"""Resumen semanal: el sábado anterior lista las evaluaciones de esa semana.

Regla: toda evaluación de lunes a viernes se muestra también en el **sábado
anterior**, en un único evento con el detalle de la semana completa.

    Sáb 2026-10-10  →  "14, 15 y 16 oct · 3 evaluaciones"
                       Mié 14 oct
                       IDIOMA EXTRANJERO (ITALIANO)
                       Prof. VALENTINA ANDREA PÉREZ DÍAZ
                       Número 4
                       Sub-número 1
                       Canción
                       coef. 1

                       Jue 15 oct
                       ARTES VISUALES
                       …

Cada evaluación es **un ítem por línea** (fecha, asignatura, profesor,
número —y sub-número si es una sub-evaluación—, nombre y coeficiente, sólo
los que traiga el registro) y cada fecha se separa de la siguiente por una
**línea en blanco**, igual en el aviso y en la página del calendario.

Son los mismos campos de los diálogos del sitio («Detalle de evaluación» y
«Detalle de sub-evaluación»): allí la evaluación trae **Número** y la
sub-evaluación trae **Número** y **Sub-número**, el nombre va sin el
«E3:»/«SE2-2:» que trae la lista, y **no aparece la ponderación** — que la
fuente no enseña en el detalle.

Los resumenes usan las mismas columnas que las evaluaciones, así que los
exportadores no necesitan cambios. Su identidad es la **fecha del sábado**
(por eso un resumen se actualiza en su lugar si cambian las fechas de la
semana y no se duplica).
"""

from __future__ import annotations

import re
from datetime import date, timedelta

MESES_CORTOS = ["", "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago",
                "sep", "oct", "nov", "dic"]
DIAS_CORTOS = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]

TIPO_RESUMEN = "Resumen semanal"
ASIGNATURA_RESUMEN = "📚 Resumen de la semana"
ABREVIATURA_RESUMEN = "SEMANA"


def sabado_anterior(fecha: date) -> date:
    """Sábado de la semana (lun-vie) a la que pertenece esa fecha."""
    lunes = fecha - timedelta(days=fecha.weekday())
    return lunes - timedelta(days=2)


def _corta(fecha: date) -> str:
    return f"{fecha.day} {MESES_CORTOS[fecha.month]}"


def _etiqueta_fechas(fechas: list[date]) -> str:
    """«14, 15 y 16 oct» — con mes sólo si las fechas cruzan de mes."""
    mismo_mes = len({f.month for f in fechas}) == 1
    partes = [str(f.day) if mismo_mes else _corta(f) for f in fechas]
    if len(partes) == 1:
        texto = partes[0]
    else:
        texto = ", ".join(partes[:-1]) + " y " + partes[-1]
    return f"{texto} {MESES_CORTOS[fechas[0].month]}" if mismo_mes else texto


# El sitio trae «E3:» / «SE2-2:» delante del nombre en la lista, pero sus
# diálogos de detalle lo muestran solo: aquí se respeta ese formato.
PREFIJO = re.compile(r"^(?:E|SE)\d+(?:-\d+)?:\s*")


def nombre_solo(nombre) -> str:
    """Nombre de la prueba sin el «E3:» / «SE2-2:» que trae la lista."""
    return PREFIJO.sub("", str(nombre or "").strip()).strip()


def numeros(registro: dict) -> list[str]:
    """«Número» y, si es sub-evaluación, «Sub-número» (así los pide la fuente)."""
    numero = str(registro.get("NUMERO") or "").strip()
    if not numero:
        return []
    if "Sub" in str(registro.get("TIPO") or "") and "." in numero:
        base, _, sub = numero.partition(".")
        lineas = [f"Número {base}"]
        if sub.strip():
            lineas.append(f"Sub-número {sub.strip()}")
        return lineas
    return [f"Número {numero}"]


def campos_item(registro: dict, *, con_tipo: bool = False) -> list[str]:
    """Una evaluación en «un ítem, un salto», como la pinta la página.

    Mismo orden y mismas etiquetas que las tarjetas del detalle: **sin la
    ponderación** y **sin el «E3:»/«SE2-2:»** que trae la lista.

    Va como «Etiqueta: valor». ``con_tipo`` agrega «Tipo:», que la página no
    enseña y sirve para distinguir una sub-evaluación de su evaluación.
    """
    lineas = []
    for etiqueta, valor in (
            ("Fecha", registro.get("FECHA")),
            ("Día", registro.get("DIA")),
            ("Asignatura", registro.get("ASIGNATURA")),
            ("Profesor(a)", registro.get("PROFESOR"))):
        texto = str(valor or "").strip()
        if texto:
            lineas.append(f"{etiqueta}: {texto}")
    for fila in numeros(registro):          # «Número 2» y «Sub-número 2»
        etiqueta, _, valor = fila.partition(" ")
        lineas.append(f"{etiqueta}: {valor}")
    for etiqueta, valor in (
            ("Nombre", nombre_solo(registro.get("EVALUACION"))),
            ("Contenido", registro.get("CONTENIDO")),
            ("Coeficiente", registro.get("COEFICIENTE"))):
        texto = str(valor or "").strip()
        if texto:
            lineas.append(f"{etiqueta}: {texto}")
    if con_tipo:
        tipo = str(registro.get("TIPO") or "").strip()
        if tipo:
            lineas.append(f"Tipo: {tipo}")
    return lineas


def _fila(fecha: date, registro: dict) -> str:
    """Un item, un salto: cada dato del registro en su propia línea."""
    lineas = [f"{DIAS_CORTOS[fecha.weekday()]} {_corta(fecha)}"]
    asignatura = str(registro.get("ASIGNATURA") or "").strip()
    if asignatura:
        lineas.append(asignatura)
    evaluacion = nombre_solo(registro.get("EVALUACION"))
    if evaluacion:
        lineas.append(evaluacion)
    profesor = str(registro.get("PROFESOR") or "").strip()
    if profesor:
        lineas.append(f"Prof. {profesor}")
    lineas.extend(numeros(registro))
    coeficiente = str(registro.get("COEFICIENTE") or "").strip()
    if coeficiente:
        lineas.append(f"coef. {coeficiente}")
    return "\n".join(lineas)


def resumenes_semanales(registros: list[dict]) -> list[dict]:
    """Un registro-resumen por sábado que tenga evaluaciones de lunes a viernes."""
    grupos: dict[date, list[tuple[date, dict]]] = {}

    for registro in registros:
        if registro.get("TIPO") == TIPO_RESUMEN:
            continue
        iso = str(registro.get("FECHA") or "")
        if len(iso) != 10:
            continue
        try:
            fecha = date.fromisoformat(iso)
        except ValueError:
            continue
        if fecha.weekday() > 4:            # sólo lunes a viernes
            continue
        grupos.setdefault(sabado_anterior(fecha), []).append((fecha, registro))

    resumenes: list[dict] = []
    for sabado in sorted(grupos):
        filas = sorted(
            grupos[sabado],
            key=lambda par: (par[0], str(par[1].get("ASIGNATURA") or ""),
                             str(par[1].get("NUMERO") or "")),
        )
        fechas = sorted({fecha for fecha, _ in filas})
        plural = "evaluación" if len(filas) == 1 else "evaluaciones"
        resumenes.append({
            "FECHA": sabado.isoformat(),
            "DIA": "Sábado",
            "ASIGNATURA": ASIGNATURA_RESUMEN,
            "ABREVIATURA": ABREVIATURA_RESUMEN,
            "EVALUACION": f"{_etiqueta_fechas(fechas)} · {len(filas)} {plural}",
            "CONTENIDO": "\n\n".join(_fila(fecha, reg) for fecha, reg in filas),
            "PROFESOR": "",
            "NUMERO": "",
            "COEFICIENTE": "",
            "PONDERACION": "",
            "TIPO": TIPO_RESUMEN,
        })
    return resumenes
