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
    def __init__(self, url: str, cuerpo: str, headers: dict | None = None):
        self._url = url
        self._cuerpo = cuerpo
        self.headers = headers or {}

    def geturl(self) -> str:
        return self._url

    def read(self) -> bytes:
        if isinstance(self._cuerpo, bytes):
            return self._cuerpo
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


HTML_INFORMES = """<html><head><title>Informes</title></head><body>
<select id="selector-informe-certificado">
<option value="NULL">SELECCIONE UN INFORME O CERTIFICADO</option>
<option value="1">INFORME DE CALIFICACIONES</option>
<option value="2">INFORME DE PERSONALIDAD</option>
<option value="3">CERTIFICADO DE ESTUDIOS</option>
<option value="4">CERTIFICADO DE ALUMNO REGULAR</option>
<option value="5">CERTIFICADO DE ASISTENCIA</option>
<option value="6">CERTIFICADO DE MATRÍCULA</option>
<option value="7">CERTIFICADO DE TRASLADO</option>
</select>
<script>
var periodos = [{"codigo":"2066","nombre":"PRIMER SEMESTRE","fecha_inicio":"04-03-2026","fecha_termino":"05-07-2026","actual":"f"},{"codigo":"2067","nombre":"SEGUNDO SEMESTRE","fecha_inicio":"06-07-2026","fecha_termino":"18-12-2026","actual":"t"}];
var informesPersonalidad = [{"uuid":"uuid-1","nombre":"1ELE 2026","tipo_informe":"2","rbd":"17660","anio":"2026","codigo_curso":"37578"}];
function f() {
  case '1': 'codigocurso=37578' + '&alumnos=--26801022K' + '&fecha=18-12-2026' + '&anioInformeMasivo=2026';
  case '2': 'value="26801022K"';
}
</script></body></html>"""


class ClienteInformesFalso:
    def __init__(self, resultado=b"%PDF-1.4 prueba", html_extra=""):
        self.llamadas = []
        self.resultado = resultado
        self.html_extra = html_extra

    def pedir(self, url, datos=None, extras=None):
        self.llamadas.append((url, datos))
        if url == mod.URL_INFORMES:
            return Respuesta(url, HTML_INFORMES, {"Content-Type": "text/html"})
        if "imprimirEstudiantesSeleccionados2.php" in url:
            assert "codigocurso=37578" in url and "periodo=2067" in url
            return Respuesta(url, self.resultado, {"Content-Type": "application/pdf"})
        if "generarInformePdf.php" in url:
            assert datos["informes[0][uuid]"] == "uuid-1"
            assert datos["alumnos_seleccionados[0][rut]"] == "26801022K"
            assert datos["periodos[]"] == "2067"
            return Respuesta(url, self.resultado, {"Content-Type": "application/pdf"})
        if "certificadoestudios.php" in url:
            return Respuesta(url, self.html_extra, {"Content-Type": "text/html; charset=UTF-8"})
        raise AssertionError("URL inesperada: " + url)


def probar_informes():
    cliente = ClienteInformesFalso(html_extra="<html><head><title>Certificado</title></head><body>ok</body></html>")
    original = mod.iniciar_sesion
    mod.iniciar_sesion = lambda rut, password: cliente
    try:
        opciones = mod.obtener_opciones_informes("12.345.678-9", "secreta")
        assert [o["valor"] for o in opciones["opciones"]] == ["NULL", "1", "2", "3", "4", "5", "6", "7"]
        assert opciones["opciones"][1]["texto"] == "INFORME DE CALIFICACIONES"
        assert opciones["periodos"][1] == {"codigo": "2067", "nombre": "SEGUNDO SEMESTRE", "seleccionado": True}
        assert opciones["informes_personalidad"][0]["tipo_informe"] == "2"

        pdf = mod.obtener_documento_informe("12.345.678-9", "secreta", "1", periodo="2067")
        assert pdf["ok"] is True and pdf["mime"] == "application/pdf"
        assert pdf["nombre"] == "Informe de calificaciones.pdf"
        import base64
        assert base64.b64decode(pdf["archivo"]) == b"%PDF-1.4 prueba"

        pers = mod.obtener_documento_informe(
            "12.345.678-9", "secreta", "2", periodo="2067", informe_uuid="uuid-1"
        )
        assert pers["nombre"] == "Informe de personalidad.pdf"

        html_doc = mod.obtener_documento_informe("12.345.678-9", "secreta", "3")
        assert html_doc["mime"] == "text/html; charset=utf-8"
        assert html_doc["nombre"] == "Certificado de estudios.html"
        documento = base64.b64decode(html_doc["archivo"]).decode("utf-8")
        assert '<base href="https://edufacil.cl/colegios/libroClase/certificados/">' in documento

        for args, mensaje in (
            (dict(tipo="9"), "certificado"),
            (dict(tipo="1", periodo="9999"), "periodo"),
            (dict(tipo="7", fecha_retiro="fecha mala", colegio="Colegio"), "fecha de retiro"),
            (dict(tipo="7", fecha_retiro="2026-12-18", colegio=""), "colegio de destino"),
        ):
            try:
                mod.obtener_documento_informe("12.345.678-9", "secreta", **args)
                raise AssertionError("debía fallar: " + str(args))
            except ValueError as exc:
                assert mensaje in str(exc)
    finally:
        mod.iniciar_sesion = original
    print("  ok  informes y certificados: opciones, descarga PDF/HTML y validaciones")


if __name__ == "__main__":
    probar_utilidades()
    probar_obtener_notas()
    probar_errores()
    probar_handler_cors()
    probar_informes()
    print("TODO OK: API de notas e informes (sin red)")
