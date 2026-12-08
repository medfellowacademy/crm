import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { Card, Table, Tag, Button, Space, Typography, DatePicker, Segmented, Modal, Form, Input, InputNumber, Alert, Tooltip, message } from 'antd';
import { FilePdfOutlined, DownloadOutlined, SendOutlined, SettingOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { invoicesAPI } from '../../api/api';
import { fmtBoth } from '../../utils/finance';
import InvoiceModal, { downloadInvoice } from './InvoiceModal';

const { Text } = Typography;
const errorText = (e, fallback) => (typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : fallback);
const money = (amount, currency) => `${Number(amount).toLocaleString(currency === 'INR' ? 'en-IN' : 'en-US', { maximumFractionDigits: 2 })} ${currency}`;

function SettingsModal({ open, onClose }) {
  const qc = useQueryClient();
  const [form] = Form.useForm();
  const { data } = useQuery({ queryKey: ['invoice-settings'], queryFn: () => invoicesAPI.settings().then((r) => r.data), enabled: open });
  const save = useMutation({
    mutationFn: (v) => invoicesAPI.saveSettings(v).then((r) => r.data),
    onSuccess: (d) => { message.success(`Next invoice: ${d.example}`); qc.invalidateQueries({ queryKey: ['invoice-settings'] }); onClose(); },
    onError: (e) => message.error(errorText(e, 'Could not save')),
  });
  return (
    <Modal open={open} onCancel={onClose} title="Invoice numbering" okText="Save" onOk={() => form.submit()} confirmLoading={save.isPending} destroyOnClose>
      {data && (
        <Form form={form} layout="vertical" initialValues={{ prefix: data.prefix, next_seq: data.next_seq }} onFinish={(v) => save.mutate(v)}>
          <Alert type="info" showIcon style={{ marginBottom: 12 }}
            message={`Next invoice number: ${data.example}`}
            description="Format: prefix-year-MMDD(invoice date)/running number. The running number only goes up, so a number is never used twice." />
          <Form.Item name="prefix" label="Prefix" rules={[{ required: true }]}><Input placeholder="MFA-VS" /></Form.Item>
          <Form.Item name="next_seq" label="Next running number" rules={[{ required: true }]}
            extra="Set this once to continue from the last invoice your team issued by hand.">
            <InputNumber min={1} style={{ width: '100%' }} />
          </Form.Item>
        </Form>
      )}
    </Modal>
  );
}

/** Payments > Invoices (Super Admin): payments still to invoice, and every invoice issued. */
export default function InvoicesTab() {
  const [view, setView] = useState('todo');
  const [month, setMonth] = useState(dayjs());
  const [days, setDays] = useState(60);
  const [target, setTarget] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);

  const pending = useQuery({ queryKey: ['invoice-pending', days], queryFn: () => invoicesAPI.pending(days).then((r) => r.data), enabled: view === 'todo' });
  const issued = useQuery({ queryKey: ['invoice-register', month.format('YYYY-MM')], queryFn: () => invoicesAPI.register(month.format('YYYY-MM')).then((r) => r.data), enabled: view === 'issued' });
  const settings = useQuery({ queryKey: ['invoice-settings'], queryFn: () => invoicesAPI.settings().then((r) => r.data), retry: false });

  const openFor = async (leadId, key) => {
    try {
      const { data } = await invoicesAPI.forLead(leadId);
      const payment = data.payments.find((x) => x.key === key);
      if (!payment) { message.warning('That payment was not found. Refresh the list.'); return; }
      setTarget({ leadId, payment, defaults: data.defaults, email: data.email, name: data.name });
    } catch (e) {
      message.error(errorText(e, 'Could not open the invoice'));
    }
  };

  if (settings.isError) {
    return <Alert type="warning" showIcon message="Invoices are not available" description={errorText(settings.error, 'Only Super Admins can issue invoices.')} />;
  }

  const todoCols = [
    { title: 'Doctor', dataIndex: 'name', render: (v, r) => (<div><Text strong>{v}</Text><div style={{ fontSize: 12, color: '#6b7280' }}>{r.email || <Text type="danger">no email</Text>}</div></div>) },
    { title: 'Course', dataIndex: 'course', ellipsis: true },
    { title: 'Payment', dataIndex: 'description' },
    { title: 'Received on', dataIndex: 'date', width: 120, render: (v) => dayjs(v).format('DD/MM/YYYY'), sorter: (a, b) => a.date.localeCompare(b.date) },
    { title: 'In CRM', dataIndex: 'amount_inr', align: 'right', render: (v) => fmtBoth(v) },
    { title: 'Currency', dataIndex: 'currency', width: 90, render: (v) => <Tag>{v}</Tag> },
    { title: '', width: 140, render: (_, r) => <Button type="primary" size="small" icon={<FilePdfOutlined />} onClick={() => openFor(r.lead_id, r.payment_key)}>Create invoice</Button> },
  ];
  const issuedCols = [
    { title: 'Invoice no', dataIndex: 'invoice_no', render: (v, r) => (<Space direction="vertical" size={0}><Text strong>{v}</Text>{r.status === 'cancelled' && <Tag color="red">Cancelled</Tag>}</Space>) },
    { title: 'Doctor', dataIndex: 'received_from' },
    { title: 'Payment', dataIndex: 'description' },
    { title: 'Amount', render: (_, r) => money(r.amount, r.currency) },
    { title: 'Invoice date', dataIndex: 'invoice_date', render: (v) => dayjs(v).format('DD/MM/YYYY') },
    { title: 'Email', render: (_, r) => (r.status === 'cancelled' ? <Tooltip title={r.cancel_reason}><Text type="secondary">cancelled</Text></Tooltip>
      : r.sent_at ? <Tooltip title={`${r.sent_to} · ${dayjs(r.sent_at).format('DD/MM/YYYY, h:mm A')}`}><Tag color="green">Sent{r.sent_count > 1 ? ` ×${r.sent_count}` : ''}</Tag></Tooltip>
        : <Tooltip title={r.send_error}><Tag color="orange">Not sent</Tag></Tooltip>) },
    { title: 'By', dataIndex: 'created_by', width: 110 },
    { title: '', width: 170, render: (_, r) => (
      <Space>
        <Button size="small" icon={<DownloadOutlined />} onClick={() => downloadInvoice(r)} />
        {r.status === 'issued' && <Button size="small" icon={<SendOutlined />} onClick={() => openFor(r.lead_ref, r.payment_key)}>{r.sent_at ? 'Resend' : 'Send'}</Button>}
      </Space>) },
  ];

  return (
    <div>
      <Space wrap style={{ width: '100%', justifyContent: 'space-between', marginBottom: 16 }}>
        <Space wrap>
          <Segmented value={view} onChange={setView} options={[{ label: 'To invoice', value: 'todo' }, { label: 'Issued invoices', value: 'issued' }]} />
          {view === 'todo'
            ? <Segmented value={days} onChange={setDays} options={[{ label: 'Last 30 days', value: 30 }, { label: '60 days', value: 60 }, { label: '6 months', value: 180 }, { label: 'All', value: 3650 }]} />
            : <DatePicker picker="month" value={month} onChange={(v) => v && setMonth(v)} allowClear={false} />}
        </Space>
        <Space>
          {settings.data && <Text type="secondary">Next number: <Text code>{settings.data.example}</Text></Text>}
          <Button icon={<SettingOutlined />} onClick={() => setSettingsOpen(true)}>Numbering</Button>
        </Space>
      </Space>
      <Card styles={{ body: { padding: 0 } }}>
        {view === 'todo' ? (
          <Table rowKey={(r) => `${r.lead_id}-${r.payment_key}`} size="middle" loading={pending.isLoading} dataSource={pending.data?.payments || []}
            columns={todoCols} pagination={{ pageSize: 20, hideOnSinglePage: true }} scroll={{ x: 'max-content' }}
            locale={{ emptyText: 'Every payment in this period has an invoice' }} />
        ) : (
          <Table rowKey="id" size="middle" loading={issued.isLoading} dataSource={issued.data?.invoices || []}
            columns={issuedCols} pagination={{ pageSize: 20, hideOnSinglePage: true }} scroll={{ x: 'max-content' }}
            locale={{ emptyText: `No invoices dated ${month.format('MM/YYYY')}` }} />
        )}
      </Card>
      <InvoiceModal target={target} onClose={() => setTarget(null)} />
      <SettingsModal open={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  );
}
