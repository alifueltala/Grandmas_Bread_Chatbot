/* Pruebas de integración del controlador con APIs de voz simuladas.
 * No sustituyen la validación acústica con un micrófono y usuarios reales.
 * Ejecutar: node --test tests/voz.test.cjs
 */
const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const codigo = fs.readFileSync(path.join(__dirname, '../tienda/static/tienda/voz.js'), 'utf8');

function entorno({soporta = true, seguro = true, tts = true, rol = 'client', guardado = false} = {}) {
  function emisor(obj = {}) {
    const eventos = new Map();
    obj.addEventListener = (nombre, fn) => {
      const lista = eventos.get(nombre) || []; lista.push(fn); eventos.set(nombre, lista);
    };
    obj.dispatchEvent = evento => { (eventos.get(evento.type) || []).forEach(fn => fn(evento)); };
    return obj;
  }
  const ids = {};
  for (const id of ['gb-chat-mic', 'gb-voice-status', 'gb-voice-transcript', 'gb-voice-read', 'gb-voice-hands',
    'gb-voice-stop', 'gb-chat-panel', 'gb-voice-help', 'gb-voice-note']) {
    ids[id] = emisor({dataset: {}, hidden: false, checked: false, disabled: false, textContent: '', attrs: {},
      setAttribute(n, v) {this.attrs[n] = v;}});
  }
  const nav = [['ir a la tienda', '/']];
  if (rol === 'client') nav.push(['mis pedidos', '/mis-pedidos/']);
  if (rol === 'production') nav.push(['panel de planta', '/planta/'], ['lotes', '/planta/lotes/'],
    ['indicadores', '/planta/indicadores/'], ['cierre diario', '/planta/cierre/']);
  const botones = [...nav.map(([c, url]) => ({c, url})),
    ...['abrir chat', 'cerrar chat', 'repetir', 'detener', 'ayuda'].map(c => ({c}))]
    .map(({c, url}) => emisor({dataset: {vozComando: c, ...(url ? {vozUrl: url} : {})}}));
  ids['gb-voice-help'].querySelectorAll = () => botones;
  const envios = [], locales = [], reconocimientos = [], lecturas = [], navegaciones = [];
  const timers = new Map(); let serial = 0;
  const almacenamiento = new Map([['gb-voz-leer', guardado ? '1' : '0']]);
  const ventana = emisor({isSecureContext: seguro, location: {origin: 'http://localhost:8000', assign: url => navegaciones.push(url)}});
  const documento = emisor({getElementById: id => ids[id], hidden: false});
  class CustomEvent {constructor(type, opciones = {}) {this.type = type; this.detail = opciones.detail;}}
  class Reconocimiento {
    constructor() {reconocimientos.push(this);}
    start() {this.onstart?.();}
    stop() {this.onend?.();}
    abort() {this.abortado = true;}
    resultado(texto, final = true) {
      const r = [{transcript: texto}]; r.isFinal = final;
      this.onresult?.({results: [r], resultIndex: 0});
    }
    error(error) {this.onerror?.({error}); this.onend?.();}
  }
  const sintesis = emisor({speaking: false, cancelaciones: 0,
    getVoices: () => [{lang: 'en-US'}, {lang: 'es-MX', name: 'Español'}],
    speak(u) {this.speaking = true; lecturas.push(u);},
    cancel() {this.speaking = false; this.cancelaciones++;}
  });
  if (soporta) ventana.webkitSpeechRecognition = Reconocimiento;
  if (tts) {
    ventana.speechSynthesis = sintesis;
    ventana.SpeechSynthesisUtterance = class {constructor(text) {this.text = text;}};
  }
  let siguienteRespuesta = 'Respuesta del servidor';
  ventana.enviarMensajeChatbot = async mensaje => {
    envios.push(mensaje);
    ventana.dispatchEvent(new CustomEvent('chatbot:procesando', {detail: {activo: true}}));
    await Promise.resolve();
    const datos = {respuesta: siguienteRespuesta, sugerencias: [], enlaces: []};
    ventana.dispatchEvent(new CustomEvent('chatbot:respuesta', {detail: datos}));
    return datos;
  };
  ventana.addEventListener('chatbot:abrir', e => { ids['gb-chat-panel'].hidden = !e.detail.abierto; });
  ventana.addEventListener('chatbot:local', e => locales.push(e.detail.texto));
  vm.runInNewContext(codigo, {window: ventana, document: documento, CustomEvent, URL,
    localStorage: {getItem: k => almacenamiento.get(k), setItem: (k, v) => almacenamiento.set(k, v)},
    setTimeout: (fn, ms) => {const n = ++serial; timers.set(n, {fn, ms}); return n;},
    clearTimeout: n => timers.delete(n), console});
  const click = id => ids[id].dispatchEvent({type: 'click'});
  const change = (id, v) => {ids[id].checked = v; ids[id].dispatchEvent({type: 'change'});};
  const emitir = (nombre, detail) => ventana.dispatchEvent(new CustomEvent(nombre, {detail}));
  const timer = ms => {
    const item = [...timers].find(([, v]) => v.ms === ms);
    assert.ok(item, `Debe existir temporizador de ${ms} ms`);
    timers.delete(item[0]); item[1].fn();
  };
  const escuchar = texto => {
    click('gb-chat-mic');
    assert.ok(reconocimientos.length);
    reconocimientos.at(-1).resultado(texto);
  };
  const terminarLectura = () => {
    let n = lecturas.length - 1;
    for (let limite = 0; limite < 100 && sintesis.speaking; limite++) {
      const actual = lecturas[n]; sintesis.speaking = false; actual.onend?.(); n++;
    }
  };
  return {ids, ventana, documento, envios, locales, reconocimientos, lecturas, navegaciones, timers, almacenamiento,
    sintesis, emitir, click, change, timer, escuchar, terminarLectura,
    respuesta: t => {siguienteRespuesta = t;}};
}
const esperar = async () => {await Promise.resolve(); await Promise.resolve(); await Promise.resolve();};

