// Lógica del listón local portada de edufacil/informacion_local.py.
// Sin dependencias: se puede ejecutar en Cloudflare Workers y en Node (pruebas).
//
// Fuentes públicas:
//  - Ruta 160: formulario público de Transporte Informa Biobío (AJAX).
//  - Clima: Open-Meteo para Coronel.
//  - Noticias: BioBioChile (regional; si no hay Coronel, nacional).
// Nunca inventa datos: si una fuente falla o está caducada, devuelve estado
// "error" o "sinreportes" con su texto honesto, igual que la versión Python.

export const BIOBIO = 'https://www.biobiochile.cl/lista/categorias/region-del-bio-bio';
export const BIOBIO_NACIONAL = 'https://www.biobiochile.cl/lista/categorias/nacional';
export const MAX_NOTICIAS = 10;
export const TRANSITO = 'https://biobio.transporteinforma.cl/estado-de-movilidad/';
export const AJAX_TRANSITO = 'https://biobio.transporteinforma.cl/wp-admin/admin-ajax.php';
export const METEO = 'https://api.open-meteo.com/v1/forecast';
const MESES = { enero: 1, febrero: 2, marzo: 3, abril: 4, mayo: 5, junio: 6, julio: 7,
  agosto: 8, septiembre: 9, octubre: 10, noviembre: 11, diciembre: 12 };
const ZONA = 'America/Santiago';
const HORA = 3600000;
const DIA = 86400000;

// ---------------------------------------------------------------- texto y fechas

export function texto(valor) {
  return String(valor ?? '').replace(/\s+/g, ' ').trim();
}

export function decodificar(fragmento) {
  return String(fragmento ?? '')
    .replace(/&#x([0-9a-f]+);/gi, (_, h) => String.fromCodePoint(parseInt(h, 16)))
    .replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
    .replace(/&nbsp;/gi, ' ').replace(/&lt;/gi, '<').replace(/&gt;/gi, '>')
    .replace(/&quot;/gi, '"').replace(/&#39;|&apos;/gi, "'").replace(/&amp;/gi, '&');
}

/** Texto visible de un fragmento HTML, con espacios colapsados. */
export function aTexto(fragmento) {
  return texto(decodificar(String(fragmento ?? '')
    .replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<[^>]*>/g, ' ')));
}

function offsetEn(ms, zona = ZONA) {
  const partes = new Intl.DateTimeFormat('en-US', { timeZone: zona, timeZoneName: 'longOffset' })
    .formatToParts(new Date(ms));
  const nombre = (partes.find(p => p.type === 'timeZoneName') || {}).value || 'GMT';
  const m = nombre.match(/GMT([+-])(\d{2}):(\d{2})/);
  if (!m) return 0;
  return (m[1] === '-' ? -1 : 1) * (Number(m[2]) * 60 + Number(m[3])) * 60000;
}

/** Instante (ms) de una hora local de Chile. */
export function instanteLocal(y, mes, d, h = 0, mi = 0, zona = ZONA) {
  const utc = Date.UTC(y, mes - 1, d, h, mi);
  let t = utc - offsetEn(utc, zona);
  t = utc - offsetEn(t, zona);
  return t;
}

/** Partes de fecha en Chile para un instante. */
export function fechaChile(ms, zona = ZONA) {
  const p = {};
  for (const parte of new Intl.DateTimeFormat('en-CA', { timeZone: zona, year: 'numeric',
    month: '2-digit', day: '2-digit' }).formatToParts(new Date(ms))) {
    p[parte.type] = parte.value;
  }
  return { y: Number(p.year), m: Number(p.month), d: Number(p.day),
    iso: `${p.year}-${p.month}-${p.day}` };
}

/** Fecha española tipo «Martes 27 Octubre, 2026 | 20:00» o «27 de octubre de 2026». */
export function fechaEs(valor, zona = ZONA) {
  const t = texto(valor).toLowerCase().normalize('NFC');
  const m = t.match(/(\d{1,2})\s+(?:de\s+)?([a-záéíóú]+),?\s+(?:de\s+)?(\d{4})(?:\s*\|\s*(\d{2}):(\d{2}))?/);
  if (!m || !(m[2] in MESES)) return null;
  const y = Number(m[3]), mes = MESES[m[2]], d = Number(m[1]);
  const h = Number(m[4] || 0), mi = Number(m[5] || 0);
  if (d < 1 || d > 31 || h > 23 || mi > 59) return null;
  const ms = instanteLocal(y, mes, d, h, mi, zona);
  const local = fechaChile(ms, zona);
  if (local.y !== y || local.m !== mes || local.d !== d) return null;
  return ms;
}

export function enlaceValido(url, dominio) {
  try {
    const u = new URL(url);
    return u.protocol === 'https:' && u.hostname === dominio && !u.username && !u.password
      && (!u.port || u.port === '443');
  } catch {
    return false;
  }
}

// ---------------------------------------------------------------- descarga

export async function descargar(url, opciones = {}) {
  const { metodo = 'GET', datos = null, parametros = null,
    agente = 'CalendarioScuola-Local/1.0', fetcher = fetch } = opciones;
  let destino = url;
  if (parametros) {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(parametros)) q.set(k, String(v));
    destino += (destino.includes('?') ? '&' : '?') + q.toString();
  }
  const control = new AbortController();
  const reloj = setTimeout(() => control.abort(), 20000);
  try {
    const init = { method: metodo, headers: { 'User-Agent': agente }, signal: control.signal };
    if (datos) {
      init.body = new URLSearchParams(datos).toString();
      init.headers['Content-Type'] = 'application/x-www-form-urlencoded;charset=UTF-8';
    }
    const respuesta = await fetcher(destino, init);
    if (!respuesta.ok) throw new Error('HTTP ' + respuesta.status);
    const buffer = await respuesta.arrayBuffer();
    if (buffer.byteLength > 2_000_000) throw new Error('Respuesta demasiado grande');
    let salida = new TextDecoder('utf-8').decode(buffer);
    if (salida.charCodeAt(0) === 0xfeff) salida = salida.slice(1);
    return salida;
  } finally {
    clearTimeout(reloj);
  }
}

