// The monthly revenue race: who is on the podium, and what gets said about it. Pure, so it can be tested.

import { ordinal } from '../tv/milestones';
import { CHEERS, FIXED, inPlace, named, sayAmount } from './voice';

const lakhs = (n, digits) => String(Number((Number(n || 0) / 100000).toFixed(digits)));
export const showLakhs = (n) => lakhs(n, 2);

const showGap = (n) => (n >= 100000 ? `₹${showLakhs(n)}L` : `₹${Math.max(1, Math.round(n / 1000))}K`);

const racing = (people) => (people || []).filter((p) => p.revenue > 0);
export const podium = (people) => racing(people).slice(0, 3);

// Who is on top now if it changed since `before` (null when it did not, or when the race had not started).
export function newLeader(before, people) {
  const now = podium(people)[0];
  return before && now && before !== now.name ? now.name : null;
}

// Everyone whose number went up since the last look, biggest first. `before` is totals() of the same month.
export const totals = (people) => Object.fromEntries((people || []).map((p) => [p.name, p.revenue]));
export function gains(before, people) {
  if (!before) return [];
  return (people || []).map((p, i) => ({ name: p.name, added: p.revenue - (before[p.name] || 0), total: p.revenue, place: i + 1 }))
    .filter((g) => g.added >= 1)
    .sort((a, b) => b.added - a.added);
}

// Two updates waiting for the screen become one: amounts add up, the newest total and place win.
export function mergeGains(older, newer) {
  const all = new Map((older || []).map((g) => [g.name, g]));
  (newer || []).forEach((g) => all.set(g.name, { ...g, added: g.added + (all.get(g.name)?.added || 0) }));
  return [...all.values()].sort((a, b) => b.added - a.added);
}

export const gainLine = (g) => `${g.name} adds ${showGap(g.added)}!`;

export const cheer = (n) => CHEERS[Math.abs(n) % CHEERS.length];

// Encouragement lines, one per person chasing. All of them name someone and say what it takes.
export function chaseLines(people) {
  const r = racing(people);
  if (!r.length) return ['The board is empty. The first enrollment takes the lead!'];
  if (r.length === 1) return [`${r[0].name} is out in front. Who will chase?`];
  return r.slice(1, 6).map((p, i) => {
    const goal = i < 2 ? r[i] : r[2];                         // 2nd and 3rd chase the next place, the rest chase the podium
    const gap = goal.revenue - p.revenue;
    if (gap <= 0) return `${p.name} is level with ${goal.name}. One sale decides it!`;
    return i < 2 ? `${p.name} is ${showGap(gap)} behind ${goal.name}. Go get it!` : `${p.name} is ${showGap(gap)} from the podium. Keep pushing!`;
  });
}

// A line for the person looking at the page.
export function myLine(people, me) {
  const r = people || [];
  const mine = r.find((p) => p.name.toLowerCase() === String(me || '').toLowerCase());
  if (!mine) return null;
  const top = podium(r);
  if (!top.length) return 'The race is open. Make the first enrollment of the month!';
  if (mine.name === top[0].name) return top[1] ? `You are leading by ${showGap(mine.revenue - top[1].revenue)}. Don't slow down!` : 'You are leading. Keep going!';
  const i = top.findIndex((p) => p.name === mine.name);
  const goal = i > 0 ? top[i - 1] : top[top.length - 1];
  const gap = goal.revenue - mine.revenue;
  if (gap <= 0) return `You are level with ${goal.name}. One sale puts you ahead!`;
  return `You are ${showGap(gap)} behind ${goal.name}. You can do it!`;
}

// What is announced, in order: `text` is shown, `say` is the recorded phrases that speak it, and
// `spot` is the podium place that lights up meanwhile.
export function script(people, prize, { leader, added = [], turn = 0 } = {}) {
  const top = podium(people);
  const cheerUp = { text: cheer(turn), say: [cheer(turn)] };
  if (!top.length) return [{ text: `The highest revenue race has started. Who will win the ${prize}?`, say: [FIXED.open] }, cheerUp];
  const end = {
    text: `Who will win the ${prize}? It's not over yet! ${cheer(turn)}`,
    say: [prize.trim().toLowerCase() === 'brand new phone' ? FIXED.phone : FIXED.prize, cheer(turn)],
  };
  const news = added.slice(0, 4).map((g) => ({
    spot: g.place <= 3 ? g.place - 1 : undefined,
    text: `${g.name} adds ${sayAmount(g.added)}, and is now at ${sayAmount(g.total)}, in ${ordinal(g.place)} place! Well done ${g.name}!`,
    say: [named('adds', g.name), sayAmount(g.added), FIXED.now, sayAmount(g.total), inPlace(g.place), named('praise', g.name)].filter(Boolean),
  }));
  if (news.length && !leader) {                              // a new number: say that, not the whole board again
    const star = added[0];
    const goal = star.place > 1 && people[star.place - 2];
    const gap = goal ? goal.revenue - star.total : 0;
    if (gap > 0) {
      news.push({
        spot: star.place <= 4 ? star.place - 2 : undefined, text: `Only ${sayAmount(gap)} more to catch ${goal.name}!`,
        say: [FIXED.gap, sayAmount(gap), named('catch', goal.name)],
      });
    }
    return [{ text: FIXED.news, say: [FIXED.news] }, ...news, end];
  }
  const out = [leader
    ? { text: `Attention everyone! We have a new leader! ${leader} takes the top spot!`, say: [FIXED.leader, named('leads', leader)] }
    : { text: FIXED.start, say: [FIXED.start] }, ...news];
  top.forEach((p, i) => out.push({
    spot: i, text: `In ${['first', 'second', 'third'][i]} place, ${p.name}, with ${sayAmount(p.revenue)}!`,
    say: [named(`place${i + 1}`, p.name), sayAmount(p.revenue)],
  }));
  if (top[1] && top[0].revenue > top[1].revenue) {
    const gap = sayAmount(top[0].revenue - top[1].revenue);
    out.push({
      spot: 1, text: `${top[1].name}, you are only ${gap} behind ${top[0].name}. Go for it!`,
      say: [named('only', top[1].name), gap, named('behind', top[0].name)],
    });
  }
  const next = racing(people).slice(3, 6).map((p) => p.name);
  if (next.length) {
    out.push({
      text: `${next.length > 1 ? `${next.slice(0, -1).join(', ')} and ${next[next.length - 1]}` : next[0]}, the podium is waiting for you.`,
      say: [...next.map((n) => named('call', n)), FIXED.podium],
    });
  }
  return [...out, end];
}