test('dictado es-EC: intermedios visibles sin envío y un único resultado final', async () => {
  const e = entorno(); e.click('gb-chat-mic');
  const r = e.reconocimientos.at(-1);
  assert.equal(r.lang, 'es-EC'); assert.equal(r.interimResults, true);
  assert.equal(e.ids['gb-chat-mic'].dataset.state, 'escuchando');
  r.resultado('cuánto hay de pan', false);
  assert.equal(e.ids['gb-voice-transcript'].textContent, 'cuánto hay de pan');
  assert.equal(e.envios.length, 0);
  r.resultado('cuánto hay de pan de agua'); await esperar();
  assert.deepEqual(e.envios, ['cuánto hay de pan de agua']);
  assert.equal(e.ids['gb-chat-mic'].dataset.state, 'inactivo');
});

test('idioma no disponible: respaldo es-ES, sin enviar el dictado incompleto', async () => {
  const e = entorno(); e.click('gb-chat-mic');
  e.reconocimientos[0].error('language-not-supported');
  assert.equal(e.reconocimientos.length, 2);
  assert.equal(e.reconocimientos[1].lang, 'es-ES');
  e.reconocimientos[1].resultado('Hola'); await esperar();
  assert.deepEqual(e.envios, ['Hola']);
});

test('confirmaciones habladas exactas se convierten en sí; otras frases no', async () => {
  for (const entrada of ['sí', 'confirmo', 'dale', 'Sí.']) {
    const e = entorno(); e.emitir('chatbot:respuesta', {respuesta: '¿Confirmas? Sí/no.'});
    e.escuchar(entrada); await esperar(); assert.deepEqual(e.envios, ['sí']);
  }
  const e = entorno(); e.emitir('chatbot:respuesta', {respuesta: '¿Confirmas? Sí/no.'});
  e.escuchar('sí pero cambia la cantidad'); await esperar();
  assert.deepEqual(e.envios, ['sí pero cambia la cantidad']);
});

test('dale sin confirmación no se transforma, no/cancelar conservan la cancelación', async () => {
  for (const [entrada, salida] of [['dale', 'dale'], ['No.', 'no'], ['Cancelar', 'cancelar']]) {
    const e = entorno(); e.escuchar(entrada); await esperar(); assert.deepEqual(e.envios, [salida]);
  }
});

test('comandos de navegación permitidos son locales y los de otro rol se rechazan', async () => {
  const e = entorno(); e.escuchar('mis pedidos'); await esperar();
  assert.deepEqual(e.navegaciones, ['http://localhost:8000/mis-pedidos/']); assert.equal(e.envios.length, 0);
  const c = entorno(); c.escuchar('panel de planta'); await esperar();
  assert.equal(c.envios.length, 0); assert.equal(c.navegaciones.length, 0);
  assert.match(c.locales.at(-1), /no está disponible/);
  const p = entorno({rol: 'production'}); p.escuchar('cierre diario'); await esperar();
  assert.deepEqual(p.navegaciones, ['http://localhost:8000/planta/cierre/']); assert.equal(p.envios.length, 0);
});

test('ayuda lista únicamente comandos del rol y abrir/cerrar chat son locales', async () => {
  const e = entorno({rol: 'anon'}); e.escuchar('ayuda'); await esperar();
  assert.match(e.locales.at(-1), /ir a la tienda/); assert.doesNotMatch(e.locales.at(-1), /panel de planta|mis pedidos/);
  e.escuchar('cerrar chat'); await esperar(); assert.equal(e.ids['gb-chat-panel'].hidden, true);
  e.escuchar('abrir chat'); await esperar(); assert.equal(e.ids['gb-chat-panel'].hidden, false);
  assert.equal(e.envios.length, 0);
});

