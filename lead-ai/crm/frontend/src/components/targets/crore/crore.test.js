import React from 'react';
import { createRoot } from 'react-dom/client';
import { act } from 'react-dom/test-utils';
import TeamFilm from './TeamFilm';
import { croreDue, croreKey, croreScript, filmDue, showCrore } from './crore';
import { playLines } from '../contest/contestSound';
import { generalPhrases } from '../contest/voice';

const crore = {
  month: '2026-12', level: 1, revenue: 10957857, enrolled: 53,
  months: [{ month: '2026-04', revenue: 941504 }, { month: '2026-11', revenue: 7751362 }, { month: '2026-12', revenue: 10957857 }],
  people: [{ name: 'A' }, { name: 'B' }],
};

test('due once per crore: a new month or a higher crore, never the same or an older one', () => {
  expect(croreDue(null, '')).toBe(false);
  expect(croreDue(crore, '')).toBe(true);
  expect(croreDue(crore, croreKey(crore))).toBe(false);
  expect(croreDue({ ...crore, level: 2 }, '2026-12:1')).toBe(true);
  expect(croreDue(crore, '2026-12:2')).toBe(false);
  expect(croreDue({ ...crore, month: '2027-01' }, '2026-12:2')).toBe(true);
});

test('amounts never round up to a crore that was not reached', () => {
  expect([showCrore(10957857), showCrore(941504), showCrore(10000000)]).toEqual(['₹1.09 Cr', '₹9.4L', '₹1.00 Cr']);
});

test('the speech crosses the crore, shows the growth, calls everyone and ends with applause', () => {
  const s = croreScript(crore);
  expect(s.map((l) => l.scene).filter((x, i, a) => x !== a[i - 1])).toEqual(['stop', 'climb', 'crossed', 'growth', 'words', 'people', 'words', 'next', 'clap']);
  const text = s.map((l) => l.text).join('|');
  expect(text).toMatch('We have crossed one crore!');
  expect(text).toMatch('In April, we closed 9.4 lakhs');
  expect(text).toMatch('Next stop, two crore!');
  expect(s.filter((l) => l.person).map((l) => l.person)).toEqual(['A', 'B']);
  expect(s[s.length - 1].fx).toBe('applause');
  expect(croreScript({ ...crore, months: crore.months.slice(2) }).some((l) => /we closed/.test(l.text))).toBe(false);
});

test('every general phrase of the speech is one that gets recorded', () => {
  const recorded = new Set(generalPhrases());
  for (let m = 1; m <= 12; m += 1) {
    const s = croreScript({ ...crore, month: `2027-${String(m).padStart(2, '0')}`, level: (m % 5) + 1 });
    s.flatMap((l) => l.say || []).filter((p) => !p.name).forEach((p) => expect(recorded.has(p)).toBe(true));
  }
});

test('without sound it still runs through to the end, keeping each line’s own length', () => {
  jest.useFakeTimers();
  const onDone = jest.fn();
  const seen = [];
  playLines(croreScript(crore), { ctx: null, clips: null, onLine: (l) => seen.push(l.scene), onDone });
  jest.advanceTimersByTime(120000);
  expect(onDone).toHaveBeenCalledTimes(1);
  expect(seen).toHaveLength(croreScript(crore).length);
  jest.useRealTimers();
});

test('the film is due once a month, and only when there is one', () => {
  expect(filmDue(null, '')).toBe(false);
  expect(filmDue(crore, '')).toBe(false);
  expect(filmDue({ ...crore, film: true }, '')).toBe(true);
  expect(filmDue({ ...crore, film: true, level: 2 }, '2026-12')).toBe(false);
});

describe('team film', () => {
  beforeAll(() => { global.IS_REACT_ACT_ENVIRONMENT = true; });
  const fire = (el, name) => act(() => { el.dispatchEvent(new Event(name)); });
  const show = async (getUrl, play = () => Promise.resolve(), times) => {
    window.HTMLMediaElement.prototype.play = jest.fn(play);
    const onDone = jest.fn();
    const box = document.createElement('div');
    await act(async () => { createRoot(box).render(<TeamFilm getUrl={getUrl} times={times} onDone={onDone} />); });
    return { onDone, video: box.querySelector('video') };
  };
  const link = () => Promise.resolve('https://x/film.mp4');

  test('watched to the end', async () => {
    const { onDone, video } = await show(link);
    expect(video.getAttribute('src')).toBe('https://x/film.mp4');
    fire(video, 'ended');
    fire(video, 'error');
    expect(onDone.mock.calls).toEqual([[true]]);
  });

  test('three times in a row', async () => {
    const { onDone, video } = await show(link, undefined, 3);
    fire(video, 'ended');
    fire(video, 'ended');
    expect(onDone).not.toHaveBeenCalled();
    expect(video.play).toHaveBeenCalledTimes(3);
    fire(video, 'ended');
    expect(onDone.mock.calls).toEqual([[true]]);
  });

  test('no link, or a browser that refuses to play: the TV moves on and the film stays due', async () => {
    expect((await show(() => Promise.reject(new Error('404')))).onDone.mock.calls).toEqual([[false]]);
    expect((await show(link, () => Promise.reject(new Error('blocked')))).onDone.mock.calls).toEqual([[false]]);
  });

  test('a film that never starts, or freezes, does not hold the TV', async () => {
    jest.useFakeTimers();
    const { onDone, video } = await show(link);
    act(() => { jest.advanceTimersByTime(20000); });
    fire(video, 'playing');
    act(() => { jest.advanceTimersByTime(120000); });
    expect(onDone).not.toHaveBeenCalled();
    act(() => { jest.advanceTimersByTime(60000); });
    expect(onDone.mock.calls).toEqual([[false]]);
    jest.useRealTimers();
  });
});
