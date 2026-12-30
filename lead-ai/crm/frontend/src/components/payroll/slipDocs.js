// Printable salary and incentive slips, and the payroll register download.
import dayjs from 'dayjs';
import { message } from 'antd';

export const fmtINR  = (n)   => `₹${Number(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

const escapeHtml = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

export function generateSlipHTML(slip) {
  const monthLabel = dayjs((slip.month || '2025-01') + '-01').format('MMMM YYYY');
  const perDay     = slip.working_days > 0 ? slip.gross_salary / slip.working_days : 0;
  const unpaid     = Number(slip.effective_absent || 0) + Number(slip.days_not_employed || 0);
  const logoUrl    = window.location.origin + '/medfellow-logo.png';
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>Salary Slip - ${escapeHtml(slip.user_name)} - ${monthLabel}</title>
<style>
  body{font-family:Arial,sans-serif;max-width:750px;margin:40px auto;padding:20px;color:#333}
  .header{display:flex;align-items:center;justify-content:space-between;border-bottom:3px solid #1890ff;padding-bottom:16px;margin-bottom:24px}
  .header-logo img{height:64px;width:auto;display:block}
  .header-right{text-align:right}
  .slip-title{font-size:18px;font-weight:700;color:#1890ff}
  .slip-sub{font-size:13px;color:#666;margin-top:4px}
  .info-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:24px;background:#f8faff;padding:16px;border-radius:8px}
  .info-item label{font-size:11px;color:#888;display:block;margin-bottom:2px}
  .info-item span{font-weight:600;font-size:14px}
  table{width:100%;border-collapse:collapse;margin-bottom:24px}
  th{background:#1890ff;color:white;padding:9px 12px;text-align:left;font-size:13px}
  td{padding:8px 12px;border-bottom:1px solid #f0f0f0;font-size:13px}
  tr:nth-child(even) td{background:#fafafa}
  .net-row td{background:#f6ffed !important;font-weight:700;font-size:15px;color:#389e0d;border-top:2px solid #b7eb8f}
  .deduction-row td{color:#cf1322}
  .notes-box{background:#fffbe6;border:1px solid #ffe58f;padding:12px 16px;border-radius:6px;font-size:13px;margin-bottom:20px}
  .footer{text-align:center;font-size:11px;color:#999;margin-top:32px;border-top:1px solid #f0f0f0;padding-top:12px}
  @media print{body{margin:0}}
</style></head><body>
<div class="header">
  <div class="header-logo"><img src="${logoUrl}" alt="MedFellow Academy" /></div>
  <div class="header-right">
    <div class="slip-title">Salary Slip</div>
    <div class="slip-sub">${monthLabel}</div>
  </div>
</div>
<div class="info-grid">
  <div class="info-item"><label>Employee Name</label><span>${escapeHtml(slip.user_name)}</span></div>
  <div class="info-item"><label>Employee Email</label><span>${escapeHtml(slip.user_email)}</span></div>
  <div class="info-item"><label>Month</label><span>${monthLabel}</span></div>
  <div class="info-item"><label>Generated On</label><span>${dayjs().format('DD/MM/YYYY')}</span></div>
</div>
<table>
  <thead><tr><th colspan="2">Attendance Summary</th></tr></thead>
  <tbody>
    <tr><td>Total Working Days</td><td>${slip.working_days}</td></tr>
    <tr><td>Present (on time)</td><td>${slip.days_present}</td></tr>
    <tr><td>Late Arrivals</td><td>${slip.days_late}</td></tr>
    <tr><td>Left Early</td><td>${slip.days_left_early}</td></tr>
    ${slip.half_days > 0 ? `<tr><td>Half Days</td><td>${slip.half_days}</td></tr>` : ''}
    <tr><td>Absent${slip.half_days > 0 ? ' (a half day counts as 0.5)' : ''}</td><td>${slip.days_absent}</td></tr>
    ${slip.days_not_employed > 0 ? `<tr><td>Days before joining</td><td>${slip.days_not_employed}</td></tr>` : ''}
    ${(slip.paid_festival_days || 0) > 0 ? `<tr><td>Festivals / Holidays (paid)</td><td>${slip.paid_festival_days}</td></tr>` : ''}
    <tr><td>Paid Leaves Allowed</td><td>${slip.paid_leaves_allowed}</td></tr>
    <tr><td>Effective Absent (after paid leave)</td><td>${slip.effective_absent}</td></tr>
  </tbody>
</table>
<table>
  <thead><tr><th>Earnings / Deductions</th><th>Amount</th></tr></thead>
  <tbody>
    <tr><td>Gross Monthly Salary</td><td>${fmtINR(slip.gross_salary)}</td></tr>
    <tr><td>Per Day Rate</td><td>${fmtINR(perDay)}</td></tr>
    ${unpaid > 0 ? `<tr class="deduction-row"><td>Loss of Pay (${unpaid} days &times; ${fmtINR(perDay)})</td><td>&minus; ${fmtINR(slip.absent_deduction)}</td></tr>` : ''}
    ${slip.late_deduction_total > 0 ? `<tr class="deduction-row"><td>Late Arrival Deduction (${slip.days_late} days &times; ${fmtINR(slip.late_deduction_per_day)})</td><td>&minus; ${fmtINR(slip.late_deduction_total)}</td></tr>` : ''}
    ${(slip.advance_deduction || 0) > 0 ? `<tr class="deduction-row"><td>Advance Deduction</td><td>&minus; ${fmtINR(slip.advance_deduction)}</td></tr>` : ''}
    ${(slip.leave_payout_amt || 0) > 0 ? `<tr style="color:#389e0d"><td>Leave Encashment (${slip.leave_payout_days} day(s) &times; ${fmtINR(perDay)})</td><td>+ ${fmtINR(slip.leave_payout_amt)}</td></tr>` : ''}
    ${slip.allowance > 0 ? `<tr style="color:#389e0d"><td>Allowance</td><td>+ ${fmtINR(slip.allowance)}</td></tr>` : ''}
    ${slip.reimbursement > 0 ? `<tr style="color:#389e0d"><td>Reimbursement</td><td>+ ${fmtINR(slip.reimbursement)}</td></tr>` : ''}
    ${(slip.incentive_amount || 0) > 0 ? `<tr style="color:#389e0d"><td>Incentive${slip.incentive_note ? ` (${escapeHtml(slip.incentive_note)})` : ''}</td><td>+ ${fmtINR(slip.incentive_amount)}</td></tr>` : ''}
    <tr class="net-row"><td>Net Salary Payable</td><td>${fmtINR(slip.net_salary)}</td></tr>
  </tbody>
</table>
${slip.notes ? `<div class="notes-box"><b>Notes:</b> ${escapeHtml(slip.notes)}</div>` : ''}
<div class="footer">Generated by MedFellow CRM &bull; ${dayjs().format('DD/MM/YYYY HH:mm')} &bull; For official use only</div>
</body></html>`;
}

