import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Alert, Button, Card, Checkbox, Col, DatePicker, Input, InputNumber, message, Modal, Popconfirm, Row, Select, Space, Statistic, Steps,
  Table, Tag, Tooltip, Typography,
} from 'antd';
import dayjs from 'dayjs';
import { payrollAPI } from '../../api/api';
import { downloadPayrollCSV, fmtINR } from './slipDocs';

const { Text } = Typography;
const METHODS = ['Bank transfer', 'UPI', 'Cash', 'Cheque', 'Mixed'];
const errMsg = (e) => e?.response?.data?.detail || e.message;
const minus = (v) => (Number(v) > 0 ? <span style={{ color: '#cf1322' }}>− {fmtINR(v)}</span> : '—');
const plus = (v) => (Number(v) > 0 ? <span style={{ color: '#389e0d' }}>+ {fmtINR(v)}</span> : '—');
const days = (v) => (Number(v) > 0 ? Number(v) : '—');

function PersonModal({ row, month, onClose, onSaved }) {
  const [form, setForm] = useState({
    skip: row.skip, full_attendance: row.full_attendance, advance_deduction: row.advance_set ? row.advance_deduction : null,
    allowance: row.allowance || 0, reimbursement: row.reimbursement || 0, note: row.note || '',
  });
  const set = (k) => (v) => setForm(f => ({ ...f, [k]: v }));
  const save = useMutation({
    mutationFn: () => payrollAPI.runPerson(month, {
      ...form, allowance: form.allowance || 0, reimbursement: form.reimbursement || 0, user_email: row.user_email,
    }),
    onSuccess: (res) => { onSaved(res.data); onClose(); },
    onError: (e) => message.error(errMsg(e)),
  });
  const amount = (label, k, extra) => (
    <Col xs={24} sm={8}>
      <div style={{ fontSize: 12, color: '#595959', marginBottom: 4 }}>{label}</div>
      <InputNumber aria-label={label} min={0} style={{ width: '100%' }} value={form[k]} onChange={set(k)} disabled={form.skip} {...extra} />
    </Col>
  );
  return (
    <Modal open title={row.user_name} okText="Save" onCancel={onClose} onOk={() => save.mutate()} confirmLoading={save.isPending}>
      <Space direction="vertical" size={16} style={{ width: '100%' }}>
        <Checkbox checked={form.full_attendance} disabled={form.skip} onChange={e => set('full_attendance')(e.target.checked)}>
          Full attendance: does not check in, pay every day
        </Checkbox>
        <Checkbox checked={form.skip} onChange={e => set('skip')(e.target.checked)}>Leave out of this month's payroll</Checkbox>
        <Row gutter={[12, 12]}>
          {amount('Advance to take (₹)', 'advance_deduction', { max: row.advance_owed, placeholder: `Planned: ${row.advance_planned}` })}
          {amount('Allowance (₹)', 'allowance')}
          {amount('Reimbursement (₹)', 'reimbursement')}
        </Row>
        <Text type="secondary" style={{ fontSize: 12 }}>
          {row.advance_owed > 0 ? `${fmtINR(row.advance_owed)} of advances still to take back. Leave the box empty to follow the plan.` : 'No advance to take back.'}
          {' '}Incentives are paid separately and are not added here.
        </Text>
        <Input.TextArea aria-label="Note on the slip" rows={2} maxLength={300} placeholder="Note printed on the slip (optional)" value={form.note} onChange={e => set('note')(e.target.value)} />
      </Space>
    </Modal>
  );
}