// ---------------------------------------------------------------- estructura

const NOMBRES = {
  ruta: ['160', 'Ruta 160 · Coronel', 'Transporte Informa Biobío', TRANSITO],
  clima: ['☁', 'Tiempo en Coronel', 'Open-Meteo', 'https://open-meteo.com/'],
  noticias: ['BB', 'BioBioChile', 'BioBioChile', BIOBIO],
};
const VIGENCIA = { ruta: 3600, clima: 10800, noticias: 86400 };

export function base(tipo, ahoraMs) {
  const [icono, categoria, fuente, url] = NOMBRES[tipo];
  return { id: tipo, icono, categoria, fuente, url, estado: 'ok',
    consultado: new Date(ahoraMs).toISOString(), publicado: '', enlaces: [],
    vigencia_segundos: VIGENCIA[tipo] };
}

// ---------------------------------------------------------------- HTML

/** Bloques <div> con la clase indicada, con cierre balanceado. */
export function bloques(html, clase) {
  const salida = [];
  const apertura = new RegExp('<div\\b[^>]*class="[^"]*\\b' + clase + '\\b[^"]*"[^>]*>', 'gi');
  let m;
  while ((m = apertura.exec(html))) {
    const inicio = apertura.lastIndex;
    const etiqueta = /<(\/?)div\b[^>]*>/gi;
    etiqueta.lastIndex = inicio;
    let nivel = 1;
    let e;
    let cierre = -1;
    while ((e = etiqueta.exec(html))) {
      nivel += e[1] === '/' ? -1 : 1;
      if (nivel === 0) { cierre = e.index; break; }
    }
    if (cierre < 0) break;
    salida.push(html.slice(inicio, cierre));
    apertura.lastIndex = etiqueta.lastIndex;
  }
  return salida;
}

// ---------------------------------------------------------------- noticias

