// Sounds of the crore milestone, on the Web Audio API like the contest's: a drum roll that lasts exactly as long
// as the counter climbs, the hit, and slow warm chords under the speech.
import { brass, drum, noise } from '../contest/contestSound';

const output = (ctx, level) => {
  const g = ctx.createGain();
  g.gain.value = level;
  g.connect(ctx.destination);
  return g;
};

export function playRoll(ctx, seconds) {
  const t = ctx.currentTime + 0.05;
  const out = output(ctx, 0.8);
  noise(ctx, out, t, seconds, { from: 200, to: 6000, peak: 0.25 });
  const beats = Math.round(seconds * 9);
  for (let i = 0; i < beats; i += 1) drum(ctx, out, t + seconds * (1 - (1 - i / beats) ** 1.5), 0.12 + (i / beats) * 0.5);
}

export function playHit(ctx) {
  const t = ctx.currentTime + 0.02;
  const out = output(ctx, 0.85);
  brass(ctx, out, [130.81, 196, 261.63], t, 0.4, 0.09);
  brass(ctx, out, [174.61, 220, 349.23], t + 0.45, 0.4, 0.09);
  brass(ctx, out, [130.81, 261.63, 329.63, 392, 523.25], t + 0.9, 2.2, 0.08);
  [0, 0.45, 0.9].forEach((d) => drum(ctx, out, t + d, 1, 200));
  noise(ctx, out, t + 0.3, 3.5, { from: 900, to: 1700, peak: 0.8 });          // the crowd
}

// C, G, A minor, F: held chords with a soft high note, repeated until the returned function is called.
export function startChords(ctx) {
  const rate = ctx.sampleRate;
  const bar = 2.8;
  const buf = ctx.createBuffer(1, Math.round(rate * bar * 4), rate);
  const d = buf.getChannelData(0);
  const add = (at, seconds, freq, level, attack) => {
    const from = Math.round(at * rate);
    const n = Math.round(seconds * rate);
    for (let i = 0; i < n; i += 1) {
      const t = i / rate;
      const shape = Math.min(1, t / attack) * Math.min(1, (seconds - t) / (seconds * 0.4));
      d[(from + i) % d.length] += level * shape * (Math.sin(2 * Math.PI * freq * t) + 0.25 * Math.sin(4 * Math.PI * freq * t));
    }
  };
  [[130.81, 164.81, 196], [98, 146.83, 196], [110, 164.81, 220], [87.31, 130.81, 174.61]].forEach((chord, b) => {
    chord.forEach((f) => add(b * bar, bar * 1.25, f, 0.2, 0.7));
    add(b * bar, bar, chord[2] * 2, 0.07, 0.02);
    add(b * bar + bar / 2, bar / 2, chord[1] * 4, 0.05, 0.02);
  });
  const src = ctx.createBufferSource();
  src.buffer = buf;
  src.loop = true;
  const g = ctx.createGain();
  g.gain.setValueAtTime(0.0001, ctx.currentTime);
  g.gain.exponentialRampToValueAtTime(0.16, ctx.currentTime + 2);
  src.connect(g).connect(ctx.destination);
  src.start();
  return () => {
    const t = ctx.currentTime;
    g.gain.cancelScheduledValues(t);
    g.gain.setValueAtTime(0.16, t);
    g.gain.exponentialRampToValueAtTime(0.0001, t + 1.5);
    src.stop(t + 1.6);
  };
}
