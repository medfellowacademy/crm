import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Modal, Row, Col, Form, Select, InputNumber, Input, DatePicker, Button, Alert, Space, Typography, Tag, Spin, Collapse, Popconfirm, message,
} from 'antd';
import { SendOutlined, DownloadOutlined, FilePdfOutlined, StopOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { invoicesAPI } from '../../api/api';
import { fmtBoth } from '../../utils/finance';

const { Text } = Typography;
const errorText = (e, fallback) => (typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : fallback);
const MODE_FROM_METHOD = { upi: 'UPI', card: 'Card', cash: 'Cash', cheque: 'Cheque', 'bank transfer': 'Bank Transfer', neft: 'Bank Transfer', imps: 'Bank Transfer', rtgs: 'Bank Transfer', link: 'Link Transfer' };

export const downloadInvoice = async (inv) => {
  try {
    const res = await invoicesAPI.pdf(inv.id);
    const url = URL.createObjectURL(new Blob([res.data], { type: 'application/pdf' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = `Invoice_${String(inv.invoice_no).replace(/[^A-Za-z0-9-]+/g, '_')}.pdf`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (e) {
    message.error('Could not download the invoice');
  }
};

/**
 * Create, preview and email the payment receipt / invoice for one received payment (Super Admin only).
 * target = { leadId, payment: {key, description, amount_inr, date, method, invoice}, defaults: {currency, received_from, program}, email, name }
 */
export default function InvoiceModal({ target, onClose, onDone }) {
  const qc = useQueryClient();
  const [form] = Form.useForm();
  const [pdfUrl, setPdfUrl] = useState(null);
  const [previewing, setPreviewing] = useState(false);
  const [previewError, setPreviewError] = useState(null);
  const timer = useRef(null);
  const open = !!target;
  const existing = target?.payment?.invoice || null;

  const settings = useQuery({ queryKey: ['invoice-settings'], queryFn: () => invoicesAPI.settings().then((r) => r.data), enabled: open, staleTime: 60 * 1000 });

  const initial = useMemo(() => {
    if (!target) return {};
    const p = target.payment;
    const currency = target.defaults?.currency || 'INR';
    const method = String(p.method || '').toLowerCase();
    return {
      currency,
      amount: currency === 'INR' ? Math.round(p.amount_inr) : null,
      payment_mode: MODE_FROM_METHOD[method] || (p.method && settings.data?.payment_modes?.includes(p.method) ? p.method : 'Link Transfer'),
      description: p.description,
      received_from: target.defaults?.received_from || '',
      invoice_date: dayjs(),
    };
  }, [target, settings.data]);

  const payload = (v) => ({
    lead_id: target.leadId, payment_key: target.payment.key, currency: v.currency, amount: v.amount ?? null,
    payment_mode: v.payment_mode, description: v.description, received_from: v.received_from,
    invoice_date: v.invoice_date ? v.invoice_date.format('YYYY-MM-DD') : null,
  });

  const refreshPreview = () => {
    if (!target) return;
    const v = form.getFieldsValue(true);
    if (!existing && v.currency !== 'INR' && !v.amount) { setPreviewError(`Enter the amount received in ${v.currency} to see the invoice.`); return; }
    setPreviewing(true);
    setPreviewError(null);
    invoicesAPI.preview(payload(v))
      .then((res) => {
        const url = URL.createObjectURL(new Blob([res.data], { type: 'application/pdf' }));
        setPdfUrl((old) => { if (old) URL.revokeObjectURL(old); return url; });
      })
      .catch(async (e) => {
        let msg = 'The preview could not be made';
        try { msg = JSON.parse(await e.response.data.text()).detail || msg; } catch (x) { /* not JSON */ }
        setPreviewError(msg);
      })
      .finally(() => setPreviewing(false));
  };

  useEffect(() => {
    if (!open) return undefined;
    form.setFieldsValue(initial);
    const t = setTimeout(refreshPreview, 50);
    return () => clearTimeout(t);
  }, [open, initial]);
  useEffect(() => () => { if (pdfUrl) URL.revokeObjectURL(pdfUrl); }, [pdfUrl]);

  const onValuesChange = () => {
    clearTimeout(timer.current);
    timer.current = setTimeout(refreshPreview, 600);
  };

  const done = (msg) => {
    message.success(msg);
    qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('invoice') });
    onDone && onDone();
    onClose();
  };
  const send = useMutation({
    mutationFn: (v) => invoicesAPI.send({ ...payload(v), subject: v.subject || null, message: v.message || null }).then((r) => r.data),
    onSuccess: (d) => done(`${d.resent ? 'Invoice sent again' : 'Invoice issued and sent'}: ${d.invoice.invoice_no} to ${d.invoice.sent_to}`),
    onError: (e) => {
      message.error(errorText(e, 'The invoice could not be sent'), 8);
      qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('invoice') });
    },
  });
  const cancel = useMutation({
    mutationFn: (reason) => invoicesAPI.cancel(existing.id, reason),
    onSuccess: () => done(`Invoice ${existing.invoice_no} cancelled. You can now issue a corrected one.`),
    onError: (e) => message.error(errorText(e, 'Could not cancel')),
  });
  const [cancelReason, setCancelReason] = useState('');

  const p = target?.payment;
  const s = settings.data;
  return (
    <Modal open={open} onCancel={onClose} width={1100} style={{ top: 24 }} destroyOnClose footer={null}
      title={<span><FilePdfOutlined /> {existing ? `Invoice ${existing.invoice_no}` : 'New payment receipt / invoice'} — {target?.name}</span>}>
      {open && (
        <Row gutter={20}>
          <Col xs={24} lg={10}>
            <Alert type="info" showIcon style={{ marginBottom: 12 }}
              message={`${p.description} · ${fmtBoth(p.amount_inr)} in the CRM · received ${p.date ? dayjs(p.date).format('DD/MM/YYYY') : '—'}`} />
            {existing ? (
              <Space direction="vertical" style={{ width: '100%' }}>
                {Math.round(existing.amount_inr) !== Math.round(p.amount_inr) && (
                  <Alert type="error" showIcon message="The payment was changed after this invoice was issued"
                    description={`This invoice was made when the CRM showed ${fmtBoth(existing.amount_inr)}. The CRM now shows ${fmtBoth(p.amount_inr)}. Sending again sends the old amount. If the new amount is right, cancel this invoice and create a new one.`} />
                )}
                <Alert type={existing.sent_at ? 'success' : 'warning'} showIcon
                  message={existing.sent_at ? `Issued and sent to ${existing.sent_to}` : 'Issued but not emailed yet'}
                  description={existing.sent_at
                    ? `Last sent ${dayjs(existing.sent_at).format('DD/MM/YYYY, h:mm A')} (${existing.sent_count} time${existing.sent_count === 1 ? '' : 's'}).`
                    : existing.send_error} />
                <Text type="secondary">An issued invoice never changes and its number is never reused. Sending again sends this same invoice.
                  To correct it, cancel it and issue a new one.</Text>
                <Form form={form} layout="vertical">
                  <Collapse size="small" items={[{ key: 'mail', label: 'Edit the email (optional)', children: (
                    <>
                      <Form.Item name="subject" label="Subject"><Input placeholder="Payment Receipt / Invoice … - MedFellow Academy" /></Form.Item>
                      <Form.Item name="message" label="Message"><Input.TextArea rows={6} placeholder="Leave empty to use the standard message" /></Form.Item>
                    </>) }]} />
                </Form>
                <Space wrap>
                  <Button type="primary" icon={<SendOutlined />} loading={send.isPending}
                    onClick={() => send.mutate(form.getFieldsValue(true))}>{existing.sent_at ? 'Send again' : 'Send now'} to {target.email || 'doctor'}</Button>
                  <Button icon={<DownloadOutlined />} onClick={() => downloadInvoice(existing)}>Download PDF</Button>
                  <Popconfirm title={`Cancel invoice ${existing.invoice_no}?`}
                    description={<Input placeholder="Reason (for example: wrong amount)" value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} />}
                    okText="Cancel invoice" okButtonProps={{ danger: true, disabled: cancelReason.trim().length < 3 }}
                    onConfirm={() => cancel.mutate(cancelReason.trim())}>
                    <Button danger icon={<StopOutlined />}>Cancel invoice</Button>
                  </Popconfirm>
                </Space>
              </Space>
            ) : (
              <Form form={form} layout="vertical" onValuesChange={onValuesChange} onFinish={(v) => send.mutate(v)}>
                <Row gutter={10}>
                  <Col span={9}>
                    <Form.Item name="currency" label="Currency received" rules={[{ required: true }]}>
                      <Select showSearch options={(s?.currencies || ['INR']).map((c) => ({ value: c, label: c }))}
                        onChange={(c) => form.setFieldsValue({ amount: c === 'INR' ? Math.round(p.amount_inr) : null })} />
                    </Form.Item>
                  </Col>
                  <Col span={15}>
                    <Form.Item noStyle shouldUpdate={(a, b) => a.currency !== b.currency}>
                      {({ getFieldValue }) => (
                        <Form.Item name="amount" label={`Amount received (${getFieldValue('currency') || 'INR'})`}
                          rules={[{ required: true, message: 'Enter the amount the doctor actually paid' }]}
                          extra={getFieldValue('currency') !== 'INR' ? `The CRM records ${fmtBoth(p.amount_inr)}. Enter what was actually paid in ${getFieldValue('currency')}.` : null}>
                          <InputNumber style={{ width: '100%' }} min={0.01} step={1} />
                        </Form.Item>
                      )}
                    </Form.Item>
                  </Col>
                </Row>
                <Row gutter={10}>
                  <Col span={12}>
                    <Form.Item name="payment_mode" label="Payment mode" rules={[{ required: true }]}>
                      <Select options={(s?.payment_modes || ['Link Transfer']).map((m) => ({ value: m, label: m }))} />
                    </Form.Item>
                  </Col>
                  <Col span={12}>
                    <Form.Item name="invoice_date" label="Invoice date" rules={[{ required: true }]}>
                      <DatePicker style={{ width: '100%' }} allowClear={false}
                        disabledDate={(d) => d && (d.isAfter(dayjs(), 'day') || (p.date && d.isBefore(dayjs(p.date), 'day')))} />
                    </Form.Item>
                  </Col>
                </Row>
                <Form.Item name="description" label="Description" rules={[{ required: true }]}><Input maxLength={80} /></Form.Item>
                <Form.Item name="received_from" label="Received from" rules={[{ required: true }]}><Input maxLength={120} /></Form.Item>
                <Collapse size="small" style={{ marginBottom: 12 }} items={[{ key: 'mail', label: 'Edit the email (optional)', children: (
                  <>
                    <Form.Item name="subject" label="Subject"><Input placeholder="Payment Receipt / Invoice <number> - MedFellow Academy" /></Form.Item>
                    <Form.Item name="message" label="Message"><Input.TextArea rows={6} placeholder="Leave empty to use the standard thank-you message" /></Form.Item>
                  </>) }]} />
                {!target.email && <Alert type="error" showIcon style={{ marginBottom: 12 }} message="This doctor has no email address in the CRM. Add it first." />}
                <Text type="secondary" style={{ display: 'block', fontSize: 12, marginBottom: 10 }}>
                  Number on sending: the next one for the invoice date (preview shows it), fixed once issued. It goes to {target.email || '—'} from your connected mailbox, with the PDF attached.
                </Text>
                <Popconfirm title="Issue and email this invoice?" description="Its number is fixed once issued."
                  okText="Send invoice" onConfirm={() => form.submit()} disabled={!target.email}>
                  <Button type="primary" size="large" block icon={<SendOutlined />} loading={send.isPending} disabled={!target.email}>
                    Issue and send invoice
                  </Button>
                </Popconfirm>
              </Form>
            )}
          </Col>
          <Col xs={24} lg={14}>
            <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
              <Text type="secondary" style={{ fontSize: 12 }}>PREVIEW: exactly what the doctor receives</Text>
              {!existing && <Button size="small" onClick={refreshPreview} loading={previewing}>Refresh preview</Button>}
            </div>
            <div style={{ border: '1px solid #e5e7eb', borderRadius: 8, height: 640, background: '#f5f5f5', position: 'relative', overflow: 'hidden' }}>
              {previewError && <Alert type="warning" showIcon message={previewError} style={{ margin: 12 }} />}
              {pdfUrl && !previewError && <iframe title="Invoice preview" src={`${pdfUrl}#toolbar=0&navpanes=0&view=FitH`} style={{ width: '100%', height: '100%', border: 0 }} />}
              {previewing && <div style={{ position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'rgba(255,255,255,.5)' }}><Spin /></div>}
            </div>
          </Col>
        </Row>
      )}
    </Modal>
  );
}
