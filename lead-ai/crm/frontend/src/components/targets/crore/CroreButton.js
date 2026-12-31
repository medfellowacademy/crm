import React, { useEffect, useRef, useState } from 'react';
import { Button } from 'antd';
import { SoundOutlined } from '@ant-design/icons';
import { targetsAPI } from '../../../api/api';
import { AuthAvatar } from '../SalesAvatar';
import CroreCelebration from './CroreCelebration';
import { FACE } from './crore';

const loadNames = (codes) => targetsAPI.voice(codes).then((r) => r.data);
const photo = (p, ring, on) => <AuthAvatar userId={p.user_id} version={p.avatar_v} name={p.name} ring={ring} glow={on} size={90} style={FACE} />;

// Plays the crore milestone on this computer, for a meeting or to see it before the TV does.
export default function CroreButton({ crore }) {
  const [on, setOn] = useState(false);
  const audio = useRef(null);
  useEffect(() => () => { audio.current?.close?.(); }, []);
  useEffect(() => {
    if (!on) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setOn(false); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [on]);
  const play = () => {
    try {
      audio.current = audio.current || new (window.AudioContext || window.webkitAudioContext)();
      audio.current.resume?.();
    } catch { /* no audio on this device */ }
    setOn(true);
  };
  return (
    <>
      <Button type="primary" icon={<SoundOutlined />} onClick={play}>Play ₹{crore.level} crore celebration</Button>
      {on && (
        <CroreCelebration crore={crore} ctx={audio.current} loadNames={loadNames} photo={photo} onDone={() => setOn(false)}>
          <Button onClick={() => setOn(false)}>Close</Button>
        </CroreCelebration>
      )}
    </>
  );
}
