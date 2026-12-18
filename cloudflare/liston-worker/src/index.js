// Cloudflare Worker: mantiene fresco el listón local (Tiempo, Ruta 160,
// noticias) sin depender de la PC. Un Cron Trigger cada 15 minutos consulta
// las fuentes públicas y publica el snapshot en Supabase (liston_publico).
// Además, al inicio de cada hora UTC (00, 15, 30 y 45) dispara el workflow de
// GitHub Actions que baja el calendario y envía los avisos, porque el cron
// `schedule` propio de GitHub Actions no estaba ejecutando corridas.
//
// La página (Cloudflare Pages) sigue leyendo liston_publico igual que antes.

import { recopilar, publicarListon } from './liston.js';

const REPO_GITHUB = 'Akon2k/CalendarioEvaScuola_Rafa';
const WORKFLOW_GITHUB = 'calendario.yml';

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(Promise.all([
      ejecutar(env).catch((error) => {
        console.error('liston error:', String((error && error.message) || error));
      }),
      dispararCalendario(event, env)
        .then((r) => {
          console.log('calendario:', r && r.disparado ? 'disparado' : (r && r.motivo) || 'sin accion');
        })
        .catch((error) => {
          console.error('calendario dispatch error:', String((error && error.message) || error));
        }),
    ]));
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/health') {
      return json({ ok: true, worker: 'liston', ahora: new Date().toISOString() });
    }
    // Disparo manual (para probar sin esperar al cron). Requiere CRON_SECRET.
    if ((url.pathname === '/run' || url.pathname === '/disparar') && request.method === 'POST') {
      if (!autorizado(request, env)) {
        return new Response('No autorizado', { status: 401 });
      }
      try {
        if (url.pathname === '/disparar') {
          return json(await dispararCalendario(null, env, fetch, true));
        }
        return json(await ejecutar(env));
      } catch (error) {
        return json({ ok: false, error: String((error && error.message) || error) }, 500);
      }
    }
    return new Response(
      'Calendario · listón. GET /health · POST /run y /disparar con Authorization: Bearer <CRON_SECRET>',
      { status: 404 });
  },
};

function autorizado(request, env) {
  const esperado = env.CRON_SECRET || '';
  const dado = (request.headers.get('Authorization') || '').replace(/^Bearer\s+/i, '');
  return Boolean(esperado) && iguales(dado, esperado);
}

function horaChile(ms) {
  try {
    const partes = new Intl.DateTimeFormat('en-US', {
      timeZone: 'America/Santiago', hour: '2-digit', hourCycle: 'h23',
    }).formatToParts(new Date(ms));
    const hora = partes.find((p) => p.type === 'hour');
    return hora ? Number(hora.value) : -1;
  } catch (error) {
    return -1;
  }
}

// Dispara el workflow de GitHub Actions cada hora UTC en los momentos útiles:
// 00:00 Chile (scrapeo + avisos de fecha fija) y de 08 a 21 Chile (avisos y
// scrapeo a las 08, 12, 16 y 20). El plan fino lo decide el propio workflow.
export async function dispararCalendario(event, env, fetcher = fetch, forzar = false) {
  const cuando = new Date(event && event.scheduledTime != null ? event.scheduledTime : Date.now());
  if (!forzar && cuando.getUTCMinutes() !== 0) {
    return { ok: false, motivo: 'fuera-de-hora' };
  }
  const hora = horaChile(cuando.getTime());
  if (!forzar && !(hora === 0 || (hora >= 8 && hora <= 21))) {
    return { ok: false, motivo: 'hora-sin-tareas', hora };
  }
  const token = env && env.GITHUB_TOKEN;
  if (!token) {
    return { ok: false, motivo: 'sin-github-token' };
  }
  const repo = (env && env.GITHUB_REPO) || REPO_GITHUB;
  const workflow = (env && env.GITHUB_WORKFLOW) || WORKFLOW_GITHUB;
  const url = `https://api.github.com/repos/${repo}/actions/workflows/${workflow}/dispatches`;
  const respuesta = await fetcher(url, {
    method: 'POST',
    headers: {
      'Authorization': `Bearer ${token}`,
      'Accept': 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'CalendarioEvaScuola-Liston',
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({
      ref: (env && env.GITHUB_REF) || 'main',
      inputs: { automatico: 'si' },
    }),
  });
  if (!respuesta.ok) {
    let detalle = '';
    try { detalle = (await respuesta.text()).slice(0, 160); } catch (error) { detalle = ''; }
    throw new Error(`GitHub workflow_dispatch HTTP ${respuesta.status}${detalle ? ': ' + detalle : ''}`);
  }
  return { ok: true, disparado: true, horaChile: hora };
}

async function ejecutar(env) {
  const datos = await recopilar();
  const resultado = await publicarListon(datos, env);
  const estados = datos.lecturas.map(l => `${l.id}:${l.estado}`).join(', ');
  console.log(`liston ${datos.consultado} · ${estados} · `
    + (resultado.publicado ? 'publicado' : resultado.motivo));
  return { ok: true, consultado: datos.consultado, estados, ...resultado };
}

function json(objeto, status = 200) {
  return new Response(JSON.stringify(objeto), {
    status,
    headers: { 'Content-Type': 'application/json; charset=utf-8' },
  });
}

function iguales(a, b) {
  const x = String(a || ''), y = String(b || '');
  let distinto = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    distinto |= (x.charCodeAt(i) || 0) ^ (y.charCodeAt(i) || 0);
  }
  return distinto === 0;
}
