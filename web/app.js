import {ICONS} from './icons.js';
import {ctx, output, level, buffer, api, wav, beatBuffer} from './engine.js';

// ---------- small helpers ----------
export const $ = (q, el = document) => el.querySelector(q), $$ = (q, el = document) => [...el.querySelectorAll(q)];
const app = $('#app'), rem = () => parseFloat(getComputedStyle(document.documentElement).fontSize);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v)), copyOf = v => JSON.parse(JSON.stringify(v));
const icon = name => `<svg viewBox="0 0 24 24">${ICONS[name]}</svg>`;
const clock = s => `${Math.floor(s / 60)}:${(s % 60).toFixed(1).padStart(4, '0')}`;
const whole = s => s == null ? '—' : `${Math.floor(Math.round(s) / 60)}:${String(Math.round(s) % 60).padStart(2, '0')}`;
function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'html') node.innerHTML = v;            // only ever our own icons
    else if (k === 'style') node.style.cssText = v;
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  node.append(...kids.filter(k => k != null));
  return node;
}
const bars = (cls = 'mini') => el('span', {class: 'bars ' + cls, html: [.35, .65, 1, .65, .35].map((h, n) => `<i style="--h:${h};--n:${n}"></i>`).join('')});
// Two icons follow the concept rather than the icon set.
ICONS.mic = '<rect x="9" y="2.5" width="6" height="11.5" rx="3"/><path d="M5.8 11.5a6.2 6.2 0 0 0 12.4 0M12 17.8v3.4M8.9 21.4h6.2"/>';
ICONS['folder-plus'] = '<path d="M13 19.3H4.6A1.9 1.9 0 0 1 2.7 17.4V5.6a1.9 1.9 0 0 1 1.9-1.9h3.7a2 2 0 0 1 1.6.8l.9 1.3a2 2 0 0 0 1.6.8h6.8a1.9 1.9 0 0 1 1.9 1.9v4.6M19.6 14.6v6M16.6 17.6h6"/>';
$$('[data-icon]').forEach(n => n.insertAdjacentHTML('afterbegin', icon(n.dataset.icon)));
$$('[data-bars]').forEach(n => n.dataset.bars ? n.append(bars()) : n.innerHTML = (n.classList.contains('big') ? [.33, .59, 1, .6, .33] : [.35, .62, 1, .62, .35]).map((h, i) => `<i style="--h:${h};--n:${i}"></i>`).join(''));

const prefs = {motion: !matchMedia('(prefers-reduced-motion: reduce)').matches, snap: true, overdub: true, format: 'MP3', master: false, metro: false};
try { Object.assign(prefs, JSON.parse(localStorage.prefs || '{}')); } catch {}
const keep = () => { try { localStorage.prefs = JSON.stringify(prefs); } catch {} };

export function toast(text, bad) {
  const node = el('div', {class: 'toast' + (bad ? ' bad' : ''), role: bad ? 'alert' : 'status'}, text);
  $('#toasts').append(node);
  while ($('#toasts').children.length > 3) $('#toasts').firstChild.remove();
  setTimeout(() => { node.classList.add('bye'); setTimeout(() => node.remove(), 300); }, bad ? 6000 : 2800);
}
const activity = [];
function note(text, path, bad) { activity.unshift({text, path, at: new Date()}); activity.length = Math.min(activity.length, 30); $('#bell').classList.add('unread'); toast(text, bad); }
/** Run something that can fail, and say so if it does. */
const attempt = fn => async (...a) => { try { return await fn(...a); } catch (e) { note(e.message || String(e), null, true); } };

let closeMenu = () => {};
function menu(anchor, items, {right} = {}) {
  const was = anchor.classList.contains('open'); closeMenu(); if (was) return;
  const box = el('div', {class: 'menu', role: 'menu'}), veil = el('div', {class: 'veil'});
  for (const it of items) {
    if (!it) box.append(el('hr'));
    else if (it.info) box.append(el('p', {}, it.info));
    else { const b = el('button', {role: 'menuitem', onclick: () => { closeMenu(); it.run(); }}); if (it.icon) b.innerHTML = icon(it.icon); b.append(it.text); if (it.on) b.append(el('em', {class: 'tick'}, '✓')); else if (it.key) b.append(el('em', {}, it.key)); box.append(b); }
  }
  $('#float').append(veil, box); anchor.classList.add('open');
  const a = anchor.getBoundingClientRect(), b = {w: box.offsetWidth, h: box.offsetHeight}, up = a.bottom + b.h + 12 > innerHeight && a.top > b.h;
  box.style.left = clamp(right ? a.right - b.w : a.left, 8, innerWidth - b.w - 8) + 'px'; box.style.top = Math.max(8, up ? a.top - b.h - 7 : a.bottom + 7) + 'px';
  box.style.setProperty('--ox', right ? '100%' : '0'); box.style.setProperty('--oy', up ? '100%' : '0');
  closeMenu = () => { veil.remove(); box.remove(); anchor.classList.remove('open'); closeMenu = () => {}; };
  veil.onpointerdown = () => closeMenu();
}
function ask(title, value, ok = 'Save') {
  return new Promise(done => {
    const input = el('input', {value, maxlength: 80, 'aria-label': title}), veil = el('div', {class: 'veil dark'});
    const end = v => { veil.remove(); done(v); };
    veil.append(el('div', {class: 'dialog', role: 'dialog'}, el('h3', {}, title), input, el('div', {class: 'acts'},
      el('button', {class: 'box', onclick: () => end(null)}, 'Cancel'), el('button', {class: 'glow', onclick: () => end(input.value.trim() || null)}, ok))));
    veil.onpointerdown = e => e.target === veil && end(null);
    input.onkeydown = e => { e.stopPropagation(); if (e.key === 'Enter') end(input.value.trim() || null); if (e.key === 'Escape') end(null); };
    $('#float').append(veil); input.focus(); input.select();
  });
}
let tipTimer; const tip = $('#tip');
document.addEventListener('pointerover', e => {
  const t = e.target.closest?.('[data-tip]'); clearTimeout(tipTimer); tip.classList.remove('on');
  if (t) tipTimer = setTimeout(() => { tip.textContent = t.dataset.tip; const r = t.getBoundingClientRect(); const below = r.bottom + 40 < innerHeight;
    tip.style.left = clamp(r.left + r.width / 2 - tip.offsetWidth / 2, 6, innerWidth - tip.offsetWidth - 6) + 'px'; tip.style.top = (below ? r.bottom + 8 : r.top - tip.offsetHeight - 8) + 'px'; tip.classList.add('on'); }, 350);
});
document.addEventListener('pointerdown', () => { clearTimeout(tipTimer); tip.classList.remove('on'); }, true);
const paintRange = r => r.style.setProperty('--v', (r.value - r.min) / (r.max - r.min) * 100 + '%');
document.addEventListener('input', e => e.target.type === 'range' && paintRange(e.target));
/** Follow a pointer from press to release. */
function follow(e, move, up = () => {}) {
  const m = ev => move(ev), u = ev => { removeEventListener('pointermove', m); removeEventListener('pointerup', u); removeEventListener('pointercancel', u); up(ev); };
  addEventListener('pointermove', m); addEventListener('pointerup', u); addEventListener('pointercancel', u);
}

// ---------- pages ----------
let page = 'home';
function moveGlides() {
  const tab = $(`.tabs [data-go=${page}]`), g = $('.tabs .glide');
  g.style.opacity = tab ? 1 : 0;
  if (tab) { g.style.width = tab.offsetWidth + 'px'; g.style.height = tab.offsetHeight + 'px'; g.style.transform = `translateX(${tab.offsetLeft}px)`; }
  $('aside .glide').style.transform = `translateY(${$(`aside [data-go=${page}]`).offsetTop}px)`;
}
export function go(name) {
  page = name; app.dataset.page = name; closeMenu(); $('#panel').classList.remove('on');
  $$('main section').forEach(s => s.classList.toggle('on', s.id === name)); moveGlides();
  if (name !== 'beat') beatStop();
  if (name !== 'studio' && !recorder) stop();
  if (name !== 'library') preview(null);
  if (name === 'library') loadLibrary();
  if (name === 'studio') draw();
}
$$('[data-go]').forEach(b => b.onclick = () => recorder ? toast('Finish recording first.') : go(b.dataset.go));

