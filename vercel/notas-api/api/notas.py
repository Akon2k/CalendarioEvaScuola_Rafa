"""API de notas de EduFácil para el Calendario Escolar.

- Recibe { rut, pass } por POST, inicia sesión en EduFácil, consulta las notas
  del alumno y devuelve el JSON limpio.
- No guarda credenciales, cookies ni notas: todo vive en memoria durante la
  petición.
- No registra credenciales en los logs.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler

BASE = "https://edufacil.cl"
URL_LOGIN = BASE + "/login.php"
URL_CONTROL = BASE + "/control3.php"
URL_CALIFICACIONES = BASE + "/estudiantes/calificacionesestudiante2.php"
URL_NOTAS = BASE + "/estudiantes/obtenerNotasPeriodo.php"
AGENTE = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/154.0.0.0 Safari/537.36"
)
CABECERAS = {
    "User-Agent": AGENTE,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-ES,es;q=0.9",
}


class ErrorCredenciales(Exception):
    pass


def variantes_rut(rut):
    original = str(rut or "").strip()
    limpio = re.sub(r"[^0-9kK]", "", original)
    salidas = []

    def agregar(valor):
        if valor and valor not in salidas:
            salidas.append(valor)

    agregar(original)
    agregar(limpio)
    if len(limpio) >= 2:
        cuerpo, dv = limpio[:-1], limpio[-1].upper()
        agregar(f"{cuerpo}-{dv}")
        con_puntos = re.sub(r"(?<=\d)(?=(\d{3})+$)", ".", cuerpo)
        agregar(f"{con_puntos}-{dv}")
    return salidas


def mensaje_info(url):
    consulta = urllib.parse.urlsplit(str(url or "")).query
    for clave, valor in urllib.parse.parse_qsl(consulta):
        if clave == "info" and valor:
            return valor.replace("\ufffd", "").strip()
    return ""


class Cliente:
    def __init__(self, timeout=20):
        self.timeout = timeout
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def pedir(self, url, datos=None, extras=None):
        cabeceras = dict(CABECERAS)
        if extras:
            cabeceras.update(extras)
        cuerpo = None
        if datos is not None:
            cuerpo = urllib.parse.urlencode(datos).encode("utf-8")
            cabeceras["Content-Type"] = "application/x-www-form-urlencoded;charset=UTF-8"
        peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras)
        return self.opener.open(peticion, timeout=self.timeout)


def iniciar_sesion(rut, password):
    visto = ""
    for variante in variantes_rut(rut):
        cliente = Cliente()
        try:
            with cliente.pedir(URL_LOGIN) as r:
                r.read()
            with cliente.pedir(
                URL_CONTROL,
                {
                    "rut_usuario": variante,
                    "pass": password,
                    "no_cerrar_sesion": "yes",
                },
            ) as r:
                final = r.geturl()
                r.read()
        except urllib.error.HTTPError as exc:
            final = exc.geturl()
            if "info=" in final:
                visto = mensaje_info(final)
                continue
            raise
        except urllib.error.URLError as exc:
            raise RuntimeError(f"No se pudo conectar con EduFácil: {exc.reason}") from exc

        if "info=" in final:
            visto = mensaje_info(final) or "credenciales rechazadas"
            continue
        if "aplicacion" in final.lower() and "login" not in final.lower():
            return cliente
        visto = "la sesión no quedó iniciada"
    raise ErrorCredenciales(
        f"No se pudo iniciar sesión en EduFácil: {visto or 'revisa el RUT y la contraseña'}"
    )


def extraer_periodos(html):
    mp = re.search(r"var\s+periodos\s*=\s*(\[[\s\S]*?\])\s*;", html)
    if not mp:
        raise RuntimeError("EduFácil no entregó la lista de periodos")
    try:
        periodos = json.loads(mp.group(1))
    except ValueError as exc:
        raise RuntimeError("Periodos de EduFácil ilegibles") from exc
    mr = re.search(r"rut:\s*'([^']+)'\s*,\s*curso:\s*(\d+)", html) or re.search(
        r'rut:\s*"([^"]+)"\s*,\s*curso:\s*(\d+)', html
    )
    if not mr or not isinstance(periodos, list) or not periodos:
        raise RuntimeError("EduFácil cambió el formato de la página de notas")
    return periodos, mr.group(1), mr.group(2)


def texto(valor):
    if valor is None:
        return ""
    return str(valor).strip()


def limpiar_asignatura(asignatura):
    notas = []
    for nota in asignatura.get("notas") or []:
        try:
            numero = int(nota.get("numero") or 0)
        except (TypeError, ValueError):
            numero = 0
        if numero > 0:
            notas.append(
                {
                    "numero": numero,
                    "nota": texto(nota.get("nota")),
                    "roja": nota.get("es_roja") is True
                    or nota.get("es_roja") == "t",
                }
            )
    notas.sort(key=lambda n: n["numero"])
    try:
        orden = int(asignatura.get("orden") or 0)
    except (TypeError, ValueError):
        orden = 0
    return {
        "nombre": texto(asignatura.get("nombre")),
        "orden": orden,
        "notas": notas,
        "promedio_periodo": texto(asignatura.get("promedio_periodo")),
        "promedio_curso_periodo": texto(asignatura.get("promedio_curso_periodo")),
        "promedio_final": texto(asignatura.get("promedio_final")),
        "promedio_curso_final": texto(asignatura.get("promedio_curso_final")),
        "examen_periodo": texto(asignatura.get("examen_periodo")),
        "examen_final": texto(asignatura.get("examen_final")),
    }


def limpiar_situacion(situacion):
    if not isinstance(situacion, dict):
        return None
    return {
        "promedio_alumno_periodo": texto(situacion.get("promedio_alumno_periodo")),
        "promedio_curso_periodo": texto(situacion.get("promedio_curso_periodo")),
        "promedio_alumno_final": texto(situacion.get("promedio_alumno_final")),
        "promedio_curso_final": texto(situacion.get("promedio_curso_final")),
        "observacion": texto(situacion.get("observacion")),
    }


def obtener_notas(rut, password):
    if not rut or not password:
        raise ValueError("Faltan el RUT y la contraseña")
    cliente = iniciar_sesion(rut, password)

    try:
        with cliente.pedir(URL_CALIFICACIONES) as r:
            final = r.geturl()
            html = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"EduFácil respondió {exc.code} al pedir las notas") from exc
    if "login.php" in final.lower():
        raise ErrorCredenciales("La sesión expiró")
    periodos, rut_alumno, curso = extraer_periodos(html)

    salida = {
        "ok": True,
        "periodos": [
            {
                "codigo": p.get("codigo"),
                "nombre": texto(p.get("nombre")),
                "desde": texto(p.get("fecha_inicio")),
                "hasta": texto(p.get("fecha_termino")),
                "seleccionado": p.get("seleccionado") is True,
            }
            for p in periodos
        ],
        "notas": [],
    }

    for p in periodos:
        try:
            with cliente.pedir(
                URL_NOTAS,
                {
                    "rut": rut_alumno,
                    "curso": str(curso),
                    "periodo": str(p.get("codigo")),
                    "calificaciones_sub_asignaturas": "1",
                },
                {
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                    "X-Requested-With": "XMLHttpRequest",
                    "Referer": URL_CALIFICACIONES,
                },
            ) as r:
                datos = json.loads(r.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"EduFácil respondió {exc.code} al pedir un periodo") from exc
        except ValueError as exc:
            raise RuntimeError("Respuesta de notas ilegible") from exc
        if not isinstance(datos, dict) or datos.get("error"):
            mensaje = texto(datos.get("mensaje")) if isinstance(datos, dict) else ""
            raise RuntimeError(mensaje or "EduFácil informó un error al pedir las notas")
        asignaturas = [
            limpiar_asignatura(a)
            for a in (datos.get("asignaturas") or [])
            if isinstance(a, dict)
        ]
        asignaturas.sort(key=lambda a: (a["orden"], a["nombre"]))
        salida["notas"].append(
            {
                "codigo": p.get("codigo"),
                "nombre": texto(p.get("nombre")),
                "desde": texto(p.get("fecha_inicio")),
                "hasta": texto(p.get("fecha_termino")),
                "asignaturas": asignaturas,
                "situacion": limpiar_situacion(datos.get("situacion_final")),
            }
        )
    return salida


ORIGENES = [
    re.compile(r"^https://calendarioscuolar\.kamus\.site$"),
    re.compile(r"^https://vercel-notas-test\.vercel\.app$"),
    re.compile(r"^http://(127\.0\.0\.1|localhost)(:\d+)?$"),
]


class handler(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):
        # No registrar rutas ni cuerpos; solo el código de respuesta.
        pass

    def _permitido(self):
        origen = self.headers.get("Origin") or ""
        return not origen or any(rx.match(origen) for rx in ORIGENES), origen

    def _cabeceras(self, origen):
        cabeceras = {
            "Cache-Control": "no-store",
            "Vary": "Origin",
        }
        if origen:
            cabeceras.update(
                {
                    "Access-Control-Allow-Origin": origen,
                    "Access-Control-Allow-Methods": "POST, OPTIONS",
                    "Access-Control-Allow-Headers": "Content-Type",
                    "Access-Control-Max-Age": "600",
                }
            )
        return cabeceras

    def _json(self, estado, objeto, origen=""):
        cuerpo = json.dumps(objeto, ensure_ascii=False).encode("utf-8")
        self.send_response(estado)
        cabeceras = self._cabeceras(origen)
        for clave, valor in cabeceras.items():
            self.send_header(clave, valor)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_OPTIONS(self):
        permitido, origen = self._permitido()
        if not permitido:
            self._json(403, {"ok": False, "error": "Origen no permitido"})
            return
        self.send_response(204)
        for clave, valor in self._cabeceras(origen).items():
            self.send_header(clave, valor)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        ruta = (self.path or "/").split("?", 1)[0]
        if ruta in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "https://calendarioscuolar.kamus.site/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        permitido, origen = self._permitido()
        if not permitido:
            self._json(403, {"ok": False, "error": "Origen no permitido"})
            return
        self._json(200, {"ok": True, "servicio": "notas"}, origen)

    def do_POST(self):
        permitido, origen = self._permitido()
        # En producción sólo se atiende a los orígenes del sitio (el navegador
        # siempre envía Origin en este POST JSON); así no queda como proxy
        # abierto a cualquier llamada directa sin cabecera.
        if not permitido or not origen:
            self._json(403, {"ok": False, "error": "Origen no permitido"})
            return
        try:
            largo = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            largo = 0
        if largo > 4096:
            self._json(413, {"ok": False, "error": "La solicitud es demasiado grande"}, origen)
            return
        try:
            crudo = self.rfile.read(largo) if largo else b"{}"
            datos = json.loads(crudo.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"ok": False, "error": "Solicitud inválida"}, origen)
            return
        rut = str((datos or {}).get("rut") or "").strip()
        clave = str((datos or {}).get("pass") or "")
        if not rut or not clave:
            self._json(
                400,
                {"ok": False, "error": "Escribe el RUT y la contraseña de EduFácil"},
                origen,
            )
            return
        if len(rut) > 40 or len(clave) > 200:
            self._json(400, {"ok": False, "error": "Los datos son demasiado largos"}, origen)
            return
        try:
            resultado = obtener_notas(rut, clave)
            self._json(200, resultado, origen)
        except ErrorCredenciales as exc:
            self._json(401, {"ok": False, "error": str(exc)[:200]}, origen)
        except Exception:
            self._json(
                502,
                {
                    "ok": False,
                    "error": "No se pudieron leer las notas ahora. Revisa los datos e inténtalo de nuevo.",
                },
                origen,
            )
