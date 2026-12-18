// Pruebas de la lógica del worker del listón, sin red.
// Uso: node test_liston_worker.mjs
import assert from 'node:assert/strict';
import {
  AJAX_TRANSITO, BIOBIO, BIOBIO_NACIONAL, MAX_NOTICIAS, METEO as METEO_URL,
  enlaceValido, fechaEs, instanteLocal, noticias, numero, parsearNoticias,
  parsearRuta, publicarListon, recopilar, ruta, tiempo,
} from './src/liston.js';
import { dispararCalendario } from './src/index.js';

const AHORA = instanteLocal(2026, 10, 27, 21, 30);   // 21:30 en Chile

function noticia(titulo, fecha, url) {
  return `<div class="article-text-container"><a href="${url}"><h2>${titulo}</h2></a>`
    + `<div class="article-date-hour">${fecha}</div></div>`;
}

const URL_REG = 'https://www.biobiochile.cl/noticias/nacional/region-del-bio-bio/2026/10/27/';
const HTML_NOTICIAS = (
  noticia('Noticias regionales', 'Martes 27 Octubre, 2026 | 20:00', URL_REG + 'regional.shtml')
  + noticia('Actividad en Coronel', 'Martes 27 Octubre, 2026 | 11:00', URL_REG + 'coronel.shtml')
  + noticia('No debe salir del futuro', 'Miércoles 28 Octubre, 2026 | 20:00', URL_REG + 'futura.shtml')
  + noticia('Muy antigua', 'Lunes 01 Junio, 2026 | 12:00', URL_REG + 'vieja.shtml')
  + noticia('Coronel insegura', 'Martes 27 Octubre, 2026 | 12:00',
    'https://evil.example/noticias/nacional/region-del-bio-bio/robo')
);

function tarjeta(fecha, sector = 'Ruta 160 - Coronel') {
  return `<div class="card--state"><div class="card--state__header">${sector}</div>
  <div class="card--state__text"><div><strong>Categoría:</strong> Trabajos <strong>${fecha}</strong></div>
  <p><strong>Descripción</strong> Obras informadas por la fuente.</p>
  <a href="https://biobio.transporteinforma.cl/estado-de-la-movilidad/informe/">Ver</a></div></div>`;
}

const METEO = {
  utc_offset_seconds: -10800,
  current: { time: '2026-10-27T21:00', temperature_2m: 12.4,
    wind_speed_10m: 8.2, precipitation: 0, weather_code: 3 },
  daily: { time: ['2026-10-27'], temperature_2m_min: [8],
    temperature_2m_max: [16], precipitation_probability_max: [20] },
};

function fetcherFalso(rutas) {
  const entradas = Object.entries(rutas).sort((a, b) => b[0].length - a[0].length);
  const llamadas = [];
  const fn = async (url, init = {}) => {
    llamadas.push({ url: String(url), method: init.method || 'GET', body: init.body || '' });
    for (const [clave, cuerpo] of entradas) {
      if (!String(url).startsWith(clave)) continue;
      if (cuerpo instanceof Error) throw cuerpo;
      if (cuerpo && typeof cuerpo === 'object' && 'status' in cuerpo) {
        return new Response(cuerpo.body || '', { status: cuerpo.status });
      }
      return new Response(typeof cuerpo === 'string' ? cuerpo : JSON.stringify(cuerpo),
        { status: 200 });
    }
    throw new Error('Destino imprevisto: ' + url);
  };
  fn.llamadas = llamadas;
  return fn;
}

// ---- noticias
const titulares = parsearNoticias(HTML_NOTICIAS, AHORA);
assert.deepEqual(titulares.map(n => n.titulo), ['Actividad en Coronel', 'Noticias regionales']);
assert.equal(titulares[0].fecha, new Date(instanteLocal(2026, 10, 27, 11, 0)).toISOString());