// ---------- home ----------
const cards = $$('.card'); let lit = 0, idle = 0;
function light(i) { lit = (i + 3) % 3; cards.forEach((c, n) => c.classList.toggle('lit', n === lit)); $$('.pager i').forEach((d, n) => d.classList.toggle('on', n === lit)); }
cards.forEach((c, i) => { c.onpointerenter = c.onfocus = () => { light(i); idle = 0; }; });
setInterval(() => { if (page === 'home' && prefs.motion && !document.hidden && !$('.card:hover') && ++idle > 1) light(lit + 1); }, 2600);
let filesFor = 'song';
const starts = {beat: () => go('beat'), record: () => { go('studio'); record(); }, import: () => pickFiles('song')};
$$('[data-start]').forEach(b => b.onclick = () => starts[b.dataset.start]());

// ---------- the song ----------
let info, song = {name: 'Song', path: null, tracks: [], clips: []}, past = [], next = [], selected = null, nextId = 1;
const peaks = new Map(), lengthOf = c => (c.out - c.in) / c.speed, songEnd = () => Math.max(0, ...song.clips.map(c => c.offset + lengthOf(c)));
const COLORS = ['#a663ff', '#35b8ff', '#ff5fae', '#35dcb0', '#ffa64d', '#7b8cff'];
const colorOf = i => COLORS[[...new Set(song.tracks.map(t => t.name.toLowerCase()))].indexOf(song.tracks[i].name.toLowerCase()) % COLORS.length];
const adopt = data => { data.clips.forEach(c => { c.id = nextId++; if (c.peaks) peaks.set(c.path, c.peaks); delete c.peaks; }); return data; };
const plain = () => ({version: 2, beat: pattern, tracks: song.tracks, clips: song.clips.map(({id, ...c}) => ({...c, peaks: peaks.get(c.path) || []}))});
const picked = () => song.clips.find(c => c.id === selected);
const shot = () => copyOf({tracks: song.tracks, clips: song.clips});
function remember(before = shot()) { past.push(before); if (past.length > 60) past.shift(); next = []; }
let saveTimer;
function changed({audio = true} = {}) {
  draw(); if (audio && playing) restart();
  clearTimeout(saveTimer); saveTimer = setTimeout(() => api('autosave', plain()).catch(() => {}), 900);
}
function travel(from, to) { if (!from.length || recorder) return; to.push(shot()); Object.assign(song, from.pop()); if (!picked()) selected = null; changed(); }
const undo = () => page === 'beat' ? beatTravel(beatPast, beatNext) : travel(past, next), redo = () => page === 'beat' ? beatTravel(beatNext, beatPast) : travel(next, past);
function addClip(found, {name, at = 0, trim = 0} = {}) {
  peaks.set(found.path, found.peaks);
  let track = song.tracks.findIndex((_, i) => !song.clips.some(c => c.track === i));
  const label = (name || found.name.replace(/\.[^.]+$/, '').replace(/-20\d{6}.*/, '')).slice(0, 40);
  if (track < 0) track = song.tracks.push({name: label, volume: 1, pan: 0, mute: false, solo: false}) - 1; else song.tracks[track].name = label;
  const c = {id: nextId++, path: found.path, duration: found.duration, in: Math.min(trim, found.duration / 2), out: found.duration, offset: at, track, speed: 1, reverse: false, fade_in: 0, fade_out: 0, fresh: true};
  song.clips.push(c); selected = c.id;
}
const addPath = attempt(async (path, options) => { const found = await api('clip', {path}); remember(); addClip(found, options); go('studio'); changed(); });

