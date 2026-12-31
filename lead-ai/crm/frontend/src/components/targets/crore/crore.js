// The crore milestone: when it is due on the TV, and what is said. Pure, so it can be tested.
// `crore` comes from the server: {month, level, revenue, enrolled, months: [{month, revenue}], people: [{name}]}.
import { CRORE, MONTHS, named, sayAmount } from '../contest/voice';

export const ONE_CRORE = 10000000;
export const monthName = (m) => MONTHS[Number(m.slice(5, 7)) - 1];
export const showCrore = (n) => (n >= ONE_CRORE ? `₹${(Math.floor(n / 100000) / 100).toFixed(2)} Cr` : `₹${(n / 100000).toFixed(1)}L`);

// "2026-12:1". A later month, or a higher crore in the same month, sorts after what was already celebrated.
export const croreKey = (c) => `${c.month}:${c.level}`;
export const croreDue = (c, done) => !!c && croreKey(c) > (done || '');
export const filmDue = (c, done) => !!c?.film && c.month > (done || '');       // one film a month

export const FACE = { width: 'min(10.5vw, 19vh)', height: 'min(10.5vw, 19vh)', fontSize: 'min(3.8vw, 7vh)' };

const DONE = 'tv_crore_celebrated';
export const readDone = () => { try { return localStorage.getItem(DONE) || ''; } catch { return ''; } };
export const saveDone = (key) => { try { localStorage.setItem(DONE, key); } catch { /* this TV keeps no memory */ } };

const FILM = 'tv_film_played';
export const readFilm = () => { try { return localStorage.getItem(FILM) || ''; } catch { return ''; } };
export const saveFilm = (month) => { try { localStorage.setItem(FILM, month); } catch { /* this TV keeps no memory */ } };

// `scene` is what the screen shows, `fx` a sound that starts with the line, `ms` its length when nothing is
// spoken, `person` the face that lights up.
export function croreScript(c) {
  const month = monthName(c.month);
  const first = c.months[0];
  const line = (scene, ...say) => ({ scene, text: say.join(' '), say });
  const grew = first && first.month !== c.month && first.revenue > 0 && first.revenue < c.level * ONE_CRORE * 0.6;
  return [
    line('stop', CRORE.stop),
    { scene: 'climb', fx: 'roll', text: `${month} ${c.month.slice(0, 4)}`, ms: 4600 },
    { scene: 'crossed', fx: 'hit', text: '', ms: 1900 },
    line('crossed', CRORE.crossed(c.level)),
    line('crossed', CRORE.month(c.level)),
    line('crossed', CRORE.big),
    ...(grew ? [line('growth', CRORE.closed(monthName(first.month)), sayAmount(first.revenue))] : []),
    line('growth', CRORE.inMonth(month), CRORE.weCrossed(c.level)),
    line('growth', CRORE.trust),
    line('words', CRORE.calls),
    line('words', CRORE.follow),
    line('people', CRORE.yours),
    // someone with no recording yet is still shown, for as long as a name takes to say
    ...c.people.map((p) => ({ scene: 'people', person: p.name, text: p.name, say: [{ name: named('call', p.name).name }], ms: 1000, gap: 60 })),
    line('people', CRORE.everyone),
    line('words', CRORE.proud),
    line('words', CRORE.again),
    line('next', CRORE.next(c.level)),
    line('clap', CRORE.clap),
    { scene: 'clap', fx: 'applause', text: 'Congratulations, team MedFellow!', ms: 9000 },
  ];
}
