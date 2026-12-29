import React, { useState } from 'react';
import { Modal, Button, DatePicker, Space, Typography } from 'antd';
import dayjs from 'dayjs';

const at10 = (days) => dayjs().add(days, 'day').hour(10).minute(0).second(0);
const QUICK = [{ label: 'Tomorrow', days: 1 }, { label: 'In 3 days', days: 3 }, { label: 'Next week', days: 7 }];

/**
 * Asked when a lead is saved with a working status (see NEEDS_FOLLOW_UP) but no next follow-up date.
 * Without a date nobody is reminded and the lead is forgotten. Mount it only while it is needed.
 */
export default function NextFollowUpModal({ name, status, saving, onSave, onCancel }) {
  const [date, setDate] = useState(null);
  return (
    <Modal
      open title="When is the next follow-up?" okText="Save" onCancel={onCancel} confirmLoading={saving}
      okButtonProps={{ disabled: !date }} onOk={() => onSave(date.toISOString())} width={440}
    >
      <Typography.Paragraph type="secondary">
        {name || 'This lead'} is marked <b>{status}</b>, so it needs a next follow-up date. Nothing is saved until you pick one.
      </Typography.Paragraph>
      <Space wrap style={{ marginBottom: 10 }}>
        {QUICK.map((q) => (
          <Button key={q.days} type={date && date.isSame(at10(q.days), 'day') ? 'primary' : 'default'} onClick={() => setDate(at10(q.days))}>{q.label}</Button>
        ))}
      </Space>
      <DatePicker
        showTime={{ format: 'hh:mm A', use12Hours: true }} format="DD/MM/YYYY, hh:mm A" style={{ width: '100%' }}
        value={date} onChange={setDate} disabledDate={(d) => d && d < dayjs().startOf('day')} placeholder="Or pick a date and time"
      />
    </Modal>
  );
}
