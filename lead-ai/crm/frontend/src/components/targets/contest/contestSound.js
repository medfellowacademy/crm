// The contest announcement: a drum build-up and a stadium hit (made with the Web Audio API, so there is
// no sound file to host or license), then the names read out by the browser's own voice.

function drum(ctx, out, at, gain, from = 150) {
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

function noise(ctx, out, at, seconds, { from, to, peak, type = 'bandpass' }) {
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

function brass(ctx, out, freqs, at, seconds, gain) {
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

const voiceFor = (synth) => {
  const all = synth.getVoices();
  return all.find((v) => /en[-_]IN/i.test(v.lang)) || all.find((v) => /^en/i.test(v.lang)) || null;
};
const readingTime = (text) => 900 + text.length * 62;      // ms, for screens that have no voice

// Says the lines one after another and reports which one is on. Works silently (same pace) without a voice.
// Returns a function that stops it.
export function speakLines(lines, { voice, onLine, onDone }) {
  const synth = typeof window !== 'undefined' ? window.speechSynthesis : null;
  const say = !!(voice && synth && window.SpeechSynthesisUtterance);
  let stopped = false;
  let timer;
  const run = (i) => {
    if (stopped) return;
    clearTimeout(timer);
    if (i >= lines.length) { onDone?.(); return; }
    onLine?.(lines[i]);
    const wait = readingTime(lines[i].text);
    if (!say) { timer = setTimeout(() => run(i + 1), wait); return; }
    const u = new window.SpeechSynthesisUtterance(lines[i].text);
    const v = voiceFor(synth);
    if (v) u.voice = v;
    u.lang = v?.lang || 'en-IN';
    u.rate = 0.98;
    u.pitch = 1.08;
    const began = Date.now();
    let ended = false;
    // A device with a broken or muted voice "finishes" at once: hold the line long enough to be read.
    const finish = (least) => () => {
      if (ended || stopped) return;
      ended = true;
      clearTimeout(timer);
      timer = setTimeout(() => run(i + 1), Math.max(0, least - (Date.now() - began)));
    };
    u.onend = finish(wait * 0.6);
    u.onerror = finish(wait);
    timer = setTimeout(finish(0), wait * 2 + 2500);        // some TV browsers never say they finished
    synth.speak(u);
  };
  if (say) synth.cancel();
  run(0);
  return () => { stopped = true; clearTimeout(timer); if (say) synth.cancel(); };
}
