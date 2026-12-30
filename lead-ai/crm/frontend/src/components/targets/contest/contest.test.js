import { podium, newLeader, chaseLines, myLine, script, showLakhs, gains, mergeGains, totals } from './contest';
import { loadVoice, playLines } from './contestSound';
import { code, generalPhrases, GENERIC, phrasesFor, sayAmount } from './voice';

const P = (name, revenue) => ({ name, revenue });
const race = [P('A', 2147000), P('B', 1767798), P('C', 1325400), P('D', 933159), P('E', 0)];

test('amounts', () => {
  expect([showLakhs(2147000), showLakhs(1780000), sayAmount(2147000), sayAmount(45000)]).toEqual(['21.47', '17.8', '21.5 lakhs', '45 thousand']);
});

test('only people with revenue reach the podium', () => {
  expect(podium(race).map((p) => p.name)).toEqual(['A', 'B', 'C']);
  expect(podium([P('A', 0)])).toEqual([]);
});

test('a new leader is noticed once the race is running', () => {
  expect(newLeader('B', race)).toBe('A');
  expect(newLeader('A', race)).toBeNull();
  expect(newLeader(null, race)).toBeNull();
  expect(newLeader('A', [])).toBeNull();
});

test('chasers are told who to catch and by how much', () => {
  expect(chaseLines(race)).toEqual(['B is ₹3.79L behind A. Go get it!', 'C is ₹4.42L behind B. Go get it!', 'D is ₹3.92L from the podium. Keep pushing!']);
  expect(chaseLines([P('A', 5), P('B', 5)])[0]).toMatch('level with A');
});

test('a personal line for the person on the page', () => {
  expect(myLine(race, 'a')).toMatch('leading by ₹3.79L');
  expect(myLine(race, 'B')).toMatch('behind A');
  expect(myLine(race, 'E')).toMatch('behind C');
  expect(myLine(race, 'Nobody')).toBeNull();
});

test('the voice names the podium in order, then the chasers', () => {
  const s = script(race, 'Brand new phone', { leader: 'A' });
  expect(s.filter((x) => x.spot != null).map((x) => x.spot)).toEqual([0, 1, 2, 1]);
  expect(s[0].text).toMatch('new leader! A');
  expect(s.map((x) => x.text).join(' ')).toMatch(/D, the podium is waiting.*Brand new phone/);
});

describe('new numbers', () => {
  const before = { ...totals(race), C: 1000000, D: 900000 };
  test('everyone whose number went up, never a correction down or the first look', () => {
    expect(gains(before, race)).toEqual([
      { name: 'C', added: 325400, total: 1325400, place: 3 }, { name: 'D', added: 33159, total: 933159, place: 4 },
    ]);
    expect(gains(null, race)).toEqual([]);
    expect(gains({ ...totals(race), A: 9999999 }, race)).toEqual([]);
    expect(gains({}, [P('New', 50000)])[0]).toMatchObject({ name: 'New', added: 50000 });
  });
  test('two updates waiting are added together', () => {
    expect(mergeGains([{ name: 'A', added: 1, total: 5, place: 2 }], [{ name: 'A', added: 3, total: 8, place: 1 }, { name: 'B', added: 9, total: 9, place: 3 }]))
      .toEqual([{ name: 'B', added: 9, total: 9, place: 3 }, { name: 'A', added: 4, total: 8, place: 1 }]);
  });
  test('the voice says who added how much, the new total, the place and who is next', () => {
    const s = script(race, 'Phone', { added: gains(before, race) });
    expect(s[1]).toMatchObject({ spot: 2, text: 'C adds 3.3 lakhs, and is now at 13.3 lakhs, in 3rd place! Well done C!' });
    expect(s[2].spot).toBeUndefined();
    expect(s[3]).toMatchObject({ spot: 1, text: 'Only 4.4 lakhs more to catch B!' });
  });
  test('a sale that takes the lead gets both: the new leader and the amount', () => {
    const t = script(race, 'Phone', { leader: 'A', added: [{ name: 'A', added: 400000, total: 2147000, place: 1 }] }).map((x) => x.text).join(' ');
    expect(t).toMatch(/new leader! A.*A adds 4 lakhs.*In first place, A/);
  });
});

