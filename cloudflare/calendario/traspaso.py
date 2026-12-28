"""Traspaso único desde el entorno de Actions. No registra cuerpos ni credenciales."""
import json
import os
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from tareas import RAIZ, empaquetar, llamar

PROYECTO = "calendario-rafa-motor"
REPO = "CalendarioEvaScuola_Rafa"


def pages(metodo, ruta="", datos=None):
    base = "https://api.cloudflare.com/client/v4/accounts/" + os.environ["CLOUDFLARE_ACCOUNT_ID"]
    req = Request(base + "/pages/projects" + ruta, method=metodo, headers={
        "Authorization": "Bearer " + os.environ["CLOUDFLARE_API_TOKEN"],
        "Content-Type": "application/json",
    }, data=json.dumps(datos).encode() if datos else None)
    try:
        with urlopen(req, timeout=45) as r:
            return json.load(r)["result"]
    except HTTPError as exc:
        if metodo == "GET" and exc.code == 404:
            return None
        errores = json.load(exc).get("errors", [])
        print("Pages HTTP", exc.code, "códigos", [e.get("code") for e in errores])
        raise


def traspaso():
    estado = empaquetar(RAIZ)
    print("Estado validado")
    if json.loads(os.environ["CONFIG_JSON"])["cloudflare"]["proyecto"] != "calendarioscuolar":
        raise ValueError("Destino inesperado")
    if not pages("GET", "/calendarioscuolar"):
        raise ValueError("Cuenta inesperada")
    ruta = "/" + PROYECTO
    proyecto = pages("GET", ruta)
    if not proyecto:
        print("Vinculando Pages con la rama principal")
        proyecto = pages("POST", datos={
            "name": PROYECTO, "production_branch": "main",
            "source": {"type": "github", "config": {
                "owner": "Akon2k", "repo_name": REPO, "production_branch": "main",
                "production_deployments_enabled": False, "preview_deployment_setting": "none",
                "pr_comments_enabled": False,
            }},
            "build_config": {
                "build_command": "python -m pip install -q -r requirements.txt && python cloudflare/calendario/tareas.py",
                "destination_dir": "salida-motor",
            },
        })
    origen = proyecto["source"]["config"]
    if (origen["owner"].lower() != "akon2k" or origen["repo_name"].lower() != REPO.lower()
            or proyecto["production_branch"] != "main"
            or origen["preview_deployment_setting"] != "none"
            or origen["production_deployments_enabled"]
            or proyecto["build_config"]["destination_dir"].strip("/") != "salida-motor"):
        raise ValueError("Verificar proyecto")
    print("Origen y rama verificados")
    variables = {k: {"type": "secret_text", "value": os.environ[k]} for k in (
        "CONFIG_JSON", "CLAVE_TAREAS", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN")}
    variables["PYTHON_VERSION"] = {"type": "plain_text", "value": "3.12"}
    variables["NODE_VERSION"] = {"type": "plain_text", "value": "22"}
    pages("PATCH", ruta, {"deployment_configs": {"production": {"env_vars": variables}}})
    print("Secretos cargados en producción")
    llamar("/importar", estado=estado)
    print("Estado importado en D1")
    if not proyecto.get("deployment_hooks"):
        print("Configurando disparador")
        hook = pages("POST", ruta + "/deploy_hooks", {"name": "calendario-horario", "branch": "main"})
        if "url" not in hook:
            print("Campos del disparador:", list(hook.keys()))
        llamar("/hook", hook=hook["url"])
        print("Disparador configurado")
        with urlopen(Request(hook["url"], data=b"", headers={"User-Agent": "CalendarioScuola/1.0"}), timeout=30) as r:
            print("Build de validación solicitado:", r.status)


if __name__ == "__main__":
    try:
        traspaso()
    except Exception as exc:
        print("Traspaso detenido:", type(exc).__name__, getattr(exc, "code", ""))
        sys.exit(1)
