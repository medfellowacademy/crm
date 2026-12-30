import { podium, newLeader, chaseLines, myLine, script, sayAmount, showLakhs, gains, mergeGains, totals } from './contest';
import { speakLines } from './contestSound';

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
    expect(s[1]).toEqual({ spot: 2, text: 'C adds 3.3 lakhs, and is now at 13.3 lakhs, in 3rd place! Well done C!' });
    expect(s[2].spot).toBeUndefined();
    expect(s[3]).toEqual({ spot: 1, text: 'Only 4.4 lakhs more to catch B!' });
  });
  test('a sale that takes the lead gets both: the new leader and the amount', () => {
    const t = script(race, 'Phone', { leader: 'A', added: [{ name: 'A', added: 400000, total: 2147000, place: 1 }] }).map((x) => x.text).join(' ');
    expect(t).toMatch(/new leader! A.*A adds 4 lakhs.*In first place, A/);
  });
});

describe('reading the lines out', () => {
  const lines = [{ text: 'first line of the script' }, { text: 'second line of the script' }];
  const setup = (speak) => {
    window.SpeechSynthesisUtterance = function U(text) { this.text = text; };
    window.speechSynthesis = { getVoices: () => [], cancel: jest.fn(), speak };
    const seen = [];
    const onDone = jest.fn();
    const stop = speakLines(lines, { voice: true, onLine: (l) => seen.push(l.text), onDone });
    return { seen, onDone, stop };
  };
  beforeEach(() => jest.useFakeTimers());
  afterEach(() => { jest.useRealTimers(); delete window.speechSynthesis; delete window.SpeechSynthesisUtterance; });

  test.each([
    ['finishes at once', (u) => u.onend()],
    ['fails', (u) => u.onerror()],
    ['never answers', () => {}],
  ])('a voice that %s still leaves time to read, and the announcement always ends', (_, speak) => {
    const { seen, onDone } = setup(speak);
    jest.advanceTimersByTime(1000);
    expect(seen).toHaveLength(1);
    jest.advanceTimersByTime(30000);
    expect(seen).toHaveLength(2);
    expect(onDone).toHaveBeenCalledTimes(1);
  });

  test('closing it stops everything', () => {
    const { seen, onDone, stop } = setup((u) => u.onend());
    stop();
    jest.advanceTimersByTime(60000);
    expect(seen).toHaveLength(1);
    expect(onDone).not.toHaveBeenCalled();
    expect(window.speechSynthesis.cancel).toHaveBeenCalledTimes(2);
  });
});

test('an empty month still says something', () => {
  expect(script([], 'Phone')).toHaveLength(2);
  expect(chaseLines([])).toHaveLength(1);
});
