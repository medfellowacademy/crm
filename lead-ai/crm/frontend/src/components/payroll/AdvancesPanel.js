import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Button, Card, Col, DatePicker, Divider, Empty, Input, InputNumber, message, Modal, Popconfirm, Row, Select, Space, Spin, Table, Tag } from 'antd';
import { DeleteOutlined, DollarOutlined, PlusOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { attendanceAPI, usersAPI } from '../../api/api';
import { fmtINR } from './slipDocs';

const { Option } = Select;

// ── Advances Panel (admin) ────────────────────────────────────────────────────
export default function AdvancesPanel() {
  const queryClient = useQueryClient();
  const [filterUser,   setFilterUser]   = useState(null);
  const [filterStatus, setFilterStatus] = useState(null);
  const [showForm,     setShowForm]     = useState(false);
  const [formEmail,    setFormEmail]    = useState(null);
  const [formAmount,   setFormAmount]   = useState('');
  const [formDate,     setFormDate]     = useState(dayjs());
  const [formNotes,    setFormNotes]    = useState('');
  const [formMonth,    setFormMonth]    = useState(null);   // first salary it is taken from
  const [formPart,     setFormPart]     = useState(null);   // how much a month (empty = all at once)
  const [plan,         setPlan]         = useState(null);   // the open advance whose plan is being changed

  const { data: usersData = [] } = useQuery({
    queryKey: ['users-all'],
    queryFn: () => usersAPI.getAll().then(r => r.data?.users || r.data || []),
  });

  const { data: advances = [], isLoading } = useQuery({
    queryKey: ['advances-all', filterUser, filterStatus],
    queryFn: () => attendanceAPI.listAdvances(filterUser || undefined, filterStatus || undefined).then(r => r.data),
  });

  const createMutation = useMutation({
    mutationFn: (payload) => attendanceAPI.createAdvance(payload),
    onSuccess: () => {
      message.success('Advance recorded.');
      setShowForm(false);
      setFormEmail(null);
      setFormAmount('');
      setFormNotes('');
      setFormMonth(null);
      setFormPart(null);
      setFormDate(dayjs());
      queryClient.invalidateQueries({ queryKey: ['advances-all'] });
      queryClient.invalidateQueries({ queryKey: ['payroll-run'] });
    },
    onError: (e) => message.error('Failed: ' + (e?.response?.data?.detail || e.message)),
  });

  const planMutation = useMutation({
    mutationFn: ({ id, month, part }) => attendanceAPI.planAdvance(id, { deduct_month: month ? month.format('YYYY-MM') : null, monthly_amount: part || null }),
    onSuccess: () => {
      message.success('Plan saved.');
      setPlan(null);
      queryClient.invalidateQueries({ queryKey: ['advances-all'] });
      queryClient.invalidateQueries({ queryKey: ['payroll-run'] });
    },
    onError: (e) => message.error('Failed: ' + (e?.response?.data?.detail || e.message)),
  });

  const deleteMutation = useMutation({
    mutationFn: (id) => attendanceAPI.deleteAdvance(id),
    onSuccess: () => {
      message.success('Advance deleted.');
      queryClient.invalidateQueries({ queryKey: ['advances-all'] });
      queryClient.invalidateQueries({ queryKey: ['payroll-run'] });
    },
    onError: (e) => message.error('Failed: ' + (e?.response?.data?.detail || e.message)),
  });

  const handleCreate = () => {
    if (!formEmail) { message.warning('Select an employee.'); return; }
    if (!formAmount || parseFloat(formAmount) <= 0) { message.warning('Enter a valid amount.'); return; }
    const emp = usersData.find(u => u.email === formEmail);
    createMutation.mutate({
      user_email: formEmail,
      user_name:  emp?.full_name || formEmail,
      amount:     parseFloat(String(formAmount).replace(/,/g, '')),
      given_date: formDate.format('YYYY-MM-DD'),
      deduct_month:   formMonth ? formMonth.format('YYYY-MM') : null,
      monthly_amount: formPart || null,
      notes:      formNotes || null,
    });
  };

  const columns = [
    { title: 'Employee',    dataIndex: 'user_name',      key: 'user_name',  width: 160 },
    { title: 'Amount',      dataIndex: 'amount',         key: 'amount',     width: 120, render: v => fmtINR(v) },
    { title: 'Given Date',  dataIndex: 'given_date',     key: 'given_date', width: 130, render: d => dayjs(d).format('DD/MM/YYYY') },
    {
      title: 'Status', dataIndex: 'status', key: 'status', width: 110,
      render: s => <Tag color={s === 'pending' ? 'orange' : 'green'}>{s === 'pending' ? 'Pending' : 'Deducted'}</Tag>,
    },
    { title: 'Notes',       dataIndex: 'notes',          key: 'notes' },
    { title: 'Still to take', dataIndex: 'balance', key: 'balance', width: 120, render: v => (v > 0 ? <b>{fmtINR(v)}</b> : '—') },
    {
      title: 'Taken back', key: 'plan', width: 210,
      render: (_, a) => (a.balance > 0 ? (
        <Space size={4}>
          <span>
            {a.monthly_amount ? `${fmtINR(a.monthly_amount)} a month` : 'All at once'}
            {a.deduct_month ? ` from ${dayjs(`${a.deduct_month}-01`).format('MMM YYYY')}` : ''}
          </span>
          <Button size="small" type="link" onClick={() => setPlan({ id: a.id, name: a.user_name, balance: a.balance, month: a.deduct_month ? dayjs(`${a.deduct_month}-01`) : null, part: a.monthly_amount })}>Change</Button>
        </Space>
      ) : '—'),
    },
    {
      title: '', key: 'actions', width: 60,
      render: (_, a) => (
        <Popconfirm
          title="Delete this advance?"
          description={a.status === 'deducted'
            ? 'It was already deducted on a salary slip. The slip keeps its figures; only this record is removed.'
            : 'It will no longer be available to deduct from salary.'}
          okText="Delete" okButtonProps={{ danger: true }}
          onConfirm={() => deleteMutation.mutate(a.id)}
        >
          <Button size="small" danger icon={<DeleteOutlined />} loading={deleteMutation.isPending && deleteMutation.variables === a.id} />
        </Popconfirm>
      ),
    },
  ];

  return (
    <div>
      <Modal
        open={!!plan} title={plan ? `Take back ${plan.name}'s advance (${fmtINR(plan.balance)} left)` : ''} okText="Save"
        onCancel={() => setPlan(null)} onOk={() => planMutation.mutate(plan)} confirmLoading={planMutation.isPending}
      >
        {plan && (
          <Space wrap size={16}>
            <div>
              <div style={{ fontSize: 12, color: '#595959', marginBottom: 4 }}>Amount a month (empty = all at once)</div>
              <InputNumber aria-label="Amount a month" style={{ width: 200 }} min={1} max={plan.balance} value={plan.part} onChange={v => setPlan({ ...plan, part: v })} />
            </div>
            <div>
              <div style={{ fontSize: 12, color: '#595959', marginBottom: 4 }}>Starting from the salary of</div>
              <DatePicker picker="month" value={plan.month} onChange={m => setPlan({ ...plan, month: m })} placeholder="Next payroll" />
            </div>
          </Space>
        )}
      </Modal>
      <Card
        title={<Space><DollarOutlined />Salary Advances</Space>}
        extra={
          <Button
            type={showForm ? 'default' : 'primary'}
            icon={<PlusOutlined />}
            onClick={() => setShowForm(v => !v)}
          >
            {showForm ? 'Cancel' : 'Record Advance'}
          </Button>
        }
        style={{ marginBottom: 16 }}
      >
        {showForm && (
          <>
            <Row gutter={[12, 12]} style={{ marginBottom: 12 }}>
              <Col xs={24} sm={6}>
                <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Employee</div>
                <Select
                  style={{ width: '100%' }} placeholder="Select employee"
                  value={formEmail} onChange={setFormEmail}
                  showSearch optionFilterProp="label"
                >
                  {usersData.map(u => (
                    <Option key={u.email} value={u.email} label={u.full_name}>{u.full_name}</Option>
                  ))}
                </Select>
              </Col>
              <Col xs={24} sm={5}>
                <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Amount (₹)</div>
                <InputNumber
                  style={{ width: '100%' }} min={1} placeholder="e.g. 5000"
                  value={formAmount} onChange={setFormAmount}
                  formatter={v => `${v}`.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
                  parser={v => v.replace(/,/g, '')}
                />
              </Col>
              <Col xs={24} sm={5}>
                <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Given Date</div>
                <DatePicker style={{ width: '100%' }} value={formDate} onChange={d => d && setFormDate(d)} />
              </Col>
              <Col xs={12} sm={5}>
                <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Take back a month (₹)</div>
                <InputNumber style={{ width: '100%' }} min={1} placeholder="All at once" value={formPart} onChange={setFormPart} />
              </Col>
              <Col xs={12} sm={5}>
                <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>From the salary of</div>
                <DatePicker picker="month" style={{ width: '100%' }} value={formMonth} onChange={setFormMonth} placeholder="Next payroll" />
              </Col>
              <Col xs={24} sm={5}>
                <div style={{ fontSize: 12, color: '#8c8c8c', marginBottom: 4 }}>Notes</div>
                <Input placeholder="Optional notes" value={formNotes} onChange={e => setFormNotes(e.target.value)} />
              </Col>
              <Col xs={24} sm={3} style={{ display: 'flex', alignItems: 'flex-end' }}>
                <Button type="primary" onClick={handleCreate} loading={createMutation.isPending} block>Save</Button>
              </Col>
            </Row>
            <Divider style={{ margin: '4px 0 16px' }} />
          </>
        )}

        <Space wrap style={{ marginBottom: 12 }}>
          <Select
            style={{ width: 200 }} placeholder="Filter by employee" allowClear
            value={filterUser} onChange={setFilterUser} showSearch optionFilterProp="label"
          >
            {usersData.map(u => (
              <Option key={u.email} value={u.email} label={u.full_name}>{u.full_name}</Option>
            ))}
          </Select>
          <Select
            style={{ width: 150 }} placeholder="All statuses" allowClear
            value={filterStatus} onChange={setFilterStatus}
          >
            <Option value="pending">Pending</Option>
            <Option value="deducted">Deducted</Option>
          </Select>
        </Space>

        {isLoading ? <Spin /> : advances.length === 0
          ? <Empty description="No advances recorded yet." />
          : (
            <Table
              columns={columns} dataSource={advances}
              rowKey="id" size="small" pagination={{ pageSize: 20 }} scroll={{ x: 1000 }}
            />
          )
        }
      </Card>
    </div>
  );
}
