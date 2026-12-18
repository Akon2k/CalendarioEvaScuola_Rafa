"""API de notas e informes de EduFácil para el Calendario Escolar.

- POST /api/notas: inicia sesión y devuelve las notas del alumno.
- POST /api/informes: opciones (combobox de informes/certificados) y
  descarga de un informe o certificado.
- No guarda credenciales, cookies, notas ni documentos: todo vive en memoria
  durante la petición.
- No registra credenciales ni cuerpos en los logs.
"""
import base64
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from html import unescape as _unescape
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler

BASE = "https://edufacil.cl"
URL_LOGIN = BASE + "/login.php"
URL_CONTROL = BASE + "/control3.php"
URL_CALIFICACIONES = BASE + "/estudiantes/calificacionesestudiante2.php"
URL_NOTAS = BASE + "/estudiantes/obtenerNotasPeriodo.php"
URL_INFORMES = BASE + "/estudiantes/informes_certificados.php"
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


def _json_var(texto_html, variable, obligatorio=True):
    m = re.search(r"var\s+" + re.escape(variable) + r"\s*=\s*(\[[\s\S]*?\])\s*;", texto_html)
    if not m:
        if obligatorio:
            raise RuntimeError("EduFácil cambió el formato de informes y certificados")
        return []
    try:
        return json.loads(m.group(1))
    except ValueError as exc:
        raise RuntimeError("Datos de informes de EduFácil ilegibles") from exc


def _leer_informes(cliente):
    try:
        with cliente.pedir(URL_INFORMES) as r:
            final = r.geturl()
            texto_html = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"EduFácil respondió {exc.code} al pedir informes") from exc
    if "login.php" in final.lower():
        raise ErrorCredenciales("La sesión expiró")
    opciones = []
    m = re.search(
        r'<select[^>]*id=["\']selector-informe-certificado["\'][^>]*>([\s\S]*?)</select>',
        texto_html,
        re.I,
    )
    if m:
        for om in re.finditer(
            r'<option[^>]*value=["\']([^"\']*)["\'][^>]*>([\s\S]*?)</option>',
            m.group(1),
            re.I,
        ):
            valor = om.group(1).strip()
            etiqueta = re.sub(
                r"\s+", " ", _unescape(re.sub(r"<[^>]+>", " ", om.group(2)))
            ).strip()
            if valor or etiqueta:
                opciones.append({"valor": valor, "texto": etiqueta})
    if not opciones:
        raise RuntimeError("EduFácil no entregó los informes disponibles")
    periodos = _json_var(texto_html, "periodos")
    try:
        personales = _json_var(texto_html, "informesPersonalidad", obligatorio=False) or []
    except RuntimeError:
        personales = []
    return texto_html, opciones, periodos, personales


def _meta_informes(texto_html, periodos, personales):
    codcurso = re.search(r"codigocurso=(\d+)", texto_html)
    alumno = re.search(
        r"alumnos_seleccionados\[0\]\[rut\]'\s*value=['\"]([^'\"]+)['\"]", texto_html
    ) or re.search(r"alumnos=--([0-9Kk]+)", texto_html)
    fecha = re.search(r"fecha=(\d{2}-\d{2}-\d{4})", texto_html)
    anio = re.search(r"anioInformeMasivo=(\d{4})", texto_html)
    primero = personales[0] if personales and isinstance(personales[0], dict) else {}
    codigo_curso = codcurso.group(1) if codcurso else texto(primero.get("codigo_curso"))
    rut_alumno = alumno.group(1) if alumno else ""
    if not codigo_curso or not rut_alumno:
        raise RuntimeError("EduFácil no entregó los datos del alumno para los informes")
    rbd = texto(primero.get("rbd"))
    if not rbd:
        mrbd = re.search(r"rbd=(\d+)", texto_html)
        rbd = mrbd.group(1) if mrbd else ""
    return {
        "codcurso": codigo_curso,
        "rut": rut_alumno,
        "fecha": fecha.group(1) if fecha else datetime.now().strftime("%d-%m-%Y"),
        "anio": anio.group(1) if anio else (texto(primero.get("anio")) or str(datetime.now().year)),
        "rbd": rbd,
    }


def _buscar_periodo(periodos, codigo):
    for p in periodos:
        if isinstance(p, dict) and str(p.get("codigo")) == str(codigo):
            return p
    return None


def obtener_opciones_informes(rut, password):
    cliente = iniciar_sesion(rut, password)
    _, opciones, periodos, personales = _leer_informes(cliente)
    return {
        "ok": True,
        "opciones": opciones,
        "periodos": [
            {
                "codigo": texto(p.get("codigo")),
                "nombre": texto(p.get("nombre")),
                "seleccionado": str(p.get("actual", "")).lower() in ("t", "true", "1"),
            }
            for p in periodos
            if isinstance(p, dict)
        ],
        "informes_personalidad": [
            {
                "uuid": texto(p.get("uuid")),
                "nombre": texto(p.get("nombre")),
                "tipo_informe": texto(p.get("tipo_informe")),
            }
            for p in personales
            if isinstance(p, dict)
        ],
    }


