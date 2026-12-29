import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { DatabaseSync } from 'node:sqlite';
import { timingSafeEqual } from 'node:crypto';
import worker, { plan, programar } from './worker.mjs';

const db = new DatabaseSync(':memory:');
db.exec(readFileSync(new URL('./estado.sql', import.meta.url), 'utf8'));
const env = {
  DB: { prepare: sql => ({ first: campo => campo ? db.prepare(sql).get()[campo] : db.prepare(sql).get(),
    bind: (...args) => ({ first: () => db.prepare(sql).get(...args) }) }) },
  CLAVE_TAREAS: 'prueba',
};
db.exec(`INSERT INTO disparador VALUES (1,'https://api.cloudflare.com/client/v4/pages/webhooks/deploy_hooks/prueba')`);
crypto.subtle.timingSafeEqual = timingSafeEqual;
const ms = Date.parse('2026-12-28T15:00Z');
Date.now = () => ms;
for (const inicio of ['2026-12-28T03:00Z', '2026-06-28T04:00Z']) {
  const planes = Array.from({ length: 24 }, (_, h) => plan(Date.parse(inicio) + h * 3600000)).filter(Boolean);
  assert.equal(planes.length, 15);
  assert.deepEqual(planes.filter(p => p.descargar).map(p => p.hora), [0, 8, 12, 16, 20]);
  assert.deepEqual(planes.filter(p => p.especiales).map(p => p.hora), [0]);
}
const llamar = (ruta, datos = {}, clave = 'prueba') => worker.fetch(new Request(`https://test.invalid/${ruta}`, {
  method: 'POST', headers: { Authorization: `Bearer ${clave}` }, body: JSON.stringify(datos),
}), env);
let llamadas = 0;
const enviar = async (url, opciones) => {
  assert.equal(opciones.headers['User-Agent'], 'CalendarioScuola/1.0');
  assert.equal(opciones.body, '');
  assert.equal(opciones.redirect, 'manual');
  llamadas++;
  return Response.json({ success: true });
};
assert.equal((await llamar('reintentar')).status, 404);
assert.equal((await llamar('tomar', {}, 'falso')).status, 404);
db.exec("UPDATE calendario SET estado='inicial'");
await programar(ms, env, enviar);
assert.equal(llamadas, 0);
db.exec('UPDATE calendario SET activo=1');
await programar(ms, env, enviar);
await programar(ms, env, enviar);
assert.equal(llamadas, 1);
const turno = await (await llamar('tomar')).json();
assert.equal(turno.estado, 'inicial');
assert.equal((await (await llamar('tomar')).json()).tarea, null);
assert.equal((await llamar('importar', { estado: 'anterior' })).status, 409);
const cierre = { turno: turno.turno, estado: 'nuevo', resultado: 'ok' };
assert.equal((await llamar('cerrar', cierre)).status, 200);
assert.equal((await llamar('cerrar', cierre)).status, 409);
assert.equal(db.prepare('SELECT estado FROM calendario').get().estado, 'nuevo');
// El reintento sólo se habilita con una clave independiente y un turno pendiente.
env.CLAVE_REINTENTO = 'recuperacion';
assert.equal((await llamar('reintentar', {}, 'recuperacion')).status, 409);
assert.equal((await llamar('tomar', {}, 'recuperacion')).status, 404);
const siguiente = ms + 3600000;
Date.now = () => siguiente;
await assert.rejects(programar(siguiente, env, async () => Response.redirect('https://test.invalid/')),
  /Pages HTTP 302/);
assert.equal(db.prepare('SELECT fase FROM calendario').get().fase, 'pendiente');
const original = globalThis.fetch;
try {
  globalThis.fetch = enviar;
  assert.equal((await llamar('reintentar', {}, 'recuperacion')).status, 200);
  assert.equal(llamadas, 2);
  const recuperado = await (await llamar('tomar')).json();
  assert.equal(recuperado.estado, 'nuevo');
  assert.equal(recuperado.tarea.descargar, false);
  assert.equal((await llamar('reintentar', {}, 'recuperacion')).status, 409);
} finally {
  globalThis.fetch = original;
}
console.log('OK: horarios, acceso, pausa, estado y exclusión de duplicados');
