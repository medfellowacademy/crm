import React from 'react';
import { Card, Table, Tag, Typography } from 'antd';
import { useQuery } from '@tanstack/react-query';
import { followupsAPI } from '../../api/api';

const num = (v) => (v || 0).toLocaleString('en-IN');

/** Team view for leaders: who has late leads, and who has leads nobody will be reminded about. */
export default function TeamBehindCard({ selected, onSelect }) {
  const { data, isLoading, isError } = useQuery({
    queryKey: ['followups-team'],
    queryFn: () => followupsAPI.team().then((r) => r.data),
    staleTime: 2 * 60 * 1000,
  });
  const people = data?.people || [];
  const columns = [
    { title: 'Person', dataIndex: 'name', render: (n) => <b>{n}</b> },
    { title: 'Late', dataIndex: 'overdue', align: 'right', sorter: (a, b) => a.overdue - b.overdue, render: (v) => <span style={{ color: v ? '#cf1322' : undefined, fontWeight: 600 }}>{num(v)}</span> },
    { title: 'Late over 30 days', dataIndex: 'over_30', align: 'right', sorter: (a, b) => a.over_30 - b.over_30, render: num },
    { title: 'Oldest', dataIndex: 'oldest_days', align: 'right', sorter: (a, b) => a.oldest_days - b.oldest_days, render: (v) => (v ? `${num(v)} days` : '—') },
    { title: 'Due today', dataIndex: 'today', align: 'right', sorter: (a, b) => a.today - b.today, render: num },
    { title: 'No next step', dataIndex: 'unscheduled', align: 'right', sorter: (a, b) => a.unscheduled - b.unscheduled, render: (v) => (v ? <Tag color="orange" style={{ margin: 0 }}>{num(v)}</Tag> : 0) },
  ];
  return (
    <Card size="small" title="Who is behind" style={{ marginBottom: 16 }}
      extra={<Typography.Text type="secondary" style={{ fontSize: 12 }}>Click a person to see their list</Typography.Text>}>
      {isError ? <Typography.Text type="secondary">Couldn't load the team summary. Refresh to try again.</Typography.Text> : (
        <Table
          size="small" rowKey="name" loading={isLoading} dataSource={people} columns={columns} scroll={{ x: 'max-content' }}
          pagination={people.length > 8 ? { pageSize: 8, size: 'small', showSizeChanger: false } : false}
          onRow={(p) => ({
            onClick: () => onSelect(p.name === selected || p.name === 'Unassigned' ? undefined : p.name),
            style: { cursor: 'pointer', background: p.name === selected ? '#fff1e5' : undefined },
          })}
        />
      )}
    </Card>
  );
}
