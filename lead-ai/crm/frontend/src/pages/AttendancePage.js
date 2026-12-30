import React, { useState, useMemo } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Card, Button, Tag, Table, Typography, Space, Alert, Spin, Tabs, DatePicker,
  Empty, Select, Row, Col, Statistic, Tooltip, message, Input,
} from 'antd';
import {
  LoginOutlined, LogoutOutlined, EnvironmentOutlined, ClockCircleOutlined,
  DownloadOutlined, FileTextOutlined,
  TeamOutlined, CalendarOutlined, PlusOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { attendanceAPI, usersAPI, restrictionsAPI } from '../api/api';

const { Title, Text } = Typography;
const { Option } = Select;

const STATUS_TAG = {
  present:             { color: 'green',   label: 'Present' },
  late:                { color: 'orange',  label: 'Late' },
  left_early:          { color: 'gold',    label: 'Left Early' },
  late_and_left_early: { color: 'red',     label: 'Late & Left Early' },
  half_day:            { color: 'cyan',    label: 'Half Day' },
  absent:              { color: 'default', label: 'Absent' },
  week_off:            { color: 'purple',  label: 'Week Off' },
  festival:            { color: 'magenta', label: 'Festival' },
};

const fmtTime = (iso) => iso ? dayjs(iso).format('hh:mm A') : '—';

// Same rule as payroll_run.py: 4 hours or less is half a day, unless an admin marked the day by hand.
const dayStatus = (rec) => {
  if (!rec) return null;
  if (!rec.marked_by && rec.status !== 'absent' && rec.check_in_at && rec.check_out_at
      && dayjs(rec.check_out_at).diff(dayjs(rec.check_in_at)) <= 4 * 3600 * 1000) return 'half_day';
  return rec.status;
};

function hoursWorked(checkIn, checkOut) {
  if (!checkIn || !checkOut) return '—';
  const diff = dayjs(checkOut).diff(dayjs(checkIn), 'minute');
  if (diff <= 0) return '—';
  return `${Math.floor(diff / 60)}h ${diff % 60}m`;
}

function getCurrentLocation() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) {
      reject(new Error('Your browser does not support location services.'));
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude }),
      (err) => reject(new Error(
        err.code === err.PERMISSION_DENIED
          ? 'Location permission denied. Please allow location access to check in/out.'
          : 'Could not determine your location. Please try again.'
      )),
      { enableHighAccuracy: true, timeout: 15000 }
    );
  });
}