export function bulkSlipHTML(selectedSlips) {
  const bodies = selectedSlips.map((slip) => {
    const inner = generateSlipHTML(slip)
      .replace(/<!DOCTYPE html>[\s\S]*?<body[^>]*>/i, '')
      .replace(/<\/body>[\s\S]*$/i, '');
    return `<div class="slip-page">${inner}</div>`;
  });
  return `<!DOCTYPE html><html><head><meta charset="utf-8">
<title>Salary Slips — Bulk Download</title>
<style>
  body{font-family:Arial,sans-serif;margin:0;padding:0;color:#333}
  .slip-page{max-width:750px;margin:40px auto;padding:20px;page-break-after:always}
  .slip-page:last-child{page-break-after:auto}
  .header{display:flex;align-items:center;justify-content:space-between;border-bottom:3px solid #1890ff;padding-bottom:16px;margin-bottom:24px}
  .header-logo img{height:64px;width:auto;display:block}
  .header-right{text-align:right}
  .slip-title{font-size:18px;font-weight:700;color:#1890ff}
  .slip-sub{font-size:13px;color:#666;margin-top:4px}
  .info-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:24px;background:#f8faff;padding:16px;border-radius:8px}
  .info-item label{font-size:11px;color:#888;display:block;margin-bottom:2px}
  .info-item span{font-weight:600;font-size:14px}
  table{width:100%;border-collapse:collapse;margin-bottom:24px}
  th{background:#1890ff;color:white;padding:9px 12px;text-align:left;font-size:13px}
  td{padding:8px 12px;border-bottom:1px solid #f0f0f0;font-size:13px}
  tr:nth-child(even) td{background:#fafafa}
  .net-row td{background:#f6ffed !important;font-weight:700;font-size:15px;color:#389e0d;border-top:2px solid #b7eb8f}
  .deduction-row td{color:#cf1322}
  .notes-box{background:#fffbe6;border:1px solid #ffe58f;padding:12px 16px;border-radius:6px;font-size:13px;margin-bottom:20px}
  .footer{text-align:center;font-size:11px;color:#999;margin-top:32px;border-top:1px solid #f0f0f0;padding-top:12px}
  @media print{.slip-page{margin:0;padding:16px}}
</style></head><body>${bodies.join('\n')}</body></html>`;
}

