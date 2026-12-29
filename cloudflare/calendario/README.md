# Actualización del calendario en Cloudflare

`calendario-rafa-tareas` se ejecuta a cada hora UTC y calcula la hora en
`America/Santiago`. En D1 reserva un solo turno y solicita por POST una
compilación de `calendario-rafa-motor` (Pages, rama `main` de GitHub).
El listón conserva su cron independiente cada 15 minutos.

| Hora local | Operación |
|---|---|
| 00 | Descargar, publicar y procesar fechas especiales |
| 08, 12, 16, 20 | Descargar, publicar y procesar avisos |
| Otras horas de 08 a 21 inclusive | Procesar avisos con la última descarga publicada |

Pages lee el código del repositorio. Desactivar compilaciones por push y vistas
previas. Directorio de salida **`salida-motor`**: contiene sólo un texto fijo.
La raíz del repositorio, `logs` y `salida` nunca deben ser directorios públicos.
El proyecto del sitio real es `calendarioscuolar`; `publicar.py --solo-pages`
sube únicamente los siete archivos de la PWA sin modificar el repositorio.
La copia estática de GitHub deja de actualizarse automáticamente.

Comando de compilación desde la raíz:

```sh
python -m pip install -q -r requirements.txt && python cloudflare/calendario/tareas.py
```

Secretos de producción de Pages: `CONFIG_JSON`, `CLOUDFLARE_ACCOUNT_ID`,
`CLOUDFLARE_API_TOKEN` (Pages: Edit) y `CLAVE_TAREAS` (compartida con el Worker).
La URL privada del hook está en D1. Proteger los permisos de escritura de `main`:
la próxima compilación ejecutará su código con los secretos de producción.
Los cambios en `worker.mjs` requieren `npx wrangler deploy --keep-vars` desde esta carpeta.

## Supervisión y recuperación

Desde esta carpeta, con Wrangler autenticado:

```sh
npx wrangler d1 execute calendario-rafa-estado --remote --command "SELECT activo, datetime(turno*3600,'unixepoch') AS inicio_utc, fase, resultado FROM calendario"
```

No mostrar `estado` ni `disparador`: contienen información privada. D1 guarda
el último JSON del calendario, las huellas de avisos, las fechas especiales y
las suscripciones caducas. Supabase sigue gestionando sus datos habituales.

- `pendiente`: Pages todavía no ha tomado el turno. Revisar la cola de builds.
  Si no hay una compilación en curso, durante esa misma hora se puede repetir
  la solicitud con `POST /reintentar` al Worker y `Authorization: Bearer …`.
  Para habilitarlo configurar temporalmente el secreto independiente
  `CLAVE_REINTENTO` y retirarlo después. La ruta conserva el plan original y
  rechaza turnos en ejecución o cerrados. Cada nueva solicitud puede consumir
  otra compilación de Pages.
- `ejecutando`: si se interrumpe después de empezar, se bloquean nuevos turnos
  para evitar repetir avisos. Verificar primero el historial de Pages y los envíos
  antes de reconciliar el estado y cambiar la fase a `cerrado`.
- `cerrado`: revisar `resultado`. `descarga_2` indica fallo de login. Si falló
  la descarga o la publicación se conserva el JSON anterior para los avisos.
  `ok` indica que los procesos terminaron, sin confirmar recepción en dispositivos.
- Para pausar entre turnos, `UPDATE calendario SET activo=0 WHERE id=1`.
  Para reanudar tras comprobar el estado, cambiar a `activo=1`. Evitar dos
  programadores simultáneos y no restaurar una caché antigua sobre D1.

Presupuesto: 15 builds al día, hasta 465 al mes. El plan Free ofrece
[500 compilaciones al mes](https://developers.cloudflare.com/pages/platform/limits/)
compartidas con otros proyectos; revisar el consumo antes de hacer pruebas adicionales.

Pruebas locales desde la raíz, sin usar credenciales ni red:

```sh
python -m unittest cloudflare.calendario.test_tareas
node cloudflare/calendario/test_worker.mjs
node cloudflare/liston-worker/test_liston_worker.mjs
```
