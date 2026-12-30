import React, { useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Alert, Button, Card, Col, DatePicker, Divider, Input, InputNumber, message, Popconfirm, Row, Select, Space, Table, Tag, Typography } from 'antd';
import { DeleteOutlined, DollarOutlined, FilePdfOutlined, PlusOutlined, SaveOutlined, WarningOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { attendanceAPI, payrollAPI } from '../../api/api';
import { fmtINR, printIncentiveSlips } from './slipDocs';

const { Text } = Typography;

// Salaries (part="salaries") and incentives, which are paid separately from salary (part="incentives").
export default function PayrollSetup({ part }) {
  const queryClient = useQueryClient();
  const [drafts, setDrafts] = useState({});          // employee id -> salary being typed
  const [base,   setBase]   = useState('collected');
  const [slabs,  setSlabs]  = useState([]);

  const { data: employees = [], isLoading } = useQuery({
    queryKey: ['payroll-employees'],
    queryFn:  () => payrollAPI.employees().then(r => r.data),
  });
  const { data: rules } = useQuery({
    queryKey: ['incentive-settings'],
    queryFn:  () => payrollAPI.incentiveSettings().then(r => r.data),
  });
  const [incUser,    setIncUser]    = useState(null);
  const [incMonth,   setIncMonth]   = useState(dayjs());
  const [incRevenue, setIncRevenue] = useState(null);
  const [incPercent, setIncPercent] = useState(null);
  const [incNote,    setIncNote]    = useState('');
  const [incPicked,  setIncPicked]  = useState([]);          // ids ticked in the recorded-incentives list
  const incMonthStr = incMonth.format('YYYY-MM');
  const incAmount   = Math.round((Number(incRevenue) || 0) * (Number(incPercent) || 0) / 100);
  const { data: incentives = [] } = useQuery({
    queryKey: ['payroll-incentives', incMonthStr],
    queryFn:  () => payrollAPI.incentives(incMonthStr).then(r => r.data),
  });
  // only ticks that still exist in the month on screen count (a delete or a month change drops them)
  const pickedIncentives = incentives.filter(i => incPicked.includes(i.id));
  const { data: dupes = [] } = useQuery({
    queryKey: ['payroll-duplicates'],
    queryFn:  () => payrollAPI.duplicateSlips().then(r => r.data),
  });
  useEffect(() => {
    if (rules) { setBase(rules.base); setSlabs(rules.slabs.map(s => ({ ...s }))); }
  }, [rules]);

  const errMsg = (e) => 'Failed: ' + (e?.response?.data?.detail || e.message);

  const saveSalary = useMutation({
    mutationFn: ({ id, salary }) => payrollAPI.setSalary(id, salary),
    onSuccess: (_, { id }) => {
      message.success('Salary saved.');
      setDrafts(d => { const n = { ...d }; delete n[id]; return n; });
      queryClient.invalidateQueries({ queryKey: ['payroll-employees'] });
    },
    onError: (e) => message.error(errMsg(e)),
  });

  const saveRules = useMutation({
    mutationFn: () => payrollAPI.saveIncentiveSettings({
      base, slabs: slabs.map(s => ({ min_pct: Number(s.min_pct) || 0, rate_pct: Number(s.rate_pct) || 0 })),
    }),
    onSuccess: () => { message.success('Incentive rules saved.'); queryClient.invalidateQueries({ queryKey: ['incentive-settings'] }); },
    onError: (e) => message.error(errMsg(e)),
  });

  const saveIncentive = useMutation({
    mutationFn: () => payrollAPI.saveIncentive({
      user_email: incUser, month: incMonthStr, revenue: Number(incRevenue) || 0, percent: Number(incPercent) || 0, note: incNote || null,
    }),
    onSuccess: (res) => {
      message.success(res?.data?.replaced ? 'Incentive updated.' : 'Incentive saved.');
      queryClient.invalidateQueries({ queryKey: ['payroll-incentives'] });
      setIncRevenue(null); setIncPercent(null); setIncNote('');
    },
    onError: (e) => message.error(errMsg(e)),
  });
  const deleteIncentive = useMutation({
    mutationFn: (id) => payrollAPI.deleteIncentive(id),
    onSuccess: () => { message.success('Incentive removed.'); queryClient.invalidateQueries({ queryKey: ['payroll-incentives'] }); },
    onError: (e) => message.error(errMsg(e)),
  });
  const fillFromSales = async () => {
    if (!incUser) { message.warning('Select an employee first.'); return; }
    try {
      const d = (await payrollAPI.incentive(incMonthStr, incUser)).data;
      setIncRevenue(d.base_amount);
      message.info(`Filled with ${d.base === 'collected' ? 'money collected' : 'revenue booked'} in ${incMonthStr}: ${fmtINR(d.base_amount)}`);
    } catch (e) { message.error(errMsg(e)); }
  };

  const deleteSlip = useMutation({
    mutationFn: (id) => attendanceAPI.deleteSlip(id),
    onSuccess: () => {
      message.success('Salary slip deleted.');
      queryClient.invalidateQueries({ queryKey: ['payroll-duplicates'] });
      queryClient.invalidateQueries({ queryKey: ['salary-slips'] });
    },
    onError: (e) => message.error(errMsg(e)),
  });

  const setSlab = (i, key, v) => setSlabs(cur => cur.map((s, j) => (j === i ? { ...s, [key]: v } : s)));
  const sortedSlabs = [...slabs].sort((a, b) => (Number(a.min_pct) || 0) - (Number(b.min_pct) || 0));
  const money = (v) => ({
    min: 0, style: { width: 150 }, formatter: x => `${x}`.replace(/\B(?=(\d{3})+(?!\d))/g, ','), parser: x => x.replace(/,/g, ''), value: v,
  });

  return (
    <div>
      {part === 'salaries' && <Card title={<Space><DollarOutlined />Monthly salaries</Space>} style={{ marginBottom: 16 }}>
        <Text type="secondary" style={{ display: 'block', marginBottom: 12 }}>
          Set each person's gross monthly salary once. The monthly payroll uses it for everyone.
        </Text>
        <Table
          size="small" loading={isLoading} rowKey="id" dataSource={employees} pagination={{ pageSize: 15, hideOnSinglePage: true }}
          columns={[
            { title: 'Employee', dataIndex: 'full_name', render: (v, r) => <span>{v}{!r.is_active && <Tag style={{ marginLeft: 8 }}>inactive</Tag>}</span> },
            { title: 'Role', dataIndex: 'role', width: 140 },
            { title: 'Monthly salary (₹)', key: 'salary', width: 330, render: (_, r) => {
              const current = r.monthly_salary != null ? Number(r.monthly_salary) : null;
              const draft = drafts[r.id];
              const value = draft !== undefined ? draft : current;
              const changed = draft !== undefined && draft !== current;
              return (
                <Space>
                  <InputNumber {...money(value)} placeholder="not set" onChange={(v) => setDrafts(d => ({ ...d, [r.id]: v }))} />
                  <Button type="primary" size="small" disabled={!changed} loading={saveSalary.isPending && saveSalary.variables?.id === r.id}
                    onClick={() => saveSalary.mutate({ id: r.id, salary: draft ?? null })}>Save</Button>
                </Space>
              );
            } },
          ]}
        />
      </Card>}

      {part === 'incentives' && <>
      <Card title={<Space><DollarOutlined />Add an incentive</Space>} style={{ marginBottom: 16 }}>
        <Text type="secondary" style={{ display: 'block', marginBottom: 12 }}>
          Pick the employee and month, enter the revenue and the percentage, and the incentive is worked out.
          Incentives are paid separately, so they are never added to the salary slip. Download the incentive slip from the list below.
        </Text>
        <Row gutter={[12, 12]} align="bottom">
          <Col xs={24} sm={7}>
            <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Employee</div>
            <Select showSearch optionFilterProp="label" style={{ width: '100%' }} placeholder="Select employee"
              value={incUser} onChange={setIncUser}
              options={employees.filter(e => e.is_active).map(e => ({ value: e.email, label: `${e.full_name} (${e.role})` }))} />
          </Col>
          <Col xs={12} sm={4}>
            <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Month</div>
            <DatePicker picker="month" allowClear={false} style={{ width: '100%' }} value={incMonth} onChange={(v) => v && setIncMonth(v)} />
          </Col>
          <Col xs={12} sm={5}>
            <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Total revenue (₹)</div>
            <InputNumber min={0} style={{ width: '100%' }} placeholder="e.g. 250000" value={incRevenue} onChange={setIncRevenue}
              formatter={x => `${x}`.replace(/\B(?=(\d{3})+(?!\d))/g, ',')} parser={x => x.replace(/,/g, '')} />
          </Col>
          <Col xs={12} sm={4}>
            <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Incentive %</div>
            <InputNumber min={0} max={100} step={0.5} style={{ width: '100%' }} placeholder="e.g. 2" value={incPercent} onChange={setIncPercent} addonAfter="%" />
          </Col>
          <Col xs={12} sm={4}>
            <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Incentive amount</div>
            <div style={{ fontSize: 22, fontWeight: 700, color: '#389e0d', lineHeight: '32px' }}>{fmtINR(incAmount)}</div>
          </Col>
        </Row>
        <Row gutter={[12, 12]} style={{ marginTop: 12 }}>
          <Col xs={24} sm={12}>
            <Input placeholder="Note (optional), e.g. October admissions" maxLength={200} value={incNote} onChange={e => setIncNote(e.target.value)} />
          </Col>
          <Col xs={24} sm={12}>
            <Space wrap>
              <Button onClick={fillFromSales} disabled={!incUser}>Fill revenue from sales</Button>
              <Button type="primary" icon={<SaveOutlined />} loading={saveIncentive.isPending}
                disabled={!incUser || !(Number(incRevenue) > 0) || !(Number(incPercent) > 0)} onClick={() => saveIncentive.mutate()}>
                Save incentive
              </Button>
            </Space>
          </Col>
        </Row>
        <Divider style={{ margin: '16px 0 8px' }} />
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8, flexWrap: 'wrap', gap: 8 }}>
          <div style={{ fontWeight: 600 }}>Incentives recorded for {incMonth.format('MMMM YYYY')}</div>
          <Space wrap>
            {pickedIncentives.length > 0 && (
              <Button type="primary" icon={<FilePdfOutlined />} onClick={() => printIncentiveSlips(pickedIncentives)}>
                Download selected ({pickedIncentives.length})
              </Button>
            )}
            <Button icon={<FilePdfOutlined />} disabled={incentives.length === 0} onClick={() => printIncentiveSlips(incentives)}>
              Download all ({incentives.length})
            </Button>
          </Space>
        </div>
        <Table
          size="small" rowKey="id" dataSource={incentives} pagination={false} locale={{ emptyText: 'None yet for this month' }}
          rowSelection={{ selectedRowKeys: pickedIncentives.map(i => i.id), onChange: setIncPicked }}
          columns={[
            { title: 'Employee', dataIndex: 'user_name' },
            { title: 'Revenue', dataIndex: 'revenue', align: 'right', render: v => fmtINR(v) },
            { title: '%', dataIndex: 'percent', width: 70, align: 'right', render: v => `${Number(v)}%` },
            { title: 'Incentive', dataIndex: 'amount', align: 'right', render: v => <Text strong style={{ color: '#389e0d' }}>{fmtINR(v)}</Text> },
            { title: 'Note', dataIndex: 'note', ellipsis: true },
            { title: '', key: 'x', width: 150, render: (_, r) => (
              <Space size={4}>
                <Button size="small" icon={<FilePdfOutlined />} onClick={() => printIncentiveSlips([r])}>PDF</Button>
                <Popconfirm title="Remove this incentive?" okText="Remove" okButtonProps={{ danger: true }} onConfirm={() => deleteIncentive.mutate(r.id)}>
                  <Button size="small" danger type="text" icon={<DeleteOutlined />} />
                </Popconfirm>
              </Space>
            ) },
          ]}
        />
      </Card>

      <Card title={<Space><DollarOutlined />Sales incentive rules</Space>} style={{ marginBottom: 16 }}>
        {slabs.length === 0 && (
          <Alert type="info" showIcon style={{ marginBottom: 12 }}
            message="No slabs yet"
            description="Add your own slabs below, or leave them empty and type the percentage by hand for each incentive. Nothing is built in." />
        )}
        <Text type="secondary" style={{ display: 'block', marginBottom: 12 }}>
          Achievement = the revenue booked from students enrolled in the month ÷ the person's revenue target (set on Sales Targets).
          The slabs are a guide; the percentage is typed in for each incentive.
        </Text>
        <Space direction="vertical" size={12} style={{ width: '100%' }}>
          <div>
            <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Incentive is paid on</div>
            <Select value={base} onChange={setBase} style={{ width: 360 }} options={[
              { value: 'collected', label: 'Money collected in the month (recommended)' },
              { value: 'booked',    label: 'Revenue booked from the month’s enrollments' },
            ]} />
          </div>
          <div>
            <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Slabs</div>
            {slabs.length === 0 && <Text type="secondary">No slabs set.</Text>}
            {slabs.map((s, i) => (
              <Space key={i} style={{ display: 'flex', marginBottom: 8 }} wrap>
                <span>From</span>
                <InputNumber min={0} max={1000} value={s.min_pct} onChange={v => setSlab(i, 'min_pct', v)} addonAfter="% of target" style={{ width: 170 }} />
                <span>→ pay</span>
                <InputNumber min={0} max={100} step={0.5} value={s.rate_pct} onChange={v => setSlab(i, 'rate_pct', v)} addonAfter="%" style={{ width: 120 }} />
                <Button danger type="text" icon={<DeleteOutlined />} onClick={() => setSlabs(cur => cur.filter((_, j) => j !== i))} />
              </Space>
            ))}
            <Button icon={<PlusOutlined />} disabled={slabs.length >= 10} onClick={() => setSlabs(cur => [...cur, { min_pct: 0, rate_pct: 0 }])}>Add slab</Button>
          </div>
          {sortedSlabs.length > 0 && (
            <Text type="secondary">
              Below {sortedSlabs[0].min_pct}% earns nothing{sortedSlabs.map((s, i) => (
                `; ${s.min_pct}%${sortedSlabs[i + 1] ? `–${sortedSlabs[i + 1].min_pct}%` : ' and above'} earns ${s.rate_pct}%`
              )).join('')}.
            </Text>
          )}
          <Button type="primary" icon={<SaveOutlined />} loading={saveRules.isPending} onClick={() => saveRules.mutate()}>Save incentive rules</Button>
        </Space>
      </Card>
      </>}

      {part === 'salaries' && dupes.length > 0 && (
        <Card title={<Space><WarningOutlined style={{ color: '#fa8c16' }} />Duplicate salary slips ({dupes.length})</Space>}>
          <Text type="secondary" style={{ display: 'block', marginBottom: 12 }}>
            These employee-months were saved more than once, sometimes with different pay. Keep the right one and delete the other.
          </Text>
          <Table
            size="small" rowKey={(r) => `${r.user_email}-${r.month}`} dataSource={dupes} pagination={false}
            columns={[
              { title: 'Employee', dataIndex: 'user_name' },
              { title: 'Month', dataIndex: 'month', width: 110, render: m => dayjs(`${m}-01`).format('MMM YYYY') },
              { title: 'Saved copies', key: 'slips', render: (_, r) => (
                <Space wrap>
                  {r.slips.map(s => (
                    <Popconfirm key={s.id} title="Delete this slip?" description="Only this copy is removed." okText="Delete" okButtonProps={{ danger: true }} onConfirm={() => deleteSlip.mutate(s.id)}>
                      <Button size="small" icon={<DeleteOutlined />}>
                        {fmtINR(s.net_salary)} · {dayjs(s.created_at).format('DD/MM, h:mm A')}
                      </Button>
                    </Popconfirm>
                  ))}
                </Space>
              ) },
            ]}
          />
        </Card>
      )}
    </div>
  );
}
