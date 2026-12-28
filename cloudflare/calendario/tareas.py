"""Build auxiliar de Pages. Su directorio público sólo contiene un texto fijo."""
import base64
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import Request, urlopen

RAIZ = Path(__file__).resolve().parents[2]
WORKER = "https://calendario-rafa-tareas.ivancarmonavidal.workers.dev"
CALENDARIO = "salida/calendario_evaluaciones.json"
AVISOS = "logs/avisos_estado.json"
ESPECIALES = "logs/especiales_enviados.json"
CADUCAS = "logs/suscripciones_caducas.txt"
ARCHIVOS = (CALENDARIO, AVISOS, ESPECIALES, CADUCAS)


def comprobar(datos):
    for nombre in ARCHIVOS:
        if not isinstance(datos[nombre], str):
            raise ValueError("Estado incompleto")
        if nombre != CADUCAS:
            objeto = json.loads(datos[nombre])
            if not isinstance(objeto, dict) or (nombre == CALENDARIO and not objeto.get("registros")):
                raise ValueError("Estado inválido")
    if not json.loads(datos[AVISOS]):
        raise ValueError("Falta el historial de avisos")


def empaquetar(raiz):
    datos = {n: (raiz / n).read_text(encoding="utf-8") for n in ARCHIVOS}
    datos[ESPECIALES] = datos[ESPECIALES] or "{}"  # Actions hacía touch
    comprobar(datos)
    return base64.b64encode(gzip.compress(json.dumps(datos).encode())).decode()


def restaurar(raiz, contenido):
    datos = json.loads(gzip.decompress(base64.b64decode(contenido, validate=True)))
    comprobar(datos)
    for nombre in ARCHIVOS:
        ruta = raiz / nombre
        ruta.parent.mkdir(exist_ok=True)
        ruta.write_text(datos[nombre], encoding="utf-8")


def llamar(ruta, **datos):
    peticion = Request(WORKER + ruta, data=json.dumps(datos).encode(), headers={
        "User-Agent": "CalendarioScuola/1.0",
        "Authorization": "Bearer " + os.environ["CLAVE_TAREAS"],
        "Content-Type": "application/json",
    })
    with urlopen(peticion, timeout=30) as respuesta:
        return json.load(respuesta)


def ejecutar(script, *args):
    # Mantener los identificadores y las respuestas privadas fuera del log del build.
    entorno = {k: v for k, v in os.environ.items()
               if k in ("PATH", "HOME", "LANG", "SYSTEMROOT", "TMP", "TEMP")}
    entorno["TZ"] = "America/Santiago"
    if script == "publicar.py":
        for nombre in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"):
            entorno[nombre] = os.environ[nombre]
    try:
        return subprocess.run([sys.executable, script, *args], cwd=RAIZ, env=entorno,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=420 if script == "main.py" else 240).returncode
    except subprocess.TimeoutExpired:
        return 124


def procesar(raiz, turno, config, lanzar=ejecutar):
    tarea = turno["tarea"]
    restaurar(raiz, turno["estado"])
    errores = []
    if tarea["descargar"]:
        with TemporaryDirectory() as carpeta:
            # La descarga queda aislada hasta validar JSON, generar la PWA y publicar.
            codigo = lanzar("main.py", "--config", config, "--salida", carpeta)
            if codigo:
                errores.append(f"descarga_{codigo}")
            else:
                nuevo = Path(carpeta, "calendario_evaluaciones.json").read_text(encoding="utf-8")
                if not json.loads(nuevo).get("registros"):
                    errores.append("descarga_vacia")
                else:
                    codigo = lanzar("publicar.py", "--config", config, "--solo-pages", carpeta)
                    if codigo:
                        errores.append(f"publicacion_{codigo}")
                    else:
                        (raiz / CALENDARIO).write_text(nuevo, encoding="utf-8")
    opciones = ["--solo-especiales"] if tarea["especiales"] else []
    codigo = lanzar("avisos.py", "--config", config, *opciones)
    if codigo:
        errores.append(f"avisos_{codigo}")
    return errores


def build():
    if os.environ.get("CF_PAGES_BRANCH") != "main" or os.environ.get("CF_PAGES") != "1":
        raise ValueError("Sólo producción de Pages")
    publico = RAIZ / "salida-motor"
    publico.mkdir(exist_ok=True)
    (publico / "index.html").write_text("Calendario", encoding="utf-8")
    datos = json.loads(os.environ["CONFIG_JSON"])
    if (datos["cloudflare"]["proyecto"] != "calendarioscuolar"
            or not datos["rut"] or not datos["password"] or not datos["avisos"]["vapid_privada"]
            or not datos["supabase"]["url"] or not os.environ["CLOUDFLARE_API_TOKEN"]
            or not os.environ["CLOUDFLARE_ACCOUNT_ID"]):
        raise ValueError("Configuración incompleta")
    turno = llamar("/tomar")
    if turno.get("verificar"):
        with TemporaryDirectory() as carpeta:
            destino = Path(carpeta)
            restaurar(destino, turno["estado"])
            config = destino / "privado.json"
            config.write_text(json.dumps(datos), encoding="utf-8")
            codigo = ejecutar("main.py", "--config", str(config), "--salida", str(destino / "prueba"))
            if not codigo:
                sys.path.insert(0, str(RAIZ))
                from publicar import ARCHIVOS
                if not all((destino / "prueba" / n).is_file() for n, _ in ARCHIVOS):
                    codigo = 5
            llamar("/cerrar", turno=0, estado=turno["estado"], resultado=f"verificacion_{codigo}")
            print("Descarga aislada y generación de PWA:", codigo)
            return codigo
    if not turno["tarea"]:
        print("Configuración y acceso a D1 verificados. Sin turno pendiente.")
        return 0
    with TemporaryDirectory() as carpeta:
        config = Path(carpeta, "privado.json")
        config.write_text(json.dumps(datos), encoding="utf-8")
        errores = procesar(RAIZ, turno, str(config))
    resultado = ",".join(errores) or "ok"
    estado = empaquetar(RAIZ)
    for intento in range(3):
        try:
            llamar("/cerrar", turno=turno["turno"], estado=estado, resultado=resultado)
            break
        except OSError:
            if intento == 2:
                raise
            time.sleep(2)
    print("Resultado del turno:", resultado)
    return int(bool(errores))


if __name__ == "__main__":
    try:
        sys.exit(build())
    except Exception as exc:
        print("Build interrumpido:", type(exc).__name__)
        sys.exit(1)
