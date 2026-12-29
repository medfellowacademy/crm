import { canOpenPath, accessibleDeptPages, OLD_PAGES } from './departments';
import { missingFollowUp } from './leadEnums';
import { whatsappUrl } from '../utils/whatsapp';

const counselor = { role: 'Counselor', departments: ['sales'] };

test('counselors keep their daily pages and never see team-wide ones', () => {
  ['/dashboard', '/leads', '/pipeline', '/followups', '/payments', '/calls', '/attendance', '/lead-update-activity', '/settings', '/leads/LEAD1']
    .forEach((p) => expect([p, canOpenPath(counselor, p)]).toEqual([p, true]));
  ['/funnel', '/people', '/users', '/lead-recovery', '/team-performance', '/clinical-training']
    .forEach((p) => expect([p, canOpenPath(counselor, p)]).toEqual([p, false]));
  expect(accessibleDeptPages(counselor, 'sales').map((p) => p.key)).toEqual(['/leads', '/pipeline', '/followups']);
});

test('departments and page grants limit everyone except Super Admin', () => {
  const ops = { role: 'Manager', departments: ['operations'], page_grants: [] };
  expect(canOpenPath(ops, '/clinical-training')).toBe(true);
  expect(canOpenPath(ops, '/payments')).toBe(false);
  const granted = { role: 'Team Leader', departments: ['sales'], page_grants: ['/cohort-analysis'] };
  expect(canOpenPath(granted, '/funnel')).toBe(true);
  expect(canOpenPath(granted, '/people')).toBe(false);
  const admin = { role: 'Super Admin', page_grants: ['/courses'] };
  [...Object.keys(OLD_PAGES), '/users', '/analytics', '/payments/'].forEach((p) => expect(canOpenPath(admin, p)).toBe(true));
});

test('working statuses need a next follow-up date', () => {
  expect(missingFollowUp('Hot', null)).toBe(true);
  expect(missingFollowUp('Hot', '2026-12-30')).toBe(false);
  expect(missingFollowUp('Junk', null)).toBe(false);
});

test('whatsapp links', () => {
  expect(whatsappUrl({ phone: '98765 43210' })).toBe('https://wa.me/919876543210');
  expect(whatsappUrl({ whatsapp: '+971 50 123 4567', phone: '1' })).toBe('https://wa.me/971501234567');
  expect(whatsappUrl({ phone: '12' })).toBeNull();
});