export function parsearNoticias(html, ahoraMs, { nacional = false } = {}) {
  const prefijo = nacional ? '/noticias/nacional/' : '/noticias/nacional/region-del-bio-bio/';
  const minimo = ahoraMs - 7 * DIA;
  const maximo = ahoraMs + 15 * 60000;
  const vistas = new Set();
  const noticias = [];
  for (const bloque of bloques(html, 'article-text-container')) {
    const enlaces = [...bloque.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)];
    const elegido = enlaces.find(e => decodificar(e[1]).includes(prefijo));
    if (!elegido) continue;
    const fechaHtml = bloque.match(/class="[^"]*article-date-hour[^"]*"[^>]*>([\s\S]*?)<\/[a-z]+>/i);
    if (!fechaHtml) continue;
    const url = decodificar(elegido[1]);
    const titulo = aTexto(elegido[2]).slice(0, 220);
    const publicada = fechaEs(aTexto(fechaHtml[1]));
    if (!titulo || publicada === null || !enlaceValido(url, 'www.biobiochile.cl')
        || vistas.has(url)) continue;
    if (publicada < minimo || publicada > maximo) continue;
    vistas.add(url);
    noticias.push({ titulo, url, fecha: new Date(publicada).toISOString(), _ms: publicada });
  }
  noticias.sort((a, b) => {
    const ca = a.titulo.toLowerCase().includes('coronel') ? 1 : 0;
    const cb = b.titulo.toLowerCase().includes('coronel') ? 1 : 0;
    return (cb - ca) || (b._ms - a._ms);
  });
  return noticias.slice(0, MAX_NOTICIAS).map(({ _ms, ...n }) => n);
}

export async function noticias(ahoraMs, fetcher = fetch) {
  const dato = base('noticias', ahoraMs);
  let titulares = parsearNoticias(await descargar(BIOBIO, { fetcher }), ahoraMs);
  let resumen = 'BioBioChile · Coronel y Región del Biobío. Títulos y enlaces a las publicaciones originales.';
  let alcance = 'regionales';
  if (!titulares.some(n => n.titulo.toLowerCase().includes('coronel'))) {
    // Si la fuente regional no aporta un titular reciente de Coronel, rotar
    // noticias verificadas de todo Chile, sin repetir datos antiguos.
    dato.url = BIOBIO_NACIONAL;
    alcance = 'nacionales';
    resumen = 'BioBioChile · Noticias de Chile. Títulos y enlaces a las publicaciones originales.';
    titulares = parsearNoticias(await descargar(BIOBIO_NACIONAL, { fetcher }), ahoraMs,
      { nacional: true });
  }
  if (!titulares.length) {
    dato.estado = 'sinreportes';
    dato.titulo = 'Sin titulares ' + alcance + ' recientes verificados';
    dato.resumen = 'La portada consultada no entregó titulares recientes con fecha verificable.';
    dato.detalle = 'Consulta BioBioChile para revisar otras publicaciones. No se muestran titulares inventados.';
    return dato;
  }
  const primero = titulares[0];
  dato.titulo = primero.titulo;
  dato.publicado = primero.fecha;
  dato.url = primero.url;
  dato.resumen = resumen;
  dato.detalle = '';
  dato.enlaces = titulares;
  return dato;
}

// ---------------------------------------------------------------- clima

export function numero(valor, minimo, maximo) {
  if (typeof valor !== 'number' || !Number.isFinite(valor) || valor < minimo || valor > maximo) {
    throw new Error('Dato meteorológico no válido');
  }
  return valor;
}

export function formato(valor) {
  return valor.toFixed(1).replace(/\.0$/, '').replace('.', ',');
}

function naiveUtcMs(valor) {
  const m = String(valor || '').match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?/);
  if (!m) throw new Error('Fecha meteorológica no válida');
  return Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]),
    Number(m[6] || 0));
}

function condicion(codigo) {
  if (codigo === 0 || codigo === 1) return 'despejado';
  if (codigo === 2 || codigo === 3) return 'nubosidad';
  if (codigo === 45 || codigo === 48) return 'niebla';
  if ((codigo >= 51 && codigo <= 67) || (codigo >= 80 && codigo <= 82)) return 'lluvia o llovizna';
  if ((codigo >= 71 && codigo <= 77) || codigo === 85 || codigo === 86) return 'nieve';
  if ([95, 96, 97, 99].includes(codigo)) return 'tormentas según el modelo';
  return 'condiciones sin descripción';
}

