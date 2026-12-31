// The contest announcement: a drum build-up and a stadium hit, then recorded phrases over a quiet beat.
// All of it goes through the Web Audio API, which TV browsers have; their built-in speech is often missing.
import { code } from './voice';

export function drum(ctx, out, at, gain, from = 150) {
  const o = ctx.createOscillator();
  const g = ctx.createGain();
  o.frequency.setValueAtTime(from, at);
  o.frequency.exponentialRampToValueAtTime(45, at + 0.18);
  g.gain.setValueAtTime(gain, at);
  g.gain.exponentialRampToValueAtTime(0.0001, at + 0.32);
  o.connect(g).connect(out);
  o.start(at);
  o.stop(at + 0.35);
}

export function noise(ctx, out, at, seconds, { from, to, peak, type = 'bandpass' }) {
  const buf = ctx.createBuffer(1, Math.floor(ctx.sampleRate * seconds), ctx.sampleRate);
  const d = buf.getChannelData(0);
  for (let i = 0; i < d.length; i += 1) d[i] = Math.random() * 2 - 1;
  const src = ctx.createBufferSource();
  src.buffer = buf;
  const f = ctx.createBiquadFilter();
  f.type = type;
  f.frequency.setValueAtTime(from, at);
  f.frequency.exponentialRampToValueAtTime(to, at + seconds);
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, at);
  g.gain.exponentialRampToValueAtTime(peak, at + seconds * 0.7);
  g.gain.exponentialRampToValueAtTime(0.0001, at + seconds);
  src.connect(f).connect(g).connect(out);
  src.start(at);
}

export function brass(ctx, out, freqs, at, seconds, gain) {
  const f = ctx.createBiquadFilter();
  f.type = 'lowpass';
  f.frequency.setValueAtTime(500, at);
  f.frequency.exponentialRampToValueAtTime(3200, at + 0.12);
  f.connect(out);
  freqs.forEach((freq) => [-4, 4].forEach((cents) => {
    const o = ctx.createOscillator();
    const g = ctx.createGain();
    o.type = 'sawtooth';
    o.frequency.value = freq;
    o.detune.value = cents;
    g.gain.setValueAtTime(0.0001, at);
    g.gain.exponentialRampToValueAtTime(gain, at + 0.04);
    g.gain.exponentialRampToValueAtTime(0.0001, at + seconds);
    o.connect(g).connect(f);
    o.start(at);
    o.stop(at + seconds + 0.05);
  }));
}

export const INTRO_SECONDS = 3.6;

export function playContestIntro(ctx) {
  const t = ctx.currentTime + 0.05;
  const out = ctx.createGain();
  out.gain.value = 0.85;
  out.connect(ctx.destination);
  noise(ctx, out, t, 1.6, { from: 300, to: 5000, peak: 0.22 });                              // riser
  for (let i = 0; i < 14; i += 1) drum(ctx, out, t + 1.6 * (1 - (1 - i / 14) ** 1.6), 0.25 + i * 0.03);   // speeding-up drums
  const hit = t + 1.65;
  brass(ctx, out, [146.83, 220, 293.66], hit, 0.35, 0.09);
  brass(ctx, out, [146.83, 220, 293.66], hit + 0.38, 0.25, 0.09);
  brass(ctx, out, [174.61, 261.63, 349.23, 523.25], hit + 0.62, 1.5, 0.09);
  [0, 0.38, 0.62].forEach((d) => drum(ctx, out, hit + d, 0.9, 190));
  noise(ctx, out, hit + 0.6, 2.2, { from: 900, to: 1500, peak: 0.8 });                       // crowd
}

