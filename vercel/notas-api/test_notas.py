# -*- coding: utf-8 -*-
"""Pruebas sin red de la API de notas (respuestas de EduFácil simuladas)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path.insert(0, str(RAIZ))

from api import notas as mod  # noqa: E402


HTML_CALIF = """<html><script>
var periodos = [{"codigo":2066,"codigo_nombre":1,"nombre":"PRIMER SEMESTRE","fecha_inicio":"04-03-2026","fecha_termino":"18-06-2026","seleccionado":false},{"codigo":2067,"codigo_nombre":2,"nombre":"SEGUNDO SEMESTRE","fecha_inicio":"06-07-2026","fecha_termino":"04-12-2026","seleccionado":true}];
function obtenerNotasPeriodo() { $.post('obtenerNotasPeriodo.php', { rut: '11111111-1', curso: 37578, periodo: selectorPeriodosCalificaciones.val(), calificaciones_sub_asignaturas: 1 }); }
</script></html>"""


def datos_periodo(periodo: int) -> dict:
    return {
        "error": False,
        "mensaje": "",
        "asignaturas": [
            {
                "codigo": "2", "nombre": "MATEMÁTICA", "orden": "2",
                "notas": [
                    {"numero": 1, "nota": "6.4", "es_roja": False},
                    {"numero": 2, "nota": "4.9", "es_roja": "t"},
                    {"numero": 0, "nota": "-", "es_roja": False},
                ],
                "promedio_periodo": "5.7" if periodo == 2067 else "6.0",
                "promedio_curso_periodo": "5.5", "promedio_final": "5.8",
                "promedio_curso_final": "5.6", "examen_periodo": "-",
                "examen_final": "-", "campo_interno": "no debe salir",
            },
            {
                "codigo": "1", "nombre": "LENGUAJE Y COMUNICACIÓN", "orden": "1",
                "notas": [{"numero": 1, "nota": "7.0", "es_roja": False}],
                "promedio_periodo": "7.0", "promedio_curso_periodo": "6.5",
                "promedio_final": "7.0", "promedio_curso_final": "6.6",
                "examen_periodo": "-", "examen_final": "-",
            },
        ],
        "situacion_final": {
            "promedio_alumno_periodo": "6.9", "promedio_curso_periodo": "6.8",
            "promedio_alumno_final": "6.9", "promedio_curso_final": "6.8",
            "observacion": "", "interno": "no debe salir",
        },
    }


class Respuesta:
    def __init__(self, url: str, cuerpo: str):
        self._url = url
        self._cuerpo = cuerpo

    def geturl(self) -> str:
        return self._url

    def read(self) -> bytes:
        return self._cuerpo.encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ClienteFalso:
    def __init__(self):
        self.llamadas = []

    def pedir(self, url, datos=None, extras=None):
        self.llamadas.append((url, datos))
        if url.endswith("calificacionesestudiante2.php"):
            return Respuesta(url, HTML_CALIF)
        if url.endswith("obtenerNotasPeriodo.php"):
            assert datos["rut"] == "11111111-1"
            assert datos["curso"] == "37578"
            assert datos["calificaciones_sub_asignaturas"] == "1"
            return Respuesta(url, json.dumps(datos_periodo(int(datos["periodo"]))))
        raise AssertionError("URL inesperada: " + url)


def probar_utilidades():
    assert mod.variantes_rut("12.345.678-9") == ["12.345.678-9", "123456789", "12345678-9"]
    assert mod.variantes_rut("12345678-K") == ["12345678-K", "12345678K", "12.345.678-K"]
    assert "12345678-K" in mod.variantes_rut("12345678-k")
    assert mod.mensaje_info("https://edufacil.cl/login.php?info=Credenciales+incorrectas") == "Credenciales incorrectas"
    assert mod.mensaje_info("https://edufacil.cl/login.php?x=1") == ""
    periodos, rut, curso = mod.extraer_periodos(HTML_CALIF)
    assert rut == "11111111-1" and curso == "37578"
    assert [p["codigo"] for p in periodos] == [2066, 2067]
    print("  ok  utilidades: variantes de RUT, mensajes y periodos")


def probar_obtener_notas():
    cliente = ClienteFalso()
    original = mod.iniciar_sesion
    mod.iniciar_sesion = lambda rut, password: cliente
    try:
        r = mod.obtener_notas("12.345.678-9", "secreta")
    finally:
        mod.iniciar_sesion = original
    assert r["ok"] is True
    assert [p["codigo"] for p in r["periodos"]] == [2066, 2067]
    assert r["notas"][1]["nombre"] == "SEGUNDO SEMESTRE"
    assert [a["nombre"] for a in r["notas"][1]["asignaturas"]] == ["LENGUAJE Y COMUNICACIÓN", "MATEMÁTICA"]
    mat = r["notas"][1]["asignaturas"][1]
    assert [n["numero"] for n in mat["notas"]] == [1, 2]
    assert mat["notas"][1]["roja"] is True
    assert mat["promedio_periodo"] == "5.7"
    assert "campo_interno" not in mat
    assert "interno" not in r["notas"][1]["situacion"]
    assert r["notas"][1]["situacion"]["promedio_alumno_final"] == "6.9"
    assert "11111111-1" not in json.dumps(r)
    assert len(cliente.llamadas) == 3
    print("  ok  obtener_notas: periodos, orden, notas rojas y limpieza de campos")


def probar_errores():
    class ClienteError(ClienteFalso):
        def pedir(self, url, datos=None, extras=None):
            if url.endswith("calificacionesestudiante2.php"):
                return Respuesta(url, HTML_CALIF)
            return Respuesta(url, json.dumps({"error": True, "mensaje": "Periodo cerrado"}))

    original = mod.iniciar_sesion
    mod.iniciar_sesion = lambda rut, password: ClienteError()
    try:
        try:
            mod.obtener_notas("12.345.678-9", "secreta")
            raise AssertionError("debía fallar")
        except RuntimeError as exc:
            assert "Periodo cerrado" in str(exc)
        try:
            mod.obtener_notas("", "secreta")
            raise AssertionError("debía fallar")
        except ValueError:
            pass
    finally:
        mod.iniciar_sesion = original
    print("  ok  errores: periodo con error y datos faltantes")


def probar_handler_cors():
    class Headers(dict):
        def get(self, k, default=""):
            return super().get(k, default)

    h = object.__new__(mod.handler)
    h.headers = Headers({})
    assert h._permitido() == (True, "")
    h.headers = Headers({"Origin": "https://calendarioscuolar.kamus.site"})
    permitido, origen = h._permitido()
    assert permitido is True and origen == "https://calendarioscuolar.kamus.site"
    assert h._cabeceras(origen)["Access-Control-Allow-Origin"] == origen
    assert h._cabeceras(origen)["Cache-Control"] == "no-store"
    h.headers = Headers({"Origin": "https://otro.example"})
    assert h._permitido()[0] is False
    print("  ok  handler: CORS permitido, rechazo de otros orígenes y no-store")


if __name__ == "__main__":
    probar_utilidades()
    probar_obtener_notas()
    probar_errores()
    probar_handler_cors()
    print("TODO OK: API de notas (sin red)")
