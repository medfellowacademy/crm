import React from 'react';
import { createRoot } from 'react-dom/client';
import { act } from 'react-dom/test-utils';
import EnrollmentModal from './EnrollmentModal';
import { leadsAPI } from '../../api/api';

jest.mock('../../api/api', () => ({ leadsAPI: { getFresh: jest.fn() } }));

let root;
const paint = (el) => act(async () => {
  if (!root) root = createRoot(document.body.appendChild(document.createElement('div')));
  root.render(el);
});
const until = async (check) => {
  for (let i = 0; i < 60; i += 1) {
    if (check()) return;
    await act(async () => { await new Promise((r) => { setTimeout(r, 25); }); });
  }
  throw new Error(`Never happened: ${check}`);
};
const button = (re) => [...document.querySelectorAll('button')].find((b) => re.test(b.textContent));
const click = (re) => act(async () => { button(re).click(); });
const type = (input, value) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, value);
  input.dispatchEvent(new Event('input', { bubbles: true }));
});
const says = (re) => re.test(document.body.textContent);

afterEach(async () => { await act(async () => root.unmount()); root = null; document.body.innerHTML = ''; });
beforeAll(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  window.matchMedia = window.matchMedia || (() => ({ matches: false, addListener() {}, removeListener() {}, addEventListener() {}, removeEventListener() {} }));
  global.ResizeObserver = global.ResizeObserver || class { observe() {} unobserve() {} disconnect() {} };
  Element.prototype.scrollIntoView = Element.prototype.scrollIntoView || (() => {});
});

const saved = {
  lead_id: 'L1', full_name: 'Dr Test', status: 'Enrolled', actual_revenue: 90000, enrolled_at: '2026-09-05',
  registration_payments: [{ amount: 20000, date: '2026-09-05' }],
  emi_details: [{ amount: 70000, date: '2027-01-05', status: 'pending' }],
};
const inputs = () => [...document.querySelectorAll('input[role=spinbutton]')];
const amounts = () => inputs().map((i) => i.value.replace(/[^0-9]/g, '')).join();
const show = (props) => <EnrollmentModal open onSave={() => {}} onCancel={() => {}} {...props} />;

test('opens with the payments stored now, not the copy the page had, and sends back what it saw', async () => {
  leadsAPI.getFresh.mockResolvedValue({ data: saved });
  const onSave = jest.fn();
  await paint(show({ lead: { lead_id: 'L1', full_name: 'Dr Test' }, onSave }));   // what the leads page passes: no payments
  await until(() => amounts() === '90000,20000,70000');
  await click(/save|confirm/i);
  await until(() => onSave.mock.calls.length > 0);
  const data = onSave.mock.calls[0][0];
  expect(data.registration_payments).toEqual(saved.registration_payments);
  expect(data.emi_details).toEqual(saved.emi_details);
  expect(data.payments_seen).toEqual({ registration_payments: saved.registration_payments, emi_details: saved.emi_details });
});

test('a background refresh of the page does not wipe what is being typed', async () => {
  leadsAPI.getFresh.mockResolvedValue({ data: saved });
  await paint(show({ lead: { ...saved } }));
  await until(() => amounts().startsWith('90000'));
  await type(inputs()[0], '95000');
  await paint(show({ lead: { ...saved, updated_at: 'later' } }));
  expect(amounts()).toBe('95000,20000,70000');
});

test('nothing can be saved when the latest payments could not be loaded', async () => {
  leadsAPI.getFresh.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ data: saved });
  await paint(show({ lead: saved }));
  await until(() => says(/Couldn't load the latest/));
  expect(button(/save/i).disabled).toBe(true);
  await click(/try again/i);
  await until(() => amounts().startsWith('90000'));
  expect(button(/save/i).disabled).toBe(false);
});

test('a missing amount says why it was not saved', async () => {
  const onSave = jest.fn();
  leadsAPI.getFresh.mockResolvedValue({ data: { ...saved, registration_payments: [{ amount: null, date: null }] } });
  await paint(show({ lead: saved, onSave }));
  await until(() => amounts().startsWith('90000'));
  await click(/save/i);
  await until(() => says(/Not saved yet: Enter the amount/));
  expect(onSave).not.toHaveBeenCalled();
});

test('adding another course starts empty and keeps what is typed when the page refreshes', async () => {
  leadsAPI.getFresh.mockClear();
  const props = { courseOptions: ['A'], counselorOptions: [] };
  await paint(show({ ...props, lead: { full_name: 'Dr Test' } }));
  await type(inputs()[0], '5000');
  await paint(show({ ...props, lead: { full_name: 'Dr Test' } }));
  expect(amounts()).toBe('5000');
  expect(leadsAPI.getFresh).not.toHaveBeenCalled();
});
