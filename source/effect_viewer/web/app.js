'use strict';
const $ = id => document.getElementById(id);
const ROW = 50, FPS = 60;

// --- the list ---------------------------------------------------------------------------------
let entries = [], shown = [], category = '', chosen = -1;      // chosen is an index into entries
const [CATEGORY, NAME, OWNER, ORIGINAL, IDENT, ATTACK] = [0, 1, 2, 3, 4, 5];
let haystack = [];

async function start() {
  try {
    entries = await (await fetch('api/list')).json();
  } catch {
    $('name').textContent = 'The viewer is not running';
    $('about').textContent = 'Start viewer.py again, then reload this page.';
    return;
  }
  haystack = entries.map(e => e.slice(0, 5).join('\n').toLowerCase());
  const names = [...new Set(entries.map(e => e[CATEGORY]))];
  for (const name of ['', ...names]) {
    const button = document.createElement('button');
    button.textContent = name || 'All';
    button.onclick = () => { category = name; filter(); };
    button.dataset.category = name;
    $('categories').append(button);
  }
  filter();
  const wanted = Number(location.hash.slice(1));
  choose(location.hash && entries[wanted] ? wanted : shown[0]);
}

function filter() {
  const words = $('search').value.toLowerCase().split(/\s+/).filter(Boolean), attacks = $('attacks').checked;
  shown = [];
  for (let i = 0; i < entries.length; i++) {
    const e = entries[i];
    if ((category && e[CATEGORY] !== category) || (attacks && !e[ATTACK])) continue;
    if (words.every(word => haystack[i].includes(word))) shown.push(i);
  }
  for (const button of $('categories').children) button.setAttribute('aria-pressed', button.dataset.category === category);
  $('count').textContent = shown.length ? `${shown.length.toLocaleString()} effects` :
    'Nothing matches. Try fewer words or another category.';
  $('spacer').style.height = shown.length * ROW + 'px';
  $('list').scrollTop = 0;
  rows();
}

function rows() {
  const list = $('list'), first = Math.max(0, Math.floor(list.scrollTop / ROW) - 5);
  const last = Math.min(shown.length, first + Math.ceil(list.clientHeight / ROW) + 10);
  const found = [];
  for (let at = first; at < last; at++) {
    const index = shown[at], e = entries[index], row = document.createElement('div');
    row.className = 'row';
    row.style.top = at * ROW + 'px';
    row.setAttribute('role', 'option');
    row.setAttribute('aria-selected', index === chosen);
    const name = document.createElement('b'), detail = document.createElement('span');
    name.textContent = e[NAME];
    detail.textContent = [e[OWNER], e[CATEGORY], e[ORIGINAL]].filter(Boolean).join(' · ');
    row.append(name, detail);
    row.onclick = () => choose(index);
    found.push(row);
  }
  $('spacer').replaceChildren(...found);
}

function step(by) {
  if (!shown.length) return;
  const at = shown.indexOf(chosen);
  choose(shown[at < 0 ? 0 : (at + by + shown.length) % shown.length]);
}

function choose(index) {
  if (index === undefined) { $('name').textContent = 'No effects in this list'; return; }
  chosen = index;
  history.replaceState(null, '', '#' + index);
  const at = shown.indexOf(index), list = $('list');
  if (at >= 0) {
    if (at * ROW < list.scrollTop) list.scrollTop = at * ROW;
    else if ((at + 1) * ROW > list.scrollTop + list.clientHeight) list.scrollTop = (at + 1) * ROW - list.clientHeight;
  }
  rows();
  const e = entries[index];
  $('name').textContent = e[NAME];
  $('about').textContent = [e[OWNER], e[CATEGORY], e[ORIGINAL], e[IDENT] && 'ID ' + e[IDENT]].filter(Boolean).join(' · ');
  load(index);
}

// --- drawing ----------------------------------------------------------------------------------
const canvas = $('canvas');
const gl = canvas.getContext('webgl2', {alpha: false, antialias: true, depth: true, preserveDrawingBuffer: true});
const textures = new Map();          // file name -> {texture, ready}; kept between effects
let show = null;                     // the effect on screen

function texture(name) {
  let entry = textures.get(name);
  if (!entry) {
    entry = {texture: gl.createTexture(), loaded: false, mipmap: false};
    gl.bindTexture(gl.TEXTURE_2D, entry.texture);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4));
    entry.ready = fetch('api/texture?name=' + encodeURIComponent(name)).then(async answer => {
      if (!answer.ok) throw 0;
      // The game multiplies PNG colours by their alpha when it loads them.
      const image = await createImageBitmap(await answer.blob(), {premultiplyAlpha: 'premultiply', colorSpaceConversion: 'none'});
      gl.bindTexture(gl.TEXTURE_2D, entry.texture);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, image);
      image.close();
    }).catch(() => { missing(name); }).then(() => { entry.loaded = true; });
    textures.set(name, entry);
  }
  return entry;
}