// ---------- drawing the timeline ----------
let zoom = 0, pos = 0, live = null;
const sheet = $('.sheet'), line = $('.timeline');
const room = () => line.clientWidth - 25.4 * rem() - .3 * rem(), span = () => Math.max(10, songEnd() * 1.04, live ? pos * 1.1 : 0);
const scale = () => room() / span() * Math.pow(Math.max(1, span() / .5), zoom);
function draw() {
  app.classList.toggle('vacant', !song.tracks.length && !live);
  const s = scale(), width = span() * s, left = 25.4 * rem(), keepScroll = [line.scrollLeft, line.scrollTop];
  const step = [.05, .1, .25, .5, 1, 2, 5, 10, 30, 60, 120, 300, 600].find(v => v * s > 6.5 * rem()) || 1200;
  sheet.replaceChildren(); sheet.style.width = left + width + 'px';
  const ticks = el('div', {class: 'ticks', onpointerdown: scrub}); sheet.append(ticks);
  // Only the visible ruler is built, so deep zoom on a long song stays quick.
  const from = Math.max(0, Math.floor(line.scrollLeft / s / step) - 2), to = Math.min(Math.ceil(span() / step), from + Math.ceil(room() / s / step) + 6);
  for (let i = from; i <= to; i++) {
    const t = i * step; if (t > span()) break;
    ticks.append(el('span', {style: `left:${t * s}px`}, step < 1 ? t.toFixed(2) : whole(t)));
    sheet.append(el('div', {class: 'vline', style: `left:${left + t * s}px`}), el('div', {class: 'vline minor', style: `left:${left + (t + step / 2) * s}px`}));
  }
  const solo = song.tracks.some(t => t.solo);
  song.tracks.forEach((t, i) => {
    const quiet = t.mute || solo && !t.solo;
    const slider = el('input', {type: 'range', min: 0, max: 1.5, step: .01, value: t.volume, 'aria-label': t.name + ' volume', 'data-tip': 'Volume. Double-click to reset'});
    let before; slider.onpointerdown = () => before = shot(); slider.oninput = () => { t.volume = Math.abs(slider.value - 1) < .03 ? 1 : +slider.value; mixLive(); }; slider.onchange = () => { if (before) remember(before); before = null; changed({audio: false}); };
    slider.ondblclick = () => { t.volume = 1; mixLive(); changed({audio: false}); }; paintRange(slider);
    const flag = (key, letter) => el('button', {class: `ms ${letter.toLowerCase()} ${t[key] ? 'on' : ''}`, 'aria-pressed': t[key], 'data-tip': key === 'mute' ? 'Mute' : 'Solo', onclick: () => { remember(); t[key] = !t[key]; mixLive(); changed({audio: false}); }}, letter);
    const track = el('div', {class: 'track' + (quiet ? ' quiet' : ''), oncontextmenu: e => { e.preventDefault(); trackMenu(track, i); }}, bars(), el('button', {class: 'name', 'data-tip': 'Click to rename, right-click for more', onclick: () => renameTrack(i)}, t.name), flag('mute', 'M'), flag('solo', 'S'), slider);
    const lane = el('div', {class: 'lane', style: `--c:${colorOf(i)}`, 'data-lane': i}, el('div', {class: 'head'}, track));
    lane.onpointerdown = e => { if (e.target === lane) { selected = null; scrub(e); } };
    for (const c of song.clips.filter(c => c.track === i)) lane.append(drawClip(c, s, left));
    sheet.append(lane);
  });
  if (live) sheet.append(el('div', {class: 'lane', style: '--c:#ff4a69'}, el('div', {class: 'head'}, el('div', {class: 'track'}, bars(), el('span', {class: 'name'}, 'Recording'))), live.node = drawLive(s, left)));
  if (live && !live.seen) { live.seen = true; keepScroll[1] = 1e6; }
  sheet.append(el('div', {class: 'playhead'}));
  [line.scrollLeft, line.scrollTop] = keepScroll;
  placeHead(); $('#undo').disabled = !past.length; $('#redo').disabled = !next.length; $('#split').disabled = $('#copy').disabled = !picked();
  if ($('#panel').classList.contains('on')) picked() ? clipPanel() : $('#panel').classList.remove('on');
}
function drawClip(c, s, left) {
  const w = Math.max(3, lengthOf(c) * s), h = 5.6 * rem(), name = c.path.split(/[\\/]/).pop();
  const seen = Math.min(w, 8000), art = el('canvas', {style: `width:${w}px`}), dpr = Math.min(2, devicePixelRatio);
  art.width = Math.max(1, seen * dpr); art.height = h * dpr; wavePaint(art, c, colorOf(c.track));
  const node = el('div', {class: 'clip' + (c.id === selected ? ' on' : '') + (c.fresh ? ' fresh' : ''), style: `left:${left + c.offset * s}px;width:${w}px`, 'data-id': c.id}, art, el('span', {}, name + (c.speed !== 1 ? ` · ${c.speed}×` : '') + (c.reverse ? ' · reversed' : '')),
    el('div', {class: 'trim l', 'data-part': 'in'}), el('div', {class: 'trim r', 'data-part': 'out'}),
    el('div', {class: 'fade', 'data-part': 'fade_in', 'data-tip': 'Drag to fade in', style: `left:${clamp(c.fade_in * s, 7, w)}px`}), el('div', {class: 'fade', 'data-part': 'fade_out', 'data-tip': 'Drag to fade out', style: `left:${clamp(w - c.fade_out * s, 0, w - 9)}px`}));
  delete c.fresh; node.onpointerdown = e => grab(e, c); node.ondblclick = () => clipPanel(true);
  return node;
}
function wavePaint(art, c, color) {
  const g = art.getContext('2d'), data = peaks.get(c.path) || [], {width: w, height: h} = art, mid = h * .61, tall = h * .32, len = lengthOf(c);
  const soft = `color-mix(in srgb, ${color} 74%, white)`, loud = Math.max(.05, ...data.slice(0, 2000)), fill = g.createLinearGradient(0, mid - tall, 0, mid + tall);
  fill.addColorStop(0, '#f1e9ff'); fill.addColorStop(.4, soft); fill.addColorStop(1, color);
  const top = [], n = w / 2;
  for (let i = 0; i <= n; i++) {
    const part = i / n, src = c.reverse ? c.out - part * (c.out - c.in) : c.in + part * (c.out - c.in), at = src / c.duration * (data.length - 1), k = Math.floor(at);
    const v = (data[k] || 0) + ((data[k + 1] || 0) - (data[k] || 0)) * (at - k), t = part * len;
    const fade = Math.min(1, c.fade_in ? t / c.fade_in : 1, c.fade_out ? (len - t) / c.fade_out : 1);
    top.push([part * w, Math.max(1, v / loud * tall * fade)]);
  }
  g.beginPath(); top.forEach(([x, v]) => g.lineTo(x, mid - v)); top.reverse().forEach(([x, v]) => g.lineTo(x, mid + v)); g.fillStyle = fill; g.globalAlpha = .92; g.fill();
}
let headX = 0;
function placeHead() {
  const s = scale(); headX = pos * s; const h = $('.playhead'); if (h) h.style.transform = `translateX(${headX}px)`;
  $('#clock').textContent = clock(pos) + ' / ' + clock(Math.max(live ? pos : 0, songEnd()));
}
function timeAt(e) { return clamp((e.clientX - line.getBoundingClientRect().left + line.scrollLeft - 25.4 * rem()) / scale(), 0, span()); }
function scrub(e) {
  if (recorder) return; const was = playing; if (was) halt();
  const set = ev => { pos = timeAt(ev); placeHead(); }; set(e); draw();
  follow(e, set, () => was && play());
}
function snapTo(c, offset, s, e) {
  const g = $('.guide'); g?.remove(); if (!prefs.snap || e.altKey) return offset;
  const len = lengthOf(c), points = [0, pos, ...song.clips.filter(o => o !== c).flatMap(o => [o.offset, o.offset + lengthOf(o)])]; let best = .9 * rem() / s, out = offset, at = null;
  for (const p of points) for (const v of [p, p - len]) if (v >= 0 && Math.abs(v - offset) < best) { best = Math.abs(v - offset); out = v; at = p; }
  if (at !== null) sheet.append(el('div', {class: 'guide', style: `left:${25.4 * rem() + at * s}px`}));
  return out;
}
function grab(e, c) {
  if (recorder || e.button) return; e.stopPropagation();
  const part = e.target.dataset.part || 'move', before = shot(), old = {...c}, s = scale(), len = lengthOf(old); let moved = false;
  if (selected !== c.id) { selected = c.id; draw(); }
  follow(e, ev => {
    const d = (ev.clientX - e.clientX) / s, lane = document.elementsFromPoint(ev.clientX, ev.clientY).find(n => n.dataset?.lane)?.dataset.lane;
    if (!moved && Math.abs(ev.clientX - e.clientX) < 4 && (part !== 'move' || lane == null || +lane === old.track)) return;
    moved = true;
    if (part === 'move') { c.offset = Math.max(0, old.offset + d); if (lane != null) c.track = +lane; }
    else if (part === 'fade_in') c.fade_in = clamp(old.fade_in + d, 0, len - old.fade_out);
    else if (part === 'fade_out') c.fade_out = clamp(old.fade_out - d, 0, len - old.fade_in);
    else if (part === 'in') { const spare = (old.reverse ? old.duration - old.out : old.in) / old.speed, v = clamp(d, -Math.min(spare, old.offset), len - .02); if (old.reverse) c.out = old.out - v * old.speed; else c.in = old.in + v * old.speed; c.offset = old.offset + v; }
    else { const l = Math.max(.02, len + d); if (old.reverse) c.in = Math.max(0, old.out - l * old.speed); else c.out = Math.min(old.duration, old.in + l * old.speed); }
    const l = lengthOf(c); c.fade_in = Math.min(c.fade_in, l); c.fade_out = Math.min(c.fade_out, l - c.fade_in);
    draw(); if (part === 'move') { const v = snapTo(c, c.offset, s, ev); if (v !== c.offset) { c.offset = v; const n = $(`[data-id="${c.id}"]`); n.style.left = 25.4 * rem() + v * scale() + 'px'; } }
    $(`[data-id="${c.id}"]`)?.classList.add('held');
  }, () => { $('.guide')?.remove(); if (moved) { remember(before); changed(); } });
}
async function renameTrack(i) { const name = await ask('Rename track', song.tracks[i].name); if (name) { remember(); song.tracks[i].name = name.slice(0, 40); changed({audio: false}); } }
function trackMenu(anchor, i) {
  menu(anchor, [{text: 'Rename', icon: 'pencil', run: () => renameTrack(i)}, {text: 'Reset volume and pan', icon: 'undo-2', run: () => { remember(); Object.assign(song.tracks[i], {volume: 1, pan: 0}); changed(); }},
    {text: 'Delete track', icon: 'trash-2', run: () => { remember(); song.tracks.splice(i, 1); song.clips = song.clips.filter(c => c.track !== i); song.clips.forEach(c => c.track > i && c.track--); changed(); toast('Track deleted. Press Undo to bring it back.'); }}]);
}