export default function PayrollRun() {
  const queryClient = useQueryClient();
  const [month, setMonth] = useState(dayjs().startOf('month'));
  const [editing, setEditing] = useState(null);
  const [paying, setPaying] = useState(null);       // { paid_on, method } while the "paid" box is open
  const m = month.format('YYYY-MM');
  const { data, isLoading, isFetching, error, refetch } = useQuery({
    queryKey: ['payroll-run', m],
    queryFn: () => payrollAPI.run(m).then(r => r.data),
    retry: false,
  });
  const show = (d) => queryClient.setQueryData(['payroll-run', m], d);
  const act = useMutation({
    mutationFn: ({ action, body }) => payrollAPI.runAction(m, action, body),
    onSuccess: (res, { done }) => {
      message.success(done);
      show(res.data);
      setPaying(null);
      ['salary-slips', 'advances-all'].forEach(k => queryClient.invalidateQueries({ queryKey: [k] }));
    },
    onError: (e) => { message.error(errMsg(e), 6); refetch(); },
  });

  const status = data?.status;
  const open = status === 'open';
  const rows = data?.rows || [];
  const t = data?.totals || {};
  const stuck = rows.filter(r => r.stop?.length).length;
  const step = { open: stuck ? 0 : 1, locked: 2, paid: 3 }[status];

  const columns = [
    {
      title: 'Employee', dataIndex: 'user_name', width: 170, fixed: 'left',
      render: (v, r) => <span style={{ opacity: r.skip ? 0.55 : 1 }}>{v}{r.skip && <Tag style={{ marginLeft: 6 }}>left out</Tag>}{r.full_attendance && <Tag color="blue" style={{ marginLeft: 6 }}>full</Tag>}</span>,
    },
    ...(open ? [{
        title: 'To check', key: 'check', width: 250,
        render: (_, r) => <>{r.stop.map(x => <div key={x} style={{ color: '#cf1322' }}>{x}</div>)}{r.warn.map(x => <div key={x} style={{ color: '#ad4e00' }}>{x}</div>)}</>,
      }] : []),
    { title: 'Salary', dataIndex: 'gross_salary', width: 115, align: 'right', render: v => (Number(v) > 0 ? fmtINR(v) : <Text type="danger">not set</Text>) },
    {
      title: 'Absent', dataIndex: 'days_absent', width: 80, align: 'center',
      render: (v, r) => <Tooltip title={r.absent_dates?.length ? `Absent on ${r.absent_dates.map(d => dayjs(d).format('DD/MM')).join(', ')}` : undefined}><span>{days(v)}</span></Tooltip>,
    },
    { title: 'Half days', dataIndex: 'half_days', width: 80, align: 'center', render: days },
    { title: 'Paid leave', dataIndex: 'leaves_used', width: 80, align: 'center', render: days },
    { title: 'Loss of pay', key: 'lop', width: 95, align: 'center', render: (_, r) => days(Number(r.effective_absent) + Number(r.days_not_employed || 0)) },
    { title: 'Loss of pay ₹', dataIndex: 'absent_deduction', width: 125, align: 'right', render: minus },
    { title: 'Advance', dataIndex: 'advance_deduction', width: 120, align: 'right', render: minus },
    { title: 'Extra', key: 'extra', width: 115, align: 'right', render: (_, r) => plus(['allowance', 'reimbursement', 'leave_payout_amt', 'incentive_amount'].reduce((a, k) => a + Number(r[k] || 0), 0)) },
    { title: 'To pay', dataIndex: 'net_salary', width: 125, align: 'right', render: (v, r) => (r.skip ? '—' : <b>{fmtINR(v)}</b>) },
    ...(open ? [{ title: '', key: 'edit', width: 75, fixed: 'right', render: (_, r) => <Button size="small" onClick={() => setEditing(r)}>Edit</Button> }] : []),
  ];

  return (
    <div>
      <Card style={{ marginBottom: 16 }}>
        <Space wrap size={16} align="center">
          <DatePicker aria-label="Payroll month" picker="month" allowClear={false} value={month} onChange={v => v && setMonth(v.startOf('month'))} disabledDate={d => d && d > dayjs().endOf('month')} />
          {open && (
            <Popconfirm
              title={`Lock ${month.format('MMMM YYYY')}?`}
              description={`Makes ${t.people} salary slips, ${fmtINR(t.net_salary)} in total. Attendance for the month can't be changed after this.`}
              okText="Lock" disabled={!!data.blockers.length}
              onConfirm={() => act.mutate({ action: 'lock', body: { net_salary: t.net_salary }, done: 'Month locked. The slips are ready.' })}
            >
              <Button type="primary" disabled={!!data.blockers.length} loading={act.isPending}>Approve and lock</Button>
            </Popconfirm>
          )}
          {status === 'locked' && <>
            <Button type="primary" onClick={() => setPaying({ paid_on: dayjs(), method: 'Bank transfer' })}>Mark as paid</Button>
            <Popconfirm title="Reopen this month?" description="The slips are made again when you lock it." okText="Reopen" onConfirm={() => act.mutate({ action: 'reopen', done: 'Month reopened.' })}>
              <Button loading={act.isPending}>Reopen</Button>
            </Popconfirm>
          </>}
          {status === 'paid' && <>
            <Tag color="green">Paid on {dayjs(data.paid_on).format('DD/MM/YYYY')} · {data.paid_method}</Tag>
            <Popconfirm title="Undo the paid mark?" okText="Undo" onConfirm={() => act.mutate({ action: 'unpaid', done: 'Paid mark removed.' })}><Button>Undo</Button></Popconfirm>
          </>}
          {data && !open && rows.length > 0 && <Button onClick={() => downloadPayrollCSV(rows, m)}>Download CSV</Button>}
          {open && <Button onClick={() => refetch()} loading={isFetching && !isLoading}>Refresh</Button>}
        </Space>
        {step !== undefined && <Steps size="small" current={step} style={{ marginTop: 20 }} items={[{ title: 'Check' }, { title: 'Review' }, { title: 'Locked' }, { title: 'Paid' }]} />}
      </Card>

      {error && <Alert type="error" showIcon style={{ marginBottom: 16 }} message={errMsg(error)} />}
      {status === 'old' && <Alert type="info" showIcon style={{ marginBottom: 16 }} message="This month's slips were made one by one, before the monthly payroll. They are kept exactly as they were." />}
      {open && data.blockers.length > 0 && (
        <Alert type="warning" showIcon style={{ marginBottom: 16 }} message="Before you can lock this month"
          description={<ul style={{ margin: 0, paddingLeft: 18 }}>{data.blockers.map(b => <li key={b}>{b}</li>)}</ul>} />
      )}

      {data && (
        <Row gutter={[12, 12]} style={{ marginBottom: 16 }}>
          {[['People', t.people, false], ['Salaries', t.gross_salary, true], ['Loss of pay', t.absent_deduction, true], ['Advances taken', t.advance_deduction, true], ['To pay', t.net_salary, true]].map(([title, value, money]) => (
            <Col key={title} xs={12} md={8} xl={4}><Card size="small"><Statistic title={title} value={money ? fmtINR(value || 0) : value} valueStyle={{ fontSize: 18 }} /></Card></Col>
          ))}
        </Row>
      )}

      <Card size="small">
        <Table size="small" rowKey="user_email" loading={isLoading} dataSource={rows} columns={columns} pagination={false} scroll={{ x: open ? 1450 : 1100 }} />
        <Text type="secondary" style={{ display: 'block', marginTop: 12, fontSize: 12 }}>
          One paid leave a month, the rest is loss of pay. 4 hours or less is half a day. Late arrivals don't cut pay. Sundays and festivals are paid.
        </Text>
      </Card>

      {editing && <PersonModal key={editing.user_email} row={editing} month={m} onClose={() => setEditing(null)} onSaved={show} />}
      <Modal open={!!paying} title={`Mark ${month.format('MMMM YYYY')} as paid`} okText="Mark as paid" confirmLoading={act.isPending} onCancel={() => setPaying(null)}
        onOk={() => act.mutate({ action: 'paid', body: { paid_on: paying.paid_on.format('YYYY-MM-DD'), method: paying.method }, done: 'Marked as paid.' })}>
        {paying && (
          <Space wrap>
            <DatePicker aria-label="Paid on" allowClear={false} value={paying.paid_on} onChange={v => setPaying({ ...paying, paid_on: v })} disabledDate={d => d && d > dayjs().endOf('day')} />
            <Select aria-label="How it was paid" style={{ width: 170 }} value={paying.method} onChange={v => setPaying({ ...paying, method: v })} options={METHODS.map(x => ({ value: x, label: x }))} />
          </Space>
        )}
      </Modal>
    </div>
  );
}
