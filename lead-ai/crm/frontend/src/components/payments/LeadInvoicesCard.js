import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Card, Table, Tag, Button, Tooltip } from 'antd';
import { FilePdfOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { invoicesAPI } from '../../api/api';
import { fmtBoth } from '../../utils/finance';
import InvoiceModal from './InvoiceModal';

/** On a doctor's page: every payment received, and its invoice. Shown to Super Admins only. */
export default function LeadInvoicesCard({ lead }) {
  const [target, setTarget] = useState(null);
  let role = '';
  try { role = JSON.parse(localStorage.getItem('user') || '{}').role || ''; } catch (e) { role = ''; }
  const allowed = role === 'Super Admin' && lead?.status === 'Enrolled';
  const { data, isLoading, isError } = useQuery({
    queryKey: ['invoice-lead', lead?.lead_id],
    queryFn: () => invoicesAPI.forLead(lead.lead_id).then((r) => r.data),
    enabled: allowed && !!lead?.lead_id,
    retry: false,
  });
  if (!allowed || isError) return null;

  const columns = [
    { title: 'Payment', dataIndex: 'description' },
    { title: 'Received on', dataIndex: 'date', render: (v) => (v ? dayjs(v).format('DD/MM/YYYY') : '—') },
    { title: 'Amount', dataIndex: 'amount_inr', align: 'right', render: (v) => fmtBoth(v) },
    { title: 'Invoice', render: (_, r) => (r.invoice
      ? <Tooltip title={r.invoice.sent_at ? `Sent to ${r.invoice.sent_to} on ${dayjs(r.invoice.sent_at).format('DD/MM/YYYY')}` : r.invoice.send_error}>
          <Tag color={r.invoice.sent_at ? 'green' : 'orange'}>{r.invoice.invoice_no}</Tag>
        </Tooltip>
      : <Tag>Not invoiced</Tag>) },
    { title: '', width: 140, render: (_, r) => (
      <Button size="small" type={r.invoice ? 'default' : 'primary'} icon={<FilePdfOutlined />}
        onClick={() => setTarget({ leadId: lead.lead_id, payment: r, defaults: data.defaults, email: data.email, name: data.name })}>
        {r.invoice ? 'View / resend' : 'Create invoice'}
      </Button>) },
  ];
  return (
    <Card size="small" style={{ marginBottom: 24 }} loading={isLoading}
      title={<span><FilePdfOutlined /> Payment receipts / invoices</span>}>
      <Table size="small" rowKey="key" dataSource={data?.payments || []} columns={columns} pagination={false}
        locale={{ emptyText: 'No payments received yet' }} scroll={{ x: 'max-content' }} />
      <InvoiceModal target={target} onClose={() => setTarget(null)} />
    </Card>
  );
}