const regional = noticia('Actualidad del Biobío', 'Martes 27 Octubre, 2026 | 20:00', URL_REG + 'regional.shtml');
const nacional = (
  noticia('Noticias de Santiago', 'Martes 27 Octubre, 2026 | 20:30',
    'https://www.biobiochile.cl/noticias/nacional/region-metropolitana/2026/10/27/santiago.shtml')
  + noticia('Noticias de Coquimbo', 'Martes 27 Octubre, 2026 | 20:00',
    'https://www.biobiochile.cl/noticias/nacional/region-de-coquimbo/2026/10/27/coquimbo.shtml')
  + noticia('No incluir internacionales', 'Martes 27 Octubre, 2026 | 20:45',
    'https://www.biobiochile.cl/noticias/internacional/2026/10/27/internacional.shtml')
  + noticia('No incluir futuro', 'Miércoles 28 Octubre, 2026 | 20:00',
    'https://www.biobiochile.cl/noticias/nacional/chile/2026/10/28/futuro.shtml')
  + noticia('No incluir enlace ajeno', 'Martes 27 Octubre, 2026 | 20:00',
    'https://evil.example/noticias/nacional/2026/10/27/falsa.shtml')
);
for (const fuente of [regional, '', noticia('Coronel antigua', 'Lunes 01 Junio, 2026 | 12:00', URL_REG + 'antigua.shtml')]) {
  const falso = fetcherFalso({ [BIOBIO_NACIONAL]: nacional, [BIOBIO]: fuente });
  const respaldo = await noticias(AHORA, falso);
  assert.deepEqual(falso.llamadas.map(c => c.url), [BIOBIO, BIOBIO_NACIONAL]);
  assert.deepEqual(respaldo.enlaces.map(n => n.titulo), ['Noticias de Santiago', 'Noticias de Coquimbo']);
  assert.equal(respaldo.estado, 'ok');
  assert.match(respaldo.resumen, /Noticias de Chile/);
}
{
  const falso = fetcherFalso({ [BIOBIO]: HTML_NOTICIAS });
  const local = await noticias(AHORA, falso);
  assert.equal(falso.llamadas.length, 1);
  assert.equal(local.titulo, 'Actividad en Coronel');
  assert.equal(local.detalle, '');
}
{
  const falso = fetcherFalso({ [BIOBIO]: regional, [BIOBIO_NACIONAL]: '' });
  const vacio = await noticias(AHORA, falso);
  assert.equal(vacio.estado, 'sinreportes');
  assert.deepEqual(vacio.enlaces, []);
  assert.equal(vacio.url, BIOBIO_NACIONAL);
}
{
  const muchas = Array.from({ length: 15 }, (_, i) => noticia('Regional ' + i,
    'Martes 27 Octubre, 2026 | 20:00', URL_REG + 'regional-' + i + '.shtml')).join('');
  const coronel = noticia('Coronel tiene prioridad', 'Martes 27 Octubre, 2026 | 11:00',
    URL_REG + 'coronel-prioritaria.shtml');
  const seleccion = parsearNoticias(muchas + coronel + coronel, AHORA);
  assert.equal(MAX_NOTICIAS, 10);
  assert.equal(seleccion.length, 10);
  assert.equal(seleccion[0].titulo, 'Coronel tiene prioridad');
  assert.equal(new Set(seleccion.map(n => n.url)).size, 10);
}

// ---- fechas y enlaces
assert.equal(fechaEs('23 de octubre de 2026') !== null, true);
assert.equal(fechaEs('31 de febrero de 2026'), null);
assert.equal(fechaEs('Martes 27 Octubre, 2026 | 20:00'),
  instanteLocal(2026, 10, 27, 20, 0));
assert.equal(enlaceValido('https://www.biobiochile.cl.evil.example/', 'www.biobiochile.cl'), false);
assert.equal(enlaceValido('javascript:alert(1)', 'www.biobiochile.cl'), false);
assert.equal(enlaceValido('https://www.biobiochile.cl:8443/', 'www.biobiochile.cl'), false);
assert.equal(enlaceValido('https://www.biobiochile.cl/noticias/x', 'www.biobiochile.cl'), true);