describe('the recorded voice', () => {
  const people = [P('Asha', 21470000), P('Ravi', 4123456), P('Meera', 1325400), P('Zoya', 99600), P('Kiran', 45000), P('Dev', 300), P('Nila', 0)];
  const general = new Set(generalPhrases());
  const mine = new Set(people.flatMap((p) => phrasesFor(p.name)));
  const added = [{ name: 'Zoya', added: 99499, total: 99600, place: 4 }, { name: 'Nila', added: 12, total: 12, place: 14 }];

  test('every phrase of every kind of announcement has been recorded', () => {
    const scripts = [0, 1, 2, 3, 4].flatMap((turn) => [
      script(people, 'Brand new phone', { turn }), script(people, 'Gold watch', { turn, leader: 'Asha' }), script(people, 'x', { turn, added }),
      script(people, 'x', { turn, leader: 'Asha', added }), script([], 'x', { turn }), script([P('Asha', 5)], 'x', { turn }),
    ]).flat();
    scripts.forEach((l) => {
      expect(l.say.length).toBeGreaterThan(0);
      l.say.forEach((p) => { if (p.name) { expect(mine.has(p.name)).toBe(true); expect(general.has(p.alt)).toBe(true); } else expect([p, general.has(p)]).toEqual([p, true]); });
    });
    for (let n = 1; n < 30000000; n = Math.ceil(n * 1.07)) expect([n, general.has(sayAmount(n))]).toEqual([n, true]);
  });

  test('codes are unique', () => {
    const all = [...general, ...mine];
    expect(new Set(all.map(code)).size).toBe(all.length);
  });

  const buffer = (duration) => ({ duration });
  const fakeCtx = () => {
    const started = [];
    return {
      currentTime: 0, destination: {}, started, decodeAudioData: (b, ok) => ok(buffer(1)),
      createBufferSource: () => { const s = { connect: jest.fn(), start: (at) => started.push([s.buffer, at]), stop: jest.fn() }; return s; },
    };
  };

  test('a person without a recording is spoken of generally; missing files are skipped', async () => {
    global.fetch = jest.fn((u) => Promise.resolve({ ok: !u.includes(code('3 thousand')), arrayBuffer: () => Promise.resolve(new ArrayBuffer(1)) }));
    const lines = [{ text: '', say: [{ name: 'Asha adds', alt: `${GENERIC} adds` }, { name: 'Ravi adds', alt: `${GENERIC} adds` }, '3 thousand'] }];
    const clips = await loadVoice(fakeCtx(), lines, () => Promise.resolve({ [code('Asha adds')]: btoa('x') }));
    expect([...clips.keys()].sort()).toEqual(['Asha adds', `${GENERIC} adds`]);
    const none = await loadVoice(fakeCtx(), lines, () => Promise.reject(new Error('offline')));
    expect([...none.keys()]).toEqual([`${GENERIC} adds`]);
    delete global.fetch;
  });

  describe('playing', () => {
    beforeEach(() => jest.useFakeTimers());
    afterEach(() => jest.useRealTimers());
    const lines = [{ text: 'one', say: ['a', 'b'] }, { text: 'two', say: ['missing'] }];
    const go = (o) => { const seen = []; const onDone = jest.fn(); return { seen, onDone, stop: playLines(lines, { onLine: (l) => seen.push(l.text), onDone, ...o }) }; };

    test('phrases follow each other and the next line waits for them', () => {
      const ctx = fakeCtx();
      const { seen, onDone } = go({ ctx, clips: new Map([['a', buffer(1)], ['b', buffer(2)]]) });
      expect(ctx.started.map((x) => x[1])).toEqual([0.05, 1.11]);
      jest.advanceTimersByTime(3000);
      expect(seen).toEqual(['one']);
      jest.advanceTimersByTime(600);
      expect(seen).toEqual(['one', 'two']);                 // no recording: shown for a reading time instead
      jest.advanceTimersByTime(2000);
      expect(onDone).toHaveBeenCalledTimes(1);
    });
    test('without sound it still goes through every line, and closing stops it', () => {
      const a = go({ ctx: null, clips: null });
      jest.advanceTimersByTime(10000);
      expect(a.seen).toHaveLength(2);
      expect(a.onDone).toHaveBeenCalledTimes(1);
      const b = go({ ctx: null, clips: null });
      b.stop();
      jest.advanceTimersByTime(10000);
      expect(b.seen).toHaveLength(1);
      expect(b.onDone).not.toHaveBeenCalled();
    });
  });
});

test('an empty month still says something', () => {
  expect(script([], 'Phone')).toHaveLength(2);
  expect(chaseLines([])).toHaveLength(1);
});
