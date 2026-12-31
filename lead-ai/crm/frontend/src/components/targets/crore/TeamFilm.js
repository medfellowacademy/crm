import React, { useEffect, useRef, useState } from 'react';

const START_MS = 30000;      // a film that has not started by then is given up, so the TV is never stuck on black
const OVERRUN_MS = 45000;    // the time a slow connection may add to its length

// The team film, full screen. `getUrl` asks the server for a link that expires. onDone(true) when it was watched
// to the end `times` times in a row, onDone(false) when it could not be played.
export default function TeamFilm({ getUrl, onDone, times = 1, children }) {
  const [url, setUrl] = useState(null);
  const video = useRef(null);
  const timer = useRef(null);
  const ended = useRef(false);
  const played = useRef(0);
  const done = useRef(onDone);
  done.current = onDone;

  const finish = (watched) => {
    if (ended.current) return;
    ended.current = true;
    clearTimeout(timer.current);
    done.current(watched);
  };
  const giveUpIn = (ms) => {
    clearTimeout(timer.current);
    timer.current = setTimeout(() => finish(false), ms);
  };

  const again = (e) => {
    played.current += 1;
    if (played.current >= times) { finish(true); return; }
    giveUpIn(START_MS);
    e.target.currentTime = 0;
    e.target.play()?.catch(() => finish(false));
  };

  useEffect(() => {
    ended.current = false;
    played.current = 0;
    giveUpIn(START_MS);
    getUrl().then((u) => { if (!ended.current) setUrl(u); }).catch(() => finish(false));
    return () => { ended.current = true; clearTimeout(timer.current); };
  }, [getUrl]);

  useEffect(() => {
    if (url) video.current?.play?.()?.catch(() => finish(false));       // e.g. the browser refuses sound
  }, [url]);

  return (
    <div data-testid="team-film" style={{ position: 'fixed', inset: 0, zIndex: 2000, background: '#000' }}>
      {url && (
        <video ref={video} src={url} playsInline preload="auto"
          onPlaying={(e) => giveUpIn(Math.max(0, (e.target.duration || 120) - e.target.currentTime) * 1000 + OVERRUN_MS)}
          onEnded={again} onError={() => finish(false)}
          style={{ width: '100%', height: '100%', objectFit: 'contain', display: 'block' }} />
      )}
      {children && <div style={{ position: 'absolute', top: 16, right: 16 }}>{children}</div>}
    </div>
  );
}