// ---------- playing ----------
let playing = null, token = 0;
/** Every clip becomes a scheduled source, so faders, mute and solo act while it plays. */
const play = attempt(async () => {
  if (playing || recorder) return;
  if (!song.clips.length) return toast('Add a beat, a recording or some audio first.');
  if (pos >= songEnd() - .03) pos = 0;
  await begin();
});
async function begin() {
  const mine = ++token; await ctx.resume();
  const ready = await Promise.all(song.clips.map(c => buffer(c.path, c.speed, c.reverse)));
  if (mine !== token) return;
  const at = ctx.currentTime + .06, from = pos;
  const strips = song.tracks.map(() => { const gain = ctx.createGain(), split = ctx.createChannelSplitter(2), l = ctx.createGain(), r = ctx.createGain(), join = ctx.createChannelMerger(2); gain.connect(split); split.connect(l, 0); split.connect(r, 1); l.connect(join, 0, 0); r.connect(join, 0, 1); join.connect(output); return {gain, l, r, join}; });
  playing = {at, from, strips, nodes: [], beat: 0}; mixLive(true);
  song.clips.forEach((c, i) => {
    const len = lengthOf(c), skip = Math.max(0, from - c.offset); if (skip >= len) return;
    const src = ctx.createBufferSource(), env = ctx.createGain(), start = at + Math.max(0, c.offset - from), g = env.gain;
    const volume = t => Math.max(0, Math.min(1, c.fade_in ? t / c.fade_in : 1, c.fade_out ? (len - t) / c.fade_out : 1));
    src.buffer = ready[i]; g.setValueAtTime(volume(skip), start);
    if (c.fade_in > skip) g.linearRampToValueAtTime(1, start + c.fade_in - skip);
    if (c.fade_out) { const out = len - c.fade_out; if (out > skip) g.setValueAtTime(1, start + out - skip); g.linearRampToValueAtTime(0, start + len - skip); }
    src.connect(env).connect(strips[c.track].gain);
    src.start(start, (c.reverse ? c.duration - c.out : c.in) / c.speed + skip, len - skip); playing.nodes.push(src);
  });
  app.classList.add('playing'); $('#play').innerHTML = icon('square');
}
function mixLive(now) {
  if (!playing) return; const solo = song.tracks.some(t => t.solo);
  song.tracks.forEach((t, i) => { const s = playing.strips[i]; if (!s) return; const v = t.mute || solo && !t.solo ? 0 : t.volume, set = (p, x) => now ? p.setValueAtTime(x, ctx.currentTime) : p.setTargetAtTime(x, ctx.currentTime, .015);
    set(s.gain.gain, v); set(s.l.gain, Math.min(1, 1 - t.pan)); set(s.r.gain, Math.min(1, 1 + t.pan)); });
}
function halt() { token++; if (!playing) return; playing.nodes.forEach(n => { try { n.stop(); } catch {} }); playing.strips.forEach(s => s.join.disconnect()); playing = null; app.classList.remove('playing'); $('#play').innerHTML = icon('play'); }
function stop() { if (recorder) return finish(); if (playing) halt(); else token++; }
let restartTimer; const restart = () => { clearTimeout(restartTimer); restartTimer = setTimeout(attempt(async () => { if (playing) { halt(); if (song.clips.length) await begin(); } }), 60); };
function tick(at, strong) { const o = ctx.createOscillator(), g = ctx.createGain(); o.frequency.value = strong ? 1500 : 1000; g.gain.setValueAtTime(.3, at); g.gain.exponentialRampToValueAtTime(.001, at + .05); o.connect(g).connect(ctx.destination); o.start(at); o.stop(at + .06); }
function clicks(origin, from, run) { const beat = 60 / pattern.bpm; let n = Math.max(run.beat || 0, Math.ceil(from / beat - .001)); while (origin + n * beat - from < ctx.currentTime + .15) { const at = origin + n * beat - from; if (at > ctx.currentTime) tick(at, n % 4 === 0); n++; } run.beat = n; }
function frame() {
  if (playing || recorder) {
    const run = playing || recorder; pos = Math.max(run.from, run.from + ctx.currentTime - run.at);
    if (prefs.metro) clicks(run.at, run.from, run);
    if (playing && !recorder && pos >= songEnd()) { pos = songEnd(); halt(); }
    if (live) { live.peaks.push(level(recorder.meter)); if (span() !== live.span) { live.span = span(); draw(); } else growLive(); }
    placeHead();
    const x = headX - line.scrollLeft; if (x > room() * .92 || x < 0) { if (scale() * span() > room() + 4) line.scrollLeft = headX - room() * .1; }
  }
  const loud = playing || looping ? level() : 0; app.style.setProperty('--beat', (prefs.motion && (playing || looping) ? .55 + Math.min(1, loud * 1.7) * 1.1 : 1).toFixed(3));
  beatFrame(); requestAnimationFrame(frame);
}

// ---------- recording ----------
let recorder = null;
const record = attempt(async () => {
  if (recorder) return finish(); halt(); await ctx.resume();
  let stream; try { stream = await navigator.mediaDevices.getUserMedia({audio: {echoCancellation: false, noiseSuppression: false, autoGainControl: false}}); }
  catch { throw new Error('No microphone available. Plug one in, or allow it in Windows Settings > Privacy > Microphone.'); }
  if (page !== 'studio') go('studio');
  const meter = ctx.createAnalyser(), source = ctx.createMediaStreamSource(stream), chunks = [], tape = new MediaRecorder(stream, {audioBitsPerSecond: 256000}); source.connect(meter);
  tape.ondataavailable = e => e.data.size && chunks.push(e.data);
  if (prefs.overdub && song.clips.length && pos < songEnd() - .05) await begin();
  await new Promise(r => { tape.onstart = r; tape.start(500); });
  const now = ctx.currentTime, at = playing ? playing.at : now, from = playing ? playing.from : pos;
  // What was heard at `at` reached the speakers later, so that much is trimmed off the take.
  recorder = {tape, stream, source, meter, chunks, at, from, trim: Math.max(0, at - now + (playing ? (ctx.outputLatency || 0) + (ctx.baseLatency || 0) : 0))};
  live = {peaks: [], start: from}; app.classList.add('recording', 'playing'); draw(); toast(playing ? 'Recording along with your song. Press Record again to finish.' : 'Recording. Press Record again to finish.');
});
const finish = attempt(async () => {
  const r = recorder; if (!r || r.ending) return; r.ending = true;
  const done = new Promise(ok => r.tape.onstop = ok); r.tape.stop(); await done; r.stream.getTracks().forEach(t => t.stop()); r.source.disconnect(); halt();
  recorder = null; live = null; app.classList.remove('recording', 'playing'); draw(); toast('Saving your recording…');
  const found = await api('upload?kind=recording&name=r', new Blob(r.chunks));
  remember(); addClip(found, {at: r.from, trim: r.trim}); pos = r.from; changed();
});
function drawLive(s, left) { const art = el('canvas'); live.art = art; live.left = left; const n = el('div', {class: 'clip live', style: `left:${left + live.start * s}px;width:4px`}, art, el('span', {}, 'Recording…')); requestAnimationFrame(growLive); return n; }
function growLive() {
  if (!live?.node) return; const w = Math.max(4, (pos - live.start) * scale()), h = 5.6 * rem(); live.node.style.width = w + 'px'; const a = live.art; a.width = Math.min(6000, w); a.height = h; a.style.width = w + 'px';
  const g = a.getContext('2d'); g.fillStyle = '#ff7a92'; const n = Math.floor(a.width / 3); for (let i = 0; i < n; i++) { const v = Math.max(1, Math.min(1, live.peaks[Math.floor(i / n * live.peaks.length)] || 0) * h * .33); g.fillRect(i * 3, h * .61 - v, 2, v * 2); }
}

