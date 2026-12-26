import dayjs from 'dayjs';
import { duration, endAfterMonths } from './shared';

test('duration is shown in months', () => {
  expect(duration('2027-01-02', '2027-02-01')).toBe('1 month');
  expect(duration('2027-01-02', '2027-07-01')).toBe('6 months');
  expect(duration('2027-01-02', '2027-02-15')).toBe('1 month 14 days');
  expect(duration('2027-01-02', '2027-01-15')).toBe('14 days');
  expect(duration('2027-01-05', '2027-01-01')).toBe('—');
});

test('a preset gives the matching end date, also from the end of a month', () => {
  ['2027-01-02', '2027-01-31', '2027-02-28'].forEach((from) => {
    [1, 3, 12].forEach((n) => {
      const end = endAfterMonths(dayjs(from), n);
      expect(duration(from, end.format('YYYY-MM-DD'))).toBe(`${n} month${n > 1 ? 's' : ''}`);
    });
  });
});
