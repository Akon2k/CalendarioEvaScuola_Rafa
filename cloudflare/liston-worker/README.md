# Listón local en Cloudflare Workers

Mantiene fresco el listón de **Tiempo**, **Ruta 160** y **noticias** sin depender
de la PC. Un **Cron Trigger cada 15 minutos** consulta las fuentes públicas y
publica el snapshot en Supabase (`public.liston_publico`, `id = true`).
La página de Cloudflare Pages sigue leyendo esa misma tabla: no cambia el frontend.

Además, en el minuto 0 de cada hora UTC el Worker dispara el workflow de GitHub
Actions `calendario.yml` (`workflow_dispatch` con `automatico=si`) para bajar el
calendario y enviar avisos sin depender del cron `schedule` de GitHub (que no
estaba ejecutando corridas). Solo dispara a las 00:00 de Chile y de 08:00 a
21:00 de Chile; el plan detallado lo decide el workflow.

## Piezas

| Archivo | Qué hace |
|---|---|
| `src/liston.js` | Port de `edufacil/informacion_local.py`: descarga, parseo, vigencias, estados y publicación. Sin dependencias. |
| `src/index.js` | Worker: `scheduled` (cron del listón y disparo del calendario) y `fetch` (`GET /health`, `POST /run` y `POST /disparar` con `CRON_SECRET`). |
| `wrangler.toml` | Nombre `calendario-liston`, cron `*/15 * * * *`, `SUPABASE_URL` pública. |
| `test_liston_worker.mjs` | Pruebas sin red (`node test_liston_worker.mjs`). |

Variables y secretos:

- `SUPABASE_URL` (var, ya en `wrangler.toml`): `https://icblrmookmpmzpnjeeeh.supabase.co`.
- `SUPABASE_SERVICE_ROLE_KEY` (**secreto**): permite escribir en `liston_publico`.
  Sale de Supabase → Project Settings → API (o de tu `config.json` local). No va en el repo.
- `CRON_SECRET` (**secreto**, opcional): sólo para lanzar `POST /run` o `POST /disparar` a mano.
- `GITHUB_TOKEN` (**secreto**): token fine-grained de GitHub con permiso
  **Actions: Read and write** sobre `Akon2k/CalendarioEvaScuola_Rafa`. Necesario
  para disparar el workflow del calendario. Sin él, el cron del listón sigue
  funcionando pero el calendario no se dispara.

La publicación sólo escribe si la lectura nueva es más reciente que la guardada
(misma condición que el SQL del actualizador Python). Si una fuente falla, el
snapshot conserva su estado honesto (`error` / `sinreportes`), nunca inventa datos.

## Desplegar (una vez)

Desde esta carpeta, con Wrangler ya logueado (`npx wrangler login`):

```bash
npx wrangler secret put SUPABASE_SERVICE_ROLE_KEY
npx wrangler secret put GITHUB_TOKEN       # PAT fine-grained: Actions Read and write
npx wrangler secret put CRON_SECRET        # opcional; inventa una cadena larga
npx wrangler deploy
```

Para crear `GITHUB_TOKEN`: GitHub → Settings → Developer settings → Personal
access tokens → Fine-grained tokens → Generate new token; acceso solo al
repositorio `CalendarioEvaScuola_Rafa` y permiso **Actions: Read and write**.

`npx wrangler deploy` muestra la URL `https://calendario-liston.<subdominio>.workers.dev`
y registra el cron. Comprobar:

```bash
curl https://calendario-liston.<subdominio>.workers.dev/health
curl -X POST https://calendario-liston.<subdominio>.workers.dev/run \
     -H "Authorization: Bearer <CRON_SECRET>"
curl -X POST https://calendario-liston.<subdominio>.workers.dev/disparar \
     -H "Authorization: Bearer <CRON_SECRET>"
npx wrangler tail        # ver las corridas del cron
```

Después de la primera corrida, la fila `liston_publico` en Supabase debe tener
`actualizado` de hoy y la web dejará de decir «datos desactualizados».

## Qué esperar de las fuentes

- **Noticias**: BioBioChile regional; si no hay titular de Coronel, nacional.
- **Clima**: Open-Meteo para Coronel; se descarta si tiene más de 3 horas.
- **Ruta 160**: el formulario público de Transporte Informa. Cuando la fuente
  responde «No hay resultados para esta zona», el listón queda en `error`
  («información no disponible»), igual que la versión Python.
- Si Cloudflare recibe un bloqueo o reto de alguna fuente, se verá como `error`
  en `wrangler tail`; ahí hay que revisar la fuente o migrar ese scraping a una
  API. La lógica de reintentos no cambia: el cron vuelve a intentar a los 15 min.

## Costo y límites

El plan gratuito de Workers incluye 100 000 peticiones al día; este cron usa 96
corridas diarias y unas pocas peticiones salientes cada una. No requiere servidor
ni PC encendida.

## Volver atrás

`npx wrangler delete` borra el Worker y su cron. La PC puede seguir usando
`python actualizar_liston_local.py --una-vez --publicar` como antes.