// ---------- studio buttons ----------
const withClip = fn => () => { const c = picked(); c ? fn(c) : toast('Click a clip first.'); };
const split = withClip(c => {
  const t = pos - c.offset; if (t < .02 || t > lengthOf(c) - .02) return toast('Move the playhead over the clip where you want the cut.');
  remember(); const o = {...c, id: nextId++}; const cut = c.reverse ? c.out - t * c.speed : c.in + t * c.speed;
  if (c.reverse) { c.in = cut; o.out = cut; } else { c.out = cut; o.in = cut; }
  c.fade_out = 0; o.fade_in = 0; o.offset = pos; c.fade_in = Math.min(c.fade_in, lengthOf(c)); o.fade_out = Math.min(o.fade_out, lengthOf(o)); song.clips.push(o); selected = o.id; changed();
});
const duplicate = withClip(c => { remember(); const o = {...c, id: nextId++, offset: c.offset + lengthOf(c), fresh: true}; song.clips.push(o); selected = o.id; changed(); });
const remove = withClip(c => { remember(); song.clips = song.clips.filter(o => o !== c); selected = null; changed(); });
const saveSong = attempt(async () => { let name = song.name; if (!song.path) { name = await ask('Name your song', 'My song'); if (!name) return; } const r = await api('save_project', {name, path: song.path, project: plain()}); Object.assign(song, r); toast(`Saved “${r.name}”.`); });
function load(r) { halt(); song = {name: r.name || 'Song', path: r.path || null, ...adopt({tracks: r.project.tracks, clips: r.project.clips})}; if (r.project.beat) { pattern = r.project.beat; beatDraw(); } past = []; next = []; selected = null; pos = 0; zoom = 0; $('#zoom').value = 0; paintRange($('#zoom')); song.clips.forEach(c => c.fresh = true); }
const openSong = attempt(async path => { const r = await api('open_project', {path}); load(r); go('studio'); changed(); if (r.missing.length) note(`Could not find: ${r.missing.join(', ')}`, null, true); });
$('#play').onclick = () => playing && !recorder ? halt() : recorder ? finish() : play(); $('#stop').onclick = () => { stop(); pos = 0; placeHead(); }; $('#record').onclick = () => record();
$('#rewind').onclick = () => { if (recorder) return; const was = playing; halt(); pos = 0; line.scrollLeft = 0; placeHead(); if (was) play(); };
$('#split').onclick = split; $('#copy').onclick = duplicate; $('#undo').onclick = $('#beatUndo').onclick = undo; $('#redo').onclick = $('#beatRedo').onclick = redo;
$('#zoom').oninput = e => { const s = scale(), mid = headX - line.scrollLeft; zoom = +e.target.value; const inside = mid >= 0 && mid <= room(); draw(); line.scrollLeft = inside ? pos * scale() - mid : line.scrollLeft / s * scale(); };
let scrollFrame; line.addEventListener('scroll', () => { if (zoom && !scrollFrame) scrollFrame = requestAnimationFrame(() => { scrollFrame = 0; if (Math.abs(line.scrollLeft - (line.drawn ?? -1e9)) > room() / 4) { line.drawn = line.scrollLeft; draw(); } }); });
line.addEventListener('wheel', e => { if (e.ctrlKey) { e.preventDefault(); const z = $('#zoom'); z.value = +z.value - Math.sign(e.deltaY) * .05; paintRange(z); z.oninput({target: z}); } else if (e.shiftKey) { e.preventDefault(); line.scrollLeft += e.deltaY; } }, {passive: false});
$('#metro').onclick = e => menu(e.currentTarget, [{text: 'Off', on: !prefs.metro, run: () => setMetro(false)}, {text: `On, ${pattern.bpm} BPM`, on: prefs.metro, run: () => setMetro(true)}, null, {info: 'The speed follows the tempo in Beat Maker.'}]);
function setMetro(on) { prefs.metro = on; keep(); $('#metro em').textContent = on ? 'On' : 'Off'; $('#metro').classList.toggle('ticking', on); $('#metro').style.setProperty('--bpm', pattern.bpm); }
$('#master').onclick = e => menu(e.currentTarget, [['Off', false], ['On', true]].map(([t, v]) => ({text: t, on: prefs.master === v, run: () => { prefs.master = v; keep(); labels(); }})).concat(null, {info: 'Evens out loudness for streaming when you export.'}));
$('#format').onclick = e => menu(e.currentTarget, info.formats.map(f => ({text: f, on: prefs.format === f, run: () => { prefs.format = f; keep(); labels(); }})));
function labels() { $('#master span').textContent = 'Auto-master: ' + (prefs.master ? 'On' : 'Off'); $('#format span').textContent = prefs.format; $$('#targets button').forEach(b => b.classList.toggle('on', b.textContent === prefs.format)); }
$('#add').onclick = e => menu(e.currentTarget, [{text: 'Make a beat', icon: 'drum', run: starts.beat}, {text: 'Record', icon: 'mic', run: record}, {text: 'Audio files', icon: 'file-audio', run: starts.import}, {text: 'From library', icon: 'folder', run: () => go('library')}]);
$('#more').onclick = e => menu(e.currentTarget, [{text: 'Save song', icon: 'save', key: 'Ctrl S', run: saveSong}, {text: 'Save a copy', icon: 'copy', run: () => { song.path = null; saveSong(); }}, {text: 'Open a project', icon: 'folder-open', run: () => { go('library'); setFilter('Projects'); }},
  {text: 'New song', icon: 'plus', run: () => { remember(); Object.assign(song, {name: 'Song', path: null, tracks: [], clips: []}); selected = null; pos = 0; halt(); changed(); toast('New song. Press Undo to bring the old one back.'); }}, null, {text: 'Delete clip', icon: 'trash-2', key: 'Delete', run: remove}], {right: true});
$('#export').onclick = attempt(async e => {
  if (!song.clips.length) return toast('There is nothing to export yet.'); const b = $('#export'), text = b.lastChild; b.classList.add('busy'); text.textContent = 'Exporting';
  try { const r = await api('export', {project: plain(), name: song.name === 'Song' ? 'My song' : song.name, format: prefs.format, master: prefs.master}); note(`Exported ${r.name}`, r.path); }
  finally { b.classList.remove('busy'); text.textContent = 'Export'; }
});
$('#clipTools').onclick = () => $('#panel').classList.contains('on') ? $('#panel').classList.remove('on') : picked() || song.clips.length === 1 ? clipPanel(true) : toast('Click a clip first, then open its tools.');
function clipPanel(open) {
  if (!picked() && song.clips.length === 1) { selected = song.clips[0].id; draw(); } const c = picked(), box = $('#panel'); if (!c) return; const t = song.tracks[c.track];
  if (!open && box.contains(document.activeElement) && document.activeElement.type === 'range') return;
  const drag = (text, value, min, max, step, show, set) => { const out = el('output', {}, show(value)), r = el('input', {type: 'range', min, max, step, value, 'aria-label': text}); let before = null; paintRange(r); r.oninput = () => { before ||= shot(); set(+r.value); out.textContent = show(+r.value); }; r.onchange = () => { if (before) remember(before); before = null; r.blur(); changed(); }; return el('label', {}, text, r, out); };
  const len = lengthOf(c), sec = v => v.toFixed(1) + 's';
  const rev = el('input', {type: 'checkbox'}); rev.checked = c.reverse; rev.onchange = () => { remember(); c.reverse = !c.reverse; changed(); };
  const target = el('button', {class: 'box drop', html: `<span>Vocals</span><span class="chev">${icon('chevron-down')}</span>`, onclick: () => menu(target, ['Vocals', 'Instrumental', 'All stems', 'Drums', 'Bass', 'Guitar', 'Piano', 'Other'].map(x => ({text: x, run: () => target.firstChild.textContent = x})))});
  box.replaceChildren(el('button', {class: 'x', 'aria-label': 'Close', html: icon('x'), onclick: () => box.classList.remove('on')}), el('h3', {}, c.path.split(/[\\/]/).pop()),
    drag('Speed', Math.log2(c.speed), -2, 2, .05, v => (2 ** v).toFixed(2) + '×', v => { c.speed = +(2 ** v).toFixed(3); const l = lengthOf(c); c.fade_in = Math.min(c.fade_in, l / 2); c.fade_out = Math.min(c.fade_out, l / 2); }),
    drag('Fade in', c.fade_in, 0, Math.max(.1, len - c.fade_out), .05, sec, v => c.fade_in = v), drag('Fade out', c.fade_out, 0, Math.max(.1, len - c.fade_in), .05, sec, v => c.fade_out = v),
    drag('Starts at', c.offset, 0, Math.max(30, songEnd()), .05, sec, v => c.offset = v), drag('Track pan', t.pan, -1, 1, .01, v => Math.abs(v) < .03 ? 'Centre' : (v < 0 ? 'L ' : 'R ') + Math.round(Math.abs(v) * 100), v => { t.pan = Math.abs(v) < .03 ? 0 : v; mixLive(); }),
    el('label', {}, 'Reverse', rev), el('label', {}, 'Separate with AI', target), el('div', {class: 'pairs'}, el('button', {class: 'glow', onclick: () => stems(c, target.firstChild.textContent)}, 'Separate'), el('button', {class: 'box drop', onclick: remove}, 'Delete clip')));
  if (open) requestAnimationFrame(() => box.classList.add('on'));
}
const stems = attempt(async (c, target) => {
  const {id, ...clip} = c; toast((await api('stems', {clip, target})).text); let last = '';
  for (;;) { await new Promise(r => setTimeout(r, 1500)); const j = await api('job', {}); if (j.state === 'running') { if (j.text !== last) toast(last = j.text); continue; } if (j.state !== 'done') throw new Error(j.text || 'Separation stopped.');
    const found = await Promise.all(j.paths.map(path => api('clip', {path}))); remember(); found.forEach(f => addClip(f, {at: c.offset})); note(`Separated ${found.length} part${found.length > 1 ? 's' : ''}.`); return changed(); }
});

// ---------- files in ----------
function pickFiles(what) { filesFor = what; $('#files').value = ''; $('#files').click(); }
$('#files').onchange = e => takeFiles([...e.target.files], filesFor); $('#import').onclick = () => pickFiles('library');
const takeFiles = attempt(async (files, what) => {
  if (!files.length) return; toast(`Adding ${files.length} file${files.length > 1 ? 's' : ''}…`); const found = [];
  for (const f of files) try { found.push(await api('upload?kind=file&name=' + encodeURIComponent(f.name), f)); } catch (e) { note(`${f.name}: ${e.message}`, null, true); }
  const project = found.find(f => f.project), audio = found.filter(f => f.path); if (project && what !== 'convert') await openSong(project.project);
  if (what === 'convert') { audio.forEach(f => queue.push({...f, state: 'Ready'})); drawQueue(); }
  else if (what === 'song') { if (audio.length) { remember(); audio.forEach(f => addClip(f)); go('studio'); changed(); } }
  else { loadLibrary(); if (audio.length) toast(`${audio.length} file${audio.length > 1 ? 's' : ''} added to your library.`); }
});
addEventListener('dragover', e => { e.preventDefault(); if (e.dataTransfer?.types.includes('Files')) app.classList.add('dropping'); });
addEventListener('dragleave', e => !e.relatedTarget && app.classList.remove('dropping'));
addEventListener('drop', e => { e.preventDefault(); app.classList.remove('dropping'); if (recorder) return; takeFiles([...e.dataTransfer.files], page === 'library' ? 'library' : page === 'convert' ? 'convert' : 'song'); });