def obtener_documento_informe(
    rut, password, tipo, periodo="", informe_uuid="", fecha_retiro="", colegio=""
):
    cliente = iniciar_sesion(rut, password)
    texto_html, opciones, periodos, personales = _leer_informes(cliente)
    meta = _meta_informes(texto_html, periodos, personales)
    valores = {o["valor"] for o in opciones}
    if not tipo or tipo not in valores or tipo == "NULL":
        raise ValueError("Elige un informe o certificado válido")

    cabeceras_pdf = {"Accept": "application/pdf,text/html;q=0.9,*/*;q=0.8", "Referer": URL_INFORMES}
    if tipo == "1":
        p = _buscar_periodo(periodos, periodo)
        if not p:
            raise ValueError("Elige un periodo válido")
        p_ini = texto(p.get("fecha_inicio"))
        p_fin = texto(p.get("fecha_termino"))
        if not p_ini or not p_fin:
            raise RuntimeError("El periodo elegido no tiene fechas")
        codigo_periodo = texto(p.get("codigo"))
        url = (
            BASE + "/colegios/libroClase/calificaciones/estudiantes/imprimirEstudiantesSeleccionados2.php?"
            f"codigocurso={meta['codcurso']}&periodo={codigo_periodo}&alumnos=--{meta['rut']}"
            f"&obsDesde={p_ini}&obsHasta={p_fin}&inaHasta={p_fin}&inaDesde={p_ini}"
            f"&cursosPeriodos[0][curso]={meta['codcurso']}&cursosPeriodos[0][periodo]={codigo_periodo}"
            f"&atrasosDesde={p_ini}&atrasosHasta={p_fin}&incluirSubFueraActa=true"
            "&mostrarRetirados=true&incluirLugares=false&cantidadLugares=0"
            f"&incluirLogoTimbre=1&informeConfigurable=1&anioInformeMasivo={meta['anio']}"
        )
        with cliente.pedir(url, extras=cabeceras_pdf) as r:
            contenido = r.read()
            mime_resp = r.headers.get("Content-Type", "")
    elif tipo == "2":
        elegido = next(
            (
                x
                for x in personales
                if isinstance(x, dict) and texto(x.get("uuid")) == informe_uuid
            ),
            None,
        )
        if not elegido:
            raise ValueError("Elige un informe de personalidad válido")
        formulario = {
            "informes[0][uuid]": informe_uuid,
            "informes[0][orden]": "0",
            "alumnos_seleccionados[0][orden]": "0",
            "alumnos_seleccionados[0][rut]": meta["rut"],
        }
        if texto(elegido.get("tipo_informe")) == "2":
            if not _buscar_periodo(periodos, periodo):
                raise ValueError("Elige un periodo válido")
            formulario["periodos[]"] = texto(periodo)
        with cliente.pedir(
            BASE + "/colegios/desarrolloPersonal2/generarInformePdf.php",
            formulario,
            extras=cabeceras_pdf,
        ) as r:
            contenido = r.read()
            mime_resp = r.headers.get("Content-Type", "")
    elif tipo in ("3", "4", "5", "6"):
        archivos = {
            "3": "certificadoestudios.php",
            "4": "certificadoAlumnoRegular.php",
            "5": "certificadoAsistencia.php",
            "6": "certificadoMatricula.php",
        }
        parametros = [
            ("codigocurso", meta["codcurso"]),
            ("alumnos", "--" + meta["rut"]),
            ("motivo", "Fines Pertinentes"),
            ("fecha", meta["fecha"]),
        ]
        if tipo == "3":
            parametros.append(("incluir_especialidad", "false"))
        parametros += [
            ("incluir_firma", "true"),
            ("incluir_timbre", "true"),
            ("firma_alumno", "false"),
        ]
        url = (
            BASE + "/colegios/libroClase/certificados/" + archivos[tipo] + "?"
            + urllib.parse.urlencode(parametros)
        )
        with cliente.pedir(url, extras=cabeceras_pdf) as r:
            contenido = r.read()
            mime_resp = r.headers.get("Content-Type", "")
    elif tipo == "7":
        fecha_norm = str(fecha_retiro or "").strip()
        try:
            if re.match(r"^\d{4}-\d{2}-\d{2}$", fecha_norm):
                fecha_norm = datetime.strptime(fecha_norm, "%Y-%m-%d").strftime("%d-%m-%Y")
            elif re.match(r"^\d{2}-\d{2}-\d{4}$", fecha_norm):
                datetime.strptime(fecha_norm, "%d-%m-%Y")
            else:
                raise ValueError
        except ValueError:
            raise ValueError("La fecha de retiro no es válida") from None
        colegio = str(colegio or "").strip()
        if not colegio:
            raise ValueError("Escribe el colegio de destino")
        if len(colegio) > 120:
            raise ValueError("El nombre del colegio es demasiado largo")
        alumnos_json = json.dumps(
            [{"rut": meta["rut"], "fecha_retiro": fecha_norm, "motivo": colegio}],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        b64 = base64.b64encode(alumnos_json.encode("utf-8")).decode("ascii")
        parametros = [
            ("nuevoColegio", "Fines Pertinentes"),
            ("alumnos", b64),
            ("anio", meta["anio"]),
            ("rbd", meta["rbd"]),
            ("curso", meta["codcurso"]),
            ("fecha", meta["fecha"]),
            ("incluir_firma", "true"),
            ("incluir_timbre", "true"),
            ("firma_alumno", "false"),
        ]
        url = (
            BASE + "/colegios/libroClase/certificados/certificadoTraslado.php?"
            + urllib.parse.urlencode(parametros)
        )
        with cliente.pedir(url, extras=cabeceras_pdf) as r:
            contenido = r.read()
            mime_resp = r.headers.get("Content-Type", "")
    else:
        raise ValueError("Informe no soportado")

    if not contenido:
        raise RuntimeError("EduFácil no entregó el documento")
    mime = (mime_resp or "").split(";")[0].strip().lower()
    if contenido.startswith(b"%PDF"):
        mime = "application/pdf"
    elif "html" in mime or contenido.lstrip().lower().startswith((b"<!doctype", b"<html")):
        mime = "text/html; charset=utf-8"
    else:
        mime = "application/octet-stream"
    nombres = {
        "1": "Informe de calificaciones.pdf",
        "2": "Informe de personalidad.pdf",
        "3": "Certificado de estudios.pdf",
        "4": "Certificado de alumno regular.pdf",
        "5": "Certificado de asistencia.pdf",
        "6": "Certificado de matrícula.pdf",
        "7": "Certificado de traslado.pdf",
    }
    nombre = nombres.get(tipo, "Documento.pdf")
    if mime == "text/html; charset=utf-8":
        documento = contenido.decode("utf-8", "replace")
        if not re.search(r"<base\b", documento, re.I):
            if re.search(r"<head[^>]*>", documento, re.I):
                documento = re.sub(
                    r"(<head[^>]*>)",
                    r'\1<base href="https://edufacil.cl/colegios/libroClase/certificados/">',
                    documento,
                    count=1,
                    flags=re.I,
                )
            else:
                documento = (
                    '<base href="https://edufacil.cl/colegios/libroClase/certificados/">'
                    + documento
                )
        contenido = documento.encode("utf-8")
        nombre = nombre.rsplit(".", 1)[0] + ".html"
    elif mime != "application/pdf":
        nombre = nombre.rsplit(".", 1)[0] + ".bin"
    return {
        "ok": True,
        "archivo": base64.b64encode(contenido).decode("ascii"),
        "mime": mime,
        "nombre": nombre,
    }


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
        ruta = (self.path or "").split("?", 1)[0].rstrip("/")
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
        if not isinstance(datos, dict):
            self._json(400, {"ok": False, "error": "Solicitud inválida"}, origen)
            return
        rut = str(datos.get("rut") or "").strip()
        clave = str(datos.get("pass") or "")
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

        if ruta == "/api/notas":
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
            return

        if ruta == "/api/informes":
            accion = str(datos.get("accion") or "opciones").strip().lower()
            try:
                if accion == "opciones":
                    resultado = obtener_opciones_informes(rut, clave)
                elif accion == "descargar":
                    resultado = obtener_documento_informe(
                        rut,
                        clave,
                        tipo=str(datos.get("tipo") or "").strip()[:10],
                        periodo=str(datos.get("periodo") or "").strip()[:20],
                        informe_uuid=str(datos.get("informe_uuid") or "").strip()[:80],
                        fecha_retiro=str(datos.get("fecha_retiro") or "").strip()[:20],
                        colegio=str(datos.get("colegio") or "").strip()[:160],
                    )
                else:
                    raise ValueError("Acción inválida")
                self._json(200, resultado, origen)
            except ErrorCredenciales as exc:
                self._json(401, {"ok": False, "error": str(exc)[:200]}, origen)
            except ValueError as exc:
                self._json(400, {"ok": False, "error": str(exc)[:200]}, origen)
            except Exception:
                self._json(
                    502,
                    {
                        "ok": False,
                        "error": "No se pudo generar el informe ahora. Inténtalo de nuevo.",
                    },
                    origen,
                )
            return

        self._json(404, {"ok": False, "error": "No encontrado"}, origen)
