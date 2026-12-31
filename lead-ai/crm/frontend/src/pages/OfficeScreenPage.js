import React, { useCallback, useEffect, useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import dayjs from 'dayjs';
import { displayAPI } from '../api/api';
import { fmt } from '../utils/finance';
import { SalesAvatar } from '../components/targets/SalesAvatar';
import { useCountUp } from '../components/targets/tv/TvKit';
import {
  SLIDE_TITLES, SalesSlide, TeamsSlide, ActivitySlide, AnalyticsSlide, PerformanceSlide, AttendanceSlide, PipelineSlide,
  LeadersSlide, WinsSlide, GoalSlide, FollowupsSlide,
} from '../components/targets/tv/TvSlides';
import Confetti from '../components/targets/tv/Confetti';
import { playCelebration } from '../components/targets/tv/tvSound';
import { milestoneFor } from '../components/targets/tv/milestones';
import ContestAnnouncement from '../components/targets/contest/ContestAnnouncement';
import { gains, mergeGains, newLeader, podium, totals } from '../components/targets/contest/contest';
import CroreCelebration from '../components/targets/crore/CroreCelebration';
import TeamFilm from '../components/targets/crore/TeamFilm';
import { croreDue, croreKey, FACE, filmDue, readDone, readFilm, saveDone, saveFilm } from '../components/targets/crore/crore';
import {
  LEMON, CHARCOAL, LAVENDER, INK, MUTED, DISPLAY_FONT, BODY_FONT, FS, loadBrandFonts,
} from '../components/targets/salesTheme';

const POLL_MS = 15000;
const CELEBRATE_MS = 14000;
const FILM_TIMES = 3;                      // the team film plays this many times in a row
const FIRST_CONTEST_MS = 60000;            // the first contest announcement after the TV is opened
// Drop a file at frontend/public/celebration.mp4 and it plays behind every celebration.
const CELEBRATION_VIDEO = '/celebration.mp4';

// Slides whose numbers are "today" rather than "this month" get today's date as their subtitle.
const TODAY_SLIDES = new Set(['activity', 'attendance', 'pipeline', 'wins', 'followups']);

// Quiet hours wrap past midnight (e.g. 20 to 8).
const inQuietHours = (q, hour) => {
  if (!q || !q.on || q.start === q.end) return false;
  return q.start < q.end ? hour >= q.start && hour < q.end : hour >= q.start || hour < q.end;
};

function Amount({ value }) {
  const shown = useCountUp(value, 1800);
  return (
    <div style={{ display: 'inline-block', background: LAVENDER, color: '#fff', fontFamily: DISPLAY_FONT, fontSize: 'min(4vw, 6.4vh)', padding: '0.4vh 2vw', borderRadius: 99, boxShadow: `0 0 60px ${LAVENDER}aa`, animation: 'popIn .7s .8s both' }}>
      {fmt(shown)}
    </div>
  );
}

export default function OfficeScreenPage() {
  const { token } = useParams();
  const [data, setData] = useState(null);
  const [state, setState] = useState('loading');           // loading | ok | offline | invalid
  const [celebration, setCelebration] = useState(null);
  const [contest, setContest] = useState(null);            // the contest announcement on screen, if any
  const [crore, setCrore] = useState(null);                // the crore milestone on screen, if any
  const [film, setFilm] = useState(false);                 // the team film is on screen
  const [burst, setBurst] = useState(0);
  const [soundOn, setSoundOn] = useState(false);
  const [videoOk, setVideoOk] = useState(true);
  const [now, setNow] = useState(dayjs());
  const [idx, setIdx] = useState(0);                       // which slide is on screen
  const [vh, setVh] = useState(typeof window === 'undefined' ? 1080 : window.innerHeight);
  const seen = useRef(null);                                // ids already shown; null until the first load
  const lastCompany = useRef(null);                         // company numbers at the previous poll, for milestones
  const queue = useRef([]);
  const audio = useRef(null);
  const showing = useRef(null);                             // the queue item on screen
  const latest = useRef(null);                              // newest feed, for timers
  const leaderWas = useRef(null);
  const totalsWas = useRef(null);                           // {month, by}: everyone's revenue at the previous poll
  const turns = useRef(0);
  const timers = useRef([]);
  const croreDone = useRef(readDone());                     // the last crore this TV celebrated with sound

  const filmDone = useRef(readFilm());                      // the month whose film this TV has played

  const photo = useCallback((p) => (p && p.user_id && p.avatar_v ? displayAPI.avatarUrl(token, p.user_id, p.avatar_v) : null), [token]);

  const next = useCallback(() => {
    const sale = queue.current.shift();
    setContest(null);
    setCrore(null);
    setFilm(false);
    if (!sale) { showing.current = null; setCelebration(null); return; }
    showing.current = sale;
    if (sale.crore) {                                       // also moves on by itself, after the applause
      setCelebration(null);
      setCrore(sale.crore);
      return;
    }
    if (sale.film) {                                        // moves on by itself when it ends, or cannot be played
      setCelebration(null);
      setFilm(true);
      return;
    }
    if (sale.contest) {                                     // moves on by itself when the voice has finished
      setCelebration(null);
      turns.current += 1;
      setContest({ id: turns.current, turn: turns.current, leader: sale.leader, added: sale.added });
      return;
    }
    setVideoOk(true);
    setCelebration(sale);
    setBurst((b) => b + 1);
    if (audio.current) { try { playCelebration(audio.current, { big: !!sale.milestone }); } catch { /* sound is optional */ } }
    timers.current.push(setTimeout(next, CELEBRATE_MS));
  }, []);

  const announce = useCallback((leader = null, added = []) => {
    const s = latest.current?.settings;
    if (!s?.contest?.on || inQuietHours(s.quiet, dayjs().hour())) return;
    const waiting = queue.current.find((q) => q.contest);
    if (waiting) {                                          // one is already waiting: add this news to it
      waiting.leader = leader || waiting.leader;
      waiting.added = mergeGains(waiting.added, added);
      return;
    }
    queue.current.push({ contest: true, leader, added });
    if (!showing.current) next();
  }, [next]);

  // Remembered only when it was heard: a TV whose sound is off shows it again at the next enrollment.
  const croreFinished = useCallback(() => {
    const c = showing.current?.crore;
    if (c && audio.current) { croreDone.current = croreKey(c); saveDone(croreDone.current); }
    next();
  }, [next]);

  const getFilm = useCallback(() => displayAPI.film(token).then((r) => r.data.url), [token]);
  const filmFinished = useCallback((played) => {
    const month = showing.current?.film;
    if (month && played) { filmDone.current = month; saveFilm(month); }
    next();
  }, [next]);

  const load = useCallback(async () => {
    try {
      const res = await displayAPI.feed(token);
      const d = res.data;
      setData(d);
      latest.current = d;
      setState('ok');
      const before = lastCompany.current;
      lastCompany.current = d.company;
      const ids = (d.recent || []).map((r) => r.id);
      if (seen.current === null) {
        seen.current = new Set(ids);                        // first load: don't celebrate history
      } else {
        const fresh = (d.recent || []).filter((r) => !seen.current.has(r.id)).reverse();   // oldest first
        fresh.forEach((r) => seen.current.add(r.id));
        if (fresh.length) {
          const banner = milestoneFor(before, d.company);
          if (banner) fresh[fresh.length - 1] = { ...fresh[fresh.length - 1], milestone: banner };   // newest sale carries it
          queue.current.push(...fresh);
          // The crore milestone follows the next sale. In quiet hours the office is empty, so it waits for the sale after.
          const waiting = [showing.current, ...queue.current].some((q) => q?.crore);
          if (!waiting && croreDue(d.crore, croreDone.current) && !inQuietHours(d.settings?.quiet, dayjs().hour())) queue.current.push({ crore: d.crore });
          // Then the team film, once. It is all voice and music, so a TV without sound leaves it for later.
          const filmWaiting = [showing.current, ...queue.current].some((q) => q?.film);
          if (!filmWaiting && audio.current && filmDue(d.crore, filmDone.current) && !inQuietHours(d.settings?.quiet, dayjs().hour())) queue.current.push({ film: d.crore.month });
          if (!showing.current) next();
        }
      }
      const leader = newLeader(leaderWas.current, d.people);
      leaderWas.current = podium(d.people)[0]?.name || null;
      const added = gains(totalsWas.current?.month === d.month ? totalsWas.current.by : null, d.people);
      totalsWas.current = { month: d.month, by: totals(d.people) };
      if (leader || added.length) announce(leader, added);  // every new number, after the sale that caused it
    } catch (e) {
      setState(e?.response?.status === 404 ? 'invalid' : 'offline');   // keep showing the last numbers when offline
    }
  }, [token, next, announce]);

  useEffect(() => {
    load();
    const t = setInterval(load, POLL_MS);
    return () => clearInterval(t);
  }, [load]);

  useEffect(() => {
    loadBrandFonts();
    document.title = 'MedFellow — Sales Screen';
    const clock = setInterval(() => setNow(dayjs()), 1000);
    const onResize = () => setVh(window.innerHeight);
    window.addEventListener('resize', onResize);
    const pending = timers.current;
    return () => { clearInterval(clock); window.removeEventListener('resize', onResize); pending.forEach(clearTimeout); };
  }, []);

  // The contest: shortly after the TV is opened, then every so many minutes.
  const contestOn = !!data?.settings?.contest?.on;
  const contestEvery = data?.settings?.contest?.every || 15;
  useEffect(() => {
    if (!contestOn) return undefined;
    const first = setTimeout(() => announce(), FIRST_CONTEST_MS);
    const again = setInterval(() => announce(), contestEvery * 60000);
    return () => { clearTimeout(first); clearInterval(again); };
  }, [contestOn, contestEvery, announce]);

  // Slides to show: the ones switched on in settings whose data arrived without an error.
  const settings = data?.settings || { slides: ['sales'], seconds: 15 };
  const slides = (settings.slides || []).filter((k) => k === 'sales' || k === 'teams' || (data?.slides?.[k] && !data.slides[k].error));
  const count = slides.length || 1;
  const current = slides[idx % count] || 'sales';

  // Rotate. Paused while a celebration is on screen, and restarted whenever the slide changes.
  useEffect(() => {
    if (count < 2 || celebration || contest || crore || film) return undefined;
    const t = setTimeout(() => setIdx((i) => (i + 1) % count), (settings.seconds || 15) * 1000);
    return () => clearTimeout(t);
  }, [idx, count, celebration, contest, crore, film, settings.seconds]);

  // Arrow keys step through slides (handy when someone is presenting a number).
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'ArrowRight') setIdx((i) => (i + 1) % count);
      if (e.key === 'ArrowLeft') setIdx((i) => (i - 1 + count) % count);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [count]);

  const enableSound = () => {
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      audio.current = audio.current || new Ctx();
      audio.current.resume?.();
      playCelebration(audio.current);       // plays once so whoever clicks hears that it works
      setSoundOn(true);
    } catch { /* browser without audio: silently stay muted */ }
  };

  const page = {
    height: '100vh', background: CHARCOAL, color: '#fff', fontFamily: BODY_FONT, boxSizing: 'border-box',
    padding: '3vh 3.2vw 0', fontVariantNumeric: 'tabular-nums', position: 'relative', overflow: 'hidden', display: 'flex', flexDirection: 'column',
  };

  if (state === 'invalid') {
    return (
      <div style={{ ...page, display: 'grid', placeItems: 'center', textAlign: 'center' }}>
        <div>
          <div style={{ fontSize: 64 }}>🔒</div>
          <h1 style={{ fontFamily: DISPLAY_FONT, color: LEMON }}>This screen link is no longer valid</h1>
          <p style={{ color: MUTED }}>Ask an admin for the new link (Sales Targets page).</p>
        </div>
      </div>
    );
  }
  if (!data) {
    return <div style={{ ...page, display: 'grid', placeItems: 'center' }}><div style={{ fontFamily: DISPLAY_FONT, fontSize: 28, color: LEMON }}>{state === 'offline' ? 'Connecting…' : 'Loading…'}</div></div>;
  }

  const { company, recent } = data;
  const monthLabel = dayjs(`${data.month}-01`).format('MMMM YYYY').toUpperCase();
  const subtitle = TODAY_SLIDES.has(current) ? now.format('ddd DD/MM').toUpperCase() : monthLabel.split(' ')[0];
  const ticker = recent.length
    ? recent.map((r) => `🎓 ${r.student} joined ${r.course} — closed by ${r.counselor}`).join('   ✦   ')
    : 'Every enrollment shows up here the moment it happens';
  const strip = `SALES ${monthLabel}   ✦   ${fmt(company.revenue)} REVENUE   ✦   ${company.enrolled} ENROLLMENTS   ✦   ${ticker}   ✦   `;
  const slideData = data.slides?.[current];

  const stage = {
    sales: () => <SalesSlide data={data} photo={photo} vh={vh} />,
    teams: () => <TeamsSlide data={data} photo={photo} />,
    activity: () => <ActivitySlide data={slideData} photo={photo} vh={vh} />,
    analytics: () => <AnalyticsSlide data={slideData} />,
    performance: () => <PerformanceSlide data={slideData} photo={photo} />,
    attendance: () => <AttendanceSlide data={slideData} photo={photo} />,
    pipeline: () => <PipelineSlide data={slideData} />,
    leaders: () => <LeadersSlide data={slideData} photo={photo} />,
    wins: () => <WinsSlide data={slideData} photo={photo} />,
    goal: () => <GoalSlide data={data} />,
    followups: () => <FollowupsSlide data={slideData} photo={photo} />,
  }[current];
  const quiet = inQuietHours(settings.quiet, now.hour());
  const showTicker = settings.ticker !== false && !quiet;

  return (
    <div style={page}>
      <style>{`
        @keyframes blobA { 0%,100% { transform: translate(0,0) scale(1); } 50% { transform: translate(8vw,6vh) scale(1.25); } }
        @keyframes blobB { 0%,100% { transform: translate(0,0) scale(1.1); } 50% { transform: translate(-7vw,-8vh) scale(.9); } }
        @keyframes spin { to { transform: rotate(360deg); } }
        @keyframes marquee { from { transform: translateX(0); } to { transform: translateX(-50%); } }
        @keyframes livePulse { 0% { box-shadow: 0 0 0 0 #ff3b3b99; } 100% { box-shadow: 0 0 0 14px #ff3b3b00; } }
        @keyframes slideUp { from { opacity: 0; transform: translateY(40px); } to { opacity: 1; } }
        @keyframes grow { from { transform: scaleY(0); } to { transform: scaleY(1); } }
        @keyframes floatY { 0%,100% { transform: translateY(0) rotate(-4deg); } 50% { transform: translateY(-10px) rotate(4deg); } }
        @keyframes popIn { 0% { opacity: 0; transform: scale(.55) rotate(-4deg); } 60% { opacity: 1; transform: scale(1.06) rotate(1deg); } 100% { transform: scale(1) rotate(0); } }
        @keyframes ring { 0% { transform: scale(.9); opacity: .9; } 100% { transform: scale(1.7); opacity: 0; } }
        @keyframes shine { from { background-position: 200% 0; } to { background-position: -200% 0; } }
        @keyframes fadeIn { from { opacity: 0; } to { opacity: 1; } }
        @keyframes slideIn { from { opacity: 0; transform: translateX(-60px) skewX(-8deg); } to { opacity: 1; transform: none; } }
        @keyframes stageIn { from { opacity: 0; transform: translateX(48px); } to { opacity: 1; transform: none; } }
        @keyframes tick { from { width: 0; } to { width: 100%; } }
        @media (orientation: portrait) {
          .tv-cols { grid-template-columns: minmax(0,1fr) !important; grid-auto-rows: minmax(0,1fr); }
          .tv-row { flex-wrap: wrap; }
          .tv-row > * { flex: 1 1 44% !important; }
        }
      `}</style>

      {/* living background */}
      <div aria-hidden style={{ position: 'absolute', inset: 0, pointerEvents: 'none', zIndex: 0 }}>
        <div style={{ position: 'absolute', width: '42vw', height: '42vw', left: '-10vw', top: '-12vw', background: LAVENDER, opacity: 0.28, filter: 'blur(90px)', borderRadius: '50%', animation: 'blobA 18s ease-in-out infinite' }} />
        <div style={{ position: 'absolute', width: '36vw', height: '36vw', right: '-10vw', bottom: '-10vw', background: LEMON, opacity: 0.14, filter: 'blur(100px)', borderRadius: '50%', animation: 'blobB 22s ease-in-out infinite' }} />
        <div style={{ position: 'absolute', right: '6vw', top: '10vh', width: '9vw', height: '9vw', border: `2px dashed ${LEMON}55`, borderRadius: '50%', animation: 'spin 40s linear infinite' }} />
        <div style={{ position: 'absolute', inset: 0, backgroundImage: 'radial-gradient(#ffffff0d 1px, transparent 1px)', backgroundSize: '28px 28px' }} />
      </div>

      <Confetti burstKey={burst} />

      <div style={{ position: 'relative', zIndex: 1, flex: 1, minHeight: 0, display: 'flex', flexDirection: 'column' }}>
        <header style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 16, marginBottom: '1.2vh' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: '1.4vw', minWidth: 0 }}>
            <img src="/medfellow-logo-white.png" alt="MedFellow Academy" style={{ height: 'clamp(42px,6.8vh,84px)', width: 'auto', display: 'block', flex: '0 0 auto' }} />
            <div key={current} style={{ display: quiet ? 'none' : undefined, fontFamily: DISPLAY_FONT, fontSize: FS.title, lineHeight: 1, letterSpacing: 1, whiteSpace: 'nowrap', minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis', animation: 'slideIn .6s both' }}>
              <span style={{ color: LEMON }}>{(SLIDE_TITLES[current] || current).toUpperCase()}</span>{' '}
              <span style={{ color: 'transparent', WebkitTextStroke: `2px ${LAVENDER}` }}>{subtitle}</span>
            </div>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 14, flex: '0 0 auto' }}>
            {!soundOn && <button onClick={enableSound} style={{ background: 'transparent', color: LEMON, border: `2px solid ${LEMON}`, borderRadius: 99, padding: '6px 16px', fontFamily: BODY_FONT, fontWeight: 700, fontSize: FS.caption, cursor: 'pointer' }}>🔔 Enable sound</button>}
            <div style={{ textAlign: 'right' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, justifyContent: 'flex-end', fontWeight: 700, fontSize: FS.caption, letterSpacing: 2 }}>
                <span style={{ width: 12, height: 12, borderRadius: '50%', background: state === 'offline' ? '#f59e0b' : '#ff3b3b', animation: 'livePulse 1.4s infinite' }} />
                {state === 'offline' ? 'RECONNECTING' : 'LIVE'}
              </div>
              <div style={{ fontFamily: DISPLAY_FONT, fontSize: FS.name }}>{now.format('hh:mm A')}</div>
            </div>
          </div>
        </header>

        {/* time left on this slide, with a dot per slide */}
        <div style={{ visibility: quiet ? 'hidden' : undefined, display: 'flex', alignItems: 'center', gap: 14, marginBottom: '1.2vh', flex: '0 0 auto' }}>
          <div style={{ flex: 1, height: 4, background: '#2a2a2a', borderRadius: 99, overflow: 'hidden' }}>
            {count > 1 && <div key={`${current}-${idx}`} style={{ height: '100%', background: LAVENDER, animation: `tick ${settings.seconds || 15}s linear both`, animationPlayState: celebration || contest || crore || film ? 'paused' : 'running' }} />}
          </div>
          {count > 1 && !quiet && (
            <div style={{ display: 'flex', gap: 6 }} aria-label="slides">
              {slides.map((k, i) => (
                <button key={k} title={SLIDE_TITLES[k]} onClick={() => setIdx(i)}
                  style={{ width: i === idx % count ? 28 : 10, height: 10, borderRadius: 99, border: 'none', cursor: 'pointer', padding: 0, background: i === idx % count ? LEMON : '#525252', transition: 'all .4s' }} />
              ))}
            </div>
          )}
        </div>

        {quiet ? (
          <div style={{ flex: 1, display: 'grid', placeItems: 'center', textAlign: 'center' }}>
            <div>
              <div style={{ fontFamily: DISPLAY_FONT, fontSize: 'clamp(60px,min(14vw,26vh),280px)', lineHeight: 1, color: LEMON }}>{now.format('hh:mm')}</div>
              <div style={{ fontFamily: BODY_FONT, fontWeight: 700, fontSize: FS.title, color: MUTED }}>{now.format('dddd, DD/MM')}</div>
            </div>
          </div>
        ) : (
          <div key={current} style={{ flex: 1, minHeight: 0, animation: 'stageIn .7s cubic-bezier(.2,.8,.2,1) both' }}>
            {stage()}
          </div>
        )}
      </div>

      {/* scrolling ticker */}
      {showTicker ? (
      <div style={{ position: 'relative', zIndex: 1, margin: '1.2vh -3.2vw 0', flex: '0 0 auto', background: LEMON, color: INK, overflow: 'hidden', whiteSpace: 'nowrap', padding: '1vh 0 calc(1vh + 1.2vh)' }}>
        <div style={{ display: 'inline-block', fontFamily: DISPLAY_FONT, fontSize: FS.label, animation: `marquee ${Math.max(30, strip.length / 3)}s linear infinite` }}>
          <span>{strip}</span><span>{strip}</span>
        </div>
      </div>
      ) : <div style={{ flex: '0 0 3vh' }} />}

      {contest && (
        <ContestAnnouncement
          key={`contest-${contest.id}`} people={data.people} prize={settings.contest?.prize || 'Brand new phone'} voice={settings.contest?.voice}
          ctx={soundOn ? audio.current : null} leader={contest.leader} added={contest.added} turn={contest.turn} onDone={next}
          loadNames={(codes) => displayAPI.voice(token, codes).then((r) => r.data)}
          photo={(p, ring, on) => <SalesAvatar name={p.name} src={photo(p)} ring={ring} glow={on} size={60} style={{ width: '4.6cqw', height: '4.6cqw', fontSize: '1.7cqw' }} />}
        />
      )}

      {film && <TeamFilm getUrl={getFilm} times={FILM_TIMES} onDone={filmFinished} />}

      {crore && (
        <CroreCelebration
          crore={crore} ctx={soundOn ? audio.current : null} onDone={croreFinished}
          loadNames={(codes) => displayAPI.voice(token, codes).then((r) => r.data)}
          photo={(p, ring, on) => <SalesAvatar name={p.name} src={photo(p)} ring={ring} glow={on} size={90} style={FACE} />}
        />
      )}

      {/* new-enrollment celebration */}
      {celebration && (
        <div key={celebration.id} style={{ position: 'fixed', inset: 0, zIndex: 70, background: INK, display: 'grid', placeItems: 'center', animation: 'fadeIn .4s ease', overflow: 'hidden' }}>
          {videoOk && (
            <video src={CELEBRATION_VIDEO} autoPlay muted loop playsInline onError={() => setVideoOk(false)}
              style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', objectFit: 'cover', opacity: 0.4 }} />
          )}
          {/* rotating light rays */}
          <div aria-hidden style={{ position: 'absolute', width: '220vmax', height: '220vmax', left: '50%', top: '50%', marginLeft: '-110vmax', marginTop: '-110vmax', background: `repeating-conic-gradient(${LEMON}33 0deg 10deg, transparent 10deg 30deg)`, animation: 'spin 28s linear infinite', maskImage: 'radial-gradient(circle, #000 0%, transparent 62%)', WebkitMaskImage: 'radial-gradient(circle, #000 0%, transparent 62%)' }} />
          <div aria-hidden style={{ position: 'absolute', width: '60vmin', height: '60vmin', borderRadius: '50%', background: LAVENDER, filter: 'blur(110px)', opacity: 0.55 }} />

          <div style={{ position: 'relative', textAlign: 'center', padding: '2vh 4vw', maxWidth: '92vw', maxHeight: '98vh', animation: 'popIn .8s cubic-bezier(.2,.9,.3,1.2) both' }}>
            <div style={{ position: 'relative', display: 'inline-block', marginBottom: '1.2vh' }}>
              {[0, 0.6, 1.2].map((d) => (
                <span key={d} style={{ position: 'absolute', inset: 0, borderRadius: '50%', border: `4px solid ${LAVENDER}`, animation: `ring 2.4s ${d}s ease-out infinite` }} />
              ))}
              <SalesAvatar name={celebration.counselor} src={photo({ user_id: celebration.counselor_id, avatar_v: celebration.avatar_v })} size={200} ring={LEMON} ringWidth={8} glow style={{ width: 'min(20vh, 24vw)', height: 'min(20vh, 24vw)' }} />
              <span style={{ position: 'absolute', right: -14, bottom: -6, fontSize: 'min(5vw, 8vh)', animation: 'floatY 2s ease-in-out infinite' }}>🎉</span>
            </div>
            <div style={{ fontFamily: BODY_FONT, fontWeight: 700, letterSpacing: 6, color: LAVENDER, fontSize: 'min(1.8vw, 2.8vh)', textTransform: 'uppercase' }}>Closed by</div>
            <div style={{ fontFamily: DISPLAY_FONT, color: '#fff', fontSize: 'min(4vw, 6.4vh)', lineHeight: 1.05, animation: 'slideIn .7s .25s both' }}>{celebration.counselor}</div>
            <div style={{ fontFamily: DISPLAY_FONT, fontSize: 'min(7.4vw, 11.5vh)', lineHeight: 1, margin: '1vh 0', textTransform: 'uppercase', background: `linear-gradient(100deg, ${LEMON} 30%, #fff 50%, ${LEMON} 70%)`, backgroundSize: '200% 100%', WebkitBackgroundClip: 'text', backgroundClip: 'text', color: 'transparent', animation: 'slideIn .8s .4s both, shine 3s 1.2s linear infinite' }}>
              New Enrollment!
            </div>
            <div style={{ fontFamily: BODY_FONT, fontWeight: 700, fontSize: 'min(3.2vw, 5vh)' }}>{celebration.student} just joined</div>
            <div style={{ fontFamily: BODY_FONT, color: '#d4d4d4', fontSize: 'min(2vw, 3.1vh)', margin: '0.4vh 0 1.4vh' }}>{celebration.course}</div>
            <Amount value={celebration.amount} />
            {celebration.milestone && (
              <div style={{ marginTop: '1.6vh', fontFamily: DISPLAY_FONT, color: INK, background: LEMON, display: 'inline-block', padding: '0.5vh 1.6vw', borderRadius: 99, fontSize: 'min(2.6vw, 4vh)', animation: 'popIn .7s 1.4s both' }}>
                {celebration.milestone.icon} {celebration.milestone.text}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