// ---------- beat maker ----------
const DRUM_ICONS = {Kick: 'drum', Snare: 'disc-3', Clap: 'hand', 'Closed hat': null, 'Open hat': 'bell-ring', Tom: 'cylinder'};
const NOTES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
let pattern, view = 'drums', looping = null, beatPast = [], beatNext = [], lastStep = -1;
const beatKeep = (before = copyOf(pattern)) => { beatPast.push(before); if (beatPast.length > 60) beatPast.shift(); beatNext = []; };
function beatTravel(from, to) { if (!from.length) return; to.push(copyOf(pattern)); pattern = from.pop(); beatDraw(); beatChanged(); }
function beatChanged() { beatButtons(); if (looping) refreshLoop(); clearTimeout(saveTimer); saveTimer = setTimeout(() => api('autosave', plain()).catch(() => {}), 900); }
function beatButtons() { $('#beatUndo').disabled = !beatPast.length; $('#beatRedo').disabled = !beatNext.length; $('#tempo span').textContent = pattern.bpm + ' BPM'; $('#wave .value').textContent = pattern.wave; $('#bars .value').textContent = pattern.bars + (pattern.bars > 1 ? ' Bars' : ' Bar'); $$('.knob').forEach(k => k.set(pattern[k.dataset.key])); setMetro(prefs.metro); }
const noteAt = (row, step) => pattern.notes.find(n => n[1] === row && n[0] <= step && step < n[0] + n[2]);
function beatDraw() {
  const drums = view === 'drums', grid = $('.grid'), rows = drums ? Object.keys(DRUM_ICONS) : Array.from({length: info.high - info.low + 1}, (_, i) => info.high - i), scrolled = grid.scrollTop;
  $('.pattern').classList.toggle('melody', !drums); $$('[data-view]').forEach(b => b.classList.toggle('on', b.dataset.view === view));
  $('.ruler').replaceChildren(...Array.from({length: 16}, (_, i) => el('span', {}, i % 4 ? '' : String(i / 4 + 1))), el('b'));
  grid.replaceChildren(...rows.map(row => {
    const sharp = !drums && NOTES[row % 12].includes('#'), label = el('button', {class: 'label', 'data-tip': 'Click to hear it', onclick: () => hear(row)});
    if (drums) { label.append(DRUM_ICONS[row] ? el('span', {html: icon(DRUM_ICONS[row])}) : bars(), row.replace('hat', 'Hat')); } else label.append(NOTES[row % 12] + (Math.floor(row / 12) - 1));
    return el('div', {class: 'r' + (sharp ? ' sharp' : ''), 'data-row': row}, label, ...Array.from({length: 16}, (_, i) => el('div', {class: 'cell', 'data-step': i})));
  }), el('div', {class: 'sweep'}));
  paintCells(); if (!drums) grid.scrollTop = grid.dataset.seen ? scrolled : rows.length * 1.87 * rem() * .3; grid.dataset.seen = drums ? '' : 1; beatButtons();
}
function paintCells() {
  $$('.grid .r').forEach(r => $$('.cell', r).forEach((c, i) => {
    if (view === 'drums') c.classList.toggle('on', !!pattern.drums[r.dataset.row][i]);
    else { const n = noteAt(+r.dataset.row, i); c.classList.toggle('on', !!n); c.classList.toggle('tail', !!n && i > n[0]); c.classList.toggle('long', !!n && i < n[0] + n[2] - 1); }
  }));
}
const hear = attempt(async row => { $(`.r[data-row="${row}"] .label`)?.classList.add('hit'); setTimeout(() => $$('.hit').forEach(h => h.classList.remove('hit')), 320); if (looping) return; await ctx.resume(); const s = ctx.createBufferSource(); s.buffer = await wav(view === 'drums' ? `hit?drum=${encodeURIComponent(row)}` : `hit?note=${row}&wave=${pattern.wave}`); s.connect(output); s.start(); });
$('.grid').onpointerdown = e => {
  const cell = e.target.closest('.cell'); if (!cell || e.button) return; e.preventDefault(); const row = cell.parentNode.dataset.row, step = +cell.dataset.step, before = copyOf(pattern);
  const under = ev => document.elementFromPoint(ev.clientX, ev.clientY)?.closest('.cell');
  if (view === 'drums') { const v = pattern.drums[row][step] ? 0 : 1; const put = c => { pattern.drums[c.parentNode.dataset.row][+c.dataset.step] = v; c.classList.toggle('on', !!v); }; put(cell); if (v) hear(row); follow(e, ev => { const c = under(ev); if (c) put(c); }, () => { beatKeep(before); beatChanged(); }); }
  else { const old = noteAt(+row, step); if (old) { pattern.notes.splice(pattern.notes.indexOf(old), 1); paintCells(); beatKeep(before); return beatChanged(); }
    const n = [step, +row, 1]; pattern.notes.push(n); paintCells(); hear(+row); const later = Math.min(16, ...pattern.notes.filter(o => o !== n && o[1] === +row && o[0] > step).map(o => o[0]));
    follow(e, ev => { const c = under(ev); if (c) { n[2] = clamp(+c.dataset.step + 1, step + 1, later) - step; paintCells(); } }, () => { beatKeep(before); beatChanged(); }); }
};
const loopLength = () => 240 / pattern.bpm;
const refreshLoop = (() => { let timer, run = 0; return () => { clearTimeout(timer); timer = setTimeout(attempt(async () => {
  const mine = ++run, bpm = pattern.bpm, buf = await beatBuffer(pattern); if (mine !== run || !looping) return;
  const at = ctx.currentTime + .03, phase = ((at - looping.at) / looping.length % 1 + 1) % 1, gain = ctx.createGain(), src = ctx.createBufferSource();   // same place in the bar, new sound
  src.buffer = buf; src.loop = true; gain.gain.setValueAtTime(0, at); gain.gain.linearRampToValueAtTime(1, at + .012); src.connect(gain).connect(output); src.start(at, phase * buf.duration);
  looping.gain.gain.setValueAtTime(1, at); looping.gain.gain.linearRampToValueAtTime(0, at + .012); looping.src.stop(at + .02); looping = {src, gain, length: 240 / bpm, at: at - phase * 240 / bpm};
}), 90); }; })();
let beatToken = 0;
const beatPlay = attempt(async () => { if (looping) return beatStop(); const mine = ++beatToken; await ctx.resume(); const buf = await beatBuffer(pattern); if (mine !== beatToken || looping) return; const src = ctx.createBufferSource(), gain = ctx.createGain(), at = ctx.currentTime + .04; src.buffer = buf; src.loop = true; src.connect(gain).connect(output); src.start(at); looping = {src, gain, at, length: loopLength()}; lastStep = -1; app.classList.add('looping', 'playing'); $('#beatPlay').innerHTML = icon('square'); });
function beatStop() { beatToken++; if (!looping) return; looping.src.stop(); looping = null; app.classList.remove('looping', 'playing'); $('#beatPlay').innerHTML = icon('play'); }
function beatFrame() {
  if (!looping) return; const t = ctx.currentTime - looping.at; if (t < 0) return; const step = Math.floor(t / looping.length % 1 * 16); if (step === lastStep) return; lastStep = step;
  $('.sweep').style.left = `calc(14.3rem + (100% - 14.3rem)/16*${step})`; const b = $('.ruler b'); b.style.left = step / 16 * 100 + '%'; b.textContent = step + 1;
  $$(`.cell.on[data-step="${step}"]:not(.tail)`).forEach(c => { c.classList.remove('fire'); void c.offsetWidth; c.classList.add('fire'); });
}
$('#beatPlay').onclick = beatPlay; $('#fromTop').onclick = async () => { beatStop(); await beatPlay(); }; $$('[data-view]').forEach(b => b.onclick = () => { view = b.dataset.view; $('.grid').dataset.seen = ''; beatDraw(); });
$('#starter').onclick = e => menu(e.currentTarget, Object.entries(info.presets).map(([name, p]) => ({text: name, key: p.bpm + ' BPM', run: () => { beatKeep(); pattern.bpm = p.bpm; pattern.drums = copyOf(p.drums); $('#starter span').textContent = name; view = 'drums'; beatDraw(); looping ? beatChanged() : beatPlay(); }})));
$('#beatClear').onclick = () => { beatKeep(); if (view === 'drums') Object.values(pattern.drums).forEach(r => r.fill(0)); else pattern.notes = []; paintCells(); beatChanged(); };
const setTempo = v => { beatKeep(); pattern.bpm = clamp(Math.round(v), 40, 240); beatChanged(); };
$('#tempo').onclick = e => menu(e.currentTarget, [70, 80, 90, 100, 110, 120, 128, 140, 160].map(v => ({text: v + ' BPM', on: v === pattern.bpm, run: () => setTempo(v)})).concat(null, {text: 'Type a tempo…', run: async () => { const v = parseFloat(await ask('Tempo, 40 to 240 BPM', pattern.bpm, 'Set')); if (v) setTempo(v); }}), {right: true});
$('#tempo').addEventListener('wheel', e => { e.preventDefault(); setTempo(pattern.bpm - Math.sign(e.deltaY)); }, {passive: false});
$('#wave').onclick = e => menu(e.currentTarget, info.waves.map(w => ({text: w, on: w === pattern.wave, run: () => { beatKeep(); pattern.wave = w; beatChanged(); }})));
$('#bars').onclick = e => menu(e.currentTarget, [1, 2, 4, 8].map(n => ({text: n + (n > 1 ? ' Bars' : ' Bar'), on: n === pattern.bars, run: () => { beatKeep(); pattern.bars = n; beatChanged(); }})));
$('#toStudio').onclick = attempt(async () => { if (!pattern.notes.length && !Object.values(pattern.drums).some(r => r.some(Boolean))) return toast('Your beat is empty. Pick a starter beat or click some squares.'); const b = $('#toStudio'); b.classList.add('busy'); try { const found = await api('save_beat', {pattern}); remember(); addClip(found, {name: 'Beat'}); go('studio'); changed(); } finally { b.classList.remove('busy'); } });
function knob(key, label) {
  const arc = v => { const a = p => { const r = (135 + 270 * p) * Math.PI / 180; return [28 + 24 * Math.cos(r), 28 + 24 * Math.sin(r)]; }, [x, y] = a(0), [u, w] = a(Math.max(.001, v)); return `M${x} ${y}A24 24 0 ${v > .667 ? 1 : 0} 1 ${u} ${w}`; };
  const k = el('div', {class: 'knob', 'data-key': key, tabindex: 0, role: 'slider', 'aria-label': label, 'aria-valuemin': 0, 'aria-valuemax': 100, 'data-tip': 'Drag up or down. Double-click to reset'});
  k.innerHTML = `<svg viewBox="0 0 56 56"><defs><linearGradient id="kg" x1="0" y1="1" x2="1" y2="0"><stop stop-color="#8f7bff"/><stop offset="1" stop-color="#e3d2ff"/></linearGradient><radialGradient id="kf"><stop stop-color="#0d0e19"/><stop offset="1" stop-color="#10111d"/></radialGradient></defs><path class="base" d="${arc(1)}"/><path class="arc"/><circle cx="28" cy="28" r="17.5"/><line x1="28" y1="14.5" x2="28" y2="17"/></svg><span>${label}</span>`;
  let shown = 0, goal = 0, run; const paint = () => { $('.arc', k).setAttribute('d', arc(shown)); $('.arc', k).style.opacity = shown < .004 ? 0 : 1; $('line', k).setAttribute('transform', `rotate(${-135 + 270 * shown} 28 28)`); };
  k.set = v => { goal = v; k.setAttribute('aria-valuenow', Math.round(v * 100)); cancelAnimationFrame(run); const ease = () => { shown += (goal - shown) * .28; if (Math.abs(goal - shown) < .002) shown = goal; paint(); if (shown !== goal) run = requestAnimationFrame(ease); }; ease(); };
  const put = v => { pattern[key] = +clamp(v, 0, 1).toFixed(2); k.set(pattern[key]); $('span', k).textContent = Math.round(pattern[key] * 100) + '%'; if (looping) refreshLoop(); }, end = before => { $('span', k).textContent = label; beatKeep(before); beatChanged(); };
  k.onpointerdown = e => { e.preventDefault(); const from = pattern[key], before = copyOf(pattern); follow(e, ev => put(from + (e.clientY - ev.clientY + (ev.clientX - e.clientX) * .5) / (14 * rem())), () => pattern[key] !== from ? end(before) : 0); };
  k.ondblclick = () => { const b = copyOf(pattern); put(0); end(b); }; k.onwheel = e => { e.preventDefault(); const b = copyOf(pattern); put(pattern[key] - Math.sign(e.deltaY) * .05); end(b); };
  k.onkeydown = e => { const d = {ArrowUp: .05, ArrowRight: .05, ArrowDown: -.05, ArrowLeft: -.05}[e.key]; if (d) { e.preventDefault(); const b = copyOf(pattern); put(pattern[key] + d); end(b); } };
  return k;
}
$('.knobs').append(knob('reverb', 'Reverb'), knob('echo', 'Echo'), knob('filter', 'Muffle'));

