# -*- coding: utf-8 -*-
"""Avisos por Web Push: el resumen del sábado y los cambios del calendario.

Sólo dos avisos, y ninguno diario:

* **Sábados** - el resumen de la semana que viene (el mismo que se ve en la
  página), calculado con las correcciones de la comunidad ya aplicadas, así
  que siempre refleja lo último. Si la semana que viene no tiene evaluaciones
  no hay resumen y no se avisa nada.
* **Cualquier otro día** — si algo cambió desde el último aviso llega el aviso
  **ese mismo día**: correcciones y altas de la comunidad (con el nombre de
  quien lo hizo) o cambios del propio sitio (EduFácil agregó, movió o sacó
  una prueba).

La cadena de las 08:00 corre `avisos.py` tras `main.py`, y la tarea por hora
(`avisos_dia.bat`, de 08:00 a 22:00) lo vuelve a correr para que una
corrección hecha a media tarde se anuncie el mismo día. Todo lo que se envía
se decide en `preparar_mensajes()`, que es pura y se prueba sin red; lo que
ya quedó contado vive en `logs/avisos_estado.json`:

    python avisos.py             # envía a quienes pulsaron «🔔 Avisos»
    python avisos.py --probar    # arma los mensajes y los imprime, sin enviar
    python avisos.py --probar-sabado   # manda el resumen del sábado, como prueba
    python avisos.py --sin-correcciones   # sólo el resumen del sábado

Requiere el bloque «avisos» de config.json (llave VAPID privada) y la tabla
«suscripciones» de Supabase (alta anónima con INSERT/SELECT). Quien no quiera
avisos no hace nada y la corrida sigue: si algo falla queda en
`logs/avisos.log` con código de salida 0 salvo configuración ilegible.

Las suscripciones caducas (HTTP 404/410) se anotan en
`logs/suscripciones_caducas.txt` y no se vuelven a intentar: la RLS no
permite borrarlas en la nube (append-only, igual que `ediciones`).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import requests

# Consolas cp1252 de Windows: que un emoji no corte la corrida.
for _salida in (sys.stdout, sys.stderr):
    try:
        _salida.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

from edufacil import ediciones
from edufacil.semana import TIPO_RESUMEN, resumenes_semanales

RAIZ = Path(__file__).resolve().parent
CONFIG = RAIZ / "config.json"
LOGS = RAIZ / "logs"
ARCHIVO_JSON = RAIZ / "salida" / "calendario_evaluaciones.json"
CADUCAS = LOGS / "suscripciones_caducas.txt"
ESTADO = LOGS / "avisos_estado.json"
ESPECIALES_ESTADO = LOGS / "especiales_enviados.json"
SUJETO_POR_DEFECTO = "https://edufacil.cl"

# Avisos de fecha fija: se envían una vez al año, desde la hora indicada.
# La fecha va como «mes-día»: no lleva año, así se repiten todos los años.
# hora 0 = en punto de la medianoche del día (tarea.bat los dispara a las 00:00
# con --solo-especiales; si el PC estaba apagado, la corrida de la mañana los
# recupera).
ESPECIALES = [
    {
        "tag": "navidad",
        "fecha": "12-25",
        "hora": 0,
        "titulo": "✨🎄 ¡Feliz Navidad les desea nuestra aplicación! 🎄✨",
        "cuerpo": (
            "Que estas fiestas sean un hermoso momento de recogimiento, unión "
            "y profunda paz para todos ustedes. Les deseamos de corazón que "
            "disfruten junto a los más pequeños la magia, la ternura y lo "
            "verdaderamente sencillo y bonito de esta Navidad. 🌟❤️"
        ),
    },
    {
        "tag": "anio-nuevo",
        "fecha": "01-01",
        "hora": 0,
        "titulo": "🥂✨ ¡Feliz Año Nuevo les desea esta aplicación! ✨🥂",
        "cuerpo": (
            "Cerramos este ciclo agradeciendo todo lo compartido. Ahora es "
            "momento de desconectarse, recargar energías y disfrutar de un "
            "merecido descanso en familia. Que este nuevo año venga cargado de "
            "salud, alegría y buenos momentos. ☀️🌴\n\n"
            "¡A descansar y nos vemos en marzo con las pilas recargadas! 🚀❤️"
        ),
    },
]


def registrar(mensaje: str) -> None:
    sello = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    linea = f"[{sello}] {mensaje}"
    print(linea)
    try:
        LOGS.mkdir(exist_ok=True)
        with (LOGS / "avisos.log").open("a", encoding="utf-8") as archivo:
            archivo.write(linea + "\n")
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Mensajes (funciones puras: se prueban sin red)
# ---------------------------------------------------------------------------
def _fecha_corta(valor) -> str:
    """`2026-10-08` -> `08-10` (si no se entiende, tal cual)."""
    try:
        d = date.fromisoformat(str(valor)[:10])
        return f"{d.day:02d}-{d.month:02d}"
    except ValueError:
        return str(valor)


def _corto(texto, tope=30) -> str:
    texto = str(texto or "").strip()
    return texto if len(texto) <= tope else texto[:tope - 1] + "…"


def _identidad(fila: dict) -> str:
    """`ASIGNATURA|NUMERO|TIPO` -> nombre legible."""
    base = str(fila.get("clave") or "").split("#")[0].split("|")
    nombre = (base[0] if base and base[0] else "corrección").strip()
    if len(base) > 1 and base[1].strip():
        nombre += f" n° {base[1].strip()}"
    return nombre


def _describir_correccion(fila: dict) -> str:
    """Una fila de la nube en una línea humana (sin emoji: lo pone quien llama)."""
    campos = fila.get("campos") if isinstance(fila.get("campos"), dict) else {}
    previo = fila.get("previo") if isinstance(fila.get("previo"), dict) else {}
    autor = str(fila.get("autor") or "").strip()
    sufijo = f" ({autor})" if autor else ""

    if str(fila.get("tipo") or "") == "nuevo":
        fecha = campos.get("FECHA")
        extra = f" · {_fecha_corta(fecha)}" if fecha else ""
        return f"Nueva: {_identidad(fila)}{extra}{sufijo}"

    if str(fila.get("tipo") or "") == "adjunto":
        nombre = _corto(campos.get("nombre") or "material.pdf", 100)
        return f"{_identidad(fila)}: nuevo PDF · {nombre}{sufijo}"

    partes = []
    for campo, valor in list(campos.items())[:3]:
        antes = previo.get(campo)
        if campo == "FECHA":
            if antes and str(antes) != str(valor):
                partes.append(f"fecha {_fecha_corta(antes)} → {_fecha_corta(valor)}")
            else:
                partes.append(f"fecha {_fecha_corta(valor)}")
        elif antes and str(antes) != str(valor):
            partes.append(f"{campo.lower()}: {str(antes)[:24]} → {str(valor)[:40]}")
        else:
            partes.append(f"{campo.lower()}: {str(valor)[:40]}")
    cuerpo = "; ".join(partes) or "campos varios"
    return f"{_identidad(fila)}: {cuerpo}{sufijo}"


def _describir_anulacion(fila: dict) -> str:
    """Un registro «anula» (alguien deshizo una corrección)."""
    autor = str(fila.get("autor") or "").strip()
    sufijo = f" ({autor})" if autor else ""
    if str(fila.get("clave") or "").strip():
        return f"{_identidad(fila)}: corrección anulada{sufijo}"
    return f"Corrección anulada{sufijo}"


# --- instantánea del calendario: para detectar cambios del sitio ------------
def instantanea(registros: list[dict], filas: list[dict] | None = None) -> dict:
    """Foto de las evaluaciones: ``{identidad: ["FECHA|EVALUACION", …]}``.

    Aplica antes las correcciones de la nube para que la foto sea la misma
    haya o no corrido `main.py`: así una corrección anunciada a media tarde
    no vuelve a anunciarse mañana como «cambio del sitio». Se copian los
    registros antes de aplicar, para no tocar la lista de origen.
    """
    base = [dict(registro) for registro in registros]
    if filas:
        try:
            base, _, _ = ediciones.aplicar(base, list(filas))
        except Exception:          # una fila rara no puede romper el aviso
            base = [dict(registro) for registro in registros]
    grupos: dict[str, list[str]] = {}
    for registro in base:
        if str(registro.get("TIPO") or "") == TIPO_RESUMEN:
            continue
        fecha = str(registro.get("FECHA") or "")
        if len(fecha) != 10:
            continue
        nombre = str(registro.get("EVALUACION") or "").strip()
        grupos.setdefault(ediciones.clave_base(registro), []).append(
            f"{fecha}|{nombre}")
    return {clave: sorted(valores) for clave, valores in sorted(grupos.items())}


def _emparejar(pend_v: list, pend_n: list, clave_de):
    """Une lo que coincide por `clave_de`: devuelve (pares, sobra_v, sobra_n)."""
    grupos: dict = defaultdict(deque)
    for item in pend_v:
        grupos[clave_de(item)].append(item)
    pares, sobra_n = [], []
    for item in pend_n:
        cola = grupos.get(clave_de(item))
        if cola:
            pares.append((cola.popleft(), item))
        else:
            sobra_n.append(item)
    sobra_v = [x for cola in grupos.values() for x in cola]
    return pares, sobra_v, sobra_n


def diff_instantaneas(vieja: dict, nueva: dict,
                      omitir: set[str] | None = None) -> list[str]:
    """Líneas humanas de lo que cambió entre dos instantáneas.

    Dentro de cada identidad se emparejan primero los elementos iguales, luego
    por fecha y después por nombre: mover una prueba se lee «17-10 → 16-10» y
    no como «una alta y una baja». `omitir` son identidades que ya cubre una
    corrección de la comunidad, para no contar la misma cosa dos veces.
    """
    omitir = omitir or set()
    lineas: list[str] = []
    for base in sorted(set(vieja) | set(nueva)):
        if base in omitir:
            continue
        cont_v = Counter(vieja.get(base) or [])
        cont_n = Counter(nueva.get(base) or [])
        comunes = cont_v & cont_n
        cont_v -= comunes
        cont_n -= comunes
        resto_v = sorted(cont_v.elements())
        resto_n = sorted(cont_n.elements())
        if not resto_v and not resto_n:
            continue
        nombre = _identidad({"clave": base})

        # misma fecha, distinto nombre (el profesor renombró la prueba)
        pares, resto_v, resto_n = _emparejar(
            resto_v, resto_n, lambda i: i.partition("|")[0])
        for viejo, nuevo in pares:
            fecha, _, nom_v = viejo.partition("|")
            _, _, nom_n = nuevo.partition("|")
            lineas.append(f"🔄 {nombre}: «{_corto(nom_v, 22)}» → "
                          f"«{_corto(nom_n, 22)}» ({_fecha_corta(fecha)})")

        # mismo nombre, otra fecha (la prueba se movió de día)
        pares, resto_v, resto_n = _emparejar(
            resto_v, resto_n, lambda i: i.partition("|")[2])
        for viejo, nuevo in pares:
            fecha_v, _, nom = viejo.partition("|")
            fecha_n, _, _ = nuevo.partition("|")
            lineas.append(f"🔄 {nombre}: {_fecha_corta(fecha_v)} → "
                          f"{_fecha_corta(fecha_n)} ({_corto(nom)})")

        for item in resto_v:
            fecha, _, nom = item.partition("|")
            lineas.append(f"➖ {nombre}: estaba {_fecha_corta(fecha)} "
                          f"({_corto(nom)})")
        for item in resto_n:
            fecha, _, nom = item.partition("|")
            lineas.append(f"➕ {nombre}: {_fecha_corta(fecha)} ({_corto(nom)})")
    return lineas


# --- cambios de la comunidad ------------------------------------------------
def _corte_iso(desde) -> datetime | None:
    try:
        corte = datetime.fromisoformat(str(desde).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if corte.tzinfo is None:
        corte = corte.replace(tzinfo=timezone.utc)
    return corte


def _filas_desde(filas: list[dict], desde) -> tuple[list[dict], list[dict]]:
    """(correcciones, altas y PDF, anulaciones) posteriores a `desde` (ISO).

    Las filas que otra fila anuló se saltan: de ellas sólo avisa su «↩️».
    """
    corte = _corte_iso(desde)
    if corte is None:
        return [], []
    canceladas = {str(f.get("anula")) for f in filas
                  if isinstance(f, dict) and f.get("anula")}
    recientes: list[dict] = []
    anulaciones: list[dict] = []
    for fila in filas:
        if not isinstance(fila, dict):
            continue
        creado = _corte_iso(fila.get("creado"))
        if creado is None or creado <= corte:
            continue
        tipo = str(fila.get("tipo") or "")
        if tipo == "anula":
            anulaciones.append(fila)
        elif tipo in ("correccion", "nuevo", "adjunto") and fila.get("id") \
                and str(fila["id"]) not in canceladas:
            recientes.append(fila)
    orden = lambda f: str(f.get("creado") or "")   # noqa: E731
    return sorted(recientes, key=orden), sorted(anulaciones, key=orden)


def _sello_nuevo(filas: list[dict], desde) -> str:
    """ISO del último cambio ya anunciado: lo anterior no se vuelve a contar."""
    corte = _corte_iso(desde)
    recientes, anulaciones = _filas_desde(filas, desde)
    for fila in recientes + anulaciones:
        creado = _corte_iso(fila.get("creado"))
        if creado is not None and (corte is None or creado > corte):
            corte = creado
    return (corte or datetime.now().astimezone()).isoformat()


def _lineas_de_cambios(registros: list[dict], filas: list[dict],
                       estado: dict) -> list[str]:
    """Líneas de lo que cambió desde el último aviso (comunidad y sitio)."""
    lineas: list[str] = []
    cubiertas: set[str] = set()

    desde = estado.get("ultima_edicion")
    if desde:
        recientes, anulaciones = _filas_desde(filas, desde)
        for fila in recientes:
            # La marca la impone el trigger de Supabase, nunca el navegador.
            # La cola del servidor se encarga de enviarlo/reintentarlo; no
            # repetir el mismo cambio en el aviso horario del PC.
            if fila.get("push_inmediato") is not True:
                prefijo = "📎 " if fila.get("tipo") == "adjunto" else "✏️ "
                lineas.append(prefijo + _describir_correccion(fila))
            clave = str(fila.get("clave") or "").strip()
            if clave:
                cubiertas.add(clave.split("#")[0])
        for fila in anulaciones:
            if fila.get("push_inmediato") is not True:
                lineas.append("↩️ " + _describir_anulacion(fila))
            clave = str(fila.get("clave") or "").strip()
            if clave:
                cubiertas.add(clave.split("#")[0])

    vieja = estado.get("huellas")
    if isinstance(vieja, dict) and vieja:
        lineas += diff_instantaneas(vieja, instantanea(registros, filas),
                                    omitir=cubiertas)
    return lineas


def _resumen_de(registros: list[dict], hoy: date) -> dict | None:
    """El resumen del sábado `hoy` (si esa semana tiene evaluaciones)."""
    for fila in resumenes_semanales(registros):
        if str(fila.get("FECHA") or "") == hoy.isoformat():
            return fila
    return None


def _recorte(lineas: list[str], tope=4) -> str:
    if len(lineas) <= tope:
        return "\n".join(lineas)
    return "\n".join(lineas[:tope] + [f"+{len(lineas) - tope} más"])


def preparar_mensajes(registros: list[dict], filas: list[dict],
                      hoy: date | None = None,
                      estado: dict | None = None) -> list[dict]:
    """Payloads de notificación listos para enviar (sin red, bien testeable).

    * **Sábado** → el resumen de la semana que viene; si hubo cambios desde el
      último aviso cuelgan de él bajo un «Cambios:», así el resumen siempre
      sale actualizado con lo que se cambió.
    * **Cualquier otro día** → sólo los cambios (de la comunidad o del sitio),
      y sólo si los hay.
    * Sin cambios y sin resumen: sin mensajes — las evaluaciones de todos los
      días ya no avisan.
    """
    hoy = hoy or date.today()
    estado = estado or {}
    cambios = _lineas_de_cambios(registros, filas, estado)

    resumen = None
    if (hoy.weekday() == 5
            and str(estado.get("ultimo_resumen") or "") != hoy.isoformat()):
        resumen = _resumen_de(registros, hoy)

    if resumen is not None:
        cuerpo = str(resumen.get("CONTENIDO") or "").strip() or str(
            resumen.get("EVALUACION") or "").strip()
        if cambios:
            cuerpo += "\n\nCambios:\n" + _recorte(cambios)
        return [{
            "titulo": f"📚 Resumen del sábado: {resumen.get('EVALUACION')}",
            "cuerpo": cuerpo,
            "tag": "resumen",
            "incluye_cambios": bool(cambios),
        }]
    if cambios:
        hay_edicion = any(l.startswith(("✏️", "↩️", "📎")) for l in cambios)
        return [{
            "titulo": "✏️ Cambios en el calendario" if hay_edicion
                      else "🔄 El calendario cambió",
            "cuerpo": _recorte(cambios),
            "tag": "cambios",
        }]
    return []


# ---------------------------------------------------------------------------
# Estado: lo que ya quedó contado
# ---------------------------------------------------------------------------
def cargar_estado() -> dict:
    try:
        datos = json.loads(ESTADO.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_estado(estado: dict) -> None:
    try:
        LOGS.mkdir(exist_ok=True)
        ESTADO.write_text(json.dumps(estado, ensure_ascii=False, indent=1),
                          encoding="utf-8")
    except OSError as exc:
        registrar(f"no se pudo guardar el estado de los avisos: {exc}")


# ---------------------------------------------------------------------------
# Nube: suscripciones y envío
# ---------------------------------------------------------------------------
def mensaje_prueba() -> dict:
    """El aviso que manda `--enviar-prueba` (para probar el botón 🔔)."""
    return {
        "titulo": "🔔 Aviso de prueba",
        "cuerpo": "¡Así llegan los avisos! Los sábados verás el resumen de la "
                  "semana que viene y, si alguien corrige o cambia algo, te "
                  "avisamos ese mismo día.",
        "tag": "prueba",
    }


def cargar_especiales() -> dict:
    """Qué avisos de fecha fija ya salieron: {tag: «AAAA-MM-DD»}."""
    try:
        datos = json.loads(ESPECIALES_ESTADO.read_text(encoding="utf-8"))
        return datos if isinstance(datos, dict) else {}
    except (OSError, ValueError):
        return {}


def guardar_especiales(datos: dict) -> None:
    try:
        LOGS.mkdir(exist_ok=True)
        ESPECIALES_ESTADO.write_text(json.dumps(datos, indent=2),
                                     encoding="utf-8")
    except OSError:
        pass


def especiales_pendientes(hoy: date, ahora: datetime,
                          enviados: dict | None = None) -> list[dict]:
    """Avisos de fecha fija que tocan en esta corrida (uno por año).

    Sale el mismo día desde la hora indicada. Si ese día no hubo corrida (PC
    apagado), se tolera el día siguiente para no perder el saludo; pasado eso
    se descarta, porque un «Feliz Navidad» el 28 no tiene sentido.
    """
    enviados = enviados or {}
    pendientes = []
    for especial in ESPECIALES:
        mes, dia = (int(parte) for parte in especial["fecha"].split("-"))
        objetivo = date(hoy.year, mes, dia)
        if objetivo > hoy:                 # enero: la fecha es del año anterior
            objetivo = date(hoy.year - 1, mes, dia)
        dias = (hoy - objetivo).days
        if dias not in (0, 1):
            continue
        if enviados.get(especial["tag"]) == objetivo.isoformat():
            continue
        if dias == 0 and ahora.hour < int(especial.get("hora", 9)):
            continue
        pendientes.append({**especial, "objetivo": objetivo.isoformat()})
    return pendientes


def mensajes_de_sabado(registros: list[dict],
                       hoy: date | None = None) -> list[dict]:
    """El aviso real del próximo sábado, para `--probar-sabado`.

    Calcula el mismo mensaje que se enviará el sábado (resumen puro, sin
    cambios ni estado) para poder verlo sin tocar nada de lo contado.
    """
    hoy = hoy or date.today()
    sabado = hoy + timedelta(days=(5 - hoy.weekday()) % 7)
    return [m for m in preparar_mensajes(registros, [], hoy=sabado, estado={})
            if m.get("tag") == "resumen"]


def cargar_suscripciones(sup: dict) -> list[dict]:
    respuesta = requests.get(
        f"{sup['url']}/rest/v1/suscripciones",
        headers={"apikey": sup["key"], "Accept": "application/json"},
        params={"select": "endpoint,p256dh,auth"}, timeout=20)
    respuesta.raise_for_status()
    filas = respuesta.json()
    return filas if isinstance(filas, list) else []


def leer_caducas() -> set[str]:
    try:
        return {linea.strip() for linea in
                CADUCAS.read_text(encoding="utf-8").splitlines() if linea.strip()}
    except OSError:
        return set()


def anotar_caduca(endpoint: str) -> None:
    try:
        caducas = leer_caducas()
        if endpoint in caducas:
            return
        LOGS.mkdir(exist_ok=True)
        with CADUCAS.open("a", encoding="utf-8") as archivo:
            archivo.write(endpoint + "\n")
    except OSError:
        pass


def enviar(sup: dict, avisos: dict, suscripcion: dict, mensaje: dict) -> str:
    """Un push. Devuelve 'ok', 'caduca' (404/410) o 'error'."""
    from pywebpush import WebPushException, webpush

    try:
        webpush(
            subscription_info={
                "endpoint": suscripcion["endpoint"],
                "keys": {"p256dh": suscripcion["p256dh"],
                         "auth": suscripcion["auth"]},
            },
            data=json.dumps({
                "titulo": mensaje["titulo"],
                "cuerpo": mensaje["cuerpo"],
                "url": "./",
                "tag": mensaje.get("tag") or "calendario",
            }, ensure_ascii=False),
            vapid_private_key=avisos["vapid_privada"],
            vapid_claims={"sub": str(avisos.get("sujetos") or SUJETO_POR_DEFECTO)},
            # ttl=0 (el valor por omisión de pywebpush) descarta el aviso si el
            # teléfono está dormido o sin red en ese instante. Con un día de
            # vigencia FCM lo guarda y lo entrega cuando el equipo despierta.
            ttl=24 * 60 * 60,
            # «high» evita que Android lo aplace hasta la próxima ventana de
            # mantenimiento (Doze).
            headers={"Urgency": "high"},
        )
        return "ok"
    except WebPushException as exc:
        codigo = getattr(getattr(exc, "response", None), "status_code", None)
        if codigo in (404, 410):
            return "caduca"
        registrar(f"  fallo del envío (HTTP {codigo}): {str(exc)[:120]}")
        return "error"
    except Exception as exc:  # noqa: BLE001 - un push jamás corta la corrida
        registrar(f"  fallo del envío: {str(exc)[:140]}")
        return "error"


# ---------------------------------------------------------------------------
# Corrida completa
# ---------------------------------------------------------------------------
def principal(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Avisos por Web Push: resumen del sábado y cambios.")
    parser.add_argument("--probar", action="store_true",
                        help="arma los mensajes y los imprime, sin enviar")
    parser.add_argument("--sin-correcciones", action="store_true",
                        help="sólo el resumen del sábado (no consulta la nube)")
    parser.add_argument("--enviar-prueba", action="store_true",
                        help="manda un aviso de prueba a los suscritos aunque "
                             "hoy no toque (para verificar el botón 🔔)")
    parser.add_argument("--probar-sabado", action="store_true",
                        help="manda a los suscritos el resumen real del "
                             "próximo sábado, sin tocar el estado")
    parser.add_argument("--solo-especiales", action="store_true",
                        help="sólo los avisos de fecha fija (Navidad, Año "
                             "Nuevo): no envía resumen ni cambios ni toca su "
                             "estado. Lo usa la corrida de las 00:00")
    parser.add_argument("--probar-especial", metavar="TAG",
                        choices=[especial["tag"] for especial in ESPECIALES],
                        help="manda ese aviso de fecha fija tal cual saldrá, "
                             "sin marcarlo como enviado (para probar)")
    parser.add_argument("--config", type=Path, default=CONFIG)
    args = parser.parse_args(argv)

    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        registrar(f"No se pudo leer {args.config.name}: {exc}")
        return 1

    sup = config.get("supabase") or {}
    avisos = config.get("avisos") or {}
    if not sup or not str(avisos.get("vapid_privada") or "").strip():
        registrar("Avisos no configurados (falta «supabase» o «avisos."
                  "vapid_privada»): nada que hacer")
        return 0
    clave_sup = str(sup.get("anon_key") or sup.get("key") or "")
    if not clave_sup or not sup.get("url"):
        registrar("Supabase mal configurado en config.json: no se envía nada")
        return 0

    try:
        datos = json.loads(ARCHIVO_JSON.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        registrar(f"No hay salida/calendario_evaluaciones.json ({exc}): "
                  "corre `python main.py` primero")
        return 1
    registros = datos.get("registros") or []

    filas: list[dict] = []
    nube_ok = True
    if args.solo_especiales:
        pass                      # a medianoche no hace falta consultar la nube
    elif not args.sin_correcciones:
        try:
            nube = ediciones.cargar_nube(config)
            if nube is None:
                nube_ok = False
            else:
                filas = ediciones.obtener_filas(nube)
        except ediciones.ErrorNube as exc:
            nube_ok = False
            registrar(f"Supabase no responde ({exc}): sólo el resumen, "
                      "sin cambios")

    # Sin nube no se toca el estado de cambios: lo que quedó pendiente se
    # cuenta en la próxima corrida buena (si no, se anunciaría «al revés»).
    cambios_activos = (nube_ok and not args.sin_correcciones
                       and not args.solo_especiales)
    hoy = date.today()
    estado = cargar_estado()
    estado_prepara = estado if cambios_activos else {
        "ultimo_resumen": estado.get("ultimo_resumen")}

    if args.solo_especiales:
        mensajes = []                 # sólo fechas fijas: nada de resumen/cambios
    else:
        mensajes = preparar_mensajes(registros, filas, hoy=hoy,
                                     estado=estado_prepara)
        if args.probar_sabado:
            mensajes = mensajes_de_sabado(registros, hoy=hoy)
            if not mensajes:
                registrar("--probar-sabado: la semana que viene no tiene "
                          "resumen de sábado para probar")
                return 0
        if args.enviar_prueba:
            mensajes = [mensaje_prueba()]
        if args.probar_especial:
            elegido = next((especial for especial in ESPECIALES
                            if especial["tag"] == args.probar_especial), None)
            if elegido is None:
                registrar("--probar-especial: no existe «"
                          + args.probar_especial + "»")
                return 2
            mensajes = [{"titulo": elegido["titulo"],
                         "cuerpo": elegido["cuerpo"],
                         "tag": elegido["tag"]}]
            registrar(f"Prueba del aviso «{elegido['tag']}»: no se marca como "
                      "enviado, saldrá igual en su fecha")

    # Avisos de fecha fija (Navidad, Año Nuevo): se suman a lo que ya había.
    # Las pruebas nunca los tocan ni alteran su estado.
    enviados_especiales = cargar_especiales()
    especiales = ([] if (args.enviar_prueba or args.probar_sabado
                         or args.probar_especial)
                  else especiales_pendientes(hoy, datetime.now(),
                                             enviados_especiales))
    por_especial: dict[int, dict] = {}
    for especial in especiales:
        por_especial[len(mensajes)] = especial
        mensajes.append({"titulo": especial["titulo"],
                         "cuerpo": especial["cuerpo"],
                         "tag": especial["tag"]})

    if args.probar:
        print(json.dumps(mensajes, ensure_ascii=False, indent=2))
        return 0

    por_resumen = {i for i, m in enumerate(mensajes)
                   if m.get("tag") == "resumen"}
    por_cambios = {i for i, m in enumerate(mensajes)
                   if m.get("tag") == "cambios" or m.get("incluye_cambios")}

    if not mensajes:
        if args.solo_especiales:
            return 0              # hoy no hay ningún saludo de fecha fija
        registrar("Sin cambios ni resumen pendiente: no se envía nada")
        if cambios_activos:
            nuevo = dict(estado)
            # También avanzar si todo lo nuevo pertenece al worker inmediato:
            # no dejar sus claves tapando cambios futuros del sitio.
            nuevo["huellas"] = instantanea(registros, filas)
            nuevo["ultima_edicion"] = _sello_nuevo(filas, estado.get("ultima_edicion"))
            guardar_estado(nuevo)
        return 0

    try:
        suscripciones = cargar_suscripciones(
            {"url": sup["url"], "key": clave_sup})
    except requests.RequestException as exc:
        registrar(f"No se pudo leer las suscripciones ({exc}): no se envía nada")
        return 1
    caducas = leer_caducas()
    vivas = [s for s in suscripciones
             if s.get("endpoint") and s["endpoint"] not in caducas]
    if not vivas:
        registrar("0 suscripciones vivas: nadie ha pulsado «🔔 Avisos» todavía "
                  "(lo pendiente queda para la próxima corrida)")
        return 0

    sup_envio = {"url": sup["url"], "key": clave_sup}
    enviados = fallidos = fuera = 0
    entregados: set[int] = set()
    for suscripcion in vivas:
        for indice, mensaje in enumerate(mensajes):
            resultado = enviar(sup_envio, avisos, suscripcion, mensaje)
            if resultado == "ok":
                enviados += 1
                entregados.add(indice)
            elif resultado == "caduca":
                fuera += 1
                anotar_caduca(suscripcion["endpoint"])
                break                       # ya no sirve esta suscripción
            else:
                fallidos += 1

    # El estado sólo avanza con lo que de verdad llegó: si un envío falló,
    # queda pendiente y la próxima corrida lo reintenta. Las pruebas
    # (--enviar-prueba, --probar-sabado) jamás tocan el estado, y la corrida de
    # medianoche (--solo-especiales) tampoco: sólo mueve el de fechas fijas.
    if not (args.enviar_prueba or args.probar_sabado or args.probar_especial):
        if not args.solo_especiales:
            nuevo = dict(estado)
            if cambios_activos:
                if entregados & por_cambios:
                    nuevo["huellas"] = instantanea(registros, filas)
                    nuevo["ultima_edicion"] = _sello_nuevo(
                        filas, estado.get("ultima_edicion"))
                elif not por_cambios:
                    nuevo.setdefault("huellas", instantanea(registros, filas))
                    nuevo.setdefault("ultima_edicion",
                                     datetime.now().astimezone().isoformat())
            if entregados & por_resumen:
                nuevo["ultimo_resumen"] = hoy.isoformat()
            guardar_estado(nuevo)
        if por_especial:
            entregados_esp = [especial for indice, especial in por_especial.items()
                              if indice in entregados]
            for especial in entregados_esp:
                enviados_especiales[especial["tag"]] = especial["objetivo"]
            if entregados_esp:
                guardar_especiales(enviados_especiales)
                registrar("Avisos especiales enviados: "
                          + ", ".join(e["tag"] for e in entregados_esp))

    resumen = (f"Avisos: {enviados} enviados, {fallidos} con error, "
               f"{fuera} caducas · {len(vivas)} suscripciones vivas de "
               f"{len(suscripciones)}")
    registrar(resumen)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(principal())
    except KeyboardInterrupt:
        print("\nCancelado.")
        sys.exit(130)
