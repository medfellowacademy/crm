import React from 'react';
import { createRoot } from 'react-dom/client';
import { act } from 'react-dom/test-utils';
import TeamFilm from './TeamFilm';
import { addSales, croreRounds, croreScript, showCrore } from './crore';
import { playLines } from '../contest/contestSound';
import { generalPhrases } from '../contest/voice';

const crore = {
  month: '2026-12', level: 1, revenue: 10957857, enrolled: 53,
  months: [{ month: '2026-04', revenue: 941504 }, { month: '2026-11', revenue: 7751362 }, { month: '2026-12', revenue: 10957857 }],
  people: [{ name: 'A' }, { name: 'B' }],
};

test('speech, film and contest, three rounds', () => {
  const kinds = (o) => croreRounds(crore, o).map((q) => (q.crore ? 'speech' : q.film ? 'film' : 'contest')).join(' ');
  expect(kinds({ film: true, contest: true })).toBe('speech film contest speech film contest speech film contest');
  expect(kinds({ film: false, contest: false })).toBe('speech speech speech');
  const [a, , , , , b] = croreRounds(crore, { film: true, contest: true });
  expect(a.crore).toBe(crore);
  expect(b).toEqual({ contest: true, leader: null, added: [] });
});

test('a sale made during the rounds is announced next, in the order the sales came', () => {
  const rest = [{ film: '2026-12' }, { contest: true }, { crore }];
  expect(addSales([{ id: 1 }, ...rest], [{ id: 2 }, { id: 3 }])).toEqual([{ id: 1 }, { id: 2 }, { id: 3 }, ...rest]);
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

describe('team film', () => {
  beforeAll(() => { global.IS_REACT_ACT_ENVIRONMENT = true; });
  const fire = (el, name) => act(() => { el.dispatchEvent(new Event(name)); });
  const show = async (getUrl, play = () => Promise.resolve()) => {
    window.HTMLMediaElement.prototype.play = jest.fn(play);
    const onDone = jest.fn();
    const box = document.createElement('div');
    await act(async () => { createRoot(box).render(<TeamFilm getUrl={getUrl} onDone={onDone} />); });
    return { onDone, box, video: box.querySelector('video') };
  };
  const link = () => Promise.resolve('https://x/film.mp4');

  test('watched to the end', async () => {
    const { onDone, video } = await show(link);
    expect(video.getAttribute('src')).toBe('https://x/film.mp4');
    fire(video, 'ended');
    fire(video, 'error');
    expect(onDone.mock.calls).toEqual([[true]]);
  });

  test('a failed try goes on from where it stopped, with a fresh link', async () => {
    jest.useFakeTimers();
    const getUrl = jest.fn(link);
    const { onDone, video, box } = await show(getUrl);
    video.currentTime = 40;
    fire(video, 'error');
    await act(async () => { jest.advanceTimersByTime(2100); });
    const second = box.querySelector('video');
    expect(second).not.toBe(video);
    expect(second.currentTime).toBe(40);
    expect(getUrl.mock.calls).toEqual([[false], [true]]);
    expect(onDone).not.toHaveBeenCalled();
    fire(second, 'ended');
    expect(onDone.mock.calls).toEqual([[true]]);
    jest.useRealTimers();
  });

  test('no link, a browser that refuses, or a film that never starts: after three tries the TV moves on', async () => {
    jest.useFakeTimers();
    const wait = async (ms, times) => { for (let i = 0; i < times; i += 1) await act(async () => { jest.advanceTimersByTime(ms); }); };
    const noLink = await show(() => Promise.reject(new Error('404')));
    await wait(2100, 1);
    expect(noLink.onDone).not.toHaveBeenCalled();
    await wait(2100, 1);
    expect(noLink.onDone.mock.calls).toEqual([[false]]);
    const refused = await show(link, () => Promise.reject(new Error('blocked')));
    await wait(2100, 2);
    expect(refused.onDone.mock.calls).toEqual([[false]]);
    const stuck = await show(link);
    await wait(1000, 100);
    expect(stuck.onDone.mock.calls).toEqual([[false]]);
    jest.useRealTimers();
  });

  test('a film that plays is not cut off', async () => {
    jest.useFakeTimers();
    const { onDone, video, box } = await show(link);
    await act(async () => { jest.advanceTimersByTime(20000); });
    fire(video, 'playing');
    await act(async () => { jest.advanceTimersByTime(120000); });
    expect(box.querySelector('video')).toBe(video);
    expect(onDone).not.toHaveBeenCalled();
    jest.useRealTimers();
  });
});
