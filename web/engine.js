// Sound and requests to the app behind this window.
export const ctx = new AudioContext({latencyHint: 'interactive'});
const limiter = ctx.createDynamicsCompressor(), meter = ctx.createAnalyser();
Object.assign(limiter.threshold, {value: -3}); limiter.ratio.value = 20; limiter.attack.value = .002; limiter.release.value = .08; limiter.knee.value = 0;
export const output = ctx.createGain(); output.connect(limiter).connect(meter).connect(ctx.destination); meter.fftSize = 512;
const samples = new Float32Array(512);
export function level(node = meter) { node.fftSize = 512; node.getFloatTimeDomainData(samples); let top = 0; for (const v of samples) top = Math.max(top, Math.abs(v)); return top; }

async function check(r) { if (r.ok) return r; let text; try { text = (await r.json()).error; } catch {} throw new Error(text || 'Resonate stopped responding. Close it and open it again.'); }
const send = async (path, body) => { let r; try { r = await fetch('/api/' + path, {method: 'POST', body: body instanceof Blob ? body : JSON.stringify(body)}); } catch { throw new Error('Resonate stopped responding. Close it and open it again.'); } return check(r); };
export const api = async (path, body) => (await send(path, body)).json();
export const beatBuffer = async pattern => ctx.decodeAudioData(await (await send('render_beat', {pattern})).arrayBuffer());

const cache = new Map();
/** Decoded sound, kept for the most recent 24 files. */
export function wav(url) {
  if (cache.has(url)) { const hit = cache.get(url); cache.delete(url); cache.set(url, hit); return hit; }
  const job = fetch('/' + url).then(check).then(r => r.arrayBuffer()).then(b => ctx.decodeAudioData(b));
  cache.set(url, job); job.catch(() => cache.delete(url)); if (cache.size > 24) cache.delete(cache.keys().next().value); return job;
}
export const buffer = (path, speed, reverse) => wav(`audio?path=${encodeURIComponent(path)}&speed=${speed}&reverse=${reverse ? 1 : 0}`);
