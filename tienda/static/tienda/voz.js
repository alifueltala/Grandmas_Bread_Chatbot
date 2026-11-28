/* Control de voz de Grandma's Bread. Solo APIs del navegador; sin claves ni SDK.
 * La API del navegador puede procesar el audio mediante su propio proveedor.
 * Navegación y controles son locales. Los datos se cambian solo desde Django.
 */
(function () {
  'use strict';
  const porId = id => document.getElementById(id);
  const mic = porId('gb-chat-mic');
  if (!mic) return;
  const estado = porId('gb-voice-status');
  const transcripcion = porId('gb-voice-transcript');
  const leer = porId('gb-voice-read');
  const manos = porId('gb-voice-hands');
  const parar = porId('gb-voice-stop');
  const panel = porId('gb-chat-panel');
  const ayuda = porId('gb-voice-help');
  const Reconocer = window.SpeechRecognition || window.webkitSpeechRecognition;
  const sintesis = window.speechSynthesis;
  const puedeHablar = Boolean(sintesis && window.SpeechSynthesisUtterance);
  const navegacion = new Map();
  const comandos = Array.from(ayuda.querySelectorAll('[data-voz-comando]'));
  const reservados = ['ir a la tienda', 'mis pedidos', 'panel de planta', 'lotes', 'indicadores', 'cierre diario'];
  comandos.forEach(b => { if (b.dataset.vozUrl) navegacion.set(b.dataset.vozComando, b.dataset.vozUrl); });

  let reconocimiento = null;
  let escuchando = false;
  let iniciando = false;
  let ocupado = false;
  let hablando = false;
  let idioma = 'es-EC';
  let reintentoIdioma = false;
  let temporizador = null;
  let reinicio = null;
  let ultimaRespuesta = '';
  let esperaConfirmacion = false;
  let generacionLectura = 0;
  let voces = [];

  function normalizar(texto) {
    return texto.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .replace(/[¿?¡!.,;:]/g, '').replace(/\s+/g, ' ').trim();
  }
  function mostrar(tipo, texto) {
    mic.dataset.state = tipo;
    mic.setAttribute('aria-pressed', String(tipo === 'escuchando'));
    mic.setAttribute('aria-label', tipo === 'escuchando' ? 'Detener micrófono y manos libres (Alt+V)' : 'Activar micrófono (Alt+V)');
    mic.textContent = tipo === 'escuchando' ? 'Parar mic' : tipo === 'procesando' ? '…' : 'Mic';
    estado.textContent = texto;
  }
  function abrir(abierto) {
    window.dispatchEvent(new CustomEvent('chatbot:abrir', {detail: {abierto}}));
  }
  function local(texto, hablar = true) {
    window.dispatchEvent(new CustomEvent('chatbot:local', {detail: {texto}}));
    if (hablar && leer.checked) pronunciar(texto);
    else mostrar('inactivo', texto);
  }
  function limpiar(texto) {
    return texto.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
      .replace(/https?:\/\/\S+|www\.\S+/gi, '')
      .replace(/<[^>]*>/g, '')
      .replace(/\$/g, ' dólares ')
      .replace(/%/g, ' por ciento ')
      .replace(/[^\p{L}\p{N}\s.,;:¿?¡!\-]/gu, ' ')
      .replace(/[•*#_→×]/g, ' ').replace(/\s+/g, ' ').trim();
  }
  function actualizarVoces() { voces = puedeHablar ? sintesis.getVoices() : []; }
  if (puedeHablar) {
    actualizarVoces();
    sintesis.addEventListener('voiceschanged', actualizarVoces);
  }
  try { leer.checked = localStorage.getItem('gb-voz-leer') === '1'; } catch (e) { /* Almacenamiento bloqueado: valor por defecto. */ }

  function cortarEscucha() {
    clearTimeout(temporizador); clearTimeout(reinicio);
    if (reconocimiento) {
      const r = reconocimiento;
      // Desconectar eventos antes de abortar evita enviar un resultado tardío.
      reconocimiento = null;
      r.onresult = r.onend = r.onerror = r.onstart = null;
      try { r.abort(); } catch (e) { /* Ya estaba detenido. */ }
    }
    escuchando = iniciando = false;
    reintentoIdioma = false;
  }
  function cortarLectura() {
    generacionLectura += 1;
    hablando = false;
    if (puedeHablar) sintesis.cancel();
  }
  function detener() {
    manos.checked = false;
    cortarEscucha(); cortarLectura();
    mostrar('inactivo', 'Voz detenida. Manos libres desactivado.');
  }
  function fallar(texto) {
    manos.checked = false;
    cortarEscucha(); cortarLectura();
    mostrar('error', texto);
  }
  function volverAEscuchar() {
    clearTimeout(reinicio);
    if (!manos.checked || !leer.checked || panel.hidden || ocupado || hablando) return;
    // Pausa breve tras el fin de la síntesis para que no entre el eco del altavoz.
    reinicio = setTimeout(() => empezar(false), 650);
  }
  function pronunciar(texto, forzar = false) {
    if (!puedeHablar || (!leer.checked && !forzar)) return;
    cortarEscucha(); cortarLectura();
    const limpio = limpiar(texto);
    if (!limpio) { volverAEscuchar(); return; }
    const turno = generacionLectura;
    // Frases cortas evitan cortes del sintetizador con respuestas extensas.
    const partes = limpio.match(/.{1,180}(?:\s|$)|\S{1,180}/g) || [limpio];
    hablando = true;
    mostrar('procesando', 'Leyendo respuesta. Puedes pulsar Detener lectura.');
    function siguiente() {
      if (turno !== generacionLectura) return;
      if (!partes.length) {
        hablando = false;
        mostrar('inactivo', 'Lectura terminada.');
        volverAEscuchar();
        return;
      }
      const frase = new window.SpeechSynthesisUtterance(partes.shift().trim());
      actualizarVoces();
      const voz = voces.find(v => /^es[-_]EC$/i.test(v.lang)) ||
        voces.find(v => /^es[-_]ES$/i.test(v.lang)) || voces.find(v => /^es(?:[-_]|$)/i.test(v.lang));
      frase.lang = voz ? voz.lang : 'es-ES';
      if (voz) frase.voice = voz;
      frase.rate = 1;
      frase.onend = siguiente;
      frase.onerror = e => {
        if (turno !== generacionLectura || ['canceled', 'interrupted'].includes(e.error)) return;
        fallar('No se pudo leer la respuesta. Comprueba las voces de español del sistema y usa el chat de texto.');
      };
      sintesis.speak(frase);
    }
    siguiente();
  }

  function procesarComando(texto) {
    const t = normalizar(texto);
    if (t === 'detener') { detener(); return true; }
    if (t === 'cerrar chat') { detener(); abrir(false); return true; }
    if (t === 'abrir chat') { abrir(true); mostrar('inactivo', 'Chat abierto.'); volverAEscuchar(); return true; }
    if (t === 'repetir') {
      if (ultimaRespuesta) pronunciar(ultimaRespuesta, true);
      else local('Todavía no hay una respuesta para repetir.');
      return true;
    }
    if (t === 'ayuda') {
      abrir(true); ayuda.open = true;
      local('Comandos disponibles para tu cuenta: ' + comandos.map(b => b.dataset.vozComando).join(', ') +
        '. También puedes hacer consultas. En una confirmación di sí, confirmo o dale; para cancelar, no o cancelar.');
      return true;
    }
    if (navegacion.has(t)) {
      const destino = new URL(navegacion.get(t), window.location.origin);
      if (destino.origin !== window.location.origin) { fallar('La dirección de navegación no es válida.'); return true; }
      detener();
      window.location.assign(destino.href);
      return true;
    }
    if (reservados.includes(t)) {
      local('Ese comando no está disponible para tu cuenta. Di ayuda para conocer tus opciones.');
      return true;
    }
    return false;
  }
  async function enviarDictado(texto) {
    const limpio = texto.trim();
    if (!limpio) { fallar('No escuché ninguna palabra. Pulsa el micrófono e inténtalo otra vez.'); return; }
    if (procesarComando(limpio)) return;
    let mensaje = limpio;
    const t = normalizar(limpio);
    // Solo las respuestas completas son confirmaciones; «sí, pero…» no guarda datos.
    if (esperaConfirmacion && ['si', 'confirmo', 'dale'].includes(t)) mensaje = 'sí';
    if (['no', 'cancelar'].includes(t)) mensaje = t;
    if (mensaje.length > 500) { fallar('El dictado supera los 500 caracteres. Divide la consulta.'); return; }
    ocupado = true;
    mostrar('procesando', 'Procesando la consulta…');
    const resultado = await window.enviarMensajeChatbot(mensaje);
    ocupado = false;
    if (!resultado) { fallar('No se recibió respuesta. Revisa tu conexión o sesión y consulta el pedido antes de repetir una operación.'); return; }
    if (!hablando) {
      mostrar('inactivo', leer.checked ? 'Respuesta recibida.' : 'Respuesta recibida. Lectura en voz alta desactivada.');
      volverAEscuchar();
    }
  }

  function empezar(manual = true) {
    clearTimeout(reinicio);
    abrir(true);
    if (!Reconocer) { mostrar('error', 'Este navegador no ofrece reconocimiento de voz. Usa Chrome/Edge compatible o escribe tu mensaje.'); return; }
    if (!window.isSecureContext) {
      fallar('El micrófono requiere HTTPS o localhost. En este equipo abre http://127.0.0.1:8000/; desde otro dispositivo utiliza HTTPS.');
      return;
    }
    if (ocupado) { mostrar('procesando', 'Espera a que termine la consulta actual.'); return; }
    if (escuchando || iniciando) return;
    if (manual) cortarLectura();
    if (hablando || (puedeHablar && sintesis.speaking)) return;
    cortarEscucha();
    transcripcion.textContent = '';
    const r = new Reconocer();
    reconocimiento = r;
    r.lang = idioma;
    r.continuous = false;
    r.interimResults = true;
    r.maxAlternatives = 1;
    let finales = '';
    let intermedios = '';
    let fallo = false;
    let finSolicitado = false;
    iniciando = true;
    mostrar('procesando', 'Solicitando acceso al micrófono…');
    function limite() {
      clearTimeout(temporizador);
      temporizador = setTimeout(() => {
        // No se envían resultados intermedios como si fueran definitivos.
        fallo = true;
        fallar('Se agotó el tiempo de escucha. Pulsa el micrófono y habla después de «Escuchando».');
      }, 15000);
    }
    r.onstart = () => {
      iniciando = false; escuchando = true;
      mostrar('escuchando', 'Escuchando (' + idioma + ')… habla ahora. Pulsa el micrófono para detener.');
      limite();
    };
    r.onresult = evento => {
      finales = ''; intermedios = '';
      for (let i = 0; i < evento.results.length; i++) {
        const resultado = evento.results[i];
        if (resultado.isFinal) finales += resultado[0].transcript + ' ';
        else intermedios += resultado[0].transcript + ' ';
      }
      transcripcion.textContent = (finales + intermedios).trim();
      limite();
      if (finales.trim() && !finSolicitado) {
        finSolicitado = true;
        // Pedir fin de sesión; onend hace un único envío del resultado final.
        mostrar('procesando', 'Preparando el texto reconocido…');
        r.stop();
      }
    };
    r.onerror = evento => {
      fallo = true;
      clearTimeout(temporizador);
      if (evento.error === 'language-not-supported' && idioma === 'es-EC') {
        idioma = 'es-ES'; reintentoIdioma = true;
        mostrar('procesando', 'Español de Ecuador no disponible. Probando español de España…');
        return;
      }
      const mensajes = {
        'not-allowed': window.isSecureContext ?
          'Permiso de micrófono denegado. Abre los permisos del sitio junto a la dirección, permite el micrófono y vuelve a pulsar Mic.' :
          'El micrófono requiere HTTPS o localhost. Abre http://127.0.0.1:8000/ en este equipo o publica mediante HTTPS.',
        'service-not-allowed': 'El navegador bloqueó el reconocimiento. Revisa los permisos y la configuración de voz o usa otro navegador compatible.',
        'audio-capture': 'No se encontró un micrófono disponible. Conéctalo y revisa la entrada de sonido de Windows.',
        'no-speech': 'No se detectó voz. Acércate al micrófono y vuelve a intentarlo.',
        'network': 'El servicio de reconocimiento del navegador no está disponible. Revisa internet; puedes seguir escribiendo.',
        'language-not-supported': 'El navegador no admite es-EC ni es-ES. Usa el chat escrito o un navegador con reconocimiento en español.',
        'aborted': 'Escucha interrumpida. Pulsa Mic para volver a intentarlo.'
      };
      fallar(mensajes[evento.error] || 'No se pudo reconocer la voz. Revisa el micrófono o utiliza texto.');
    };
    r.onend = () => {
      clearTimeout(temporizador);
      reconocimiento = null; iniciando = escuchando = false;
      if (reintentoIdioma) {
        reintentoIdioma = false;
        empezar(false);
        return;
      }
      if (fallo) return;
      if (finales.trim()) enviarDictado(finales.trim());
      else fallar('No se obtuvo una frase completa. Pulsa Mic y vuelve a hablar; no se envió ningún mensaje.');
    };
    try { r.start(); limite(); }
    catch (e) {
      fallar(e.name === 'NotAllowedError' ? 'No se permitió el micrófono. Revisa HTTPS/localhost y los permisos del sitio.' :
        'No se pudo iniciar la escucha. Cierra otras aplicaciones que usen el micrófono y vuelve a intentar.');
    }
  }

  mic.addEventListener('click', () => {
    // Pulsarlo durante manos libres siempre apaga ese modo, incluso al hablar.
    if (manos.checked || escuchando || iniciando) detener();
    else empezar(true);
  });
  parar.addEventListener('click', detener);
  leer.addEventListener('change', () => {
    try { localStorage.setItem('gb-voz-leer', leer.checked ? '1' : '0'); } catch (e) { /* Preferencia solo en esta página. */ }
    if (!leer.checked) detener();
  });
  manos.addEventListener('change', () => {
    if (!manos.checked) { detener(); return; }
    if (!leer.checked) {
      leer.checked = true;
      try { localStorage.setItem('gb-voz-leer', '1'); } catch (e) { /* Sin persistencia. */ }
    }
    empezar(true);
  });
  comandos.forEach(b => b.addEventListener('click', () => procesarComando(b.dataset.vozComando)));
  window.addEventListener('keydown', e => {
    if (e.altKey && !e.ctrlKey && !e.metaKey && e.code === 'KeyV' && !e.repeat) {
      e.preventDefault();
      if (manos.checked || escuchando || iniciando) detener(); else empezar(true);
    }
  });
  window.addEventListener('chatbot:procesando', () => {
    ocupado = true;
    cortarEscucha(); cortarLectura();
    mostrar('procesando', 'Procesando la consulta…');
  });
  window.addEventListener('chatbot:respuesta', e => {
    ocupado = false;
    ultimaRespuesta = e.detail.respuesta;
    const t = normalizar(ultimaRespuesta);
    esperaConfirmacion = /confirmas|responde (?:unicamente )?si o no|responde si o no|aceptas el tratamiento/.test(t);
    if (leer.checked) pronunciar(ultimaRespuesta);
    else mostrar('inactivo', 'Respuesta recibida. Lectura en voz alta desactivada.');
  });
  window.addEventListener('chatbot:error', () => { ocupado = false; detener(); mostrar('error', 'No se pudo obtener una respuesta. Puedes volver a escribir.'); });
  window.addEventListener('chatbot:visibilidad', e => { if (!e.detail.abierto) detener(); });
  window.addEventListener('pagehide', detener);
  document.addEventListener('visibilitychange', () => { if (document.hidden) detener(); });

  if (!Reconocer) {
    mic.hidden = true; manos.disabled = true;
    porId('gb-voice-note').textContent = 'Este navegador no ofrece reconocimiento de voz. El chat de texto sigue disponible.';
    mostrar('error', 'Reconocimiento de voz no disponible. Usa Chrome/Edge compatible o el chat de texto.');
  } else mic.hidden = false;
  if (!puedeHablar) {
    leer.checked = false; leer.disabled = true; manos.disabled = true; parar.disabled = true;
    mostrar('error', 'Este navegador no puede leer respuestas. Puedes dictar si el micrófono está disponible o escribir.');
  }
})();
