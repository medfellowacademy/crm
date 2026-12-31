import React, { useEffect, useRef, useState } from 'react';
import Confetti from '../tv/Confetti';
import { useCountUp } from '../tv/TvKit';
import { playCelebration } from '../tv/tvSound';
import { BODY_FONT, CHARCOAL, DISPLAY_FONT, INK, LEMON, loadBrandFonts } from '../salesTheme';
import { loadVoice, playLines } from '../contest/contestSound';
import { playHit, playRoll, startChords } from './croreSound';
import { croreScript, monthName, ONE_CRORE, showCrore } from './crore';

const ROLL_MS = 4200;              // the counter lands just before the hit
const CONFETTI = ['#ffffff', INK, '#ff9a1a', LEMON, '#ffffff'];
const size = (vw, vh) => `min(${vw}vw, ${vh}vh)`;

function Climb({ to }) {
  const n = useCountUp(to, ROLL_MS);
  return (
    <div style={{ fontFamily: DISPLAY_FONT, color: LEMON, fontSize: size(10.5, 24), lineHeight: 1, whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
      ₹{n.toLocaleString('en-IN')}
    </div>
  );
}

// Every month so far as a bar, and the crore line that only the last one goes through.
function Growth({ crore }) {
  const goal = crore.level * ONE_CRORE;
  const top = Math.max(goal, ...crore.months.map((m) => m.revenue)) * 1.06;
  return (
    <div style={{ width: '86vw' }}>
      <div style={{ position: 'relative', height: '52vh', display: 'flex', alignItems: 'flex-end', gap: '1.6vw' }}>
        <div style={{ position: 'absolute', left: 0, right: 0, bottom: `${(goal / top) * 100}%`, borderTop: '4px dashed #ffffff', zIndex: 1 }}>
          <span style={{ position: 'absolute', left: 0, bottom: 8, fontFamily: DISPLAY_FONT, fontSize: size(2.6, 4.6), whiteSpace: 'nowrap' }}>₹{crore.level} crore</span>
        </div>
        {crore.months.map((m, i) => {
          const last = m.month === crore.month;
          return (
            <div key={m.month} style={{ flex: 1, minWidth: 0, height: `${(m.revenue / top) * 100}%`, background: last ? LEMON : '#6b6b6b', borderRadius: '10px 10px 0 0', transformOrigin: 'bottom', animation: `croreGrow .9s ${i * 0.16}s cubic-bezier(.2,.8,.2,1) both` }} />
          );
        })}
      </div>
      <div style={{ display: 'flex', gap: '1.6vw', marginTop: '1.4vh' }}>
        {crore.months.map((m) => (
          <div key={m.month} style={{ flex: 1, minWidth: 0, textAlign: 'center', color: m.month === crore.month ? LEMON : '#e0e0e0', whiteSpace: 'nowrap' }}>
            <div style={{ fontFamily: DISPLAY_FONT, fontSize: size(1.75, 3.6) }}>{showCrore(m.revenue)}</div>
            <div style={{ fontWeight: 700, fontSize: size(1.5, 3) }}>{monthName(m.month).slice(0, 3)}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

function People({ people, called, photo }) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: '2.6vh 1.4vw', width: '92vw' }}>
      {people.map((p, i) => {
        const on = called === i;
        const was = i <= called;
        return (
          <div key={p.name} style={{ width: size(13.5, 24), textAlign: 'center', opacity: was ? 1 : 0.4, transform: on ? 'scale(1.1)' : 'none', transition: 'opacity .25s, transform .25s' }}>
            <div style={{ display: 'grid', placeItems: 'center' }}>{photo(p, was ? LEMON : '#6b6b6b', on)}</div>
            <div style={{ marginTop: '.8vh', fontWeight: 700, fontSize: size(1.8, 3.3), lineHeight: 1.15, color: on ? LEMON : '#fff' }}>{p.name}</div>
          </div>
        );
      })}
    </div>
  );
}

// The whole milestone, full screen: a pause, the climb to the crore, the speech, and the applause.
// `ctx` is an unlocked AudioContext, or null to run it silently. `photo(person, ring, lit)` draws a face.
export default function CroreCelebration({ crore, ctx, loadNames, photo, onDone, children }) {
  const first = useRef({ crore, ctx, loadNames });         // one celebration keeps one script, whatever the feed does
  const done = useRef(onDone);
  done.current = onDone;
  const [line, setLine] = useState({ scene: 'stop', text: '' });
  const [called, setCalled] = useState(-1);
  const c = first.current.crore;

  useEffect(() => {
    loadBrandFonts();
    const f = first.current;
    const lines = croreScript(f.crore);
    let gone = false;
    let stop;
    let endChords = () => {};
    const sound = (play) => { if (f.ctx) { try { play(f.ctx); } catch { /* sound is optional */ } } };
    const wait = (ms) => new Promise((r) => { setTimeout(r, ms); });
    const clips = f.ctx ? Promise.race([loadVoice(f.ctx, lines, f.loadNames), wait(10000)]).catch(() => null) : null;
    Promise.all([clips, wait(1200)]).then(([ready]) => {
      if (gone) return;
      stop = playLines(lines, {
        ctx: f.ctx,
        clips: ready,
        onLine: (l) => {
          setLine(l);
          if (l.person) setCalled(f.crore.people.findIndex((p) => p.name === l.person));
          else if (l.text) setCalled((n) => (n < 0 ? n : f.crore.people.length));      // everyone stays lit
          if (l.fx === 'roll') sound((a) => playRoll(a, ROLL_MS / 1000));
          if (l.fx === 'hit') sound((a) => { playHit(a); endChords = startChords(a); });
          if (l.fx === 'applause') { endChords(); endChords = () => {}; sound((a) => playCelebration(a, { big: true })); }
        },
        onDone: () => done.current?.(),
      });
    });
    return () => { gone = true; stop?.(); endChords(); };
  }, []);

  const { scene, text } = line;
  const bright = scene === 'crossed' || scene === 'next' || scene === 'clap';
  const unit = c.level === 1 ? '₹1 crore' : `₹${c.level} crore`;
  const statement = (t, s = size(5.4, 10.5)) => (
    <div key={t} style={{ fontFamily: DISPLAY_FONT, fontSize: s, lineHeight: 1.12, maxWidth: '86vw', textAlign: 'center', textWrap: 'balance', animation: 'croreIn .5s both' }}>{t}</div>
  );
  const caption = (t) => <div style={{ minHeight: '2.6em', marginTop: '3.5vh', fontWeight: 700, fontSize: size(2.7, 4.8), lineHeight: 1.25, maxWidth: '84vw', textAlign: 'center', textWrap: 'balance' }}>{t}</div>;

  return (
    <div role="dialog" aria-label={`${unit} milestone`} style={{ position: 'fixed', inset: 0, zIndex: 1200, overflow: 'hidden', background: bright ? LEMON : CHARCOAL, color: bright ? INK : '#fff', fontFamily: BODY_FONT, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center' }}>
      <style>{`
        @keyframes croreGrow { from { transform: scaleY(0); } to { transform: scaleY(1); } }
        @keyframes croreIn { from { opacity: 0; transform: translateY(18px); } to { opacity: 1; transform: none; } }
        @keyframes croreStamp { 0% { transform: scale(2.4); opacity: 0; } 55% { transform: scale(.96); opacity: 1; } 100% { transform: scale(1); } }
        [aria-label$="milestone"] .sales-face { background: #fff !important; }
        @media (prefers-reduced-motion: reduce) { [aria-label$="milestone"] * { animation-duration: .01s !important; animation-delay: 0s !important; } }
      `}</style>
      {scene === 'stop' && text && statement(text)}
      {scene === 'climb' && (
        <>
          <div style={{ fontWeight: 700, fontSize: size(3, 5.4), marginBottom: '2vh' }}>{text}</div>
          <Climb to={c.level * ONE_CRORE} />
        </>
      )}
      {scene === 'crossed' && (
        <>
          <div style={{ fontFamily: DISPLAY_FONT, fontSize: size(17, 36), lineHeight: 0.95, letterSpacing: '-0.03em', whiteSpace: 'nowrap', animation: 'croreStamp .55s cubic-bezier(.2,.9,.3,1) both' }}>{unit}</div>
          <div style={{ marginTop: '3vh', fontWeight: 700, fontSize: size(3, 5.4) }}>
            {monthName(c.month)}: ₹{Math.round(c.revenue).toLocaleString('en-IN')} from {c.enrolled} enrollments
          </div>
          {caption(text)}
        </>
      )}
      {scene === 'growth' && <><Growth crore={c} />{caption(text)}</>}
      {scene === 'words' && statement(text)}
      {scene === 'people' && <><People people={c.people} called={called} photo={photo} />{caption(line.person ? '' : text)}</>}
      {scene === 'next' && statement(text, size(9, 18))}
      {scene === 'clap' && statement(text, size(7, 14))}
      {(scene === 'crossed' || scene === 'clap') && <Confetti burstKey={scene} colors={CONFETTI} ms={scene === 'clap' ? 9000 : 12000} zIndex={1201} />}
      {children && <div style={{ position: 'absolute', right: 20, top: 20, zIndex: 1202 }}>{children}</div>}
    </div>
  );
}
