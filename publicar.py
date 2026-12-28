# -*- coding: utf-8 -*-
"""Sube `salida/` a Cloudflare Pages: la URL fija de la PWA.

La página (HTML + manifest + sw.js + iconos) queda publicada en
`https://calendarioscuolar.kamus.site/` (y también en el
`*.pages.dev` del proyecto) y se actualiza sola en cada corrida de la
tarea programada. El código fuente NO se sube: sólo los archivos que
genera `main.py` en `salida/`.

Uso:
    python publicar.py            # sube sólo lo que cambió
    python publicar.py --forzar   # sube todo aunque no haya cambios

La subida a Cloudflare se hace con Wrangler (`npx wrangler pages deploy`),
que usa la sesión con la que se autorizó una vez con
`npx wrangler login`. La configuración es el bloque «cloudflare»
de config.json:

    "cloudflare": { "proyecto": "calendario-scuola",
                    "dominio": "calendarioscuolar.kamus.site" }

Además, los mismos archivos quedan como respaldo en el repositorio
público de GitHub (`gh auth login` una sola vez); ese repo ya no es el
alojamiento: sólo conserva una copia versionada. Si algo falla, deja el
error en el log y devuelve código distinto de cero sin romper lo demás.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import requests

# Consolas cp1252 de Windows: que un símbolo raro no corte la corrida.
for _salida in (sys.stdout, sys.stderr):
    try:
        _salida.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass

RAIZ = Path(__file__).resolve().parent
CONFIG = RAIZ / "config.json"
SALIDA = RAIZ / "salida"
LOGS = RAIZ / "logs"
API = "https://api.github.com"
REPO_POR_DEFECTO = "CalendarioEvaScuola_Rafa"
PROYECTO_POR_DEFECTO = "calendario-scuola"
DOMINIO_POR_DEFECTO = "calendarioscuolar.kamus.site"

# nombre local -> nombre en el repo (index.html es lo que Pages sirve como /)
ARCHIVOS = [
    ("calendario_evaluaciones.html", "index.html"),
    ("manifest.webmanifest", "manifest.webmanifest"),
    ("sw.js", "sw.js"),
    ("icon-192.png", "icon-192.png"),
    ("icon-512.png", "icon-512.png"),
    ("icon-maskable-512.png", "icon-maskable-512.png"),
    ("apple-touch-icon.png", "apple-touch-icon.png"),
]


def registrar(mensaje: str) -> None:
    sello = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    linea = f"[{sello}] {mensaje}"
    print(linea)
    try:
        LOGS.mkdir(exist_ok=True)
        with (LOGS / "publicar.log").open("a", encoding="utf-8") as archivo:
            archivo.write(linea + "\n")
    except OSError:
        pass


def _gh(*argumentos: str) -> str:
    """Ejecuta `gh` y devuelve la salida (stderr limpio si falla)."""
    try:
        proceso = subprocess.run(["gh", *argumentos], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        raise RuntimeError("No está el GitHub CLI (gh). Instálalo con: winget install GitHub.cli")
    if proceso.returncode != 0:
        detalle = (proceso.stderr or proceso.stdout or "").strip().splitlines()
        raise RuntimeError("gh " + argumentos[0] + ": " + (detalle[-1] if detalle else "error"))
    return proceso.stdout.strip()


def _sesion() -> tuple[requests.Session, str]:
    token = _gh("auth", "token")
    if not token:
        raise RuntimeError("gh no está autenticado. Ejecuta: gh auth login")
    sesion = requests.Session()
    sesion.headers.update({
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    usuario = None
    try:
        respuesta = sesion.get(f"{API}/user", timeout=20)
        if respuesta.ok:
            usuario = respuesta.json().get("login")
    except ValueError:
        usuario = None
    if not usuario:
        # En GitHub Actions, GITHUB_TOKEN es un token de instalación (no de
        # persona) y /user no devuelve login; el dueño sale de GITHUB_REPOSITORY.
        usuario = os.environ.get("GITHUB_REPOSITORY", "").split("/", 1)[0].strip()
    if not usuario:
        raise RuntimeError("No se pudo determinar el usuario de GitHub para el respaldo")
    return sesion, usuario


def _huella(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def _wrangler(argumentos: list[str]) -> None:
    """Corre `npx wrangler …` y falla (RuntimeError) si sale distinto de cero."""
    entorno = dict(os.environ)
    entorno["WRANGLER_SEND_METRICS"] = "false"
    entorno["WRANGLER_HIDE_BANNER"] = "true"
    comando = " ".join(f'"{a}"' if " " in a else a for a in ["npx", "-y", "wrangler",
                                                              *argumentos])
    try:
        proceso = subprocess.run(comando, shell=True, capture_output=True,
                                 text=True, encoding="utf-8", errors="replace",
                                 cwd=RAIZ, env=entorno, timeout=600)
    except OSError as exc:
        raise RuntimeError(f"no se pudo correr Wrangler (¿está Node.js?): {exc}") from None
    if proceso.returncode != 0:
        detalle = ((proceso.stdout or "") + (proceso.stderr or "")).strip()
        ultimas = [l for l in detalle.splitlines() if l.strip()][-3:]
        raise RuntimeError("wrangler " + argumentos[0] + ": "
                           + (" | ".join(ultimas) or f"error {proceso.returncode}"))


def _publicar_cloudflare(proyecto: str, salida: Path = SALIDA) -> None:
    """Sube los archivos publicados a Cloudflare Pages con Wrangler."""
    with tempfile.TemporaryDirectory() as carpeta:
        for origen, destino in ARCHIVOS:
            if (salida / origen).exists():
                shutil.copy2(salida / origen, Path(carpeta) / destino)
        _wrangler(["pages", "deploy", carpeta, "--project-name", proyecto,
                   "--branch", "main", "--commit-dirty=true"])
    registrar(f"subido a Cloudflare Pages (proyecto «{proyecto}»)")


def preparar_pagina(salida: Path) -> None:
    ruta_html = salida / "calendario_evaluaciones.html"
    if ruta_html.exists():
        try:
            from edufacil.noticias_liston import aplicar_noticias_y_liston
            html_actual = ruta_html.read_text(encoding="utf-8")
            ruta_html.write_text(aplicar_noticias_y_liston(html_actual), encoding="utf-8")
            registrar("Noticias Scuola y listón actualizados en calendario_evaluaciones.html")
        except Exception as exc:
            raise RuntimeError('No se publicó una versión incompleta: ' + str(exc)) from None

    faltan = [origen for origen, _ in ARCHIVOS if not (salida / origen).exists()]
    if "calendario_evaluaciones.html" in faltan:
        raise RuntimeError("No está salida/calendario_evaluaciones.html: corre `python main.py` primero")
    if faltan:
        registrar("Faltan archivos (se publica sin ellos): " + ", ".join(faltan))


def publicar(repo: str, forzar: bool, proyecto: str, dominio: str) -> str:
    """Sube los archivos cambiados y devuelve la URL pública."""
    preparar_pagina(SALIDA)
    estado_ruta = LOGS / "publicado.json"
    try:
        estado = json.loads(estado_ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        estado = {}

    plan = [(o, d) for o, d in ARCHIVOS
            if not (SALIDA / o).exists() or forzar
            or _huella(SALIDA / o) != estado.get(d)]
    if not plan:
        registrar("Página al día: nada que subir")
        return _url_publica(proyecto, dominio)

    # Primero Cloudflare (el alojamiento de la página); después el respaldo
    # en GitHub. Si GitHub falla, Cloudflare ya quedó actualizado.
    _publicar_cloudflare(proyecto)

    sesion, usuario = _sesion()
    registro_repo = sesion.get(f"{API}/repos/{usuario}/{repo}", timeout=20)
    if registro_repo.status_code == 404:
        registrar(f"Creando el repositorio público «{usuario}/{repo}»…")
        creado = sesion.post(f"{API}/user/repos", timeout=30, json={
            "name": repo,
            "description": "Calendario de Evaluaciones de la Scuola Italiana (PWA)",
            "private": False,
            "has_issues": False,
            "has_projects": False,
            "has_wiki": False,
        })
        if creado.status_code not in (200, 201):
            raise RuntimeError(f"no se pudo crear el repo: HTTP {creado.status_code} "
                               f"{creado.text[:160]}")
        rama = creado.json().get("default_branch") or "main"
    elif registro_repo.status_code != 200:
        raise RuntimeError(f"GET /repos/{usuario}/{repo}: HTTP {registro_repo.status_code}")
    else:
        rama = registro_repo.json().get("default_branch") or "main"

    sello = datetime.now().strftime("%Y-%m-%d %H:%M")
    for origen, destino in plan:
        ruta = SALIDA / origen
        if not ruta.exists():
            continue
        contenido = base64.b64encode(ruta.read_bytes()).decode("ascii")
        actual = sesion.get(f"{API}/repos/{usuario}/{repo}/contents/{destino}",
                            params={"ref": rama}, timeout=20)
        if actual.status_code not in (200, 404):
            raise RuntimeError(f"GET contents/{destino}: HTTP {actual.status_code}")
        cuerpo = {"message": f"publicar {sello}", "content": contenido, "branch": rama}
        if actual.status_code == 200:
            cuerpo["sha"] = actual.json()["sha"]
        subido = sesion.put(f"{API}/repos/{usuario}/{repo}/contents/{destino}",
                            json=cuerpo, timeout=60)
        if subido.status_code not in (200, 201):
            raise RuntimeError(f"PUT contents/{destino}: HTTP {subido.status_code} "
                               f"{subido.text[:160]}")
        registrar(f"subido {destino} ({len(ruta.read_bytes()):,} bytes)")

    # Guardar huellas sólo si todo salió bien (si no, se reintenta al próximo)
    nuevo_estado = {destino: _huella(SALIDA / origen)
                    for origen, destino in ARCHIVOS if (SALIDA / origen).exists()}
    nuevo_estado["__usuario__"] = usuario
    estado_ruta.write_text(json.dumps(nuevo_estado, indent=2), encoding="utf-8")
    return _url_publica(proyecto, dominio)


def _url_publica(proyecto: str, dominio: str) -> str:
    """La URL que queda publicada: el dominio propio, o la de pages.dev."""
    if dominio:
        return f"https://{dominio}/"
    return f"https://{proyecto}.pages.dev/"


def principal(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publica la página en Cloudflare Pages.")
    parser.add_argument("--forzar", action="store_true",
                        help="sube todos los archivos aunque no hayan cambiado")
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--solo-pages", type=Path, metavar="CARPETA",
                        help="publicar la PWA completa desde esta carpeta, sin escribir en GitHub")
    args = parser.parse_args(argv)

    try:
        config = json.loads(args.config.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        registrar(f"No se pudo leer {args.config.name}: {exc}")
        return 1
    repo = str((config.get("github") or {}).get("repo") or REPO_POR_DEFECTO)
    nube = config.get("cloudflare") or {}
    proyecto = str(nube.get("proyecto") or PROYECTO_POR_DEFECTO)
    dominio = str(nube.get("dominio") or "").strip().strip("/")

    try:
        if args.solo_pages:
            salida = args.solo_pages.resolve()
            preparar_pagina(salida)
            if not all((salida / nombre).is_file() for nombre, _ in ARCHIVOS):
                raise RuntimeError("La PWA está incompleta")
            _publicar_cloudflare(proyecto, salida)
            return 0
        url = publicar(repo, args.forzar, proyecto, dominio)
    except RuntimeError as exc:
        registrar(f"ERROR AL PUBLICAR: {exc}")
        return 1
    except requests.RequestException as exc:
        registrar(f"ERROR DE RED AL PUBLICAR: {exc}")
        return 1
    if url:
        registrar(f"Publicado en {url}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(principal())
    except KeyboardInterrupt:
        print("\nCancelado.")
        sys.exit(130)