export async function tiempo(ahoraMs, fetcher = fetch) {
  const dato = base('clima', ahoraMs);
  const respuesta = JSON.parse(await descargar(METEO, { fetcher, parametros: {
    latitude: -37.03386, longitude: -73.14019, timezone: ZONA,
    current: 'temperature_2m,weather_code,precipitation,wind_speed_10m',
    daily: 'temperature_2m_max,temperature_2m_min,precipitation_probability_max',
    forecast_days: 3, temperature_unit: 'celsius', wind_speed_unit: 'kmh',
  } }));
  const actual = respuesta.current || {};
  const offset = numero(respuesta.utc_offset_seconds, -43200, 50400);
  const publicada = naiveUtcMs(actual.time) - offset * 1000;
  if (publicada < ahoraMs - 3 * HORA || publicada > ahoraMs + 30 * 60000) {
    throw new Error('Datos del tiempo fuera de vigencia');
  }
  const temperatura = numero(actual.temperature_2m, -80, 65);
  const viento = numero(actual.wind_speed_10m, 0, 500);
  const lluvia = numero(actual.precipitation, 0, 1000);
  const codigo = numero(actual.weather_code, 0, 99);
  const pronostico = [];
  const diario = respuesta.daily || {};
  const hoy = fechaChile(ahoraMs).iso;
  const limite = fechaChile(ahoraMs + 2 * DIA).iso;
  const fechas = Array.isArray(diario.time) ? diario.time.slice(0, 3) : [];
  for (let i = 0; i < fechas.length; i++) {
    const fecha = String(fechas[i]);
    if (!/^\d{4}-\d{2}-\d{2}$/.test(fecha) || fecha < hoy || fecha > limite) continue;
    try {
      const minima = numero(diario.temperature_2m_min[i], -80, 65);
      const maxima = numero(diario.temperature_2m_max[i], -80, 65);
      const prob = numero(diario.precipitation_probability_max[i], 0, 100);
      pronostico.push(`${fecha.slice(8, 10)}/${fecha.slice(5, 7)}: ${formato(minima)}–`
        + `${formato(maxima)} °C · probabilidad de lluvia ${Number(prob)}%`);
    } catch {
      // Un día incompleto no invalida el resto.
    }
  }
  dato.titulo = `Coronel: ${formato(temperatura)} °C · ${condicion(codigo)}`;
  dato.resumen = `Viento ${formato(viento)} km/h · precipitación ${formato(lluvia)} mm. `
    + 'Estimación de Open-Meteo, no alerta oficial.';
  dato.publicado = new Date(publicada).toISOString();
  dato.detalle = 'Tiempo estimado para Coronel por modelos meteorológicos.\n\n'
    + pronostico.join('\n')
    + '\n\nLas alertas oficiales de DMC/SENAPRED no están integradas en esta vista.';
  return dato;
}

// ---------------------------------------------------------------- ruta

export function parsearRuta(html, ahoraMs) {
  const tarjetas = bloques(html, 'card--state');
  const reportes = [];
  for (const tarjeta of tarjetas) {
    const sinIconos = tarjeta.replace(/<i\b[^>]*>[\s\S]*?<\/i>/gi, ' ');
    const contenido = aTexto(sinIconos);
    if (!contenido.toLowerCase().includes('coronel') || !/ruta\s*160/i.test(contenido)) continue;
    const caja = bloques(tarjeta, 'card--state__text')[0];
    if (!caja) continue;
    const fecha = fechaEs(aTexto(caja));
    if (fecha === null || fecha < ahoraMs - 24 * HORA || fecha > ahoraMs) continue;
    const enlace = tarjeta.match(/<a\b[^>]*href="([^"]+)"/i);
    if (!enlace || !enlaceValido(decodificar(enlace[1]), 'biobio.transporteinforma.cl')) continue;
    const desc = caja.match(/<p[^>]*>\s*<strong>\s*Descripci[oó]n\s*<\/strong>([\s\S]*?)<\/p>/i);
    let descripcion = desc ? aTexto(desc[1]) : contenido;
    descripcion = texto(descripcion.replace(/^Descripción\s*/i, ''));
    reportes.push({ titulo: descripcion.slice(0, 300), url: decodificar(enlace[1]),
      fecha: new Date(fecha).toISOString(), precision: 'dia', _ms: fecha });
  }
  reportes.sort((a, b) => b._ms - a._ms);
  return { reportes: reportes.slice(0, 3).map(({ _ms, ...r }) => r), cantidad: tarjetas.length };
}