// ---- ruta
{
  const html = tarjeta('27 de octubre de 2026') + tarjeta('26 de octubre de 2026')
    + tarjeta('27 de octubre de 2026', 'Otra comuna');
  const { reportes, cantidad } = parsearRuta(html, AHORA);
  assert.equal(cantidad, 3);
  assert.equal(reportes.length, 1);
  assert.equal(reportes[0].precision, 'dia');
  assert.equal(reportes[0].titulo, 'Obras informadas por la fuente.');
}
{
  const falso = fetcherFalso({ [AJAX_TRANSITO]: { success: true,
    data: tarjeta('26 de octubre de 2026') } });
  const dato = await ruta(AHORA, falso);
  assert.equal(falso.llamadas[0].method, 'POST');
  assert.match(falso.llamadas[0].body, /action=get_incidents/);
  assert.equal(dato.estado, 'sinreportes');
  assert.match(dato.resumen, /No significa/);
}

// ---- clima
{
  const falso = fetcherFalso({ [METEO_URL]: METEO });
  const dato = await tiempo(AHORA, falso);
  assert.match(dato.titulo, /12,4 °C/);
  assert.match(dato.resumen, /no alerta oficial/);
  const consulta = new URL(falso.llamadas[0].url);
  assert.equal(consulta.searchParams.get('latitude'), '-37.03386');
  assert.equal(consulta.searchParams.get('longitude'), '-73.14019');
  assert.match(dato.detalle, /27\/10: 8–16 °C · probabilidad de lluvia 20%/);
  assert.equal(dato.publicado, new Date(instanteLocal(2026, 10, 27, 21, 0)).toISOString());

  const viejo = structuredClone(METEO);
  viejo.current.time = '2025-10-27T21:00';
  await assert.rejects(() => tiempo(AHORA, fetcherFalso({ [METEO_URL]: viejo })),
    /fuera de vigencia/);
}

for (const valor of [true, null, '12', NaN, Infinity, 10000]) {
  assert.throws(() => numero(valor, -80, 65));
}

// ---- recopilar
{
  const falso = fetcherFalso({
    [BIOBIO]: HTML_NOTICIAS,
    [METEO_URL]: METEO,
    [AJAX_TRANSITO]: { success: true, data: tarjeta('26 de octubre de 2026') },
  });
  const datos = await recopilar(AHORA, falso);
  const porTipo = Object.fromEntries(datos.lecturas.map(d => [d.id, d]));
  assert.deepEqual(datos.lecturas.map(d => d.id), ['ruta', 'clima', 'noticias']);
  assert.equal(datos.consultado, new Date(AHORA).toISOString());
  assert.equal(porTipo.noticias.titulo, 'Actividad en Coronel');
  assert.match(porTipo.clima.titulo, /12,4 °C/);
  assert.equal(porTipo.ruta.estado, 'sinreportes');
  assert.ok(datos.lecturas.every(d => d.consultado === datos.consultado));
}
{
  const falso = fetcherFalso({
    [BIOBIO]: new Error('timeout'),
    [METEO_URL]: METEO,
    [AJAX_TRANSITO]: { success: true, data: tarjeta('26 de octubre de 2026') },
  });
  const parcial = Object.fromEntries((await recopilar(AHORA, falso)).lecturas.map(d => [d.id, d]));
  assert.equal(parcial.noticias.estado, 'error');
  assert.equal(parcial.clima.estado, 'ok');
}
{
  const falso = fetcherFalso({
    [BIOBIO]: new Error('timeout'),
    [METEO_URL]: new Error('timeout'),
    [AJAX_TRANSITO]: new Error('timeout'),
  });
  const fallos = (await recopilar(AHORA, falso)).lecturas;
  assert.ok(fallos.every(d => d.estado === 'error' && /no disponible/.test(d.titulo)));
}

