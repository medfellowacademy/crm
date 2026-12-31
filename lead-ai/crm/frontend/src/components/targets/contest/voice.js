// The recorded voice. Every sentence is built from a fixed set of recorded phrases, each stored under a code
// made from its words. General phrases and amounts are files in /voice. Phrases with a staff name are private:
// they come from the CRM, and a person who has no recording yet is called GENERIC.
// To record new phrases or a new person: tools/contest-voice.

export const GENERIC = 'our sales star';
const PLACES = ['first', 'second', 'third', 'fourth', 'fifth', 'sixth', 'seventh', 'eighth', 'ninth', 'tenth'];

export const NAMED = {
  place1: (n) => `In first place, ${n}, with`,
  place2: (n) => `In second place, ${n}, with`,
  place3: (n) => `In third place, ${n}, with`,
  leads: (n) => `${n} takes the top spot!`,
  adds: (n) => `${n} adds`,
  praise: (n) => `Well done, ${n}!`,
  only: (n) => `${n}, you are only`,
  behind: (n) => `behind ${n}. Go for it!`,
  catch: (n) => `more to catch ${n}!`,
  call: (n) => `${n},`,
};
export const FIXED = {
  start: 'Attention sales team! Here is the live sales contest.',
  open: 'Attention sales team! The highest revenue race has started. Who will take the lead?',
  news: 'Attention sales team! A new number is on the board!',
  leader: 'Attention everyone! We have a new leader!',
  now: 'and is now at',
  gap: 'Only',
  podium: 'the podium is waiting for you.',
  phone: "Who will win the brand new phone? It's not over yet!",
  prize: "Who will win the grand prize? It's not over yet!",
};
export const CHEERS = [
  'One more closing can change this board.',
  'Every follow-up today is a step up the podium.',
  'Champions make the extra call.',
  'The next enrollment could be yours.',
  'Finish the day stronger than you started it.',
];

// The crore milestone speech (../crore). Months and levels are separate phrases, so it works for any month.
export const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const LEVELS = ['one', 'two', 'three', 'four', 'five', 'six'];
const croreWord = (n) => LEVELS[Math.min(n, LEVELS.length) - 1];
export const CRORE = {
  stop: 'Everyone, please stop for one minute. This is for all of you.',
  crossed: (n) => `We have crossed ${croreWord(n)} crore!`,
  month: (n) => `${croreWord(n)[0].toUpperCase()}${croreWord(n).slice(1)} crore of enrollments, in a single month.`,
  big: 'This is a very big milestone for MedFellow. Congratulations, team!',
  closed: (m) => `In ${m}, we closed`,
  inMonth: (m) => `In ${m},`,
  weCrossed: (n) => `we crossed ${croreWord(n)} crore.`,
  trust: 'Behind that number are doctors who trusted us with their future.',
  calls: 'Nobody gave us this. You called when no one picked up.',
  follow: 'You followed up when it was easier to stop. That is how it was built.',
  yours: 'This belongs to you.',
  everyone: 'And to everyone behind the scenes who keeps this place running. You built this too.',
  proud: 'So today, be proud of what you did.',
  again: 'We did it once, so now we know we can do it again.',
  next: (n) => `Next stop, ${croreWord(n + 1)} crore!`,
  clap: 'Now, the biggest round of applause, for yourselves!',
};
export const crorePhrases = () => [
  ...Object.values(CRORE).filter((p) => typeof p === 'string'),
  ...[CRORE.crossed, CRORE.month, CRORE.weCrossed, CRORE.next].flatMap((f) => [1, 2, 3, 4, 5].map((n) => f(n))),
  ...[CRORE.closed, CRORE.inMonth].flatMap((f) => MONTHS.map(f)),
];

export const inPlace = (n) => (PLACES[n - 1] ? `in ${PLACES[n - 1]} place!` : null);
export const named = (phrase, name) => ({ name: NAMED[phrase](name), alt: NAMED[phrase](GENERIC) });

// Rounded to what has been recorded: thousands, tenths of a lakh up to 40, then whole lakhs up to 200.
export function sayAmount(n) {
  if (n < 99500) return `${Math.max(1, Math.round(n / 1000))} thousand`;
  const tenths = Math.round(n / 10000);
  const v = tenths <= 400 ? tenths / 10 : Math.min(200, Math.round(n / 100000));
  return v === 1 ? '1 lakh' : `${v} lakhs`;
}

export const phrasesFor = (name) => Object.values(NAMED).map((f) => f(name));
export function generalPhrases() {
  const amounts = [];
  for (let i = 1; i <= 99; i += 1) amounts.push(`${i} thousand`);
  for (let i = 10; i <= 400; i += 1) amounts.push(sayAmount(i * 10000));
  for (let i = 41; i <= 200; i += 1) amounts.push(`${i} lakhs`);
  return [...new Set([...Object.values(FIXED), ...CHEERS, ...PLACES.map((_, i) => inPlace(i + 1)), ...phrasesFor(GENERIC), ...amounts, ...crorePhrases()])];
}

// Two rounds of FNV-1a: short, stable, and says nothing about the words.
export function code(text) {
  const run = (seed) => {
    let h = seed;
    for (let i = 0; i < text.length; i += 1) h = Math.imul(h ^ text.charCodeAt(i), 16777619) >>> 0;
    return h.toString(16).padStart(8, '0');
  };
  return run(2166136261) + run(3339675911);
}
