import React from 'react';
import { DISPLAY_FONT, BODY_FONT } from '../salesTheme';
import { podium, showLakhs } from './contest';

// The artwork has three empty blocks and a phone. Names, photos and numbers are drawn on top of it, so the
// board is always live. Positions are percentages of the picture; sizes are cqw (1% of the board's width).
const SPOT = [
  { left: 8.2, width: 16.2, top: 47, glow: '#ff2d2d', medal: '#1' },
  { left: 27, width: 15.8, top: 53.5, glow: '#dfe4ea', medal: '2' },
  { left: 45, width: 15.8, top: 59.5, glow: '#ffa45c', medal: '3' },
];
const FLOOR = 74.5;
const RED = 'linear-gradient(180deg,#ff9a8c,#ff2a2a 65%,#c40d0d)';
const WHITE = 'linear-gradient(180deg,#fff 35%,#b9b9b9)';
const metal = (backgroundImage) => ({ backgroundImage, WebkitBackgroundClip: 'text', backgroundClip: 'text', color: 'transparent', filter: 'drop-shadow(0 .25cqw .2cqw #000)' });
const oneLine = { whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' };
const nameSize = (name) => Math.min(2, 21 / Math.max(6, name.length));

export default function ContestBoard({ people, prize, line, spot = null, leader, fresh, photo, style }) {
  const top = podium(people);
  const at = (o) => ({ position: 'absolute', ...o });
  return (
    <div style={{ containerType: 'inline-size', width: '100%', ...style }}>
      <style>{`
        @keyframes contestPulse { 0%,100% { transform: scale(1); } 50% { transform: scale(1.07); } }
        @keyframes contestRise { from { opacity: 0; transform: translateY(2cqw); } to { opacity: 1; transform: none; } }
        @media (prefers-reduced-motion: reduce) { .contest-spot { animation: none !important; } }
      `}</style>
      <div style={{ position: 'relative', aspectRatio: '16 / 9', overflow: 'hidden', borderRadius: '1.6cqw', color: '#fff', fontFamily: BODY_FONT, background: '#0a0303 url(/sales-contest.jpg) center / cover', textAlign: 'center' }}>
        <div style={at({ left: '26%', right: '4%', top: '3.5%', fontFamily: DISPLAY_FONT, textTransform: 'uppercase', transform: 'skewX(-8deg)' })}>
          <div style={{ display: 'inline-block', fontFamily: BODY_FONT, fontWeight: 700, fontSize: '1.35cqw', letterSpacing: '.45cqw', padding: '.3cqw 2cqw', background: '#a80c0c', borderRadius: '.4cqw' }}>
            {(leader && '★ New leader ★') || (fresh && '★ New number ★') || '• Live leaderboard •'}
          </div>
          <div style={{ fontSize: '5.4cqw', lineHeight: 1.12, ...metal(WHITE) }}>Sales contest</div>
          <div style={{ fontSize: '3.7cqw', lineHeight: 1.1, ...metal(RED) }}>Highest revenue race</div>
        </div>

        {top.map((p, i) => {
          const s = SPOT[i];
          const on = spot === i;
          return (
            <div key={p.name} className="contest-spot" style={at({ left: `${s.left}%`, width: `${s.width}%`, bottom: `${100 - FLOOR}%`, animation: `contestRise .7s ${0.25 * (2 - i)}s both` })}>
              <div style={{ animation: on ? 'contestPulse .9s ease-in-out infinite' : undefined, transformOrigin: '50% 100%' }}>
                {i > 0 && <div style={{ display: 'grid', placeItems: 'center', marginBottom: '1cqw' }}>{photo(p, s.glow, on)}</div>}
                <div style={{ height: `${(FLOOR - s.top) * 0.5625}cqw`, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: '.35cqw' }}>
                  {i === 0 && photo(p, s.glow, on)}
                  <div style={{ ...oneLine, maxWidth: '94%', boxSizing: 'border-box', background: '#050505cc', border: `.12cqw solid ${s.glow}`, borderRadius: '.4cqw', padding: '.15cqw .8cqw', fontFamily: DISPLAY_FONT, fontSize: `${nameSize(p.name)}cqw`, textTransform: 'uppercase' }}>
                    <span style={{ color: s.glow, marginRight: '.5cqw' }}>{s.medal}</span>{p.name}
                  </div>
                  <div style={{ fontFamily: DISPLAY_FONT, fontSize: ['3.2cqw', '2.9cqw', '2.5cqw'][i], lineHeight: 1, textShadow: `0 0 1.4cqw ${s.glow}, 0 .2cqw .3cqw #000` }}>
                    {showLakhs(p.revenue)}<span style={{ fontSize: '1.35cqw', marginLeft: '.4cqw' }}>Lakhs</span>
                  </div>
                </div>
              </div>
            </div>
          );
        })}
        {!top.length && (
          <div style={at({ left: '7%', width: '55%', top: '56%', fontFamily: DISPLAY_FONT, fontSize: '3cqw', lineHeight: 1.1, textShadow: '0 .2cqw .6cqw #000' })}>Who takes the first spot?</div>
        )}

        <div style={at({ right: '5%', width: '30%', top: '80%' })}>
          <div style={{ display: 'inline-block', background: '#050505e6', border: '.14cqw solid #ff2d2d', borderRadius: '.5cqw', padding: '.4cqw 1.2cqw' }}>
            <div style={{ fontWeight: 700, fontSize: '1.1cqw', letterSpacing: '.3cqw', color: '#ff8f80' }}>GRAND PRIZE</div>
            <div style={{ fontFamily: DISPLAY_FONT, fontSize: `${Math.min(1.9, 38 / Math.max(prize.length, 20))}cqw`, textTransform: 'uppercase' }}>{prize}</div>
          </div>
        </div>
        <div style={at({ left: '5%', width: '58%', top: '78.5%', fontFamily: DISPLAY_FONT, textTransform: 'uppercase', transform: 'skewX(-8deg)' })}>
          <div style={{ fontSize: `${Math.min(2.5, 100 / (prize.length + 20))}cqw`, lineHeight: 1.15, ...metal(WHITE) }}>Who will win the {prize}?</div>
          <div style={{ display: 'inline-block', marginTop: '.4cqw', padding: '.15cqw 1.8cqw', borderRadius: 99, fontSize: '1.8cqw', background: '#b30d0d', border: '.14cqw solid #ff6a5c', boxShadow: '0 0 1.6cqw #ff2d2d99' }}>It's not over yet!</div>
        </div>
        <div style={at({ left: 0, right: 0, bottom: 0, minHeight: '6.5%', boxSizing: 'border-box', padding: '.6cqw 2cqw', background: '#a80c0cdd', fontWeight: 700, fontSize: '1.7cqw', ...oneLine })}>{line}</div>
      </div>
    </div>
  );
}
