import dayjs from 'dayjs';

/** The server stores times in UTC and often without saying so; read as local time they are 5½ hours out. */
export const parseUTC = (ts) => {
  if (!ts) return null;
  const s = String(ts);
  return dayjs(/T\d/.test(s) && !/(Z|[+-]\d{2}:?\d{2})$/.test(s) ? `${s}Z` : s);
};
