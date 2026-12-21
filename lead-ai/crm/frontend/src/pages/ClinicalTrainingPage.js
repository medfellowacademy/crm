import React, { useMemo, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  Table, Card, Row, Col, Input, Select, DatePicker, Tag, Button, Modal, Form, Space, Tabs, Statistic,
  Typography, Progress, Alert, Popconfirm, Segmented, message,
} from 'antd';
import { DownloadOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { clinicalAPI, hospitalsAPI } from '../api/api';
import { fmtBoth as fmt } from '../utils/finance';

const { Title, Text } = Typography;

const PAY = {
  paid: { label: 'Fully paid', color: 'green' },
  partial: { label: 'Balance due', color: 'gold' },
  overdue: { label: 'Overdue', color: 'red' },
  not_started: { label: 'Nothing received', color: 'default' },
};
const TRAINING_COLOR = {
  'Not scheduled': 'default', Upcoming: 'blue', Ongoing: 'processing', Completed: 'green',
  'On Hold': 'orange', Dropped: 'red',
};

const day = (d) => (d ? dayjs(d).format('DD/MM/YYYY') : '—');
// cards are narrow: lakh / crore keeps the figure on one line
const short = (n) => {
  const v = Number(n) || 0;
  if (v >= 1e7) return `₹${(v / 1e7).toFixed(2)} Cr`;
  if (v >= 1e5) return `₹${(v / 1e5).toFixed(2)} L`;
  return `₹${Math.round(v).toLocaleString('en-IN')}`;
};
const monthName = (m) => dayjs(`${m}-01`).format('MMM YYYY');

export const duration = (start, end) => {
  if (!start || !end) return '—';
  const days = dayjs(end).diff(dayjs(start), 'day') + 1;
  if (days < 14) return `${days} day${days === 1 ? '' : 's'}`;
  const weeks = Math.floor(days / 7);
  const rest = days % 7;
  return rest ? `${weeks} weeks ${rest} d` : `${weeks} weeks`;
};

// Every filter in one place: the figures, the tables and the option counts all use it.
const FILTERS = [
  { key: 'month', label: 'Enrolled month', of: (s) => (s.enroll_date || '').slice(0, 7), text: monthName },
  { key: 'country', label: 'Country', of: (s) => s.country },
  { key: 'course', label: 'Course', of: (s) => s.course },
  { key: 'hospital', label: 'Hospital', of: (s) => s.hospitalName },
  { key: 'training', label: 'Training status', of: (s) => s.training_status },
  { key: 'payment', label: 'Payment status', of: (s) => s.payment_status, text: (v) => PAY[v]?.label || v },
  { key: 'counselor', label: 'Counselor', of: (s) => s.counselor },
];
const valueOf = (f, s) => f.of(s) || 'Not set';

const passes = (s, picked, search, skip) => {
  if (search) {
    const q = search.trim().toLowerCase();
    if (![s.name, s.phone, s.email, s.lead_id].some((v) => String(v || '').toLowerCase().includes(q))) return false;
  }
  return FILTERS.every((f) => f.key === skip || !picked[f.key]?.length || picked[f.key].includes(valueOf(f, s)));
};

const totals = (rows) => rows.reduce((t, s) => ({
  students: t.students + 1,
  fee: t.fee + s.total,
  collected: t.collected + s.collected,
  balance: t.balance + s.balance,
  overdue: t.overdue + s.overdue,
  paid: t.paid + (s.payment_status === 'paid' ? 1 : 0),
  pending: t.pending + (s.balance > 0 ? 1 : 0),
  late: t.late + (s.overdue > 0 ? 1 : 0),
  scheduled: t.scheduled + (s.training_status !== 'Not scheduled' ? 1 : 0),
}), { students: 0, fee: 0, collected: 0, balance: 0, overdue: 0, paid: 0, pending: 0, late: 0, scheduled: 0 });

const groupBy = (rows, key) => rows.reduce((m, s) => {
  const k = key(s);
  if (!m.has(k)) m.set(k, []);
  m.get(k).push(s);
  return m;
}, new Map());

const downloadCsv = (rows) => {
  const head = ['Name', 'Phone', 'Email', 'Country', 'Course', 'Counselor', 'Enrolled', 'Total fee', 'Received', 'Balance',
    'Overdue', 'Payment status', 'Training status', 'Training start', 'Training end', 'Duration', 'Hospital', 'Department'];
  const lines = rows.map((s) => [s.name, s.phone, s.email, s.country, s.course, s.counselor, day(s.enroll_date), s.total,
    s.collected, s.balance, s.overdue, PAY[s.payment_status]?.label, s.training_status, day(s.training?.start_date),
    day(s.training?.end_date), duration(s.training?.start_date, s.training?.end_date), s.hospitalName || '',
    s.training?.department || '']);
  // a leading = + - @ would be run as a formula by spreadsheet apps
  const cell = (v) => `"${String(v ?? '').replace(/^([=+\-@])/, "'$1").replace(/"/g, '""')}"`;
  const url = URL.createObjectURL(new Blob([`﻿${[head, ...lines].map((r) => r.map(cell).join(',')).join('\n')}`], { type: 'text/csv;charset=utf-8' }));
  const a = document.createElement('a');
  a.href = url;
  a.download = `clinical-training-${dayjs().format('YYYY-MM-DD')}.csv`;
  a.click();
  URL.revokeObjectURL(url);
};

function TrainingModal({ student, hospitals, onClose }) {
  const qc = useQueryClient();
  const [form] = Form.useForm();
  const [newHospital, setNewHospital] = useState(null);
  const t = student.training;

  const done = (text) => {
    message.success(text);
    qc.invalidateQueries({ queryKey: ['clinical-training'] });
    onClose();
  };
  const fail = (e) => message.error(typeof e.response?.data?.detail === 'string' ? e.response.data.detail : 'Could not save');
  const save = useMutation({
    mutationFn: (v) => clinicalAPI.save(student.lead_id, {
      ...v,
      id: t?.id,
      start_date: v.start_date.format('YYYY-MM-DD'),
      end_date: v.end_date ? v.end_date.format('YYYY-MM-DD') : null,
    }),
    onSuccess: () => done('Training saved'),
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: () => clinicalAPI.remove(student.lead_id, t.id),
    onSuccess: () => done('Training removed'),
    onError: fail,
  });
  const addHospital = useMutation({
    mutationFn: () => hospitalsAPI.create({ name: newHospital.name.trim(), country: newHospital.country.trim() }),
    onSuccess: (res) => {
      form.setFieldsValue({ hospital_id: res.data.id });
      setNewHospital(null);
      qc.invalidateQueries({ queryKey: ['clinical-training'] });
    },
    onError: fail,
  });

  const setWeeks = (weeks) => {
    const start = form.getFieldValue('start_date');
    if (start && weeks) form.setFieldsValue({ end_date: start.add(weeks * 7 - 1, 'day') });
  };

  return (
    <Modal open title={`Clinical training: ${student.name}`} onCancel={onClose} okText="Save"
      onOk={() => form.submit()} confirmLoading={save.isPending}>
      <Form form={form} layout="vertical" onFinish={save.mutate}
        initialValues={{
          hospital_id: t?.hospital_id ?? undefined,
          department: t?.department,
          supervisor: t?.supervisor,
          start_date: t?.start_date ? dayjs(t.start_date) : null,
          end_date: t?.end_date ? dayjs(t.end_date) : null,
          status: ['Completed', 'On Hold', 'Dropped'].includes(t?.status) ? t.status : 'Ongoing',
          notes: t?.notes,
        }}>
        <Form.Item label="Hospital" name="hospital_id">
          <Select allowClear showSearch optionFilterProp="label" placeholder="Not decided yet"
            options={hospitals.map((h) => ({ value: h.id, label: [h.name, h.city, h.country].filter(Boolean).join(', ') }))} />
        </Form.Item>
        {newHospital ? (
          <Space.Compact block style={{ marginBottom: 16 }}>
            <Input placeholder="Hospital name" value={newHospital.name} onChange={(e) => setNewHospital({ ...newHospital, name: e.target.value })} />
            <Input placeholder="Country" value={newHospital.country} onChange={(e) => setNewHospital({ ...newHospital, country: e.target.value })} />
            <Button type="primary" loading={addHospital.isPending} disabled={!newHospital.name.trim() || !newHospital.country.trim()}
              onClick={() => addHospital.mutate()}>Add</Button>
          </Space.Compact>
        ) : (
          <Button type="link" size="small" icon={<PlusOutlined />} style={{ padding: 0, marginTop: -12, marginBottom: 12 }}
            onClick={() => setNewHospital({ name: '', country: '' })}>New hospital</Button>
        )}
        <Row gutter={12}>
          <Col span={12}>
            <Form.Item label="Coming on (start date)" name="start_date" rules={[{ required: true, message: 'Pick the start date' }]}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
          </Col>
          <Col span={12}>
            <Form.Item label="End date" name="end_date"><DatePicker style={{ width: '100%' }} /></Form.Item>
          </Col>
        </Row>
        <Form.Item label="Or set the duration">
          <Select placeholder="Weeks from the start date" onChange={setWeeks} allowClear
            options={[1, 2, 4, 6, 8, 12, 24].map((w) => ({ value: w, label: `${w} week${w > 1 ? 's' : ''}` }))} />
        </Form.Item>
        <Row gutter={12}>
          <Col span={12}><Form.Item label="Department" name="department"><Input /></Form.Item></Col>
          <Col span={12}><Form.Item label="Supervisor" name="supervisor"><Input /></Form.Item></Col>
        </Row>
        <Form.Item label="Status" name="status">
          <Select options={[{ value: 'Ongoing', label: 'Automatic (from the dates)' },
            { value: 'Completed', label: 'Completed' }, { value: 'On Hold', label: 'On Hold' }, { value: 'Dropped', label: 'Dropped' }]} />
        </Form.Item>
        <Form.Item label="Notes (visa, travel, stay…)" name="notes"><Input.TextArea rows={2} /></Form.Item>
      </Form>
      {t && (
        <Popconfirm title="Remove this training record?" onConfirm={() => remove.mutate()}>
          <Button danger size="small" loading={remove.isPending}>Remove training</Button>
        </Popconfirm>
      )}
    </Modal>
  );
}

const Schedule = ({ s }) => (
  <Row gutter={24}>
    <Col xs={24} xl={14}>
      <Table size="small" pagination={false} rowKey={(r) => `${r.label}-${r.date}-${r.amount}`} dataSource={s.schedule}
        scroll={{ x: 'max-content' }}
        locale={{ emptyText: 'No instalments' }}
        columns={[
          { title: 'Instalment', dataIndex: 'label' },
          { title: 'Due', dataIndex: 'date', render: day },
          { title: 'Amount', dataIndex: 'amount', align: 'right', render: fmt },
          { title: 'Status', dataIndex: 'status', render: (v) => <Tag color={v === 'paid' ? 'green' : v === 'overdue' ? 'red' : v === 'cancelled' ? 'default' : 'blue'}>{v}</Tag> },
          { title: 'Paid on', dataIndex: 'paid_date', render: day },
        ]} />
    </Col>
    <Col xs={24} xl={10}>
      <p><Text type="secondary">Email:</Text> {s.email || '—'}</p>
      <p><Text type="secondary">Supervisor:</Text> {s.training?.supervisor || '—'}</p>
      <p><Text type="secondary">Department:</Text> {s.training?.department || '—'}</p>
      <p style={{ whiteSpace: 'pre-wrap' }}><Text type="secondary">Notes:</Text> {s.training?.notes || '—'}</p>
    </Col>
  </Row>
);

export default function ClinicalTrainingPage() {
  const [picked, setPicked] = useState({});
  const [search, setSearch] = useState('');
  const [tab, setTab] = useState('students');
  const [arrivalView, setArrivalView] = useState('Upcoming');
  const [editing, setEditing] = useState(null);

  const { data, isLoading, isError, refetch } = useQuery({
    queryKey: ['clinical-training'],
    queryFn: async () => (await clinicalAPI.list()).data,
  });

  const students = useMemo(() => {
    const names = new Map((data?.hospitals || []).map((h) => [h.id, h.name]));
    return (data?.students || []).map((s) => ({ ...s, hospitalName: names.get(s.training?.hospital_id) || '' }));
  }, [data]);

  const rows = useMemo(() => students.filter((s) => passes(s, picked, search)), [students, picked, search]);
  const sum = useMemo(() => totals(rows), [rows]);
  const today = dayjs(data?.today);
  const arriving = rows.filter((s) => s.training_status === 'Upcoming' && dayjs(s.training.start_date).diff(today, 'day') <= 30).length;
  const ongoing = rows.filter((s) => s.training_status === 'Ongoing').length;

  // each list counts under all the OTHER filters, so it only offers choices that return something
  const options = (f) => {
    const counts = new Map();
    students.filter((s) => passes(s, picked, search, f.key)).forEach((s) => counts.set(valueOf(f, s), (counts.get(valueOf(f, s)) || 0) + 1));
    (picked[f.key] || []).forEach((v) => counts.has(v) || counts.set(v, 0));
    return [...counts.entries()]
      .sort((a, b) => (f.key === 'month' ? b[0].localeCompare(a[0]) : String(a[0]).localeCompare(String(b[0]))))
      .map(([v, n]) => ({ value: v, label: `${v !== 'Not set' && f.text ? f.text(v) : v} (${n})` }));
  };

  const months = useMemo(() => [...groupBy(rows, (s) => (s.enroll_date || '').slice(0, 7) || 'Not set')]
    .map(([month, list]) => ({ key: month, ...totals(list) }))
    .sort((a, b) => b.key.localeCompare(a.key)), [rows]);
  const countries = useMemo(() => [...groupBy(rows, (s) => s.country || 'Not set')]
    .map(([country, list]) => ({ key: country, ...totals(list) }))
    .sort((a, b) => b.students - a.students), [rows]);
  const biggestMonth = Math.max(1, ...months.map((m) => m.students));

  const arrivals = useMemo(() => [...groupBy(
    rows.filter((s) => (arrivalView === 'All' ? s.training?.start_date : s.training_status === arrivalView)),
    (s) => s.training.start_date.slice(0, 7),
  )].sort((a, b) => a[0].localeCompare(b[0])), [rows, arrivalView]);

  const showOnly = (key, value) => { setPicked({ ...picked, [key]: [value] }); setTab('students'); };

  const studentColumns = [
    { title: 'Doctor', key: 'name', fixed: 'left', width: 190, sorter: (a, b) => String(a.name).localeCompare(String(b.name)),
      render: (_, s) => (
        <>
          <Link to={`/leads/${s.lead_id}`}>{s.name}</Link>
          {s.course_count > 1 && <Tag color="purple" style={{ marginLeft: 4 }}>{s.course_count} courses</Tag>}
          <div><Text type="secondary" style={{ fontSize: 12 }}>{s.phone}</Text></div>
        </>
      ) },
    { title: 'Country', dataIndex: 'country', width: 110 },
    { title: 'Course', dataIndex: 'course', width: 180 },
    { title: 'Enrolled', dataIndex: 'enroll_date', width: 105, render: day, defaultSortOrder: 'descend',
      sorter: (a, b) => String(a.enroll_date || '').localeCompare(String(b.enroll_date || '')) },
    { title: 'Payment', key: 'pay', width: 190, sorter: (a, b) => a.balance - b.balance,
      render: (_, s) => (
        <>
          <Tag color={PAY[s.payment_status]?.color}>{PAY[s.payment_status]?.label}</Tag>
          <div style={{ fontSize: 12 }}>{fmt(s.collected)} of {fmt(s.total)}</div>
          {s.balance > 0 && <div style={{ fontSize: 12, color: s.overdue > 0 ? '#cf1322' : '#d48806' }}>Balance {fmt(s.balance)}</div>}
        </>
      ) },
    { title: 'Next due', key: 'next', width: 120,
      render: (_, s) => (s.next_due ? <><div>{day(s.next_due.date)}</div><Text type="secondary" style={{ fontSize: 12 }}>{fmt(s.next_due.amount)}</Text></> : '—') },
    { title: 'Coming on', key: 'start', width: 110, render: (_, s) => day(s.training?.start_date),
      sorter: (a, b) => String(a.training?.start_date || '9').localeCompare(String(b.training?.start_date || '9')) },
    { title: 'Duration', key: 'duration', width: 120, render: (_, s) => (
      <>{duration(s.training?.start_date, s.training?.end_date)}
        {s.training?.end_date && <div><Text type="secondary" style={{ fontSize: 12 }}>to {day(s.training.end_date)}</Text></div>}</>) },
    { title: 'Hospital', key: 'hospital', width: 160, render: (_, s) => s.hospitalName || '—' },
    { title: 'Training', dataIndex: 'training_status', width: 120, render: (v) => <Tag color={TRAINING_COLOR[v]}>{v}</Tag> },
    { title: 'Counselor', dataIndex: 'counselor', width: 130 },
    { title: '', key: 'act', fixed: 'right', width: 90,
      render: (_, s) => <Button size="small" icon={<EditOutlined />} onClick={() => setEditing(s)}>{s.training ? 'Edit' : 'Set'}</Button> },
  ];

  const summaryColumns = (first) => [
    first,
    { title: 'Students', dataIndex: 'students', align: 'right' },
    { title: 'Fully paid', dataIndex: 'paid', align: 'right' },
    { title: 'With balance', dataIndex: 'pending', align: 'right' },
    { title: 'Overdue', dataIndex: 'late', align: 'right' },
    { title: 'Training scheduled', dataIndex: 'scheduled', align: 'right' },
    { title: 'Total fee', dataIndex: 'fee', align: 'right', render: fmt },
    { title: 'Received', dataIndex: 'collected', align: 'right', render: fmt },
    { title: 'Balance', dataIndex: 'balance', align: 'right', render: fmt },
  ];

  if (isError) {
    return <div style={{ padding: 24 }}><Alert type="error" showIcon message="Could not load clinical training"
      action={<Button onClick={() => refetch()}>Retry</Button>} /></div>;
  }

  const cards = [
    { title: 'Enrolled', value: sum.students },
    { title: 'Fully paid', value: sum.paid },
    { title: 'With balance', value: sum.pending, sub: short(sum.balance) },
    { title: 'Overdue', value: sum.late, sub: short(sum.overdue), color: sum.late ? '#cf1322' : undefined },
    { title: 'Received', value: short(sum.collected), sub: `of ${short(sum.fee)}` },
    { title: 'Training not set', value: sum.students - sum.scheduled },
    { title: 'Coming in 30 days', value: arriving },
    { title: 'In training now', value: ongoing },
  ];

  return (
    <div style={{ padding: 24 }}>
      <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
        <Title level={3} style={{ margin: 0 }}>Clinical Training</Title>
        <Button icon={<DownloadOutlined />} disabled={!rows.length} onClick={() => downloadCsv(rows)}>Export ({rows.length})</Button>
      </Space>

      <Card size="small" style={{ marginTop: 16 }}>
        <Row gutter={[8, 8]}>
          <Col xs={24} md={8}>
            <Input.Search allowClear placeholder="Search name / phone / email" value={search} onChange={(e) => setSearch(e.target.value)} />
          </Col>
          {FILTERS.map((f) => (
            <Col xs={12} md={8} xxl={6} key={f.key}>
              <Select mode="multiple" allowClear showSearch optionFilterProp="label" maxTagCount="responsive" style={{ width: '100%' }}
                placeholder={f.label} value={picked[f.key] || []} options={options(f)}
                onChange={(v) => setPicked({ ...picked, [f.key]: v })} />
            </Col>
          ))}
          <Col><Button onClick={() => { setPicked({}); setSearch(''); }}>Clear filters</Button></Col>
        </Row>
      </Card>

      <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
        {cards.map((c) => (
          <Col xs={12} sm={8} md={6} xxl={3} key={c.title}>
            <Card size="small" loading={isLoading} style={{ height: '100%' }}>
              <Statistic title={c.title} value={c.value} valueStyle={{ fontSize: 20, color: c.color }} />
              {c.sub && <Text type="secondary" style={{ fontSize: 12 }}>{c.sub}</Text>}
            </Card>
          </Col>
        ))}
      </Row>

      <Card style={{ marginTop: 12 }}>
        <Tabs activeKey={tab} onChange={setTab} items={[
          { key: 'students', label: `Students (${rows.length})`, children: (
            <Table rowKey="lead_id" size="small" loading={isLoading} dataSource={rows} columns={studentColumns}
              scroll={{ x: 1600 }} pagination={{ defaultPageSize: 25, showSizeChanger: true }}
              expandable={{ expandedRowRender: (s) => <Schedule s={s} /> }} />
          ) },
          { key: 'months', label: 'Month-wise enrollments', children: (
            <Table size="small" loading={isLoading} dataSource={months} pagination={false} scroll={{ x: 900 }}
              columns={[
                ...summaryColumns({ title: 'Enrolled month', dataIndex: 'key', width: 260, render: (m, r) => (
                  <>
                    <Button type="link" style={{ padding: 0 }} onClick={() => showOnly('month', m)}>{m === 'Not set' ? m : monthName(m)}</Button>
                    <Progress percent={(r.students / biggestMonth) * 100} showInfo={false} size="small" />
                  </>) }),
              ]} />
          ) },
          { key: 'arrivals', label: 'Training calendar', children: (
            <>
              <Segmented value={arrivalView} onChange={setArrivalView} style={{ marginBottom: 12 }}
                options={['Upcoming', 'Ongoing', 'Completed', 'All']} />
              {!arrivals.length && <Alert type="info" showIcon message="No training dates here yet. Use Set on the Students tab to add them." />}
              {arrivals.map(([m, list]) => (
                <Card key={m} size="small" title={`${monthName(m)} — ${list.length} doctor${list.length > 1 ? 's' : ''}`} style={{ marginBottom: 12 }}>
                  <Table rowKey="lead_id" size="small" pagination={false} scroll={{ x: 900 }}
                    dataSource={[...list].sort((a, b) => a.training.start_date.localeCompare(b.training.start_date))}
                    columns={studentColumns.filter((c) => ['name', 'start', 'duration', 'hospital', 'pay', 'act'].includes(c.key) || ['country', 'course'].includes(c.dataIndex))
                      .map((c) => ({ ...c, fixed: undefined, sorter: undefined }))} />
                </Card>
              ))}
            </>
          ) },
          { key: 'countries', label: 'By country', children: (
            <Table size="small" loading={isLoading} dataSource={countries} pagination={false} scroll={{ x: 900 }}
              columns={summaryColumns({ title: 'Country', dataIndex: 'key', render: (v) => (
                <Button type="link" style={{ padding: 0 }} onClick={() => showOnly('country', v)}>{v}</Button>) })} />
          ) },
        ]} />
      </Card>

      {editing && <TrainingModal student={editing} hospitals={data?.hospitals || []} onClose={() => setEditing(null)} />}
    </div>
  );
}
