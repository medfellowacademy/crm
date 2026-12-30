import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Space } from 'antd';
import { SoundOutlined } from '@ant-design/icons';
import { targetsAPI } from '../../../api/api';
import { AuthAvatar } from '../SalesAvatar';
import { LEMON, INK } from '../salesTheme';
import ContestBoard from './ContestBoard';
import ContestAnnouncement from './ContestAnnouncement';
import { chaseLines, myLine, newLeader, podium } from './contest';

const SEEN = 'sales_contest_seen';
const seen = () => { try { return !!sessionStorage.getItem(SEEN); } catch { return true; } };
const markSeen = () => { try { sessionStorage.setItem(SEEN, '1'); } catch { /* private mode */ } };

const loadNames = (codes) => targetsAPI.voice(codes).then((r) => r.data);
const photo = (p, ring, on) => (
  <AuthAvatar userId={p.user_id} version={p.avatar_v} name={p.name} ring={ring} glow={on} size={40} ringWidth={2} style={{ width: '4.6cqw', height: '4.6cqw', fontSize: '1.7cqw' }} />
);

// The race on the Sales Targets page. It announces itself the first time the page is opened in a browser
// session and whenever the lead changes; the button plays it again. A browser only allows sound after
// the person has clicked something, so without a click it runs silently.
export default function SalesContest({ people, contest, me }) {
  const [show, setShow] = useState(null);
  const audio = useRef(null);
  const leaderWas = useRef(null);
  const [turn, setTurn] = useState(0);

  const play = useCallback((leader = null) => {
    if (navigator.userActivation?.hasBeenActive !== false) {
      try {
        audio.current = audio.current || new (window.AudioContext || window.webkitAudioContext)();
        audio.current.resume?.();
      } catch { /* no audio on this device */ }
    }
    setTurn((t) => t + 1);
    setShow({ leader, id: Date.now(), ctx: audio.current });
  }, []);

  useEffect(() => {
    const leader = newLeader(leaderWas.current, people);
    leaderWas.current = podium(people)[0]?.name || null;
    if (leader) play(leader);
    else if (people.length && !seen()) play();
    if (people.length) markSeen();
  }, [people, play]);

  useEffect(() => () => { audio.current?.close?.(); }, []);
  useEffect(() => {
    if (!show) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setShow(null); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [show]);

  const lines = chaseLines(people);
  return (
    <div style={{ marginTop: 16 }}>
      <ContestBoard people={people} prize={contest.prize} photo={photo} line={myLine(people, me) || lines[0]} />
      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 12, alignItems: 'center', justifyContent: 'space-between', marginTop: 10 }}>
        <div style={{ color: '#595959', fontWeight: 600 }}>{lines.slice(0, 3).join('  ·  ')}</div>
        <Button icon={<SoundOutlined />} style={{ background: LEMON, borderColor: LEMON, color: INK, fontWeight: 700 }} onClick={() => play()}>Play announcement</Button>
      </div>
      {show && (
        <ContestAnnouncement key={show.id} people={people} prize={contest.prize} voice={contest.voice} ctx={show.ctx} leader={show.leader} turn={turn} photo={photo} loadNames={loadNames} onDone={() => setShow(null)}>
          <Space style={{ width: '100%', justifyContent: 'center', marginTop: 14 }}>
            {!show.ctx && <Button icon={<SoundOutlined />} type="primary" onClick={() => play(show.leader)}>Play with sound</Button>}
            <Button onClick={() => setShow(null)}>Close</Button>
          </Space>
        </ContestAnnouncement>
      )}
    </div>
  );
}
