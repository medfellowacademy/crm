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

export const duration = (start, end) => {
  if (!start || !end) return '—';
  const days = dayjs(end).diff(dayjs(start), 'day') + 1;
  if (days < 1) return '—';
  if (days < 14) return `${days} day${days === 1 ? '' : 's'}`;
  const weeks = Math.floor(days / 7);
  const rest = days % 7;
  return rest ? `${weeks} weeks ${rest} d` : `${weeks} weeks`;
};