test('lectura elige español, limpia enlaces/símbolos y repetir no llama al servidor', async () => {
  const e = entorno({guardado: true});
  e.emitir('chatbot:respuesta', {respuesta: '• Pan: $0.25 → listo https://ejemplo.com/ruta # hola'});
  assert.equal(e.lecturas[0].voice.lang, 'es-MX');
  assert.doesNotMatch(e.lecturas[0].text, /https|→|•|#/);
  assert.match(e.lecturas[0].text, /dólares/);
  e.terminarLectura(); e.escuchar('repetir'); await esperar();
  assert.equal(e.envios.length, 0); assert.ok(e.lecturas.length > 1);
});

test('preferencia de lectura se guarda y desactivarla cancela síntesis', () => {
  const e = entorno(); e.change('gb-voice-read', true);
  assert.equal(e.almacenamiento.get('gb-voz-leer'), '1');
  e.emitir('chatbot:respuesta', {respuesta: 'Hola'});
  e.change('gb-voice-read', false);
  assert.equal(e.almacenamiento.get('gb-voz-leer'), '0'); assert.equal(e.sintesis.speaking, false);
});

test('manos libres pausa escucha durante síntesis y reanuda al finalizar', async () => {
  const e = entorno(); e.change('gb-voice-hands', true);
  assert.equal(e.ids['gb-voice-read'].checked, true);
  e.reconocimientos.at(-1).resultado('precio del pan'); await esperar();
  assert.equal(e.sintesis.speaking, true);
  assert.equal(e.reconocimientos.length, 1);
  e.terminarLectura(); e.timer(650);
  assert.equal(e.reconocimientos.length, 2);
  e.reconocimientos.at(-1).resultado('detener'); await esperar();
  assert.equal(e.ids['gb-voice-hands'].checked, false);
  assert.deepEqual(e.envios, ['precio del pan']);
});

test('pulsar micrófono en manos libres desactiva el modo y descarta eventos tardíos', async () => {
  const e = entorno(); e.change('gb-voice-hands', true);
  const r = e.reconocimientos.at(-1); e.click('gb-chat-mic');
  assert.equal(e.ids['gb-voice-hands'].checked, false); assert.equal(r.abortado, true);
  r.resultado('confirmo'); await esperar(); assert.equal(e.envios.length, 0);
});

test('escucha se detiene al enviar texto, cerrar ventana o cambiar de pestaña', () => {
  const e = entorno(); e.click('gb-chat-mic'); const r = e.reconocimientos.at(-1);
  e.emitir('chatbot:procesando', {activo: true}); assert.equal(r.abortado, true);
  e.emitir('chatbot:respuesta', {respuesta: 'Texto'});
  e.change('gb-voice-hands', true); e.documento.hidden = true;
  e.documento.dispatchEvent({type: 'visibilitychange'});
  assert.equal(e.ids['gb-voice-hands'].checked, false);
});

test('silencio agota timeout y no envía datos ni reinicia un bucle', () => {
  const e = entorno(); e.change('gb-voice-hands', true); e.timer(15000);
  assert.equal(e.envios.length, 0); assert.equal(e.ids['gb-voice-hands'].checked, false);
  assert.equal(e.ids['gb-chat-mic'].dataset.state, 'error');
});

test('errores de permisos, hardware, red y silencio producen mensajes y no envían', () => {
  for (const [error, patron] of [['not-allowed', /denegado/], ['audio-capture', /micrófono/],
    ['no-speech', /voz/], ['network', /internet/], ['service-not-allowed', /bloqueó/]]) {
    const e = entorno(); e.click('gb-chat-mic'); e.reconocimientos[0].error(error);
    assert.match(e.ids['gb-voice-status'].textContent, patron); assert.equal(e.envios.length, 0);
    assert.equal(e.ids['gb-chat-mic'].dataset.state, 'error');
  }
});

test('sin API se oculta micrófono y sin contexto seguro explica HTTPS/localhost', () => {
  const e = entorno({soporta: false}); assert.equal(e.ids['gb-chat-mic'].hidden, true);
  assert.equal(e.ids['gb-voice-hands'].disabled, true);
  const h = entorno({seguro: false}); h.click('gb-chat-mic');
  assert.match(h.ids['gb-voice-status'].textContent, /HTTPS o localhost/); assert.equal(h.reconocimientos.length, 0);
});

test('Alt+V inicia escucha; botón detener cancela lectura sin borrar chat', () => {
  const e = entorno(); let prevenido = false;
  e.ventana.dispatchEvent({type: 'keydown', altKey: true, code: 'KeyV', preventDefault: () => {prevenido = true;}});
  assert.equal(prevenido, true); assert.equal(e.reconocimientos.length, 1);
  e.click('gb-voice-stop'); assert.equal(e.ids['gb-chat-mic'].dataset.state, 'inactivo');
});