export async function ruta(ahoraMs, fetcher = fetch) {
  const dato = base('ruta', ahoraMs);
  const respuesta = JSON.parse(await descargar(AJAX_TRANSITO, { fetcher, metodo: 'POST',
    datos: { action: 'get_incidents', zone_slug: 'zona-region-del-bio-bio',
      category_slug: '', number_posts: 24 } }));
  if (respuesta.success !== true || typeof respuesta.data !== 'string') {
    throw new Error('El servicio vial no entregó reportes');
  }
  const { reportes, cantidad } = parsearRuta(respuesta.data, ahoraMs);
  if (!cantidad) throw new Error('No se pudo reconocer el formato del servicio vial');
  if (!reportes.length) {
    dato.estado = 'sinreportes';
    dato.titulo = 'Ruta 160 · Coronel: sin reportes recientes verificados';
    dato.resumen = 'No apareció un reporte de las últimas 24 h para este sector en la lista '
      + 'consultada. No significa que la ruta esté despejada.';
    dato.detalle = `Se revisaron ${cantidad} reportes de la lista pública de Transporte Informa Biobío.\n`
      + 'Se filtró por Ruta 160 y Coronel y por fecha de publicación.\n'
      + 'La consulta no cubre todos los canales ni mide congestión en tiempo real. '
      + 'Revisa la fuente antes de viajar.';
  } else {
    dato.titulo = reportes[0].titulo;
    dato.publicado = reportes[0].fecha;
    dato.publicado_precision = 'dia';
    dato.resumen = 'Reporte publicado recientemente sobre Ruta 160 y Coronel. Su fecha no '
      + 'garantiza que el incidente continúe vigente.';
    dato.detalle = 'Reportes de la fuente consultada. Comprueba las actualizaciones y el '
      + 'término de cada incidente en la publicación original.';
    dato.enlaces = reportes;
    dato.url = reportes[0].url;
  }
  return dato;
}

// ---------------------------------------------------------------- recopilar

export async function recopilar(ahoraMs = Date.now(), fetcher = fetch) {
  const consultado = new Date(ahoraMs).toISOString();
  async function segura(tipo, fn) {
    try {
      const dato = await fn();
      dato.consultado = consultado;
      return dato;
    } catch {
      const dato = base(tipo, ahoraMs);
      dato.estado = 'error';
      dato.titulo = `${dato.categoria}: información no disponible`;
      dato.resumen = 'No pude consultar o validar esta fuente. No se muestran datos inventados '
        + 'ni información anterior como actual.';
      dato.detalle = 'Puedes abrir la fuente original e intentarlo de nuevo más tarde.';
      return dato;
    }
  }
  const [rutaL, climaL, noticiasL] = await Promise.all([
    segura('ruta', () => ruta(ahoraMs, fetcher)),
    segura('clima', () => tiempo(ahoraMs, fetcher)),
    segura('noticias', () => noticias(ahoraMs, fetcher)),
  ]);
  return { consultado, lecturas: [rutaL, climaL, noticiasL] };
}

// ---------------------------------------------------------------- publicar

/**
 * Publica el snapshot en Supabase (tabla liston_publico) con la service key.
 * Sólo escribe si la lectura nueva es más reciente que la guardada, igual que
 * la condición SQL del actualizador Python.
 */
export async function publicarListon(datos, env, fetcher = fetch) {
  const baseUrl = String(env.SUPABASE_URL || '').replace(/\/+$/, '');
  const clave = env.SUPABASE_SERVICE_ROLE_KEY;
  if (!baseUrl || !clave) {
    throw new Error('Faltan SUPABASE_URL o SUPABASE_SERVICE_ROLE_KEY');
  }
  const cabeceras = { apikey: clave, Authorization: 'Bearer ' + clave,
    'Content-Type': 'application/json' };
  const lector = await fetcher(baseUrl + '/rest/v1/liston_publico?select=datos&id=eq.true',
    { headers: cabeceras });
  if (!lector.ok) throw new Error('No se pudo leer liston_publico: HTTP ' + lector.status);
  const filas = await lector.json().catch(() => []);
  const actual = Array.isArray(filas) && filas[0] ? filas[0].datos : null;
  if (actual && actual.consultado
      && new Date(actual.consultado).getTime() >= new Date(datos.consultado).getTime()) {
    return { publicado: false, motivo: 'ya hay una lectura igual o más nueva' };
  }
  const escritor = await fetcher(baseUrl + '/rest/v1/liston_publico?on_conflict=id', {
    method: 'POST',
    headers: { ...cabeceras, Prefer: 'resolution=merge-duplicates,return=minimal' },
    body: JSON.stringify({ id: true, datos, actualizado: new Date().toISOString() }),
  });
  if (!escritor.ok) {
    const detalle = (await escritor.text().catch(() => '')).slice(0, 200);
    throw new Error('No se pudo publicar liston_publico: HTTP ' + escritor.status + ' ' + detalle);
  }
  return { publicado: true };
}
