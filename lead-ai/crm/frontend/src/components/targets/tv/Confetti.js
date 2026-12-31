import React, { useEffect, useRef } from 'react';
import { LEMON, LAVENDER } from '../salesTheme';

// ── Confetti in brand colours: squares, dots and triangles ───────────────────
const BRAND = [LEMON, LEMON, LAVENDER, LAVENDER, '#ffffff', '#c9a6ff', '#fff77a'];

export default function Confetti({ burstKey, colors = BRAND, ms = 14000, zIndex = 80 }) {
  const ref = useRef(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !burstKey) return undefined;
    const ctx = canvas.getContext('2d');
    const resize = () => { canvas.width = window.innerWidth; canvas.height = window.innerHeight; };
    resize();
    window.addEventListener('resize', resize);
    const make = (fromCannon, side) => ({
      x: fromCannon ? (side ? canvas.width + 10 : -10) : Math.random() * canvas.width,
      y: fromCannon ? canvas.height * (0.55 + Math.random() * 0.4) : -20 - Math.random() * canvas.height * 0.5,
      w: 8 + Math.random() * 10, h: 10 + Math.random() * 12, c: colors[Math.floor(Math.random() * colors.length)],
      vx: fromCannon ? (side ? -1 : 1) * (6 + Math.random() * 12) : -1.5 + Math.random() * 3,
      vy: fromCannon ? -(10 + Math.random() * 14) : 2.5 + Math.random() * 4,
      r: Math.random() * Math.PI, vr: -0.25 + Math.random() * 0.5, shape: Math.floor(Math.random() * 3), cannon: fromCannon,
    });
    const pieces = [
      ...Array.from({ length: 140 }, () => make(false)),
      ...Array.from({ length: 90 }, () => make(true, 0)),
      ...Array.from({ length: 90 }, () => make(true, 1)),
    ];
    let raf;
    const end = performance.now() + ms - 2500;
    const frame = (t) => {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      pieces.forEach((p) => {
        if (p.cannon) { p.vy += 0.35; p.vx *= 0.985; if (p.vy > 3) p.cannon = false; }
        p.x += p.vx; p.y += p.vy; p.r += p.vr;
        if (!p.cannon && p.y > canvas.height + 20 && t < end) { p.y = -20; p.x = Math.random() * canvas.width; p.vx = -1.5 + Math.random() * 3; }
        ctx.save(); ctx.translate(p.x, p.y); ctx.rotate(p.r); ctx.fillStyle = p.c;
        if (p.shape === 0) ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        else if (p.shape === 1) { ctx.beginPath(); ctx.arc(0, 0, p.w / 2, 0, Math.PI * 2); ctx.fill(); }
        else { ctx.beginPath(); ctx.moveTo(0, -p.h / 2); ctx.lineTo(p.w / 2, p.h / 2); ctx.lineTo(-p.w / 2, p.h / 2); ctx.closePath(); ctx.fill(); }
        ctx.restore();
      });
      if (t < end || pieces.some((p) => p.y < canvas.height + 20)) raf = requestAnimationFrame(frame);
      else ctx.clearRect(0, 0, canvas.width, canvas.height);
    };
    raf = requestAnimationFrame(frame);
    return () => { cancelAnimationFrame(raf); window.removeEventListener('resize', resize); ctx.clearRect(0, 0, canvas.width, canvas.height); };
  }, [burstKey]);
  return <canvas ref={ref} style={{ position: 'fixed', inset: 0, zIndex, pointerEvents: 'none' }} />;
}