// Month-wise payroll register (all listed employees) → CSV download.
export function downloadPayrollCSV(slips, monthTag) {
  const esc = (v) => {
    const s = v == null ? '' : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const num = (v) => (v == null || v === '' ? 0 : Number(v));
  const headers = [
    'Month', 'Employee', 'Email', 'Working Days', 'Present', 'Late', 'Left Early', 'Absent',
    'Paid Festival Days', 'Paid Leaves', 'Gross Salary', 'Incentive',
    'Absent Deduction', 'Late Deduction', 'Advance Deduction', 'Total Deduction',
    'Leave Encashment', 'Allowance', 'Reimbursement', 'Net Salary', 'Generated By',
  ];
  const rows = slips.map((s) => [
    dayjs((s.month || '2025-01') + '-01').format('MMMM YYYY'),
    s.user_name, s.user_email,
    num(s.working_days), num(s.days_present), num(s.days_late), num(s.days_left_early), num(s.days_absent),
    num(s.paid_festival_days), num(s.paid_leaves_allowed),
    num(s.gross_salary), num(s.incentive_amount),
    num(s.absent_deduction), num(s.late_deduction_total), num(s.advance_deduction), num(s.total_deduction),
    num(s.leave_payout_amt), num(s.allowance), num(s.reimbursement), num(s.net_salary),
    s.generated_by ? s.generated_by.split('@')[0] : '',
  ]);
  const sum = (k) => slips.reduce((t, s) => t + num(s[k]), 0);
  rows.push([
    'TOTAL', `${slips.length} employee${slips.length !== 1 ? 's' : ''}`, '', '', '', '', '', '',
    '', '', sum('gross_salary'), sum('incentive_amount'),
    sum('absent_deduction'), sum('late_deduction_total'), sum('advance_deduction'), sum('total_deduction'),
    sum('leave_payout_amt'), sum('allowance'), sum('reimbursement'), sum('net_salary'), '',
  ]);
  const csv = [headers, ...rows].map((r) => r.map(esc).join(',')).join('\n');
  const url = URL.createObjectURL(new Blob(['﻿' + csv], { type: 'text/csv;charset=utf-8;' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `salary_register_${monthTag}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

// Incentive slip(s) for printing / saving as PDF, laid out like the salary slip: one page per employee.
function generateIncentiveSlipHTML(items) {
  const logoUrl = window.location.origin + '/medfellow-logo.png';
  const page = (i) => {
    const monthLabel = dayjs(`${i.month}-01`).format('MMMM YYYY');
    return `<section class="page">
<div class="header">
  <div class="header-logo"><img src="${logoUrl}" alt="MedFellow Academy" /></div>
  <div class="header-right">
    <div class="slip-title">Incentive Slip</div>
    <div class="slip-sub">${monthLabel}</div>
  </div>
</div>
<div class="info-grid">
  <div class="info-item"><label>Employee Name</label><span>${escapeHtml(i.user_name)}</span></div>
  <div class="info-item"><label>Employee Email</label><span>${escapeHtml(i.user_email)}</span></div>
  <div class="info-item"><label>Month</label><span>${monthLabel}</span></div>
  <div class="info-item"><label>Generated On</label><span>${dayjs().format('DD/MM/YYYY')}</span></div>
</div>
<table>
  <thead><tr><th>Incentive Calculation</th><th>Amount</th></tr></thead>
  <tbody>
    <tr><td>Total Revenue</td><td>${fmtINR(i.revenue)}</td></tr>
    <tr><td>Incentive Percentage</td><td>${Number(i.percent)}%</td></tr>
    <tr><td>Working: ${fmtINR(i.revenue)} &times; ${Number(i.percent)}%</td><td>${fmtINR(i.amount)}</td></tr>
    <tr class="net-row"><td>Incentive Payable</td><td>${fmtINR(i.amount)}</td></tr>
  </tbody>
</table>
${i.note ? `<div class="notes-box"><b>Notes:</b> ${escapeHtml(i.note)}</div>` : ''}
<div class="footer">Generated by MedFellow CRM &bull; ${dayjs().format('DD/MM/YYYY HH:mm')} &bull; For official use only</div>
</section>`;
  };
  const title = items.length === 1 ? `Incentive Slip - ${escapeHtml(items[0].user_name)} - ${dayjs(`${items[0].month}-01`).format('MMMM YYYY')}` : 'Incentive Slips';
  return `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${title}</title>
<style>
  body{font-family:Arial,sans-serif;color:#333;margin:0}
  .page{max-width:750px;margin:40px auto;padding:20px}
  .header{display:flex;align-items:center;justify-content:space-between;border-bottom:3px solid #1890ff;padding-bottom:16px;margin-bottom:24px}
  .header-logo img{height:64px;width:auto;display:block}
  .header-right{text-align:right}
  .slip-title{font-size:18px;font-weight:700;color:#1890ff}
  .slip-sub{font-size:13px;color:#666;margin-top:4px}
  .info-grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:24px;background:#f8faff;padding:16px;border-radius:8px}
  .info-item label{font-size:11px;color:#888;display:block;margin-bottom:2px}
  .info-item span{font-weight:600;font-size:14px}
  table{width:100%;border-collapse:collapse;margin-bottom:24px}
  th{background:#1890ff;color:white;padding:9px 12px;text-align:left;font-size:13px}
  td{padding:8px 12px;border-bottom:1px solid #f0f0f0;font-size:13px}
  tr:nth-child(even) td{background:#fafafa}
  .net-row td{background:#f6ffed !important;font-weight:700;font-size:15px;color:#389e0d;border-top:2px solid #b7eb8f}
  .notes-box{background:#fffbe6;border:1px solid #ffe58f;padding:12px 16px;border-radius:6px;font-size:13px;margin-bottom:20px}
  .footer{text-align:center;font-size:11px;color:#999;margin-top:32px;border-top:1px solid #f0f0f0;padding-top:12px}
  @media print{.page{margin:0 auto;page-break-after:always}.page:last-child{page-break-after:auto}}
</style></head><body>${items.map(page).join('')}</body></html>`;
}

export function printIncentiveSlips(items) {
  if (!items.length) return;
  const w = window.open('', '_blank');
  if (!w) { message.error('Allow pop-ups for this site to download the slip.'); return; }
  w.document.write(generateIncentiveSlipHTML(items));
  w.document.close();
  setTimeout(() => w.print(), 500);
}
