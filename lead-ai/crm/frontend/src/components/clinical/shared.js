import dayjs from 'dayjs';

export const CHECKS = [
  ['passport', 'Passport'], ['visa', 'Visa'], ['licence', 'Medical licence'], ['flight', 'Flight'], ['stay', 'Stay'],
];

export const PAY = {
  paid: { label: 'Fully paid', color: 'green' },
  partial: { label: 'Balance due', color: 'gold' },
  overdue: { label: 'Overdue', color: 'red' },
  not_started: { label: 'Nothing received', color: 'default' },
};

export const TRAINING_COLOR = {
  'Not scheduled': 'default', Upcoming: 'blue', Ongoing: 'processing', Completed: 'green',
  'On Hold': 'orange', Dropped: 'red',
};

export const day = (d) => (d ? dayjs(d).format('DD/MM/YYYY') : '—');

const plural = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;

// Both dates count: 2 Jan to 1 Feb is one month.
export const monthsAndDays = (start, end) => {
  const from = dayjs(start).startOf('day');
  const after = dayjs(end).startOf('day').add(1, 'day');
  const months = after.diff(from, 'month');
  return { months, days: after.diff(from.add(months, 'month'), 'day') };
};

export const duration = (start, end) => {
  if (!start || !end || dayjs(end).isBefore(dayjs(start), 'day')) return '—';
  const { months, days } = monthsAndDays(start, end);
  if (!months) return plural(days, 'day');
  return days ? `${plural(months, 'month')} ${plural(days, 'day')}` : plural(months, 'month');
};

/** The last day of a training of `n` months beginning on `start` (a dayjs date). */
export const endAfterMonths = (start, n) => start.add(n, 'month').subtract(1, 'day');
