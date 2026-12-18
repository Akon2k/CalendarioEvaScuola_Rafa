# API de notas (EduFácil) para el Calendario Escolar

Función serverless en Python (Vercel) que consulta las notas de un alumno con
las credenciales de su apoderado y devuelve un JSON limpio a la pestaña
**Notas** de `https://calendarioscuolar.kamus.site/`.

## Por qué Vercel y no Cloudflare Workers / Supabase Edge

`edufacil.cl` está detrás de Cloudflare con protección anti-bots que bloquea
las peticiones de Node/undici y Deno (403 `cf-mitigated: challenge` o
`Attention Required!`). La pila TLS de Python (OpenSSL) sí pasa, por eso este
servicio usa el runtime Python de Vercel, con las mismas credenciales y el
mismo flujo que el scraper del calendario.

## Contrato

- `POST /api/notas` con `Content-Type: application/json`:
  `{ "rut": "12.345.678-9", "pass": "..." }`
- `200`:
  ```json
  {
    "ok": true,
    "periodos": [{ "codigo": 2067, "nombre": "SEGUNDO SEMESTRE", "desde": "06-07-2026", "hasta": "04-12-2026", "seleccionado": true }],
    "notas": [{ "codigo": 2067, "nombre": "SEGUNDO SEMESTRE", "desde": "...", "hasta": "...", "asignaturas": [], "situacion": {} }]
  }
  ```
- `POST /api/informes`:
  - Opciones del combobox: `{ "rut": "...", "pass": "...", "accion": "opciones" }`
    devuelve `opciones` (informes y certificados disponibles), `periodos` e
    `informes_personalidad`.
  - Descargar: `{ "rut": "...", "pass": "...", "accion": "descargar", "tipo": "1", "periodo": "2067" }`
    (para personalidad agregar `informe_uuid`; para traslado `fecha_retiro`
    en `YYYY-MM-DD` y `colegio`). Devuelve `{ ok, archivo, mime, nombre }` con
    el documento en base64; el navegador lo descarga (los PDF) o lo abre para
    imprimir (el certificado de estudios HTML).
- `401` credenciales rechazadas; `400` solicitud inválida; `413` cuerpo grande;
  `403` origen no permitido; `502` fallo al leer EduFácil.
- `GET /api/notas` responde `{ "ok": true, "servicio": "notas" }` para salud.
- `GET /` redirige a la página principal.

## Seguridad y privacidad

- No hay base de datos: ni credenciales, ni cookies, ni notas se guardan.
- Las cookies de EduFácil viven en memoria durante la petición y se descartan.
- No se registran credenciales ni cuerpos de solicitud en los logs.
- CORS restringido a `https://calendarioscuolar.kamus.site` y orígenes locales
  de prueba; los `POST` exigen una cabecera `Origin` permitida. (CORS no
  autentica llamadas servidor-a-servidor: antes de difundir la función
  masivamente conviene añadir un límite de intentos o un Captcha.)
- El navegador guarda RUT y contraseña solo si el apoderado marca «Recordar en
  este dispositivo»; quedan en `localStorage` de su navegador, nunca en el
  servidor.

## Desplegar

```powershell
cd vercel\notas-api
npx vercel deploy --prod
```

Requiere sesión de Vercel (`npx vercel login`). El proyecto de producción es
`https://vercel-notas-test.vercel.app`; la URL usada por la página está en
`edufacil/pagina.py` (`NOTAS_API`).

## Pruebas

```powershell
python -X utf8 test_notas.py
```

Las pruebas no hacen peticiones reales a EduFácil: simulan las respuestas HTTP.
