import React, { useEffect, useRef, useState } from 'react';
import ContestBoard from './ContestBoard';
import { chaseLines, gainLine, script } from './contest';
import { INTRO_SECONDS, playContestIntro, speakLines } from './contestSound';

// The full announcement in the middle of the screen: music, then every name read out while its podium lights up.
// `ctx` is an unlocked AudioContext, or null to run it silently. Calls onDone when it has finished.
export default function ContestAnnouncement({ people, prize, voice, ctx, leader, added = [], turn = 0, photo, onDone, children }) {
  const first = useRef({ people, prize, voice, ctx, leader, added, turn });     // one announcement keeps one script
  const done = useRef(onDone);
  done.current = onDone;
  const [spot, setSpot] = useState(null);
  const [line, setLine] = useState((leader && `${leader} takes the lead!`) || (added[0] && gainLine(added[0])) || chaseLines(people)[0]);

  useEffect(() => {
    const f = first.current;
    if (f.ctx) { try { playContestIntro(f.ctx); } catch { /* sound is optional */ } }
    let stop;
    let last;
    const start = setTimeout(() => {
      stop = speakLines(script(f.people, f.prize, { leader: f.leader, added: f.added, turn: f.turn }), {
        voice: f.voice && !!f.ctx,
        onLine: (l) => { setSpot(l.spot ?? null); setLine(l.text); },
        onDone: () => { setSpot(null); last = setTimeout(() => done.current?.(), 2500); },
      });
    }, INTRO_SECONDS * 1000);
    return () => { clearTimeout(start); clearTimeout(last); stop?.(); };
  }, []);

  return (
    <div role="dialog" aria-label="Sales contest" style={{ position: 'fixed', inset: 0, zIndex: 1200, background: '#000000e6', display: 'grid', placeItems: 'center' }}>
      <div style={{ width: 'min(96vw, 165vh)' }}>
        <ContestBoard people={first.current.people} prize={prize} leader={leader} fresh={added.length > 0} photo={photo} spot={spot} line={line} />
        {children}
      </div>
    </div>
  );
}