// A quiet beat that keeps going under the voice, so the room never falls silent. Returns a function that ends it.
export function startBeat(ctx) {
  const rate = ctx.sampleRate;
  const beat = 60 / 112;
  const buf = ctx.createBuffer(1, Math.round(rate * beat * 8), rate);
  const d = buf.getChannelData(0);
  const add = (at, seconds, wave) => {
    const from = Math.round(at * rate);
    for (let i = 0; i < seconds * rate; i += 1) d[(from + i) % d.length] += wave(i / rate);
  };
  const bass = [73.42, 73.42, 87.31, 65.41];
  for (let b = 0; b < 8; b += 1) {
    add(b * beat, 0.22, (t) => 0.9 * Math.exp(-t * 16) * Math.sin(2 * Math.PI * (48 * t + 5 * (1 - Math.exp(-t * 30)))));
    add((b + 0.5) * beat, 0.05, (t) => 0.22 * Math.exp(-t * 90) * (Math.random() * 2 - 1));
    if (b % 2) add(b * beat, 0.14, (t) => 0.3 * Math.exp(-t * 28) * (Math.random() * 2 - 1));
    const f = bass[Math.floor(b / 2)];
    [0, 0.5].forEach((o) => add((b + o) * beat, 0.2, (t) => 0.3 * Math.min(1, t * 200) * Math.exp(-t * 9) * (Math.sin(2 * Math.PI * f * t) + 0.4 * Math.sin(4 * Math.PI * f * t))));
  }
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.loop = true;
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, ctx.currentTime);
  g.gain.exponentialRampToValueAtTime(0.2, ctx.currentTime + 1);
  src.connect(g).connect(ctx.destination);
  src.start();
  return () => {
    const t = ctx.currentTime;
    g.gain.cancelScheduledValues(t);
    g.gain.setValueAtTime(0.2, t);
    g.gain.exponentialRampToValueAtTime(0.0001, t + 1.2);
    src.stop(t + 1.3);
  };
}

const decode = (ctx, bytes) => new Promise((ok, no) => { ctx.decodeAudioData(bytes, ok, no); });     // the older form, for TVs
const bytesOf = (b64) => Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer;
const phraseList = (lines) => lines.flatMap((l) => l.say || []);

// Loads the recordings a script needs: {phrase: AudioBuffer}. `loadNames(codes)` gives the private ones as
// {code: base64}. Anything missing is left out; the announcement goes on without it.
export async function loadVoice(ctx, lines, loadNames) {
  const out = new Map();
  const names = [...new Set(phraseList(lines).filter((p) => p.name).map((p) => p.name))];
  let priv = {};
  try { if (names.length) priv = await loadNames(names.map(code)) || {}; } catch { /* use the general wording */ }
  await Promise.all(names.filter((n) => priv[code(n)]).map(async (n) => {
    try { out.set(n, await decode(ctx, bytesOf(priv[code(n)]))); } catch { /* damaged recording */ }
  }));
  const general = [...new Set(phraseList(lines).map((p) => (p.name ? !out.has(p.name) && p.alt : p)).filter(Boolean))];
  await Promise.all(general.map(async (p) => {
    try {
      const r = await fetch(`/voice/${code(p)}.mp3`);
      if (r.ok) out.set(p, await decode(ctx, await r.arrayBuffer()));
    } catch { /* no recording of this one */ }
  }));
  return out;
}

const readingTime = (text) => 900 + text.length * 62;      // ms, for a line that has no sound

// Goes through the lines: shows each one and plays its recordings back to back. Without sound it keeps a
// reading pace, or the line's own `ms`; `gap` is the pause after a spoken line. Returns a function that stops it.
export function playLines(lines, { ctx, clips, onLine, onDone }) {
  let stopped = false;
  let timer;
  let playing = [];
  const run = (i) => {
    if (stopped) return;
    if (i >= lines.length) { onDone?.(); return; }
    onLine?.(lines[i]);
    const bufs = ctx && clips ? (lines[i].say || []).map((p) => clips.get(p.name || p) || clips.get(p.alt)).filter(Boolean) : [];
    if (!bufs.length) { timer = setTimeout(() => run(i + 1), lines[i].ms || readingTime(lines[i].text)); return; }
    let at = ctx.currentTime + 0.05;
    playing = bufs.map((b) => {
      const src = ctx.createBufferSource();
      src.buffer = b;
      src.connect(ctx.destination);
      src.start(at);
      at += b.duration + 0.06;
      return src;
    });
    timer = setTimeout(() => run(i + 1), (at - ctx.currentTime) * 1000 + (lines[i].gap ?? 350));
  };
  run(0);
  return () => {
    stopped = true;
    clearTimeout(timer);
    playing.forEach((s) => { try { s.stop(); } catch { /* already over */ } });
  };
}