// ── Self Attendance ─────────────────────────────────────────────────────────
function SelfAttendance() {
  const queryClient = useQueryClient();
  const [actionError, setActionError] = useState('');

  const { data, isLoading } = useQuery({
    queryKey: ['attendance-today'],
    queryFn: () => attendanceAPI.today().then(res => res.data),
  });

  const { data: history = [] } = useQuery({
    queryKey: ['attendance-history'],
    queryFn: () => attendanceAPI.history(30).then(res => res.data),
  });

  const checkInMutation = useMutation({
    mutationFn: async () => {
      const { lat, lng } = await getCurrentLocation();
      return attendanceAPI.checkIn(lat, lng);
    },
    onSuccess: () => {
      setActionError('');
      queryClient.invalidateQueries({ queryKey: ['attendance-today'] });
      queryClient.invalidateQueries({ queryKey: ['attendance-history'] });
    },
    onError: (err) => setActionError(err.response?.data?.detail || err.message || 'Check-in failed'),
  });

  const checkOutMutation = useMutation({
    mutationFn: async () => {
      const { lat, lng } = await getCurrentLocation();
      return attendanceAPI.checkOut(lat, lng);
    },
    onSuccess: () => {
      setActionError('');
      queryClient.invalidateQueries({ queryKey: ['attendance-today'] });
      queryClient.invalidateQueries({ queryKey: ['attendance-history'] });
    },
    onError: (err) => setActionError(err.response?.data?.detail || err.message || 'Check-out failed'),
  });

  const record        = data?.record;
  const hasCheckedIn  = !!record?.check_in_at;
  const hasCheckedOut = !!record?.check_out_at;

  const historyColumns = [
    { title: 'Date',      dataIndex: 'date',         key: 'date',         render: (d) => dayjs(d).format('DD/MM/YYYY') },
    { title: 'Check In',  dataIndex: 'check_in_at',  key: 'check_in_at',  render: fmtTime },
    { title: 'Check Out', dataIndex: 'check_out_at', key: 'check_out_at', render: fmtTime },
    { title: 'Hours',     key: 'hours',              render: (_, r) => hoursWorked(r.check_in_at, r.check_out_at) },
    {
      title: 'Status', key: 'status',
      render: (_, r) => { const s = dayStatus(r); return <Tag color={STATUS_TAG[s]?.color || 'default'}>{STATUS_TAG[s]?.label || s}</Tag>; },
    },
  ];

  return (
    <div>
      <Card style={{ marginBottom: 24 }}>
        {isLoading ? <Spin /> : (
          <>
            <div style={{ marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
              <div>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  <ClockCircleOutlined /> Office hours: {data?.office_hours}
                </Text>
                <div style={{ fontSize: 12, color: '#8c8c8c' }}>
                  <EnvironmentOutlined /> You must be within {data?.office_radius_m}m of the office to check in/out
                </div>
              </div>
              {record?.status && (
                <Tag color={STATUS_TAG[record.status]?.color} style={{ fontSize: 13, padding: '4px 12px' }}>
                  {STATUS_TAG[record.status]?.label}
                </Tag>
              )}
            </div>

            <Space size={32} style={{ marginBottom: 20 }}>
              <div>
                <div style={{ fontSize: 12, color: '#8c8c8c' }}>Check In</div>
                <div style={{ fontSize: 22, fontWeight: 700 }}>{fmtTime(record?.check_in_at)}</div>
              </div>
              <div>
                <div style={{ fontSize: 12, color: '#8c8c8c' }}>Check Out</div>
                <div style={{ fontSize: 22, fontWeight: 700 }}>{fmtTime(record?.check_out_at)}</div>
              </div>
            </Space>

            {actionError && (
              <Alert type="error" showIcon message={actionError} style={{ marginBottom: 16 }} closable onClose={() => setActionError('')} />
            )}

            <Space>
              <Button type="primary" size="large" icon={<LoginOutlined />}
                loading={checkInMutation.isPending} disabled={hasCheckedIn}
                onClick={() => checkInMutation.mutate()}>
                {hasCheckedIn ? 'Checked In' : 'Check In'}
              </Button>
              <Button size="large" icon={<LogoutOutlined />}
                loading={checkOutMutation.isPending} disabled={!hasCheckedIn || hasCheckedOut}
                onClick={() => checkOutMutation.mutate()}>
                {hasCheckedOut ? 'Checked Out' : 'Check Out'}
              </Button>
            </Space>
          </>
        )}
      </Card>

      <Card title="Attendance History (Last 30 Days)">
        {history.length === 0
          ? <Empty description="No attendance records yet" />
          : <Table columns={historyColumns} dataSource={history} rowKey="id" pagination={{ pageSize: 10 }} size="small" />
        }
      </Card>
    </div>
  );
}

const STATUSES = [
  { value: 'present',             label: 'Present' },
  { value: 'late',                label: 'Late' },
  { value: 'left_early',          label: 'Left Early' },
  { value: 'late_and_left_early', label: 'Late & Left Early' },
  { value: 'half_day',            label: 'Half Day' },
  { value: 'absent',              label: 'Absent' },
];

// ── Team Attendance ─────────────────────────────────────────────────────────
function TeamAttendance() {
  const queryClient = useQueryClient();
  const [dateRange,     setDateRange]     = useState([dayjs().startOf('month'), dayjs()]);
  const [selectedUser,  setSelectedUser]  = useState(null);
  const [saving,        setSaving]        = useState(null); // `${user_email}-${date}` key

  const dateFrom = dateRange[0]?.format('YYYY-MM-DD');
  const dateTo   = dateRange[1]?.format('YYYY-MM-DD');

  const { data: usersData = [] } = useQuery({
    queryKey: ['users-all'],
    queryFn: () => usersAPI.getAll().then(r => r.data?.users || r.data || []),
  });

  const { data: festivals = [] } = useQuery({
    queryKey: ['festivals', dateFrom, dateTo],
    queryFn: () => attendanceAPI.listFestivals(dateFrom, dateTo).then(r => r.data),
    enabled: !!(dateFrom && dateTo),
  });
  const festivalMap = useMemo(
    () => Object.fromEntries((festivals || []).map(f => [f.date, f.name])),
    [festivals],
  );

  // Use the report endpoint — returns all users' records when no user_email given (admin)
  const { data: reportData, isLoading } = useQuery({
    queryKey: ['team-report', dateFrom, dateTo, selectedUser],
    queryFn: () => attendanceAPI.report(dateFrom, dateTo, selectedUser || undefined).then(r => r.data),
    enabled: !!(dateFrom && dateTo),
  });

  // Build rows: if a user is selected, fill every day in range (including absent/sunday).
  // If no user selected, show all records that exist across all users.
  const tableRows = useMemo(() => {
    const records = reportData?.records || [];
    if (selectedUser) {
      const byDate = {};
      records.forEach(r => { byDate[r.date] = r; });
      const emp = usersData.find(u => u.email === selectedUser);
      const rows = [];
      let cur = dateRange[0].startOf('day');
      const end = dateRange[1].startOf('day');
      while (!cur.isAfter(end)) {
        const ds = cur.format('YYYY-MM-DD');
        const isSun = cur.day() === 0;
        const isFest = !!festivalMap[ds];
        const rec = byDate[ds];
        rows.push({
          key: ds, date: ds, isSunday: isSun, isFestival: isFest, festivalName: festivalMap[ds],
          user_email:  selectedUser,
          user_name:   emp?.full_name || selectedUser,
          role:        emp?.role || '',
          status:      isFest ? 'festival' : (dayStatus(rec) || (isSun ? 'week_off' : 'absent')),
          check_in_at:  rec?.check_in_at  || null,
          check_out_at: rec?.check_out_at || null,
        });
        cur = cur.add(1, 'day');
      }
      return rows;
    }
    // All users — show every record that exists, sorted date desc then name
    return records
      .slice()
      .sort((a, b) => b.date.localeCompare(a.date) || (a.user_name || '').localeCompare(b.user_name || ''))
      .map(r => ({
        key: `${r.user_email}-${r.date}`,
        isSunday: dayjs(r.date).day() === 0,
        isFestival: !!festivalMap[r.date],
        festivalName: festivalMap[r.date],
        ...r,
        status: dayStatus(r),
      }));
  }, [reportData, selectedUser, dateRange, usersData, festivalMap]);

  const markMutation = useMutation({
    mutationFn: (payload) => attendanceAPI.adminMark(payload),
    onSuccess: (_, vars) => {
      message.success(`${vars.user_name} marked as ${STATUS_TAG[vars.status]?.label || vars.status}.`);
      setSaving(null);
      queryClient.invalidateQueries({ queryKey: ['team-report'] });
    },
    onError: (e) => { setSaving(null); message.error('Failed: ' + (e?.response?.data?.detail || e.message)); },
  });

  const handleMark = (row, status) => {
    const k = `${row.user_email}-${row.date}`;
    setSaving(k);
    markMutation.mutate({
      user_email:   row.user_email,
      user_name:    row.user_name,
      date:         row.date,
      status,
    });
  };

  const columns = [
    ...(!selectedUser ? [{ title: 'Employee', dataIndex: 'user_name', key: 'user_name', width: 160,
        filters: usersData.map(u => ({ text: u.full_name, value: u.full_name })),
        onFilter: (val, r) => r.user_name === val,
    }] : []),
    {
      title: 'Date', dataIndex: 'date', key: 'date', width: 160,
      render: (d, r) => (
        <Tooltip title={r.isFestival ? r.festivalName : undefined}>
          <span style={{
            color: r.isFestival ? '#c41d7f' : r.isSunday ? '#722ed1' : undefined,
            fontWeight: (r.isFestival || r.isSunday) ? 600 : undefined,
          }}>
            {dayjs(d).format('DD/MM/YYYY (ddd)')}
          </span>
        </Tooltip>
      ),
    },
    { title: 'Check In',  dataIndex: 'check_in_at',  key: 'check_in_at',  width: 95, render: fmtTime },
    { title: 'Check Out', dataIndex: 'check_out_at', key: 'check_out_at', width: 95, render: fmtTime },
    { title: 'Hours', key: 'hours', width: 80, render: (_, r) => hoursWorked(r.check_in_at, r.check_out_at) },
    {
      title: 'Mark Attendance', key: 'mark',
      render: (_, row) => {
        if (row.isFestival) return <Tag color="magenta">{row.festivalName ? `Festival — ${row.festivalName}` : 'Festival'}</Tag>;
        if (row.isSunday) return <Tag color="purple">Week Off</Tag>;
        const k = `${row.user_email}-${row.date}`;
        return (
          <Space size={4} wrap>
            {STATUSES.map(s => (
              <Button
                key={s.value} size="small"
                type={row.status === s.value ? 'primary' : 'default'}
                danger={s.value === 'absent' && row.status === s.value}
                loading={saving === k}
                onClick={() => handleMark(row, s.value)}
                style={row.status !== s.value ? { opacity: 0.65 } : {}}
              >
                {s.label}
              </Button>
            ))}
          </Space>
        );
      },
    },
  ];

  return (
    <Card title={<Space><TeamOutlined />Team Attendance</Space>}>
      {/* ── Filters ── */}
      <Space wrap style={{ marginBottom: 16 }}>
        <div>
          <div style={{ fontSize: 11, color: '#8c8c8c', marginBottom: 4 }}>Date Range</div>
          <DatePicker.RangePicker
            value={dateRange}
            onChange={(r) => r && r[0] && r[1] && setDateRange(r)}
            allowClear={false}
            presets={[
              { label: 'Today',      value: [dayjs(), dayjs()] },
              { label: 'This Week',  value: [dayjs().startOf('week'), dayjs()] },
              { label: 'This Month', value: [dayjs().startOf('month'), dayjs()] },
              { label: 'Last Month', value: [dayjs().subtract(1,'month').startOf('month'), dayjs().subtract(1,'month').endOf('month')] },
              { label: 'Last 7 Days', value: [dayjs().subtract(6,'day'), dayjs()] },
            ]}
          />
        </div>
        <div>
          <div style={{ fontSize: 11, color: '#8c8c8c', marginBottom: 4 }}>Employee</div>
          <Select
            style={{ width: 220 }} placeholder="All employees" allowClear
            value={selectedUser} onChange={setSelectedUser}
            showSearch optionFilterProp="label"
          >
            {usersData.map(u => (
              <Option key={u.email} value={u.email} label={u.full_name}>{u.full_name}</Option>
            ))}
          </Select>
        </div>
        {tableRows.length > 0 && (
          <div style={{ marginTop: 20, fontSize: 12, color: '#8c8c8c' }}>
            {tableRows.length} record{tableRows.length !== 1 ? 's' : ''}
            {selectedUser && (
              <> &nbsp;·&nbsp;
                Present: <b style={{ color: '#389e0d' }}>{tableRows.filter(r => ['present','late','left_early','late_and_left_early','half_day'].includes(r.status)).length}</b>
                &nbsp;· Absent: <b style={{ color: '#ff4d4f' }}>{tableRows.filter(r => r.status === 'absent').length}</b>
              </>
            )}
          </div>
        )}
      </Space>

      {isLoading ? <Spin /> : tableRows.length === 0
        ? <Empty description="No attendance records for this selection." />
        : (
          <Table
            columns={columns} dataSource={tableRows} rowKey="key"
            size="small"
            pagination={{ pageSize: 31, showSizeChanger: true, pageSizeOptions: ['15','31','62','100'] }}
            scroll={{ x: 950 }}
            rowClassName={r => r.isSunday ? 'ant-table-row-sunday' : ''}
          />
        )
      }
    </Card>
  );
}

// ── Reports ─────────────────────────────────────────────
function AttendanceReport() {
  const currentUser = JSON.parse(localStorage.getItem('user') || '{}');
  const isAdmin     = currentUser.role === 'Super Admin';

  const [dateRange,           setDateRange]           = useState([dayjs().startOf('month'), dayjs()]);
  const [selectedUser,        setSelectedUser]        = useState(isAdmin ? null : currentUser.email);
  const [festivalDate,        setFestivalDate]        = useState(null);
  const [festivalName,        setFestivalName]        = useState('');

  const { data: usersData } = useQuery({
    queryKey: ['users-all'],
    queryFn:  () => usersAPI.getAll().then(r => r.data?.users || r.data || []),
    enabled:  isAdmin,
  });

  const dateFrom = dateRange[0]?.format('YYYY-MM-DD');
  const dateTo   = dateRange[1]?.format('YYYY-MM-DD');

  const { data: festivals = [], refetch: refetchFestivals } = useQuery({
    queryKey: ['festivals', dateFrom, dateTo],
    queryFn:  () => attendanceAPI.listFestivals(dateFrom, dateTo).then(r => r.data),
    enabled:  !!(dateFrom && dateTo),
  });
  const festivalMap = useMemo(
    () => Object.fromEntries((festivals || []).map(f => [f.date, f.name])),
    [festivals],
  );

  const { data: reportData, isLoading } = useQuery({
    queryKey: ['attendance-report', dateFrom, dateTo, selectedUser],
    queryFn:  () => attendanceAPI.report(dateFrom, dateTo, selectedUser || undefined).then(r => r.data),
    enabled:  !!(dateFrom && dateTo),
  });

  const handleAddFestival = async () => {
    if (!festivalDate) { message.warning('Pick a date.'); return; }
    if (!festivalName.trim()) { message.warning('Enter a festival name.'); return; }
    try {
      await attendanceAPI.addFestival({ date: festivalDate.format('YYYY-MM-DD'), name: festivalName.trim() });
      message.success('Festival added — this date is now a paid day for everyone.');
      setFestivalDate(null);
      setFestivalName('');
      refetchFestivals();
    } catch (e) { message.error('Failed: ' + (e?.response?.data?.detail || e.message)); }
  };

  const handleDeleteFestival = async (id) => {
    try {
      await attendanceAPI.deleteFestival(id);
      refetchFestivals();
    } catch (e) { message.error('Failed: ' + (e?.response?.data?.detail || e.message)); }
  };

  const dailyList = useMemo(() => {
    if (!dateRange[0] || !dateRange[1]) return [];
    const records = reportData?.records || [];
    const today   = dayjs();
    const byDate  = {};
    records.forEach(r => { byDate[r.date] = r; });
    const rows = [];
    let cur = dateRange[0].startOf('day');
    const end = dateRange[1].startOf('day');
    while (!cur.isAfter(end)) {
      const dateStr  = cur.format('YYYY-MM-DD');
      const isSun    = cur.day() === 0;
      const isFest   = !!festivalMap[dateStr];
      const isFuture = cur.isAfter(today, 'day');
      const rec      = byDate[dateStr];
      rows.push({
        key: dateStr, date: dateStr, dayName: cur.format('ddd'),
        isSunday: isSun, isFestival: isFest, festivalName: festivalMap[dateStr], isFuture,
        status:       isFest ? 'festival' : isSun ? 'week_off' : isFuture ? null : (dayStatus(rec) || 'absent'),
        check_in_at:  rec?.check_in_at  || null,
        check_out_at: rec?.check_out_at || null,
      });
      cur = cur.add(1, 'day');
    }
    return rows;
  }, [reportData, dateRange, festivalMap]);

  const summary = useMemo(() => {
    const working       = dailyList.filter(r => !r.isFuture).length;  // ALL days incl. Sundays
    const weekOffs      = dailyList.filter(r => r.isSunday && !r.isFestival && !r.isFuture).length;
    const festivalDays  = dailyList.filter(r => r.isFestival && !r.isFuture).length;
    const present       = dailyList.filter(r => r.status === 'present').length;
    const late          = dailyList.filter(r => r.status === 'late').length;
    const leftEarly     = dailyList.filter(r => r.status === 'left_early').length;
    const lateLeftEarly = dailyList.filter(r => r.status === 'late_and_left_early').length;
    const halfDays      = dailyList.filter(r => r.status === 'half_day').length;
    const absent        = dailyList.filter(r => r.status === 'absent').length;
    const attended      = present + late + leftEarly + lateLeftEarly + halfDays * 0.5 + weekOffs + festivalDays;
    const lateDays      = late + lateLeftEarly;   // a late arrival counts as late even if they also left early
    return { working, weekOffs, festivalDays, present, late, leftEarly, lateLeftEarly, halfDays, lateDays, absent, attended };
  }, [dailyList]);

  const handleDownloadCSV = async () => {
    if (!dateFrom || !dateTo) return;
    try {
      const res = await attendanceAPI.exportCsv(dateFrom, dateTo, selectedUser || undefined);
      const url = URL.createObjectURL(new Blob([res.data], { type: 'text/csv' }));
      const a   = document.createElement('a');
      a.href     = url;
      a.download = `attendance_${dateFrom}_to_${dateTo}${selectedUser ? '_' + selectedUser.split('@')[0] : ''}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) { console.error('CSV export failed', e); }
  };

  const tableColumns = [
    {
      title: 'Date', dataIndex: 'date', key: 'date', width: 120,
      render: (d, r) => (
        <Tooltip title={r.isFestival ? r.festivalName : undefined}>
          <span style={{ color: r.isFestival ? '#c41d7f' : r.isSunday ? '#722ed1' : undefined }}>
            {dayjs(d).format('DD/MM')}
          </span>
        </Tooltip>
      ),
    },
    {
      title: 'Day', dataIndex: 'dayName', key: 'dayName', width: 60,
      render: (d, r) => <span style={{ color: r.isFestival ? '#c41d7f' : r.isSunday ? '#722ed1' : undefined }}>{d}</span>,
    },
    {
      title: 'Status', dataIndex: 'status', key: 'status', width: 160,
      render: (s, r) => {
        if (r.isFuture || !s) return <Text type="secondary">—</Text>;
        if (r.isFestival) return <Tag color="magenta">{r.festivalName ? `Festival — ${r.festivalName}` : 'Festival'}</Tag>;
        return <Tag color={STATUS_TAG[s]?.color || 'default'}>{STATUS_TAG[s]?.label || s}</Tag>;
      },
    },
    { title: 'Check In',  dataIndex: 'check_in_at',  key: 'check_in_at',  width: 110, render: fmtTime },
    { title: 'Check Out', dataIndex: 'check_out_at', key: 'check_out_at', width: 110, render: fmtTime },
    { title: 'Hours', key: 'hours', width: 90, render: (_, r) => hoursWorked(r.check_in_at, r.check_out_at) },
  ];

  return (
    <div>
      {/* ── Filters ── */}
      <Card style={{ marginBottom: 16 }}>
        <Space wrap>
          <div>
            <div style={{ fontSize: 11, color: '#8c8c8c', marginBottom: 4 }}>Date Range</div>
            <DatePicker.RangePicker
              value={dateRange}
              onChange={(range) => range && range[0] && range[1] && setDateRange(range)}
              disabledDate={(d) => d && d > dayjs().endOf('day')}
              allowClear={false}
              presets={[
                { label: 'This Month',   value: [dayjs().startOf('month'), dayjs()] },
                { label: 'Last Month',   value: [dayjs().subtract(1, 'month').startOf('month'), dayjs().subtract(1, 'month').endOf('month')] },
                { label: 'Last 7 Days',  value: [dayjs().subtract(6, 'day'), dayjs()] },
                { label: 'Last 30 Days', value: [dayjs().subtract(29, 'day'), dayjs()] },
                { label: 'This Week',    value: [dayjs().startOf('week'), dayjs()] },
              ]}
            />
          </div>
          {isAdmin && (
            <div>
              <div style={{ fontSize: 11, color: '#8c8c8c', marginBottom: 4 }}>Employee</div>
              <Select
                style={{ width: 220 }} placeholder="All employees" allowClear
                value={selectedUser} onChange={setSelectedUser} showSearch optionFilterProp="label"
              >
                {(usersData || []).map(u => (
                  <Option key={u.email} value={u.email} label={u.full_name}>
                    {u.full_name} <Text type="secondary" style={{ fontSize: 11 }}>({u.role})</Text>
                  </Option>
                ))}
              </Select>
            </div>
          )}
          <div style={{ marginTop: 20 }}>
            <Button icon={<DownloadOutlined />} onClick={handleDownloadCSV}>Download CSV</Button>
          </div>
        </Space>
      </Card>

      {/* ── Festivals / Holidays ── */}
      <Card
        size="small"
        title={<Space><CalendarOutlined />Festivals / Holidays <Text type="secondary" style={{ fontSize: 12, fontWeight: 400 }}>— a paid day for every employee</Text></Space>}
        style={{ marginBottom: 16 }}
      >
        {isAdmin && (
          <Space wrap align="end" style={{ marginBottom: festivals.length ? 12 : 0 }}>
            <div>
              <div style={{ fontSize: 11, color: '#8c8c8c', marginBottom: 4 }}>Date</div>
              <DatePicker
                value={festivalDate}
                onChange={setFestivalDate}
                placeholder="Pick a date"
              />
            </div>
            <div>
              <div style={{ fontSize: 11, color: '#8c8c8c', marginBottom: 4 }}>Festival name</div>
              <Input
                style={{ width: 220 }}
                placeholder="e.g. Diwali"
                value={festivalName}
                onChange={e => setFestivalName(e.target.value)}
                onPressEnter={handleAddFestival}
              />
            </div>
            <Button type="primary" icon={<PlusOutlined />} onClick={handleAddFestival}>Add</Button>
          </Space>
        )}
        <div>
          {festivals.length === 0
            ? <Text type="secondary" style={{ fontSize: 12 }}>No festivals in this date range.</Text>
            : festivals.map(f => (
                <Tag
                  key={f.id}
                  color="magenta"
                  closable={isAdmin}
                  onClose={(e) => { e.preventDefault(); handleDeleteFestival(f.id); }}
                  style={{ marginBottom: 4 }}
                >
                  {dayjs(f.date).format('DD/MM/YYYY')} — {f.name}
                </Tag>
              ))
          }
        </div>
      </Card>

      {/* ── Summary stats ── */}
      <Row gutter={12} style={{ marginBottom: 16 }}>
        {[
          { label: 'Total Days',       value: summary.working,                           color: '#1890ff' },
          { label: 'Days Came',        value: summary.present + summary.late + summary.leftEarly + summary.lateLeftEarly + summary.halfDays, color: '#52c41a' },
          { label: 'Week Offs (Sun)',  value: summary.weekOffs,                          color: '#722ed1' },
          { label: 'Festivals (paid)', value: summary.festivalDays,                      color: '#c41d7f' },
          { label: 'Late',             value: summary.late,                              color: '#fa8c16' },
          { label: 'Left Early',       value: summary.leftEarly + summary.lateLeftEarly, color: '#fadb14' },
          { label: 'Half Days',        value: summary.halfDays,                          color: '#13c2c2' },
          { label: 'Absent',           value: summary.absent,                            color: '#ff4d4f' },
        ].map(s => (
          <Col key={s.label} xs={12} sm={8} md={4} style={{ marginBottom: 8 }}>
            <Card size="small" bodyStyle={{ padding: '12px 16px' }}>
              <Statistic
                title={<span style={{ fontSize: 11 }}>{s.label}</span>}
                value={s.value}
                valueStyle={{ color: s.color, fontSize: 22, fontWeight: 700 }}
              />
            </Card>
          </Col>
        ))}
      </Row>
      {/* payable days = days came + week offs */}
      <div style={{ marginBottom: 12, fontSize: 13, color: '#595959' }}>
        <span style={{ fontWeight: 600 }}>Payable days:</span>{' '}
        {summary.present + summary.late + summary.leftEarly + summary.lateLeftEarly} full days
        {summary.halfDays > 0 && <> + {summary.halfDays} half</>}
        {summary.weekOffs > 0 && <> + {summary.weekOffs} week off</>}
        {summary.festivalDays > 0 && <> + {summary.festivalDays} festival</>}
        {' '}= <span style={{ fontWeight: 700, color: '#389e0d' }}>{summary.attended}</span>
        {' '}out of {summary.working} total days
        {summary.absent > 0 && <span style={{ color: '#ff4d4f' }}> · {summary.absent} absent</span>}
      </div>

      {/* ── Daily table ── */}
      <Card
        title={<Space><CalendarOutlined />{dateRange[0]?.format('DD/MM/YYYY')} → {dateRange[1]?.format('DD/MM/YYYY')} — Attendance Report</Space>}
        style={{ marginBottom: 16 }}
      >
        {isLoading ? <Spin /> : dailyList.length === 0 ? <Empty description="No data" /> : (
          <Table
            columns={tableColumns} dataSource={dailyList} rowKey="key"
            size="small" pagination={false}
            rowClassName={(r) => r.isSunday ? 'ant-table-row-sunday' : ''}
            scroll={{ y: 420 }}
          />
        )}
      </Card>

    </div>
  );
}

// ── Page ─────────────────────────────────────────────────────────────────────
export default function AttendancePage() {
  const currentUser = JSON.parse(localStorage.getItem('user') || '{}');
  const isAdmin     = currentUser.role === 'Super Admin';

  // Switches an administrator has placed on this account (enforced server-side;
  // this just hides what would only error out).
  const { data: flags = [] } = useQuery({
    queryKey: ['restrictions-me'],
    queryFn: () => restrictionsAPI.me().then(r => r.data.flags),
    staleTime: 60 * 1000,
  });
  const noTeamAttendance = flags.includes('hide_team_attendance');

  // Everyone gets their own check-in / history; Team Attendance and Reports are
  // Super Admin only. Salaries are on the Payroll page.
  const items = [
    { key: 'self', label: <Space><ClockCircleOutlined />My Attendance</Space>, children: <SelfAttendance /> },
  ];
  if (isAdmin) {
    if (!noTeamAttendance) {
      items.push(
        { key: 'team',    label: <Space><TeamOutlined />Team Attendance</Space>, children: <TeamAttendance /> },
        { key: 'reports', label: <Space><FileTextOutlined />Reports</Space>,      children: <AttendanceReport /> },
      );
    }
  }
  const hiddenNote = noTeamAttendance && (isAdmin ? 'team attendance and reports' : 'attendance history and reports');

  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Title level={3} style={{ margin: 0 }}>
          <EnvironmentOutlined style={{ marginRight: 8 }} />Attendance
        </Title>
        <Text type="secondary">Check in/out at the office and view reports.</Text>
      </div>
      {hiddenNote && (
        <Alert type="info" showIcon style={{ marginBottom: 16 }}
          message={`Access to ${hiddenNote} has been restricted by an administrator.`} />
      )}
      <Tabs items={items} />
    </div>
  );
}
