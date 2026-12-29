// El hook sólo arranca el build. D1 decide qué build puede ejecutar un turno.
const reloj = new Intl.DateTimeFormat('es-CL', {
  timeZone: 'America/Santiago', hourCycle: 'h23', hour: '2-digit',
});
const hookValido = /^https:\/\/api\.cloudflare\.com\/client\/v4\/pages\/webhooks\/deploy_hooks\/[\w-]+$/;

export function plan(ms) {
  const hora = Number(reloj.format(new Date(ms)));
  if (hora !== 0 && (hora < 8 || hora > 21)) return null;
  return { hora, descargar: [0, 8, 12, 16, 20].includes(hora), especiales: hora === 0 };
}

export async function programar(ms, env, enviar = fetch) {
  const tarea = plan(ms);
  if (!tarea) return;
  const turno = Math.floor(ms / 3600000);
  const reservado = await env.DB.prepare(
    `UPDATE calendario SET turno=?, fase='pendiente', resultado=NULL
     WHERE id=1 AND activo=1 AND estado IS NOT NULL AND turno<?
     AND fase!='ejecutando' RETURNING turno`
  ).bind(turno, turno).first();
  if (!reservado) {
    console.log('Turno omitido: pausa, duplicado o ejecución sin confirmar');
    return;
  }
  await solicitarBuild(env, enviar);
  console.log(`Turno ${turno} de las ${tarea.hora}:00 solicitado`);
}

async function solicitarBuild(env, enviar = fetch) {
  const hook = env.PAGES_HOOK || await env.DB.prepare('SELECT hook FROM disparador WHERE id=1').first('hook');
  if (!hookValido.test(hook)) {
    throw Error('Falta configurar el hook de Pages');
  }
  let r;
  try {
    r = await enviar(hook, {
      method: 'POST', redirect: 'manual', body: '',
      headers: { 'User-Agent': 'CalendarioScuola/1.0', 'Content-Type': 'application/x-www-form-urlencoded' },
    });
  } catch (e) {
    const causa = String(e.message).replaceAll(hook, 'Pages').replaceAll(hook.split('/').pop(), '[privado]');
    throw Error(`No se pudo contactar con Pages: ${causa.slice(0, 140)}`);
  }
  if (!r.ok) throw Error(`Pages HTTP ${r.status}`);
  const datos = await r.json().catch(() => null);
  if (!datos?.success) throw Error('Pages no confirmó la solicitud');
  return r.status;
}

function respuesta(datos, status = 200) {
  return Response.json(datos, { status, headers: { 'Cache-Control': 'no-store' } });
}

export default {
  scheduled(event, env, ctx) {
    ctx.waitUntil(programar(event.scheduledTime, env));
  },
  async fetch(request, env) {
    const ruta = new URL(request.url).pathname;
    const secreto = ruta === '/reintentar' ? env.CLAVE_REINTENTO : env.CLAVE_TAREAS;
    const auth = request.headers.get('Authorization') || '';
    const encoder = new TextEncoder();
    const esperado = encoder.encode(`Bearer ${secreto}`);
    const recibido = encoder.encode(auth);
    if (request.method !== 'POST' || !secreto || recibido.length !== esperado.length ||
        !crypto.subtle.timingSafeEqual(recibido, esperado)) {
      return new Response(null, { status: 404 });
    }
    const db = env.DB;
    if (ruta === '/reintentar') {
      const turno = Math.floor(Date.now() / 3600000);
      const pendiente = await db.prepare(
        `SELECT turno FROM calendario WHERE id=1 AND activo=1 AND fase='pendiente' AND turno=?`
      ).bind(turno).first();
      if (!pendiente) return respuesta({ ok: false }, 409);
      try {
        return respuesta({ ok: true, status: await solicitarBuild(env) });
      } catch (e) {
        return respuesta({ ok: false, error: e.message }, 502);
      }
    }
    if (ruta === '/tomar') {
      const turno = Math.floor(Date.now() / 3600000);
      const verificar = await db.prepare(
        `UPDATE calendario SET fase='verificando' WHERE id=1 AND activo=0
         AND fase='verificar' AND turno=0 RETURNING estado`
      ).first();
      if (verificar) return respuesta({ turno: 0, verificar: true, estado: verificar.estado });
      const fila = await db.prepare(
        `UPDATE calendario SET fase='ejecutando' WHERE id=1 AND activo=1
         AND fase='pendiente' AND turno=? RETURNING estado`
      ).bind(turno).first();
      if (!fila) return respuesta({ tarea: null });
      return respuesta({ turno, tarea: plan(turno * 3600000), estado: fila.estado });
    }
    const datos = await request.json();
    if (typeof datos.estado !== 'string' || !datos.estado || datos.estado.length > 1000000) {
      return respuesta({}, 400);
    }
    let fila;
    if (ruta === '/cerrar' && /^[a-z0-9_,-]{1,80}$/.test(datos.resultado)) {
      fila = await db.prepare(
        `UPDATE calendario SET estado=?, fase='cerrado', resultado=?
         WHERE id=1 AND turno=? AND fase IN ('ejecutando','verificando') RETURNING id`
      ).bind(datos.estado, datos.resultado, datos.turno).first();
    }
    return respuesta({ ok: !!fila }, fila ? 200 : 409);
  },
};