function program([vertex, fragment, attributes]) {
  const made = gl.createProgram();
  for (const [kind, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
    const shader = gl.createShader(kind);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader));
    gl.attachShader(made, shader);
    gl.deleteShader(shader);
  }
  for (const [name, location] of Object.entries(attributes)) gl.bindAttribLocation(made, location, name);
  gl.linkProgram(made);
  if (!gl.getProgramParameter(made, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(made));
  return {made, places: new Map()};
}

// Every draw brings its own few vertices, so a few buffers that are refilled each time are enough.
const vertices = [];
let elements = null;

const switched = (capability, on) => on ? gl.enable(capability) : gl.disable(capability);

function draw([thing, count, indices, slices, values]) {
  const [number, mode, s, pictures, layout, names] = show.things[thing], p = show.programs[number];
  gl.useProgram(p.made);
  names.forEach(([name, kind], at) => {
    if (!p.places.has(name)) p.places.set(name, gl.getUniformLocation(p.made, name));
    const place = p.places.get(name), value = values[at];
    if (kind === '1i') gl.uniform1i(place, value);
    else if (kind === '1f') gl.uniform1f(place, value);
    else if (kind === '4f') gl.uniform4fv(place, new Float32Array(show.blobs[value].buffer));
    else gl.uniformMatrix4fv(place, false, new Float32Array(show.blobs[value].buffer));
  });
  for (const [unit, [name, [min, mag, wrapS, wrapT]]] of Object.entries(pictures)) {
    if (!name) continue;
    const entry = texture(name);
    gl.activeTexture(gl.TEXTURE0 + Number(unit));
    gl.bindTexture(gl.TEXTURE_2D, entry.texture);
    if (min >= 0x2700 && entry.loaded && !entry.mipmap) { gl.generateMipmap(gl.TEXTURE_2D); entry.mipmap = true; }
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, min >= 0x2700 && !entry.mipmap ? gl.LINEAR : min);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, mag);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, wrapS);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, wrapT);
  }
  switched(gl.BLEND, s.blend); switched(gl.DEPTH_TEST, s.depth); switched(gl.CULL_FACE, s.cull);
  gl.blendFuncSeparate(...s.func); gl.blendEquationSeparate(...s.equation);
  gl.depthMask(s.mask); gl.depthFunc(s.depthFunc); gl.cullFace(s.cullFace); gl.frontFace(s.front);
  slices.forEach((reference, at) => {
    gl.bindBuffer(gl.ARRAY_BUFFER, vertices[at] ||= gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, show.blobs[reference], gl.STREAM_DRAW);
  });
  for (const [place, at, size, type, normalized, stride, offset] of layout) {
    gl.bindBuffer(gl.ARRAY_BUFFER, vertices[at]);
    gl.enableVertexAttribArray(place);
    gl.vertexAttribPointer(place, size, type, normalized, stride, offset);
  }
  if (indices !== null) {
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, elements ||= gl.createBuffer());
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, show.blobs[indices], gl.STREAM_DRAW);
    gl.drawElements(mode, count, gl.UNSIGNED_INT, 0);
  } else gl.drawArrays(mode, 0, count);
  for (const [place] of layout) gl.disableVertexAttribArray(place);
}

