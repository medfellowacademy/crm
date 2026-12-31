import React, { useCallback, useEffect, useRef, useState } from 'react';

const START_MS = 30000;      // a try that has not started by then is given up, so the TV is never stuck on black
const OVERRUN_MS = 45000;    // the time a slow connection may add to its length
const TRIES = 3;
const RETRY_MS = 2000;

// The team film, full screen. `getUrl(fresh)` asks the server for a link that expires. A film that fails goes on
// from where it stopped, with a fresh link. onDone(true) when it was watched to the end, onDone(false) when every try failed.
export default function TeamFilm({ getUrl, onDone, children }) {
  const [url, setUrl] = useState(null);
  const [tries, setTries] = useState(1);
  const video = useRef(null);
  const timer = useRef(null);
  const at = useRef(0);                 // how far it got
  const over = useRef(false);           // this try has ended, one way or the other
  const done = useRef(onDone);
  done.current = onDone;

  const finish = useCallback((watched) => {
    if (over.current) return;
    over.current = true;
    clearTimeout(timer.current);
    if (watched || tries >= TRIES) { done.current(watched); return; }
    at.current = video.current?.currentTime || at.current;
    setUrl(null);
    timer.current = setTimeout(() => setTries(tries + 1), RETRY_MS);
  }, [tries]);
  const giveUpIn = useCallback((ms) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => finish(false), ms);
  }, [finish]);

  useEffect(() => {
    let left = false;
    over.current = false;
    giveUpIn(START_MS);
    getUrl(tries > 1).then((u) => { if (!left && !over.current) setUrl(u); }).catch(() => { if (!left) finish(false); });
    return () => { left = true; over.current = true; clearTimeout(timer.current); };
  }, [getUrl, tries, giveUpIn, finish]);

  useEffect(() => {
    const v = video.current;
    if (!url || !v) return;
    if (at.current) v.currentTime = at.current;
    v.play()?.catch(() => { if (video.current === v) finish(false); });       // e.g. the browser refuses sound
  }, [url, finish]);

  return (
    <div data-testid="team-film" style={{ position: 'fixed', inset: 0, zIndex: 2000, background: '#000' }}>
      {url && (
        <video key={tries} ref={video} src={url} playsInline preload="auto"
          onPlaying={(e) => giveUpIn(Math.max(0, (e.target.duration || 120) - e.target.currentTime) * 1000 + OVERRUN_MS)}
          onEnded={() => finish(true)} onError={() => finish(false)}
          style={{ width: '100%', height: '100%', objectFit: 'contain', display: 'block' }} />
      )}
      {children && <div style={{ position: 'absolute', top: 16, right: 16 }}>{children}</div>}
    </div>
  );
}
