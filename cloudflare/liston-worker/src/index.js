// Cloudflare Worker: mantiene fresco el listón local (Tiempo, Ruta 160,
// noticias) sin depender de la PC. Un Cron Trigger cada 15 minutos consulta
// las fuentes públicas y publica el snapshot en Supabase (liston_publico).
//
// La página (Cloudflare Pages) sigue leyendo liston_publico igual que antes.

import { recopilar, publicarListon } from './liston.js';

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(ejecutar(env));
  },

  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/health') {
      return json({ ok: true, worker: 'liston', ahora: new Date().toISOString() });
    }
    // Disparo manual (para probar sin esperar al cron). Requiere CRON_SECRET.
    if (url.pathname === '/run' && request.method === 'POST') {
      const esperado = env.CRON_SECRET || '';
      const dado = (request.headers.get('Authorization') || '').replace(/^Bearer\s+/i, '');
      if (!esperado || !iguales(dado, esperado)) {
        return new Response('No autorizado', { status: 401 });
      }
      try {
        return json(await ejecutar(env));
      } catch (error) {
        return json({ ok: false, error: String((error && error.message) || error) }, 500);
      }
    }
    return new Response(
      'Calendario · listón. GET /health · POST /run con Authorization: Bearer <CRON_SECRET>',
      { status: 404 });
  },
};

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
