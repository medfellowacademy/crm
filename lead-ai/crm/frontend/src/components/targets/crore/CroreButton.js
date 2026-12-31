import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, message, Space } from 'antd';
import { PlayCircleOutlined, SoundOutlined } from '@ant-design/icons';
import { targetsAPI } from '../../../api/api';
import { AuthAvatar } from '../SalesAvatar';
import CroreCelebration from './CroreCelebration';
import TeamFilm from './TeamFilm';
import { FACE } from './crore';

const loadNames = (codes) => targetsAPI.voice(codes).then((r) => r.data);
const getFilm = () => targetsAPI.film().then((r) => r.data.url);
const photo = (p, ring, on) => <AuthAvatar userId={p.user_id} version={p.avatar_v} name={p.name} ring={ring} glow={on} size={90} style={FACE} />;

// Plays the crore milestone on this computer, for a meeting or to see it before the TV does.
export default function CroreButton({ crore }) {
  const [on, setOn] = useState(false);
  const [film, setFilm] = useState(false);
  const audio = useRef(null);
  useEffect(() => () => { audio.current?.close?.(); }, []);
  useEffect(() => {
    if (!on && !film) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') { setOn(false); setFilm(false); } };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [on, film]);
  const filmDone = useCallback((played) => {
    setFilm(false);
    if (!played) message.error('The team film could not be played. Please try again.');
  }, []);
  const play = () => {
    try {
      audio.current = audio.current || new (window.AudioContext || window.webkitAudioContext)();
      audio.current.resume?.();
    } catch { /* no audio on this device */ }
    setOn(true);
  };
  return (
    <>
      <Space wrap>
        <Button type="primary" icon={<SoundOutlined />} onClick={play}>Play ₹{crore.level} crore celebration</Button>
        {crore.film && <Button icon={<PlayCircleOutlined />} onClick={() => setFilm(true)}>Play team film</Button>}
      </Space>
      {film && <TeamFilm getUrl={getFilm} onDone={filmDone}><Button onClick={() => setFilm(false)}>Close</Button></TeamFilm>}
      {on && (
        <CroreCelebration crore={crore} ctx={audio.current} loadNames={loadNames} photo={photo} onDone={() => setOn(false)}>
          <Button onClick={() => setOn(false)}>Close</Button>
        </CroreCelebration>
      )}
    </>
  );
}
