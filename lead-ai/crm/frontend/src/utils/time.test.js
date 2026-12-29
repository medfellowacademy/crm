import { parseUTC } from './time';

test('server times without a zone are UTC; zoned times and plain dates are left alone', () => {
  const at = (v) => parseUTC(v).toISOString();
  expect(at('2026-12-29T14:34:42.997715')).toBe('2026-12-29T14:34:42.997Z');
  expect(at('2026-12-29T14:34:42Z')).toBe('2026-12-29T14:34:42.000Z');
  expect(at('2026-12-29T14:34:42+00:00')).toBe('2026-12-29T14:34:42.000Z');
  expect(at('2026-12-29T20:04:42+05:30')).toBe('2026-12-29T14:34:42.000Z');
  expect(parseUTC('2026-12-29').format('YYYY-MM-DD')).toBe('2026-12-29');
  expect(parseUTC(null)).toBeNull();
});