// Two plain figures where the game's unit library puts the target and the hero (feet at y 528 of 1136).
let figure = null;
function figures(info) {
  if (!figure) {
    const c = document.createElement('canvas'), x = c.getContext('2d');
    c.width = c.height = 128;
    x.fillStyle = '#fff';
    x.beginPath(); x.arc(64, 30, 20, 0, 7); x.fill();
    x.beginPath(); x.roundRect(38, 54, 52, 70, 18); x.fill();
    figure = {image: gl.createTexture(), corners: gl.createBuffer()};
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, figure.image);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.bindBuffer(gl.ARRAY_BUFFER, figure.corners);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([0, 0, 1, 0, 0, 1, 1, 1]), gl.STATIC_DRAW);
    figure.program = program([
      'attribute vec2 c;uniform vec4 r;varying vec2 v;void main(){v=vec2(c.x,1.-c.y);gl_Position=vec4(r.xy+c*r.zw,0.,1.);}',
      'precision mediump float;uniform sampler2D t;uniform vec4 k;varying vec2 v;void main(){gl_FragColor=k*texture2D(t,v).a;}',
      {c: 0}]);
  }
  gl.useProgram(figure.program.made);
  gl.activeTexture(gl.TEXTURE0);
  gl.bindTexture(gl.TEXTURE_2D, figure.image);
  gl.enable(gl.BLEND); gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA); gl.blendEquation(gl.FUNC_ADD);
  gl.bindBuffer(gl.ARRAY_BUFFER, figure.corners);
  gl.enableVertexAttribArray(0);
  gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
  const place = name => gl.getUniformLocation(figure.program.made, name);
  gl.uniform1i(place('t'), 0);
  for (const [x, red, green, blue] of [[104, .52, .33, .36], [274, .33, .42, .58]]) {
    gl.uniform4f(place('k'), red, green, blue, 1);
    gl.uniform4f(place('r'), (x + info.margin) / info.width * 2 - 1, (info.height - 528) / info.height * 2 - 1,
      160 / info.width, 160 / info.height);
    gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
  }
  gl.disableVertexAttribArray(0);
}

function render() {
  if (!show || !show.info) return;
  const info = show.info, inner = info.width - 2 * info.margin;
  const region = {                                    // x, y from the bottom, width, height
    field: [info.margin, info.height - 640, inner, 540],
    wide: [0, info.height - 720, info.width, 720],
    screen: [info.margin, 0, inner, info.height],
  }[$('view').value];
  const scale = Math.min(3, Math.max(1, Math.min($('stage').clientWidth / region[2], $('stage').clientHeight / region[3])
    * devicePixelRatio));
  const width = Math.round(region[2] * scale), height = Math.round(region[3] * scale);
  if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
  const fit = Math.min($('stage').clientWidth / region[2], $('stage').clientHeight / region[3]);
  canvas.style.width = region[2] * fit + 'px';
  canvas.style.height = region[3] * fit + 'px';
  gl.viewport(-region[0] * scale, -region[1] * scale, info.width * scale, info.height * scale);
  const colour = $('background').value.match(/\w\w/g).map(part => parseInt(part, 16) / 255);
  gl.depthMask(true);
  gl.clearColor(...colour, 1);
  gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  const frame = show.frames[show.at];
  if (frame) frame.back.forEach(draw);
  if (info.stage && $('figures').checked) figures(info);
  if (frame) frame.front.forEach(draw);
}

// --- loading an effect ------------------------------------------------------------------------
let aborter = null;

async function load(index) {
  aborter?.abort();
  aborter = new AbortController();
  if (show) {
    for (const p of Object.values(show.programs)) gl.deleteProgram(p.made);
  }
  const mine = show = {info: null, frames: [], blobs: [], things: [], programs: {}, at: 0,
                       clock: 0, complete: false, playing: true, waits: [], ready: false, missing: new Set(), remarks: []};
  $('play').textContent = 'Pause';
  $('message').textContent = 'Loading…';
  $('hits').replaceChildren();
  remarks();
  position();
  try {
    const answer = await fetch('api/play?id=' + index, {signal: aborter.signal});
    for await (const [message, blob] of records(answer.body.getReader())) {
      if (show !== mine) return;
      receive(mine, message, blob);
    }
    if (!mine.complete) throw new Error('The viewer stopped sending this effect.');
  } catch (error) {
    if (show !== mine || error.name === 'AbortError') return;
    mine.complete = true;
    mine.failed = true;
    $('message').textContent = 'This effect could not be played: ' + error.message;
  }
}

async function* records(reader) {
  let kept = new Uint8Array(0);
  for (;;) {
    const {done, value} = await reader.read();
    if (done) return;
    const joined = new Uint8Array(kept.length + value.length);
    joined.set(kept); joined.set(value, kept.length);
    kept = joined;
    while (kept.length >= 8) {
      const view = new DataView(kept.buffer, kept.byteOffset), text = view.getUint32(0, true), blob = view.getUint32(4, true);
      if (kept.length < 8 + text + blob) break;
      yield [JSON.parse(new TextDecoder().decode(kept.subarray(8, 8 + text))), kept.subarray(8 + text, 8 + text + blob)];
      kept = kept.slice(8 + text + blob);
    }
  }
}

