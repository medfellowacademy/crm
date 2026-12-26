import React, { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  Drawer, Form, Input, InputNumber, Select, AutoComplete, DatePicker, Segmented, Checkbox, Progress, Button, Space, Alert,
  Card, Row, Col, Tag, Typography, Popconfirm, Divider, message,
} from 'antd';
import { MailOutlined, PlusOutlined, DeleteOutlined, ArrowRightOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { clinicalAPI, hospitalsAPI } from '../../api/api';
import { fmtBoth as fmt } from '../../utils/finance';
import { CHECKS, PAY, TRAINING_COLOR, day, duration, monthsAndDays, endAfterMonths } from './shared';

const { Text } = Typography;
const MONTHS = [1, 2, 3, 4, 6, 12];
const MANUAL = ['Completed', 'On Hold', 'Dropped'];

const errorText = (e) => (typeof e.response?.data?.detail === 'string' ? e.response.data.detail : 'Could not save');

const initialValues = (t) => ({
  hospital_id: t?.hospital_id ?? undefined,
  branch_label: t?.branch_label || undefined,
  department: t?.department,
  supervisor: t?.supervisor,
  start_date: t?.start_date ? dayjs(t.start_date) : null,
  end_date: t?.end_date ? dayjs(t.end_date) : null,
  status: MANUAL.includes(t?.status) ? t.status : 'Ongoing',
  required_hours: Number(t?.required_hours) || undefined,
  sessions: (t?.sessions || []).map((s) => ({ date: s.date ? dayjs(s.date) : null, hours: s.hours, note: s.note })),
  notes: t?.notes,
  checks: CHECKS.filter(([k]) => t?.checklist?.[k]).map(([k]) => k),
});

function Money({ s }) {
  const percent = s.total > 0 ? Math.min(100, Math.round((s.collected / s.total) * 100)) : 0;
  return (
    <Card size="small" style={{ marginBottom: 16 }}>
      <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
        <Text strong>{fmt(s.collected)} received of {fmt(s.total)}</Text>
        <Tag color={PAY[s.payment_status]?.color}>{PAY[s.payment_status]?.label}</Tag>
      </Space>
      <Progress percent={percent} status={s.overdue > 0 ? 'exception' : undefined} />
      <Text type="secondary" style={{ fontSize: 12 }}>
        {s.balance > 0 ? `Balance ${fmt(s.balance)}` : 'Nothing left to collect'}
        {s.overdue > 0 ? ` · overdue ${fmt(s.overdue)}` : ''}
        {s.next_due ? ` · next due ${day(s.next_due.date)} (${fmt(s.next_due.amount)})` : ''}
      </Text>
    </Card>
  );
}

/** Everything about one doctor's clinical training. `everyone` is used to show who else is there on those dates. */
export default function TrainingDrawer({ student, record, hospitals, everyone, hasNext, onClose, onSaved, onAddAnother, onEditRecord }) {
  const qc = useQueryClient();
  const [form] = Form.useForm();
  const [newHospital, setNewHospital] = useState(null);
  const [logChanged, setLogChanged] = useState(false);
  const [then, setThen] = useState(null);                 // null | 'letter' | 'next'

  const hospitalId = Form.useWatch('hospital_id', form);
  const start = Form.useWatch('start_date', form);
  const end = Form.useWatch('end_date', form);
  const sessions = Form.useWatch('sessions', form);
  const checks = Form.useWatch('checks', form) || [];
  const required = Form.useWatch('required_hours', form);

  const hospital = hospitals.find((h) => h.id === hospitalId);
  const branches = (hospital?.locations || []).filter((l) => l.label);
  const departments = [...new Set((hospital?.locations || []).flatMap((l) => l.departments || []))];
  const logged = (sessions || []).reduce((n, x) => n + (Number(x?.hours) || 0), 0);
  const shownHours = (sessions || []).length ? logged : Number(record?.completed_hours) || 0;
  const length = start && end && !end.isBefore(start, 'day') ? monthsAndDays(start, end) : null;
  const wholeMonths = length && !length.days ? length.months : null;

  const alongside = !hospitalId || !start ? [] : everyone.filter((s) => {
    const t = s.training;
    if (s.lead_id === student.lead_id || !t || t.hospital_id !== hospitalId || !t.start_date || t.status === 'Dropped') return false;
    const mine = [start.format('YYYY-MM-DD'), (end || start).format('YYYY-MM-DD')];
    return t.start_date <= mine[1] && (t.end_date || t.start_date) >= mine[0];
  });

  const save = useMutation({
    mutationFn: async ({ checks: done, sessions: log, ...v }) => {
      const body = {
        ...v,
        id: record?.id,
        branch_label: v.branch_label || null,
        required_hours: v.required_hours || 0,
        start_date: v.start_date.format('YYYY-MM-DD'),
        end_date: v.end_date ? v.end_date.format('YYYY-MM-DD') : null,
        checklist: Object.fromEntries(CHECKS.map(([k]) => [k, (done || []).includes(k)])),
      };
      // the hours log is sent only when edited, so hours typed on the Hospitals page are not wiped
      if (logChanged) {
        body.sessions = (log || []).filter((x) => x?.hours).map((x) => ({
          date: x.date ? x.date.format('YYYY-MM-DD') : null, hours: x.hours, note: x.note || null,
        }));
      }
      const res = await clinicalAPI.save(student.lead_id, body);
      return { ...body, ...res.data };
    },
    onSuccess: (saved) => {
      message.success('Training saved');
      qc.invalidateQueries({ queryKey: ['clinical-training'] });
      onSaved(saved, then);
    },
    onError: (e) => message.error(errorText(e)),
  });
  const remove = useMutation({
    mutationFn: () => clinicalAPI.remove(student.lead_id, record.id),
    onSuccess: () => {
      message.success('Training removed');
      qc.invalidateQueries({ queryKey: ['clinical-training'] });
      onClose();
    },
    onError: (e) => message.error(errorText(e)),
  });
  const addHospital = useMutation({
    mutationFn: () => hospitalsAPI.create({ name: newHospital.name.trim(), country: newHospital.country.trim() }),
    onSuccess: (res) => {
      form.setFieldsValue({ hospital_id: res.data.id, branch_label: undefined });
      setNewHospital(null);
      qc.invalidateQueries({ queryKey: ['clinical-training'] });
    },
    onError: (e) => message.error(errorText(e)),
  });

  const submit = (next) => { setThen(next); form.submit(); };
  const setMonths = (n) => { if (start) form.setFieldsValue({ end_date: endAfterMonths(start, n) }); };
  const history = (student.history || []).filter((r) => r.id !== record?.id);
  const hospitalName = (id) => hospitals.find((h) => h.id === id)?.name || 'Hospital not set';

  return (
    <Drawer open width={Math.min(760, window.innerWidth)} onClose={onClose}
      title={(
        <div>
          <Link to={`/leads/${student.lead_id}`}>{student.name}</Link>
          <div style={{ fontSize: 12, fontWeight: 400 }}>
            <Text type="secondary">{[student.course, student.country, student.phone, `enrolled ${day(student.enroll_date)}`].filter(Boolean).join(' · ')}</Text>
          </div>
        </div>
      )}
      footer={(
        <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
          {record ? (
            <Popconfirm title="Remove this training record?" onConfirm={() => remove.mutate()}>
              <Button danger type="text" icon={<DeleteOutlined />} loading={remove.isPending}>Remove</Button>
            </Popconfirm>
          ) : <span />}
          <Space wrap>
            <Button icon={<MailOutlined />} disabled={!student.email} loading={save.isPending && then === 'letter'}
              onClick={() => submit('letter')}>Save &amp; write joining letter</Button>
            <Button icon={<ArrowRightOutlined />} disabled={!hasNext} loading={save.isPending && then === 'next'}
              onClick={() => submit('next')}>Save &amp; next unset</Button>
            <Button type="primary" loading={save.isPending && !then} onClick={() => submit(null)}>Save</Button>
          </Space>
        </Space>
      )}>
      <Money s={student} />
      {student.balance > 0 && start && start.diff(dayjs(), 'day') <= 30 && (!end || !end.isBefore(dayjs(), 'day')) && (
        <Alert type={student.overdue > 0 ? 'error' : 'warning'} showIcon style={{ marginBottom: 16 }}
          message={`Collect ${fmt(student.balance)} before the training starts`} />
      )}

      <Form form={form} layout="vertical" onFinish={save.mutate} initialValues={initialValues(record)}
        onValuesChange={(changed) => { if ('sessions' in changed) setLogChanged(true); }}>
        <Divider orientation="left" orientationMargin={0}>Dates</Divider>
        <Row gutter={12}>
          <Col xs={24} sm={12}>
            <Form.Item label="Coming on (start date)" name="start_date" rules={[{ required: true, message: 'Pick the start date' }]}>
              <DatePicker style={{ width: '100%' }} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}><Form.Item label="End date" name="end_date"><DatePicker style={{ width: '100%' }} /></Form.Item></Col>
        </Row>
        <Space wrap style={{ marginBottom: 16 }}>
          <Text type="secondary">Duration</Text>
          <Segmented disabled={!start} value={wholeMonths} onChange={setMonths}
            options={MONTHS.map((n) => ({ value: n, label: `${n} month${n > 1 ? 's' : ''}` }))} />
          {start && end && <Tag color="blue">{duration(start, end)} · {start.format('ddd DD MMM')} → {end.format('ddd DD MMM YYYY')}</Tag>}
        </Space>

        <Divider orientation="left" orientationMargin={0}>Hospital</Divider>
        <Row gutter={12}>
          <Col xs={24} sm={14}>
            <Form.Item label="Hospital" name="hospital_id" style={{ marginBottom: 8 }}>
              <Select allowClear showSearch optionFilterProp="label" placeholder="Not decided yet"
                onChange={() => form.setFieldsValue({ branch_label: undefined })}
                options={hospitals.map((h) => ({ value: h.id, label: [h.name, h.city, h.country].filter(Boolean).join(', ') }))} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={10}>
            <Form.Item label="Branch / location" name="branch_label" style={{ marginBottom: 8 }}>
              <Select allowClear placeholder={branches.length ? 'Choose' : 'No branches listed'} disabled={!branches.length}
                options={branches.map((l) => ({ value: l.label, label: [l.label, l.city].filter(Boolean).join(', ') }))} />
            </Form.Item>
          </Col>
        </Row>
        {newHospital ? (
          <Space.Compact block style={{ marginBottom: 12 }}>
            <Input placeholder="Hospital name" value={newHospital.name} onChange={(e) => setNewHospital({ ...newHospital, name: e.target.value })} />
            <Input placeholder="Country" value={newHospital.country} onChange={(e) => setNewHospital({ ...newHospital, country: e.target.value })} />
            <Button type="primary" loading={addHospital.isPending} disabled={!newHospital.name.trim() || !newHospital.country.trim()}
              onClick={() => addHospital.mutate()}>Add</Button>
          </Space.Compact>
        ) : (
          <Button type="link" size="small" icon={<PlusOutlined />} style={{ padding: 0, marginBottom: 12 }}
            onClick={() => setNewHospital({ name: '', country: '' })}>New hospital</Button>
        )}
        {hospital && (
          <Card size="small" style={{ marginBottom: 16 }}>
            <div>
              <Text type="secondary">Hospital contact: </Text>
              {[hospital.contact_person, hospital.contact_phone, hospital.contact_email].filter(Boolean).join(' · ') || 'none saved (add it on the Hospitals page)'}
            </div>
            {start && (
              <div>
                <Text type="secondary">Also there on these dates: </Text>
                {alongside.length ? `${alongside.length} (${alongside.slice(0, 5).map((s) => s.name).join(', ')}${alongside.length > 5 ? '…' : ''})` : 'nobody else'}
              </div>
            )}
          </Card>
        )}
        <Row gutter={12}>
          <Col xs={24} sm={12}>
            <Form.Item label="Department" name="department">
              <AutoComplete options={departments.map((d) => ({ value: d }))} filterOption={(q, o) => o.value.toLowerCase().includes(q.toLowerCase())} />
            </Form.Item>
          </Col>
          <Col xs={24} sm={12}><Form.Item label="Supervisor" name="supervisor"><Input /></Form.Item></Col>
        </Row>

        <Divider orientation="left" orientationMargin={0}>Ready to join? {checks.length}/{CHECKS.length}</Divider>
        <Progress percent={(checks.length / CHECKS.length) * 100} showInfo={false} style={{ marginBottom: 8 }} />
        <Form.Item name="checks">
          <Checkbox.Group options={CHECKS.map(([value, label]) => ({ value, label }))} />
        </Form.Item>

        <Divider orientation="left" orientationMargin={0}>Attendance hours</Divider>
        <Row gutter={12} align="middle">
          <Col xs={24} sm={8}><Form.Item label="Hours required" name="required_hours"><InputNumber min={0} style={{ width: '100%' }} /></Form.Item></Col>
          <Col xs={24} sm={16}>
            <Text>{shownHours} hours completed{required ? ` of ${required}` : ''}</Text>
            {!!required && <Progress percent={Math.min(100, Math.round((shownHours / required) * 100))} />}
          </Col>
        </Row>
        <Form.List name="sessions">
          {(fields, { add, remove: drop }) => (
            <>
              {fields.map(({ key, name }) => (
                <Space key={key} align="start" wrap>
                  <Form.Item name={[name, 'date']}><DatePicker placeholder="Date" /></Form.Item>
                  <Form.Item name={[name, 'hours']}><InputNumber min={0} max={24} placeholder="Hours" /></Form.Item>
                  <Form.Item name={[name, 'note']}><Input placeholder="What was done" style={{ width: 280 }} /></Form.Item>
                  <Button type="text" danger icon={<DeleteOutlined />} aria-label="Remove day" onClick={() => drop(name)} />
                </Space>
              ))}
              <Button size="small" icon={<PlusOutlined />} onClick={() => add({ date: dayjs(), hours: 8 })}>Log a day</Button>
            </>
          )}
        </Form.List>

        <Divider orientation="left" orientationMargin={0}>Status and notes</Divider>
        <Form.Item label="Status" name="status">
          <Segmented options={[{ value: 'Ongoing', label: 'Automatic (from dates)' }, ...MANUAL.map((v) => ({ value: v, label: v }))]} />
        </Form.Item>
        <Form.Item label="Notes (visa, travel, stay…)" name="notes"><Input.TextArea rows={3} /></Form.Item>
      </Form>

      {(history.length > 0 || record) && (
        <>
          <Divider orientation="left" orientationMargin={0}>Other trainings of this doctor</Divider>
          {history.map((r) => (
            <Card key={r.id} size="small" style={{ marginBottom: 8 }}>
              <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
                <span>{day(r.start_date)} – {day(r.end_date)} · {hospitalName(r.hospital_id)}{r.department ? ` · ${r.department}` : ''}</span>
                <Space>
                  {MANUAL.includes(r.status) && <Tag color={TRAINING_COLOR[r.status]}>{r.status}</Tag>}
                  <Button size="small" onClick={() => onEditRecord(r)}>Open</Button>
                </Space>
              </Space>
            </Card>
          ))}
          {record && <Button size="small" icon={<PlusOutlined />} onClick={onAddAnother}>Add another training</Button>}
        </>
      )}
    </Drawer>
  );
}