// ---- publicar en Supabase
const ENV = { SUPABASE_URL: 'https://ejemplo.supabase.co', SUPABASE_SERVICE_ROLE_KEY: 'service-prueba' };
const DATOS = { consultado: new Date(AHORA).toISOString(), lecturas: [] };
{
  const llamadas = [];
  const falso = async (url, init = {}) => {
    llamadas.push({ url: String(url), init });
    if ((init.method || 'GET') === 'GET') return new Response('[]', { status: 200 });
    return new Response('', { status: 201 });
  };
  const r = await publicarListon(DATOS, ENV, falso);
  assert.equal(r.publicado, true);
  assert.equal(llamadas.length, 2);
  assert.equal(llamadas[0].init.headers.apikey, 'service-prueba');
  assert.equal(llamadas[1].init.method, 'POST');
  assert.match(llamadas[1].url, /on_conflict=id/);
  assert.match(llamadas[1].init.headers.Prefer, /resolution=merge-duplicates/);
  const cuerpo = JSON.parse(llamadas[1].init.body);
  assert.equal(cuerpo.id, true);
  assert.equal(cuerpo.datos.consultado, DATOS.consultado);
  assert.ok(cuerpo.actualizado);
}
{
  const masNuevo = { consultado: new Date(AHORA + 60000).toISOString(), lecturas: [] };
  const llamadas = [];
  const falso = async (url, init = {}) => {
    llamadas.push(String(url));
    return new Response(JSON.stringify([{ datos: masNuevo }]), { status: 200 });
  };
  const r = await publicarListon(DATOS, ENV, falso);
  assert.equal(r.publicado, false);
  assert.equal(llamadas.length, 1);
}
{
  const falso = async (url, init = {}) => {
    if ((init.method || 'GET') === 'GET') return new Response('[]', { status: 200 });
    return new Response('permiso denegado', { status: 403 });
  };
  await assert.rejects(() => publicarListon(DATOS, ENV, falso), /HTTP 403/);
  await assert.rejects(() => publicarListon(DATOS, { SUPABASE_URL: '' }, falso), /Faltan/);
}

{
  const llamadas = [];
  const falso = async (url, init = {}) => {
    llamadas.push({ url: String(url), init });
    return new Response(null, { status: 204 });
  };
  const env = { GITHUB_TOKEN: 'token-de-prueba' };
  const r = await dispararCalendario({ scheduledTime: Date.parse('2026-12-18T03:00:00Z') }, env, falso);
  assert.equal(r.ok, true);
  assert.equal(r.disparado, true);
  assert.equal(llamadas.length, 1);
  assert.equal(llamadas[0].init.method, 'POST');
  assert.equal(llamadas[0].url,
    'https://api.github.com/repos/Akon2k/CalendarioEvaScuola_Rafa/actions/workflows/calendario.yml/dispatches');
  assert.equal(llamadas[0].init.headers.Authorization, 'Bearer token-de-prueba');
  const cuerpo = JSON.parse(llamadas[0].init.body);
  assert.equal(cuerpo.ref, 'main');
  assert.equal(cuerpo.inputs.automatico, 'si');
  // 08:00 Chile (11:00 UTC) y 13:00 Chile (16:00 UTC, sólo avisos) también.
  for (const hora of ['2026-12-18T11:00:00Z', '2026-12-18T16:00:00Z']) {
    const ok = await dispararCalendario({ scheduledTime: Date.parse(hora) }, env, falso);
    assert.equal(ok.disparado, true);
  }
  // :15 no dispara; 01:00 y 22:00 Chile no tienen tareas.
  assert.equal((await dispararCalendario({ scheduledTime: Date.parse('2026-12-18T03:15:00Z') }, env, falso)).motivo, 'fuera-de-hora');
  assert.equal((await dispararCalendario({ scheduledTime: Date.parse('2026-12-18T04:00:00Z') }, env, falso)).motivo, 'hora-sin-tareas');
  assert.equal((await dispararCalendario({ scheduledTime: Date.parse('2026-12-18T01:00:00Z') }, env, falso)).motivo, 'hora-sin-tareas');
  assert.equal((await dispararCalendario({ scheduledTime: Date.parse('2026-12-18T03:00:00Z') }, {}, falso)).motivo, 'sin-github-token');
  const falla = async () => new Response('denegado', { status: 403 });
  await assert.rejects(
    () => dispararCalendario({ scheduledTime: Date.parse('2026-12-18T03:00:00Z') }, env, falla),
    /GitHub workflow_dispatch HTTP 403/);
}

console.log('TODO OK: noticias, ruta, clima, recopilar, publicación del listón y disparo del calendario');