// ---------- library ----------
let items = [], filter = 'All', sort = 'name', down = false, heard = null;
const loadLibrary = attempt(async () => { items = (await api('library', {})).items; drawLibrary(); });
const matches = {All: () => true, Beats: i => i.type === 'Beat', Recordings: i => i.type === 'Recording', Samples: i => i.type === 'Audio', Projects: i => i.type === 'Project'};
function setFilter(f) { filter = f; $$('#library .filters button').forEach(b => b.classList.toggle('on', b.textContent === f)); drawLibrary(); }
$$('#library .filters button').forEach(b => b.onclick = () => setFilter(b.textContent)); $$('[data-sort]').forEach(b => b.onclick = () => { down = sort === b.dataset.sort ? !down : b.dataset.sort === 'added'; sort = b.dataset.sort; drawLibrary(); });
const day = t => new Date(t * 1000).toLocaleDateString('en-US', {month: 'short', day: 'numeric', year: 'numeric'});
function drawLibrary() {
  $$('[data-sort]').forEach(b => { $('svg', b)?.remove(); b.classList.toggle('down', down); if (b.dataset.sort === sort) b.insertAdjacentHTML('beforeend', icon('chevron-up')); });
  const list = items.filter(matches[filter]).sort((a, b) => (typeof a[sort] === 'string' ? a[sort].localeCompare(b[sort], undefined, {numeric: true}) : (a[sort] ?? -1) - (b[sort] ?? -1)) * (down ? -1 : 1)), rows = $('#library .rows');
  if (!list.length) return rows.replaceChildren(el('div', {class: 'none'}, filter === 'All' ? 'Nothing here yet. Import audio, make a beat or record something.' : `No ${filter.toLowerCase()} yet.`));
  rows.replaceChildren(...list.map((i, n) => { const project = i.type === 'Project', dots = el('button', {class: 'dots', 'aria-label': 'More', html: icon('ellipsis'), onclick: () => fileMenu(dots, i)});
    const row = el('div', {class: 'row', style: `--n:${n}`, ondblclick: () => project ? openSong(i.path) : addPath(i.path)}, el('span', {class: 'bars mini thumb', html: bars().innerHTML}), el('button', {class: 'go', 'aria-label': project ? 'Open' : 'Play ' + i.name, html: icon('play'), onclick: () => project ? openSong(i.path) : preview(i.path, row)}), el('span', {class: 'title'}, i.name), el('span', {}, i.type), el('span', {class: 'num'}, whole(i.seconds)), el('span', {}, day(i.added)), dots); return row; }));
}
const preview = attempt(async (path, row) => {
  const same = heard && heard.path === path; if (heard) { try { heard.src?.stop(); } catch {} heard.row.classList.remove('live'); $('.go', heard.row).innerHTML = icon('play'); heard = null; } if (!path || same) return;
  const mine = heard = {path, row}; row.classList.add('live'); $('.go', row).innerHTML = icon('square'); await ctx.resume(); let buf; try { buf = await buffer(path, 1, false); } catch (e) { if (heard === mine) preview(null); throw e; } if (heard !== mine) return; mine.src = ctx.createBufferSource(); mine.src.buffer = buf; mine.src.connect(output); mine.src.onended = () => heard === mine && preview(null); mine.src.start();
});
const fileMenu = (anchor, i) => menu(anchor, [i.type === 'Project' ? {text: 'Open project', icon: 'folder-open', run: () => openSong(i.path)} : {text: 'Add to song', icon: 'plus', run: () => addPath(i.path)}, {text: 'Rename', icon: 'pencil', run: attempt(async () => { const name = await ask('Rename', i.name); if (!name) return; const r = await api('rename', {path: i.path, name}); song.clips.forEach(c => { if (c.path === i.path) { c.path = r.path; peaks.set(r.path, peaks.get(i.path)); } }); if (song.path === i.path) song.path = r.path; loadLibrary(); })},
  {text: 'Show in folder', icon: 'folder', run: attempt(() => api('reveal', {path: i.path}))}, null, {text: 'Move to Trash', icon: 'trash-2', run: attempt(async () => { if (song.clips.some(c => c.path === i.path)) return toast('Your open song uses this file. Remove it from the song first.', true); await api('trash', {path: i.path}); toast('Moved to the Trash folder inside your Resonate folder.'); loadLibrary(); })}], {right: true});