function receive(effect, message, blob) {
  if (message.error) throw new Error(message.error);
  if (message.width) {
    effect.info = message;
    effect.remarks = message.notes;
  } else if (message.end) {
    effect.complete = true;
    if (message.cut) effect.remarks.push('This effect never ends by itself, so it stops after 20 seconds here.');
    if (!effect.frames.some(f => f.back.length || f.front.length)) {
      effect.empty = true;
      $('message').textContent = 'This effect draws nothing.';
    }
    ticks();
  } else {
    for (const [number, source] of Object.entries(message.shaders)) effect.programs[number] = program(source);
    effect.things.push(...message.things);
    let offset = 0;
    for (const size of message.sizes) { effect.blobs.push(blob.slice(offset, offset + size)); offset += size; }
    for (const name of message.missing || []) effect.missing.add(name);
    for (const [, , , pictures] of message.things)
      for (const [name] of Object.values(pictures)) if (name) effect.waits.push(texture(name).ready);
    effect.frames.push(message);
    if (effect.frames.length === 1) settle(effect);
  }
  remarks();
  position();
}

// Play once the next half second is here, with its pictures.
async function settle(effect) {
  effect.ready = false;
  const wanted = effect.at + FPS / 2;
  while (show === effect && effect.frames.length < wanted && !effect.complete) await new Promise(r => setTimeout(r, 15));
  await Promise.all(effect.waits);
  if (show !== effect) return;
  effect.ready = true;
  if (!effect.failed && !effect.empty) $('message').textContent = '';
}

function missing(name) { if (show) { show.missing.add(name); remarks(); } }

function remarks() {
  const parts = show.info ? ['Files: ' + show.info.files.join(', ')] : [];
  parts.push(...show.remarks);
  if (show.missing.size) parts.push('Not in the packs: ' + [...show.missing].join(', ') + '.');
  $('notes').textContent = parts.join('  ');
}

function ticks() {
  const last = Math.max(1, show.frames.length - 1);
  $('hits').replaceChildren(...show.info.hits.filter(hit => hit <= last).map(hit => {
    const mark = document.createElement('i');
    mark.style.left = `calc(8px + (100% - 16px) * ${hit / last})`;
    return mark;
  }));
  $('timeline').title = show.info.hits.length ? 'Marks show when the hits land' : '';
}

// --- playback ---------------------------------------------------------------------------------
function position() {
  const count = show.frames.length;
  $('seek').max = Math.max(0, count - 1);
  $('seek').value = show.at;
  $('frame').textContent = count ? `${show.at + 1} / ${count}${show.complete ? '' : '…'}` : '0 / 0';
}

let before = 0;
function tick(now) {
  const passed = Math.min(100, now - before);
  before = now;
  if (show?.ready && show.playing) {
    show.clock += passed / 1000 * FPS * Number($('speed').value);
    while (show.clock >= 1) {
      show.clock -= 1;
      if (show.at + 1 < show.frames.length) show.at++;
      else if (show.complete) { ended(); break; }
      else { show.clock = 0; settle(show); break; }           // let the engine get ahead again
    }
    if (show.frames.length) position();
  }
  try { render(); } catch (error) {
    show.playing = false;
    $('message').textContent = 'This effect could not be drawn: ' + error.message;
  }
  requestAnimationFrame(tick);
}

function ended() {
  const what = $('ending').value;
  if (what === 'loop') show.at = 0;
  else if (what === 'next') step(1);
  else toggle(false);
}

function toggle(playing = !show.playing) {
  if (playing && show.complete && show.at === show.frames.length - 1) show.at = 0;
  show.playing = playing;
  show.clock = 0;
  $('play').textContent = playing ? 'Pause' : 'Play';
}

function seek(frame) {
  toggle(false);
  show.at = Math.max(0, Math.min(show.frames.length - 1, frame));
  position();
}

$('search').oninput = $('attacks').onchange = filter;
$('list').onscroll = rows;
$('previous').onclick = () => step(-1);
$('next').onclick = () => step(1);
$('play').onclick = () => toggle();
$('seek').oninput = () => seek(Number($('seek').value));
addEventListener('resize', rows);
addEventListener('keydown', event => {
  const busy = event.target.matches('select, input:not([type=checkbox])');
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    if (busy && event.target.id !== 'search') return;
    step(event.key === 'ArrowDown' ? 1 : -1);
  } else if (busy || event.ctrlKey || event.metaKey || event.altKey) return;
  else if (event.key === ' ' && !event.target.matches('button, input')) toggle();
  else if (event.key === 'ArrowRight') seek(show.at + 1);
  else if (event.key === 'ArrowLeft') seek(show.at - 1);
  else if (event.key === '/') $('search').focus();
  else return;
  event.preventDefault();
});

if (gl) { start(); requestAnimationFrame(tick); }
else $('name').textContent = 'This browser has no WebGL 2, which the effects need.';