// ---------- converter ----------
let queue = [];
function drawQueue() { $('#convertAll').disabled = !queue.some(q => q.state === 'Ready'); $('#queue').replaceChildren(...(queue.length ? queue.map((q, n) => el('div', {class: 'row' + (q.state === 'Converting…' ? ' live' : ''), style: `--n:${q.shown ? 0 : n}`}, el('span', {class: 'bars mini thumb', html: bars().innerHTML}), el('span'), el('span', {class: 'title'}, q.name), el('span', {}, q.state), el('button', {'aria-label': 'Remove', html: icon('x'), onclick: () => { queue.splice(queue.indexOf(q), 1); drawQueue(); }}))) : [el('div', {class: 'none'}, 'Drop songs or videos here, or press Add files. Converted copies go to your Exports folder.')])); }
$('#pick').onclick = () => pickFiles('convert');
$('#convertAll').onclick = attempt(async () => { const b = $('#convertAll'); b.classList.add('busy'); let done = 0; for (const q of queue.filter(q => q.state === 'Ready')) { q.state = 'Converting…'; drawQueue(); try { const r = await api('convert', {path: q.path, format: prefs.format}); q.state = 'Saved as ' + prefs.format; q.name = r.name; done++; } catch (e) { q.state = 'Failed'; note(`${q.name}: ${e.message}`, null, true); } drawQueue(); } b.classList.remove('busy'); if (done) note(`Converted ${done} file${done > 1 ? 's' : ''} to ${prefs.format}.`); });

// ---------- search, activity, settings ----------
function search() {
  const input = el('input', {placeholder: 'Search files, beats and actions', 'aria-label': 'Search'}), results = el('div', {class: 'results'}), veil = el('div', {class: 'veil dark'}); let at = 0, found = [];
  const actions = [['Make a beat', 'drum', starts.beat], ['Record', 'mic', starts.record], ['Add audio files', 'folder-plus', starts.import], ['Export song', 'upload', () => $('#export').click()], ['Save song', 'save', saveSong], ['Convert files', 'music', () => go('convert')], ['Settings', 'settings', () => go('settings')], ...Object.keys(info.presets).map(p => [p + ' beat', 'drum', () => { go('beat'); beatKeep(); pattern.bpm = info.presets[p].bpm; pattern.drums = copyOf(info.presets[p].drums); view = 'drums'; beatDraw(); beatChanged(); }])];
  const paint = () => results.replaceChildren(...found.map(([t, i, run], n) => el('button', {class: n === at ? 'at' : '', onclick: () => { veil.remove(); run(); }}, el('span', {html: icon(i)}), t))), find = () => { const q = input.value.toLowerCase(); found = [...actions, ...items.map(i => [i.name, i.type === 'Project' ? 'folder-open' : 'file-audio', () => i.type === 'Project' ? openSong(i.path) : addPath(i.path)])].filter(r => r[0].toLowerCase().includes(q)).slice(0, 30); at = 0; paint(); };
  input.oninput = find; input.onkeydown = e => { e.stopPropagation(); if (e.key === 'Escape') veil.remove(); if (e.key === 'Enter' && found[at]) { veil.remove(); found[at][2](); } const d = {ArrowDown: 1, ArrowUp: -1}[e.key]; if (d) { e.preventDefault(); at = clamp(at + d, 0, found.length - 1); paint(); results.children[at]?.scrollIntoView({block: 'nearest'}); } };
  veil.onpointerdown = e => e.target === veil && veil.remove(); veil.append(el('div', {class: 'dialog', role: 'dialog'}, input, results)); $('#float').append(veil); input.focus(); find(); api('library', {}).then(r => { items = r.items; find(); }).catch(() => {});
}
$('#search').onclick = search;
$('#bell').onclick = e => { $('#bell').classList.remove('unread'); menu(e.currentTarget, activity.length ? activity.slice(0, 8).map(a => a.path ? {text: a.text, icon: 'folder', key: 'Show', run: attempt(() => api('reveal', {path: a.path}))} : {info: a.text}) : [{info: 'Exports, conversions and problems show up here.'}], {right: true}); };
$('#me').onclick = e => menu(e.currentTarget, [{info: `${info.user}, everything stays on this computer.`}, {text: 'Open my files', icon: 'folder-open', run: attempt(() => api('reveal', {}))}, {text: 'Settings', icon: 'settings', run: () => go('settings')}], {right: true});
for (const key of ['motion', 'snap', 'overdub']) { const box = $('#' + key); box.checked = prefs[key]; box.onchange = () => { prefs[key] = box.checked; keep(); app.classList.toggle('still', !prefs.motion); }; }
$('#openFolder').onclick = attempt(() => api('reveal', {}));
addEventListener('keydown', e => {
  if (e.target.matches('input:not([type=range]):not([type=checkbox])') || $('.veil.dark')) return; const k = e.key.toLowerCase(), c = e.ctrlKey || e.metaKey;
  const map = c ? {z: e.shiftKey ? redo : undo, y: redo, k: search, s: saveSong, d: page === 'studio' && duplicate} : {' ': () => page === 'beat' ? beatPlay() : page === 'studio' && $('#play').click(), escape: () => { closeMenu(); $('#panel').classList.remove('on'); }, ...(page === 'studio' ? {delete: remove, backspace: remove, s: split, home: () => $('#rewind').click()} : page === 'home' ? {arrowright: () => light(lit + 1), arrowleft: () => light(lit + 2)} : {})};
  if (map[k]) { e.preventDefault(); if (k === ' ') document.activeElement?.blur(); map[k](); }
});
addEventListener('resize', () => { moveGlides(); if (page === 'studio') draw(); });
addEventListener('beforeunload', () => { if (info) navigator.sendBeacon('/api/autosave', JSON.stringify(plain())); });

// ---------- start ----------
info = await api('state', {}); pattern = info.pattern; app.classList.toggle('still', !prefs.motion); $('#folder').textContent = info.folder;
if (info.autosave) load({project: info.autosave});
$('#targets').append(...info.formats.map(f => el('button', {onclick: () => { prefs.format = f; keep(); labels(); queue.forEach(q => q.state = q.state.startsWith('Saved') ? q.state : 'Ready'); drawQueue(); }}, f)));
if (!info.formats.includes(prefs.format)) prefs.format = 'MP3'; labels(); beatDraw(); drawQueue(); paintRange($('#zoom')); await document.fonts.ready; go('home'); requestAnimationFrame(frame);
if (info.queued.length) { const found = []; for (const path of info.queued) try { found.push(await api('clip', {path})); } catch (e) { note(e.message, null, true); } if (found.length) { remember(); found.forEach(f => addClip(f)); go('studio'); changed(); } }
document.documentElement.dataset.ready = 1;
