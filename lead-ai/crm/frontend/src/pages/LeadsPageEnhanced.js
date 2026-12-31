import React, { useState, useRef, useCallback, useMemo, useEffect } from 'react';
import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import {
  Table, Button, Tag, Progress, Space, Input, Select, DatePicker,
  Drawer, Form, message, Row, Col, Card, Statistic, Avatar, Tooltip,
  Dropdown, Segmented, Empty, Typography, Divider, Checkbox, Popover,
  Radio, InputNumber, Alert, Modal, Upload, Steps, Badge, AutoComplete, Collapse,
} from 'antd';
import { COUNTRIES, COUNTRY_DIAL_CODES } from '../config/countries';
import {
  PlusOutlined, SearchOutlined, FilterOutlined, WhatsAppOutlined,
  MailOutlined, EyeOutlined, DeleteOutlined, ReloadOutlined,
  DownloadOutlined, UserOutlined, PhoneOutlined, GlobalOutlined,
  BookOutlined, CalendarOutlined, EditOutlined, MoreOutlined,
  StarOutlined, FireOutlined, ThunderboltOutlined, TeamOutlined,
  ClockCircleOutlined, SyncOutlined, ExportOutlined, ImportOutlined,
  CheckCircleOutlined, CloseCircleOutlined, UploadOutlined,
  WarningOutlined, FunnelPlotOutlined, MessageOutlined, SettingOutlined,
} from '@ant-design/icons';
import ChatDrawer from '../components/ChatDrawer';
import NextFollowUpModal from '../components/leads/NextFollowUpModal';
import { whatsappUrl } from '../utils/whatsapp';
import DuplicateDetectionModal from '../components/leads/DuplicateDetectionModal';
import FieldMappingModal from '../components/leads/FieldMappingModal';
import WhatsAppTemplateDrawer from '../components/whatsapp/WhatsAppTemplateDrawer';
import EnrollmentModal from '../components/leads/EnrollmentModal';
import SubmissionTimeline from '../components/leads/SubmissionTimeline';
import {
  STATUS_OPTIONS, SOURCE_OPTIONS, STATUS_COLOR_MAP,
  isTerminalStatus, normalizeSource,
  missingFollowUp,
} from '../config/leadEnums';
import { isFeatureEnabled } from '../config/featureFlags';
import EmailComposeModal from '../components/email/EmailComposeModal';
import { leadsAPI, coursesAPI, counselorsAPI, usersAPI, duplicatesAPI, decayAPI, exportAPI, preferencesAPI } from '../api/api';
import { useAuth } from '../context/AuthContext';
import dayjs from 'dayjs';
import relativeTime from 'dayjs/plugin/relativeTime';
import isBetween from 'dayjs/plugin/isBetween';
import * as XLSX from 'xlsx';

dayjs.extend(relativeTime);
dayjs.extend(isBetween);

// Safely parse a date string from the server.
// Supabase may return timestamps without a timezone indicator, e.g.
// "2026-04-30T07:00:00" instead of "2026-04-30T07:00:00Z".
// Without the Z, dayjs treats it as LOCAL time, which would be wrong
// for a UTC-stored value. This helper always appends Z when no offset present.
const parseDate = (s) => {
  if (!s) return null;
  const str = String(s);
  const hasOffset = str.endsWith('Z') || /[+-]\d{2}:\d{2}$/.test(str);
  return dayjs(hasOffset ? str : str + 'Z');
};

const { RangePicker } = DatePicker;
const { Option } = Select;
const { Text, Title } = Typography;
const { Dragger } = Upload;

// TERMINAL_STATUSES / isTerminalStatus / STATUS_OPTIONS / SOURCE_OPTIONS /
// STATUS_COLOR_MAP / normalizeSource now come from ../config/leadEnums
// (single frontend copy, mirrors backend/constants.py).
const isActiveOverdue = (lead) =>
  !!lead?.follow_up_date &&
  !isTerminalStatus(lead.status) &&
  parseDate(lead.follow_up_date).isBefore(dayjs(), 'day');

// How often the overdue-leads reminder pops up on the Leads page.
const OVERDUE_REMINDER_MS = 30 * 60 * 1000;

// ── Date filter helper ──────────────────────────────────────────────────────
const makeDateFilter = (fieldKey) => ({
  filterDropdown: ({ setSelectedKeys, selectedKeys, confirm, clearFilters }) => {
    const [mode, setMode] = useState(selectedKeys[0]?.mode || 'all');
    const [date, setDate] = useState(selectedKeys[0]?.date ? dayjs(selectedKeys[0].date) : null);
    const [range, setRange] = useState(
      selectedKeys[0]?.range ? [dayjs(selectedKeys[0].range[0]), dayjs(selectedKeys[0].range[1])] : null
    );

    const apply = (m, d, r) => {
      setSelectedKeys([{ mode: m, date: d?.format?.('YYYY-MM-DD'), range: r?.map(x => x.format('YYYY-MM-DD')) }]);
      confirm();
    };

    return (
      <div style={{ padding: 16, width: 280 }}>
        <Text strong style={{ display: 'block', marginBottom: 8 }}>Filter by date</Text>
        <Radio.Group
          value={mode}
          onChange={e => { setMode(e.target.value); }}
          style={{ display: 'flex', flexDirection: 'column', gap: 6, marginBottom: 12 }}
        >
          <Radio value="all">All time</Radio>
          <Radio value="today">Today</Radio>
          <Radio value="week">This week</Radio>
          <Radio value="month">This month</Radio>
          <Radio value="on">On exact date</Radio>
          <Radio value="before">Before date</Radio>
          <Radio value="after">After date</Radio>
          <Radio value="between">Between dates</Radio>
        </Radio.Group>

        {['on', 'before', 'after'].includes(mode) && (
          <DatePicker
            style={{ width: '100%', marginBottom: 8 }}
            value={date}
            onChange={d => setDate(d)}
          />
        )}
        {mode === 'between' && (
          <RangePicker
            style={{ width: '100%', marginBottom: 8 }}
            value={range}
            onChange={r => setRange(r)}
          />
        )}

        <Space style={{ width: '100%', justifyContent: 'space-between' }}>
          <Button size="small" onClick={() => { clearFilters(); setMode('all'); setDate(null); setRange(null); }}>
            Reset
          </Button>
          <Button type="primary" size="small" onClick={() => apply(mode, date, range)}>
            Apply
          </Button>
        </Space>
      </div>
    );
  },
  onFilter: (value, record) => {
    if (!value || value.mode === 'all') return true;
    const val = record[fieldKey];
    if (!val) return false;
    // parseDate appends 'Z' when no timezone offset is present so Supabase
    // UTC timestamps are treated correctly regardless of the local timezone.
    const d = parseDate(val);
    if (!d) return false;
    const now = dayjs();
    const { mode, date, range } = value;
    if (mode === 'today')  return d.isSame(now, 'day');
    if (mode === 'week')   return d.isAfter(now.subtract(7, 'day').startOf('day'));
    if (mode === 'month')  return d.isAfter(now.subtract(1, 'month').startOf('day'));
    if (mode === 'on'      && date)              return d.isSame(dayjs(date), 'day');
    if (mode === 'before'  && date)              return d.isBefore(dayjs(date).startOf('day'));
    if (mode === 'after'   && date)              return d.isAfter(dayjs(date).endOf('day'));
    if (mode === 'between' && range?.length === 2)
      return d.isBetween(dayjs(range[0]).startOf('day'), dayjs(range[1]).endOf('day'), null, '[]');
    return true;
  },
  filterIcon: filtered => <CalendarOutlined style={{ color: filtered ? '#1890ff' : undefined }} />,
});

// ── Date column filter → server param translator ──────────────────────────
// Translates an Ant Design column filter value (from makeDateFilter) into
// the backend query params stored in the `cf` object.
//   val        – tableFilters[colKey]  (array from Ant Design, item is an object)
//   fromKey    – e.g. 'created_from'   (used for today/week/month/on/between/after)
//   toKey      – e.g. 'created_to'     (used for today/week/month/on/between/before)
//   beforeKey  – e.g. 'created_before' (exclusive upper-bound, null if unsupported)
//   afterKey   – e.g. 'created_after'  (exclusive lower-bound, null if unsupported)
//   cf         – mutable params object to populate
const applyDateColFilter = (val, fromKey, toKey, beforeKey, afterKey, cf) => {
  if (!val?.[0]) return;
  const v = typeof val[0] === 'string' ? JSON.parse(val[0]) : val[0];
  if (!v) return;
  const { mode, date, range } = v;
  if (!mode || mode === 'all') return;

  if (mode === 'today') {
    cf[fromKey] = dayjs().startOf('day').toISOString();
    cf[toKey]   = dayjs().endOf('day').toISOString();
  } else if (mode === 'week') {
    cf[fromKey] = dayjs().subtract(7, 'day').startOf('day').toISOString();
    cf[toKey]   = dayjs().endOf('day').toISOString();
  } else if (mode === 'month') {
    cf[fromKey] = dayjs().subtract(1, 'month').startOf('day').toISOString();
    cf[toKey]   = dayjs().endOf('day').toISOString();
  } else if (mode === 'on' && date) {
    // Exact day: from 00:00 to 23:59 of that day
    cf[fromKey] = dayjs(date).startOf('day').toISOString();
    cf[toKey]   = dayjs(date).endOf('day').toISOString();
  } else if (mode === 'before' && date) {
    // Before a date: records strictly before the start of that day
    if (beforeKey) {
      cf[beforeKey] = dayjs(date).startOf('day').toISOString();
    } else {
      // fallback: use toKey with exclusive upper bound
      cf[toKey] = dayjs(date).subtract(1, 'second').toISOString();
    }
  } else if (mode === 'after' && date) {
    // After a date: records strictly after the end of that day
    if (afterKey) {
      cf[afterKey] = dayjs(date).endOf('day').toISOString();
    } else {
      // fallback: use fromKey with exclusive lower bound
      cf[fromKey] = dayjs(date).add(1, 'day').startOf('day').toISOString();
    }
  } else if (mode === 'between' && range?.length === 2) {
    cf[fromKey] = dayjs(range[0]).startOf('day').toISOString();
    cf[toKey]   = dayjs(range[1]).endOf('day').toISOString();
  }
};

// ── File parser (CSV, Excel, ODS) ──────────────────────────────────────────
const parseSpreadsheet = (data, isBinary) => {
  const workbook = XLSX.read(data, { type: isBinary ? 'binary' : 'string' });
  const sheet = workbook.Sheets[workbook.SheetNames[0]];
  const rows = XLSX.utils.sheet_to_json(sheet, { defval: '' });
  // Normalize header keys: lowercase + spaces → underscores
  return rows.map(row => {
    const normalized = {};
    Object.keys(row).forEach(k => {
      normalized[k.trim().toLowerCase().replace(/\s+/g, '_')] = String(row[k] ?? '');
    });
    return normalized;
  }).filter(r => r.full_name || r.name);
};

const REQUIRED_COLS = ['full_name', 'phone'];

// Auto-retry countdown shown when the server times out (cold-start)
const AutoRetryCountdown = ({ onRetry, seconds = 15 }) => {
  const [count, setCount] = React.useState(seconds);
  React.useEffect(() => {
    if (count <= 0) { onRetry(); return; }
    const t = setTimeout(() => setCount(c => c - 1), 1000);
    return () => clearTimeout(t);
  }, [count, onRetry]);
  return <span style={{ fontSize: 12, color: '#d97706' }}>Auto-retry in {count}s</span>;
};
const QUALIFICATION_OPTIONS = [
  'MBBS','FMGE','MD','MS','DNB','DM','Mch',
  'BAMS','BUMS','BHMS','BSMS','BNYS',
  'BDS','MDS','BPT','MPT','PHARM D','OTHERS',
];
const COMPANY_OPTIONS = ['MED', 'Satish', 'Others'];

// Leads table column visibility — user-configurable, saved to their account
// (users.ui_preferences.leads_columns) so it follows them across devices.
// 'lead_info' and 'actions' are structural and always shown.
const LEAD_COLUMN_OPTIONS = [
  { key: 'email', label: 'Email', group: 'Contact' },
  { key: 'country', label: 'Country', group: 'Contact' },
  { key: 'course', label: 'Course', group: 'Interest' },
  { key: 'source', label: 'Source', group: 'Interest' },
  { key: 'ad_name', label: 'Ad Name', group: 'Interest' },
  { key: 'assigned_to', label: 'Assigned To', group: 'Ownership' },
  { key: 'status', label: 'Status', group: 'Ownership' },
  { key: 'company', label: 'Company', group: 'Ownership' },
  { key: 'ai_score', label: 'AI Score', group: 'Scoring' },
  { key: 'revenue', label: 'Revenue', group: 'Scoring' },
  { key: 'follow_up_date', label: 'Follow Up', group: 'Dates' },
  { key: 'created_at', label: 'Created', group: 'Dates' },
  { key: 'updated_at', label: 'Last Updated', group: 'Dates' },
];
const LEAD_COLUMN_GROUPS = ['Contact', 'Interest', 'Ownership', 'Scoring', 'Dates'];
const MANDATORY_LEAD_COLUMNS = ['lead_info', 'actions'];
// Everything except Email, which is opt-in so existing layouts don't change.
const DEFAULT_VISIBLE_LEAD_COLUMNS = LEAD_COLUMN_OPTIONS.map((c) => c.key).filter((k) => k !== 'email');
const LEAD_COLUMNS_PREF_KEY = 'leads_columns';

// ════════════════════════════════════════════════════════════════════════════
const LeadsPageEnhanced = () => {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { user: authUser } = useAuth();
  const isCounselor = authUser?.role === 'Counselor';

  const [chatLead, setChatLead] = useState(null);
  const [needDate, setNeedDate] = useState(null);   // { lead, status }: status picked, next follow-up date still missing
  const [repeatDrawerVisible, setRepeatDrawerVisible] = useState(false);
  const [repeatRefreshing, setRepeatRefreshing] = useState(false);
  const [drawerVisible, setDrawerVisible] = useState(false);
  // Free-text search values for the "Course Interested" selects — lets a
  // user add a course that isn't in the predefined list instead of being
  // stuck (required field with no matching option = can't submit at all).
  const [addCourseSearch, setAddCourseSearch] = useState('');
  const [bulkCourseSearch, setBulkCourseSearch] = useState('');
  const [inlineCourseSearch, setInlineCourseSearch] = useState('');
  const [bulkDrawerVisible, setBulkDrawerVisible] = useState(false);
  const [filterDrawerVisible, setFilterDrawerVisible] = useState(false);
  const [importVisible, setImportVisible] = useState(false);
  const [importCompany, setImportCompany] = useState(null);  // set by "Import Satish": every uploaded lead gets it
  const [importStep, setImportStep] = useState(0);
  const [importData, setImportData] = useState([]);
  const [importErrors, setImportErrors] = useState([]);
  const [importProgress, setImportProgress] = useState(0);
  
  // Field mapping state
  const [mappingVisible, setMappingVisible] = useState(false);
  const [rawFileData, setRawFileData] = useState({ columns: [], rows: [] });
  const [fieldMapping, setFieldMapping] = useState({});
  const [filters, setFilters] = useState({});
  // Raw Ant Design table filter state — controlled so filters survive column recreation
  const [tableFilterState, setTableFilterState] = useState(() => {
    try {
      const saved = sessionStorage.getItem('leadsEnhanced_tableFilterState');
      return saved ? JSON.parse(saved) : {};
    } catch { return {}; }
  });
  // Derive server-side column filter params from saved tableFilterState on init
  const [columnFilters, setColumnFilters] = useState(() => {
    try {
      const saved = sessionStorage.getItem('leadsEnhanced_tableFilterState');
      if (!saved) return {};
      const tf = JSON.parse(saved);
      const cf = {};
      if (tf.country?.length)     cf.country_in        = tf.country.join(',');
      if (tf.course?.length)      cf.course_interested = tf.course.join(',');
      if (tf.source?.length)      cf.source            = tf.source.join(',');
      if (tf.company?.length)     cf.company           = tf.company.join(',');
      if (tf.status?.length)      cf.status_in         = tf.status.join(',');
      if (tf.assigned_to?.length) cf.assigned_to_in    = tf.assigned_to.join(',');
      // Restore date column filters from session
      applyDateColFilter(tf.follow_up_date, 'follow_up_from', 'follow_up_to', null,               null,              cf);
      applyDateColFilter(tf.created_at,     'created_from',   'created_to',   'created_before',   'created_after',   cf);
      applyDateColFilter(tf.updated_at,     'updated_from',   'updated_to',   'updated_before',   'updated_after',   cf);
      return cf;
    } catch { return {}; }
  });
  const [searchText, setSearchText] = useState(() => {
    try { return sessionStorage.getItem('leadsEnhanced_searchText') || ''; } catch { return ''; }
  });
  const [debouncedSearch, setDebouncedSearch] = useState(() => {
    try { return sessionStorage.getItem('leadsEnhanced_searchText') || ''; } catch { return ''; }
  });
  const [selectedRows, setSelectedRows] = useState([]);
  const [bulkEmailOpen, setBulkEmailOpen] = useState(false);
  const [emailLead, setEmailLead] = useState(null);
  const searchTimeoutRef = useRef(null);
  const [quickFilter, setQuickFilter] = useState(() => {
    try { return sessionStorage.getItem('leadsEnhanced_quickFilter') || 'all'; } catch { return 'all'; }
  });
  const [advFilters, setAdvFilters] = useState(() => {
    try {
      const saved = sessionStorage.getItem('leadsEnhanced_advFilters');
      return saved ? JSON.parse(saved) : {};
    } catch { return {}; }
  });
  const [pageSize, setPageSize] = useState(50);
  const [currentPage, setCurrentPage] = useState(1);
  const [form] = Form.useForm();
  const [bulkForm] = Form.useForm();
  const fileInputRef = useRef(null);
  // Watch country to show dial code in phone inputs
  const formCountry = Form.useWatch('country', form);
  const formDialCode = formCountry ? (COUNTRY_DIAL_CODES[formCountry] ? `+${COUNTRY_DIAL_CODES[formCountry]}` : '') : '';

  // Duplicate detection
  const [dupModalOpen,    setDupModalOpen]    = useState(false);
  const [dupCandidates,   setDupCandidates]   = useState([]);
  const [pendingLeadData, setPendingLeadData] = useState(null);

  // WhatsApp template drawer (for quick-send from table row)
  const [templateLead,    setTemplateLead]    = useState(null);
  const [enrollmentLead,  setEnrollmentLead]  = useState(null); // lead being enrolled (inline)
  const [pendingFormData, setPendingFormData] = useState(null); // {leadData, isNew} waiting for enrollment

  // Inline cell editing — tracks which cell (leadId + field) is actively being edited
  const [editingCell,  setEditingCell]  = useState({});   // { leadId, field }

  // Keep the Leads page's cold-start burst small: the table only needs
  // `leads` + `users` + `filter-options`. Everything else (decay badges,
  // the full course list, the repeated-leads drawer) is fetched lazily —
  // a short delay after mount, or when the feature that needs it is opened.
  const [deferredReady, setDeferredReady] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setDeferredReady(true), 2500);
    return () => clearTimeout(t);
  }, []);
  const [editingValue, setEditingValue] = useState(null);

  const commitEdit = (leadId, field, value) => {
    if (value !== null && value !== undefined && value !== '') {
      updateMutation.mutate({ leadId, data: { [field]: value } });
    }
    setEditingCell({});
    setEditingValue(null);
  };

  // Debounce search text (500ms delay)
  React.useEffect(() => {
    if (searchTimeoutRef.current) {
      clearTimeout(searchTimeoutRef.current);
    }
    searchTimeoutRef.current = setTimeout(() => {
      setDebouncedSearch(searchText);
    }, 500);
    return () => {
      if (searchTimeoutRef.current) {
        clearTimeout(searchTimeoutRef.current);
      }
    };
  }, [searchText]);

  // Persist advFilters to sessionStorage so they survive navigation
  React.useEffect(() => {
    try { sessionStorage.setItem('leadsEnhanced_advFilters', JSON.stringify(advFilters)); } catch {}
  }, [advFilters]);

  // Reset to first page when filters or search changes
  React.useEffect(() => {
    setCurrentPage(1);
  }, [filters, columnFilters, debouncedSearch, quickFilter, advFilters]);

  // ── Queries ────────────────────────────────────────────────────────────────
  // One builder for the table AND the figures above it, so they can never disagree about a filter.
  const buildLeadParams = (quick, paged) => {
    const params = {
      ...filters,
      ...columnFilters,   // column-level filters wired to server
    };
    if (paged) { params.skip = (currentPage - 1) * pageSize; params.limit = pageSize; }

    if (quick === 'fresh') params.status = 'Fresh';
    if (quick === 'hot') params.status = 'Hot';
    if (quick === 'warm') params.status = 'Warm';
    if (quick === 'followup') params.status = 'Follow Up';
    if (quick === 'followup_today') {
      params.follow_up_from = dayjs().startOf('day').toISOString();
      params.follow_up_to   = dayjs().endOf('day').toISOString();
    }
    if (quick === 'today') params.created_today = true;
    if (quick === 'overdue') params.overdue = true;
    if (debouncedSearch) params.search = debouncedSearch;

    if (advFilters.status?.length)        params.status_in        = advFilters.status.join(',');
    if (advFilters.country?.length)       params.country_in       = advFilters.country.join(',');
    if (advFilters.qualification?.length) params.qualification_in = advFilters.qualification.join(',');
    if (advFilters.assigned?.length) params.assigned_to_in = advFilters.assigned.join(',');
    if (advFilters.course?.length > 0) params.course_interested = advFilters.course.join(',');
    if (advFilters.source?.length > 0)   params.source   = advFilters.source.join(',');
    if (advFilters.company?.length > 0)  params.company  = advFilters.company.join(',');
    if (advFilters.utmSource?.length > 0)   params.utm_source   = advFilters.utmSource.join(',');
    if (advFilters.utmMedium?.length > 0)   params.utm_medium   = advFilters.utmMedium.join(',');
    if (advFilters.utmCampaign?.length > 0) params.utm_campaign = advFilters.utmCampaign.join(',');
    if (advFilters.minScore != null) params.min_score = advFilters.minScore;
    if (advFilters.maxScore != null) params.max_score = advFilters.maxScore;

    if (advFilters.followUp) {
      const { mode, date, range } = advFilters.followUp;
      if (mode === 'today') {
        params.follow_up_from = dayjs().startOf('day').toISOString();
        params.follow_up_to = dayjs().endOf('day').toISOString();
      } else if (mode === 'overdue') {
        params.overdue = true;
      } else if (mode === 'on' && date) {
        params.follow_up_from = dayjs(date).startOf('day').toISOString();
        params.follow_up_to = dayjs(date).endOf('day').toISOString();
      } else if (mode === 'before' && date) {
        params.follow_up_to = dayjs(date).endOf('day').toISOString();
      } else if (mode === 'after' && date) {
        params.follow_up_from = dayjs(date).startOf('day').toISOString();
      } else if (mode === 'between' && range?.length === 2) {
        params.follow_up_from = dayjs(range[0]).startOf('day').toISOString();
        params.follow_up_to = dayjs(range[1]).endOf('day').toISOString();
      }
    }

    // Created date filter (from Advanced Filter drawer)
    if (advFilters.createdDate) {
      applyDateColFilter(
        [advFilters.createdDate], 'created_from', 'created_to', 'created_before', 'created_after', params
      );
    }

    // Updated date filter (from Advanced Filter drawer)
    if (advFilters.updatedDate) {
      applyDateColFilter(
        [advFilters.updatedDate], 'updated_from', 'updated_to', 'updated_before', 'updated_after', params
      );
    }

    return params;
  };

  const leadQueryParams = React.useMemo(() => buildLeadParams(quickFilter, true),
    [filters, quickFilter, debouncedSearch, advFilters, columnFilters, currentPage, pageSize]);

  // Same filters minus paging; the tab is sent by name and the user's own day by its bounds.
  const summaryParams = React.useMemo(() => ({
    ...buildLeadParams('all', false),
    quick: quickFilter,
    today_from: dayjs().startOf('day').toISOString(),
    today_to: dayjs().endOf('day').toISOString(),
  }),
  [filters, quickFilter, debouncedSearch, advFilters, columnFilters]);

  const { data: leadsResponse = { leads: [], total: 0 }, isLoading, isFetching, refetch, error, isError } = useQuery({
    queryKey: ['leads', leadQueryParams],
    queryFn: async () => {
      try {
        const response = await leadsAPI.getAll(leadQueryParams);
        return response.data || { leads: [], total: 0 };
      } catch (err) {
        console.error('Failed to fetch leads:', err);
        throw err; // Re-throw to trigger error state
      }
    },
    staleTime: 60 * 1000,       // matches backend's 90s cache — avoid refetching data we already have
    gcTime: 5 * 60 * 1000,
    refetchInterval: false,
    refetchOnWindowFocus: true,  // re-check when user comes back to the tab
    placeholderData: keepPreviousData,  // keep showing current rows while a new page/filter loads
    retry: 3,
    retryDelay: (attemptIndex) => Math.min(2000 * 2 ** attemptIndex, 30000),
  });

  const leads = leadsResponse?.leads || [];
  const totalLeads = leadsResponse?.total || 0;

  // Secondary data (filters, users, courses, decay badges) loads as soon as
  // the leads table has painted — or 2.5s in, whichever comes first — so it
  // never competes with the one query that matters on a cold backend.
  const canDeferLoad = deferredReady || !isLoading;

  // Repeated leads: use is_repeated field from lead data (set in DB) for badge
  // Drawer uses the dedicated /api/leads/repeated endpoint for grouped view
  // Only fetched when the Repeated Leads drawer is actually opened (keeps it
  // off the page-load critical path). `keepData` keeps the result cached
  // after the drawer closes so re-opening is instant.
  const { data: repeatedData, refetch: refetchRepeated } = useQuery({
    queryKey: ['repeated-leads'],
    queryFn: () => duplicatesAPI.repeated().then(r => r.data),
    staleTime: 2 * 60 * 1000,
    enabled: repeatDrawerVisible,
  });
  const repeatedLeadIds = useMemo(
    () => new Set(leads.filter(l => l.is_repeated).map(l => l.lead_id)),
    [leads]
  );
  // Every lead that has been submitted more than once (one row per person,
  // kept with its original owner). Sorted newest repeat first by the backend.
  const repeatedLeadsList = useMemo(
    () => (repeatedData?.repeated || []),
    [repeatedData]
  );

  // Full course list (with prices) is only needed by the Add/Edit Lead drawer
  // and the inline course editor — fetch it lazily. The course *filter*
  // dropdown falls back to filterOptions.courses until then.
  const { data: courses = [] } = useQuery({
    queryKey: ['courses'],
    queryFn: async () => { try { return (await coursesAPI.getAll()).data || []; } catch { return []; } },
    staleTime: 10 * 60 * 1000, // 10 minutes - courses don't change often
    gcTime: 30 * 60 * 1000,
    enabled: canDeferLoad || drawerVisible || editingCell?.field === "course_interested",
  });

  // Feeds the assignee filter + inline assignee editor + Add form — not the
  // table rows themselves — so it can wait until just after first paint.
  const { data: usersData } = useQuery({
    queryKey: ['users'],
    queryFn: async () => { try { return (await usersAPI.getAll()).data; } catch (err) { console.error('Users fetch error:', err); return { users: [] }; } },
    staleTime: 5 * 60 * 1000, // 5 minutes - users don't change often
    gcTime: 15 * 60 * 1000,
    enabled: !isCounselor && (canDeferLoad || drawerVisible || !!editingCell?.field),
  });

  const users = Array.isArray(usersData) ? usersData : (usersData?.users || []);

  // Which Leads table columns this user wants visible — saved to their
  // account (users.ui_preferences), not localStorage, so it follows them
  // across devices. Falls back to "everything" (today's behaviour) until
  // they customise it.
  const { data: uiPreferences } = useQuery({
    queryKey: ['ui-preferences'],
    queryFn: () => preferencesAPI.get().then((r) => r.data),
    staleTime: 5 * 60 * 1000,
  });
  const visibleColumnKeys = uiPreferences?.[LEAD_COLUMNS_PREF_KEY] ?? DEFAULT_VISIBLE_LEAD_COLUMNS;
  const [columnPickerOpen, setColumnPickerOpen] = useState(false);
  const [draftColumns, setDraftColumns] = useState(visibleColumnKeys);
  const saveColumnsMutation = useMutation({
    mutationFn: (cols) => preferencesAPI.set(LEAD_COLUMNS_PREF_KEY, cols),
    onSuccess: (res) => {
      queryClient.setQueryData(['ui-preferences'], res.data);
      message.success('Column preferences saved');
      setColumnPickerOpen(false);
    },
    onError: () => message.error('Failed to save column preferences'),
  });

  // Decay config — only drives cosmetic "at risk" row badges, so fetch it a
  // beat after the table renders instead of in the page-load burst.
  const { data: decayConfig } = useQuery({
    queryKey: ['decay-config'],
    queryFn: async () => { try { return (await decayAPI.getConfig()).data; } catch { return null; } },
    staleTime: 10 * 60 * 1000,
    enabled: canDeferLoad && !isCounselor,
  });

  // Distinct filter-dropdown values computed server-side from the FULL leads
  // table — not just whatever page happens to be loaded, which is what the
  // old (leads || []).map(...) approach below silently did, only ever
  // showing values present on the current 50-row page.
  const { data: filterOptions } = useQuery({
    queryKey: ['leads-filter-options'],
    queryFn: async () => { try { return (await leadsAPI.getFilterOptions()).data; } catch { return null; } },
    staleTime: 5 * 60 * 1000,
    gcTime: 15 * 60 * 1000,
    // Only powers the filter dropdowns — defer past first paint. (This one is
    // a full-table scan server-side, so keeping it out of the burst matters.)
    enabled: canDeferLoad || filterDrawerVisible,
  });

  // Figures for the WHOLE filtered set (not just the 50 rows on screen): cards, tab counts, filter-list counts.
  const { data: summary, isError: summaryFailed } = useQuery({
    queryKey: ['leads-summary', summaryParams],
    queryFn: async () => (await leadsAPI.getSummary(summaryParams)).data,
    staleTime: 45 * 1000,
    placeholderData: (prev) => prev,     // keep showing the last figures (dimmed) while the new ones load
    retry: 1,
    enabled: canDeferLoad,
  });
  const summaryFresh = !!summary;

  // Filter-list helper: count for each option under the current filters. A list ignores its OWN filter, so after
  // picking India you still see how many Saudi Arabia leads the other filters leave. Options with no leads are hidden
  // (unless already picked) so nobody chooses something that returns nothing.
  const facetCounts = React.useMemo(() => {
    const out = {};
    Object.entries(summary?.facets || {}).forEach(([name, counts]) => {
      out[name] = {};
      Object.entries(counts).forEach(([k, n]) => { out[name][k.trim().toLowerCase()] = n; });
    });
    return out;
  }, [summary]);
  const facetCount = (name, value) => (facetCounts[name] ? (facetCounts[name][String(value).trim().toLowerCase()] || 0) : null);
  const narrowOptions = (name, values, picked = []) => {
    if (!facetCounts[name]) return values.map(v => ({ value: v, count: null }));
    return values
      .map(v => ({ value: v, count: facetCount(name, v) }))
      .filter(o => o.count > 0 || picked.includes(o.value));
  };
  const optionLabel = ({ value, count }) => (count == null ? value : `${value} (${count.toLocaleString('en-IN')})`);
  // Column-header filter menus: same narrowing and counts as the Advanced Filters lists.
  const colFilter = (name, values, picked) =>
    narrowOptions(name, values, picked || []).map(o => ({ text: optionLabel(o), value: o.value }));
  const countOptions = (name, values, picked) =>
    narrowOptions(name, values, picked).map(o => <Option key={o.value} value={o.value}>{optionLabel(o)}</Option>);

  // ── Computed filter options (memoized for performance) ────────────────────
  const uniqueStatuses   = STATUS_OPTIONS;
  const uniqueCountries  = useMemo(() =>
    filterOptions?.countries?.length
      ? filterOptions.countries
      : [...new Set((leads || []).map(l => l.country))].filter(Boolean).sort(),
    [filterOptions, leads]
  );
  const uniqueCourses    = useMemo(() =>
    filterOptions?.courses?.length
      ? [...new Set([...(courses || []).map(c => c.course_name), ...filterOptions.courses])].filter(Boolean).sort()
      : [...new Set([
      ...(courses || []).map(c => c.course_name),
      ...(leads || []).map(l => l.course_interested),
    ])].filter(Boolean).sort(),
    [courses, leads, filterOptions]
  );
  const uniqueAssigned   = useMemo(() => {
    if (isCounselor) return authUser?.full_name ? [authUser.full_name] : [];
    // Prefer the full users list so ALL counselors appear, not just those on current page
    const fromUsers = (users || []).map(u => u.full_name || u.name).filter(Boolean);
    const fromLeads = (leads || []).map(l => l.assigned_to).filter(Boolean);
    const fromServer = filterOptions?.assigned_to || [];
    return [...new Set([...fromUsers, ...fromLeads, ...fromServer])].sort();
  }, [users, leads, isCounselor, authUser, filterOptions]);
  const uniqueUtmSources   = filterOptions?.utm_sources   || [];
  const uniqueUtmMediums   = filterOptions?.utm_mediums   || [];
  const uniqueUtmCampaigns = filterOptions?.utm_campaigns || [];
  const uniqueAdNames      = filterOptions?.ad_names      || [];
  // Always show exactly the 5 canonical source options in filters —
  // don't derive from lead data (which may have legacy raw values).
  const uniqueSources = SOURCE_OPTIONS;
  const uniqueSegments   = ['Hot', 'Warm', 'Cold', 'Junk'];

  // Server-side filtering: table data is already filtered by API.
  const filteredLeads = leads;

  // ── Stats (memoized for performance) ──────────────────────────────────────
  const stats = useMemo(() => {
    const c = summary?.cards;
    if (c) {
      return { total: totalLeads, hot: c.hot, warm: c.warm, enrolled: c.enrolled, followUpToday: c.follow_up_today,
        overdue: c.overdue, avgScore: c.avg_score, revenue: c.revenue };
    }
    return { total: totalLeads, hot: null, warm: null, enrolled: null, followUpToday: null, overdue: null, avgScore: null, revenue: null };
  }, [summary, totalLeads]);

  // ── Mutations ──────────────────────────────────────────────────────────────
  const createMutation = useMutation({
    mutationFn: (d) => leadsAPI.create(d),
    onSuccess: (res) => {
      const data = res?.data || {};
      if (data.repeated) {
        // The contact already exists — the backend recorded a repeat
        // submission on the existing lead and kept it with its owner.
        const owner = data.owner || 'Unassigned';
        if (data.action === 'blocked') {
          Modal.info({
            title: 'This lead already belongs to someone',
            content: `${data.message || ''} It stays assigned to ${owner}. Your entry was logged as a repeat submission.`,
          });
        } else {
          message.warning(
            `Existing lead (owner: ${owner}) — logged as repeat submission #${data.sequence_no || ''}.`,
            5,
          );
        }
        setDrawerVisible(false); form.resetFields();
        queryClient.invalidateQueries({ queryKey: ['leads'] });
        queryClient.invalidateQueries({ queryKey: ['repeated-leads'] });
        if (data.lead_id) queryClient.invalidateQueries({ queryKey: ['lead-submissions', data.lead_id] });
        return;
      }
      message.success('Lead created!'); setDrawerVisible(false); form.resetFields();
      queryClient.invalidateQueries({ queryKey: ['leads'] });
    },
    onError: (e) => {
      console.error('Create lead error:', e);
      const detail = e.response?.data?.detail;
      if (Array.isArray(detail)) {
        const msgs = detail.map(d => `${d.loc?.slice(-1)[0] || 'field'}: ${d.msg}`).join('; ');
        message.error(`Validation error: ${msgs}`);
      } else {
        message.error(`Failed to create lead: ${detail || e.message}`);
      }
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({ leadId, data }) => leadsAPI.update(leadId, data),
    onSuccess: (updatedLead, { leadId, data: changedFields }) => {
      message.success('Lead updated!');
      // Immediately patch the cached row so "Last Updated" shows the correct
      // time right away — no waiting for the background refetch to complete.
      const now = new Date().toISOString();
      queryClient.setQueriesData(
        { queryKey: ['leads'], exact: false },
        (old) => {
          if (!old?.leads) return old;
          const patched = old.leads.map(l =>
            l.lead_id === leadId
              ? { ...l, ...changedFields, updated_at: now }
              : l
          );
          // Keep recently updated leads at the end of the default queue.
          patched.sort((a, b) =>
            new Date(a.updated_at || a.created_at) - new Date(b.updated_at || b.created_at)
          );
          return { ...old, leads: patched };
        }
      );
      // Then trigger a full background refetch for accuracy
      queryClient.invalidateQueries({ queryKey: ['leads'] });
      queryClient.invalidateQueries({ queryKey: ['lead', leadId] });
    },
    onError: (e) => message.error(typeof e?.response?.data?.detail === 'string' ? e.response.data.detail : `Failed: ${e.message}`),
  });

  // Debounced inline update — prevents rapid-fire API calls when user
  // clicks through dropdown options quickly. Waits 400ms after the last
  // change before sending the PUT request.
  const _inlineTimer = useRef({});
  const inlineUpdate = useCallback((leadId, field, value) => {
    const key = `${leadId}:${field}`;
    if (_inlineTimer.current[key]) clearTimeout(_inlineTimer.current[key]);
    _inlineTimer.current[key] = setTimeout(() => {
      delete _inlineTimer.current[key];
      updateMutation.mutate({ leadId, data: { [field]: value } });
    }, 400);
  }, [updateMutation]);

  // Cancel all pending inline timers on unmount
  useEffect(() => {
    const timers = _inlineTimer.current;
    return () => Object.values(timers).forEach(clearTimeout);
  }, []);

  // ── Overdue-follow-up reminder — pops up on load and every 30 min ──────────
  const _overdueModalOpen = useRef(false);
  useEffect(() => {
    let cancelled = false;

    const showOverdueReminder = async () => {
      if (cancelled || _overdueModalOpen.current) return;
      try {
        // Backend scopes counselors to their own leads and already excludes
        // Enrolled / Junk / Not Interested.
        const res = await leadsAPI.getAll({ overdue: true, limit: 100 });
        const rows = (res.data?.leads || res.data || []).filter(isActiveOverdue);
        if (cancelled || !rows.length) return;

        rows.sort((a, b) => parseDate(a.follow_up_date) - parseDate(b.follow_up_date));
        const shown = rows.slice(0, 8);

        _overdueModalOpen.current = true;
        Modal.warning({
          title: `${rows.length} overdue follow-up${rows.length === 1 ? '' : 's'}`,
          width: 520,
          okText: 'Got it',
          onOk: () => { _overdueModalOpen.current = false; },
          onCancel: () => { _overdueModalOpen.current = false; },
          content: (
            <div style={{ maxHeight: 340, overflowY: 'auto', marginTop: 8 }}>
              {shown.map((l) => {
                const days = dayjs().startOf('day').diff(parseDate(l.follow_up_date).startOf('day'), 'day');
                return (
                  <div
                    key={l.lead_id}
                    onClick={() => { _overdueModalOpen.current = false; Modal.destroyAll(); navigate(`/leads/${l.lead_id}`); }}
                    style={{ display: 'flex', justifyContent: 'space-between', gap: 10, padding: '6px 0',
                             borderBottom: '1px solid #f0f0f0', cursor: 'pointer' }}
                  >
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontWeight: 600, fontSize: 13 }}>{l.full_name}</div>
                      <div style={{ fontSize: 11, color: '#8c8c8c' }}>
                        {l.course_interested || 'No course'}
                        {!authUser?.role?.toLowerCase?.().includes('counselor') && l.assigned_to
                          ? ` · ${l.assigned_to}` : ''}
                      </div>
                    </div>
                    <Tag color="red" style={{ height: 22, alignSelf: 'center' }}>
                      {days <= 0 ? 'due' : `${days}d overdue`}
                    </Tag>
                  </div>
                );
              })}
              {rows.length > shown.length && (
                <div style={{ fontSize: 12, color: '#8c8c8c', marginTop: 8 }}>
                  +{rows.length - shown.length} more — use the “⚠️ Overdue” filter to see all.
                </div>
              )}
            </div>
          ),
        });
      } catch {
        /* transient — try again on the next tick */
      }
    };

    const firstTimer = setTimeout(showOverdueReminder, 4000); // let the page settle
    const interval = setInterval(showOverdueReminder, OVERDUE_REMINDER_MS);
    return () => { cancelled = true; clearTimeout(firstTimer); clearInterval(interval); };
    // eslint-disable-next-line
  }, [authUser?.email]);

  // Handle Table onChange — extracts Ant Design column filter values and maps
  // them to server-side query params. This makes ALL column filters accurate
  // across pages, not just the current page.
  const handleTableChange = useCallback((_pagination, tableFilters) => {
    // Persist raw Ant Design filter state so filteredValue bindings stay sticky
    setTableFilterState(tableFilters);
    try { sessionStorage.setItem('leadsEnhanced_tableFilterState', JSON.stringify(tableFilters)); } catch {}

    const cf = {};
    if (tableFilters.country?.length)     cf.country_in        = tableFilters.country.join(',');
    if (tableFilters.course?.length)      cf.course_interested = tableFilters.course.join(',');
    if (tableFilters.source?.length)      cf.source            = tableFilters.source.join(',');
    if (tableFilters.company?.length)     cf.company           = tableFilters.company.join(',');
    if (tableFilters.ad_name?.length)     cf.ad_name           = tableFilters.ad_name.join(',');
    if (tableFilters.status?.length)      cf.status_in         = tableFilters.status.join(',');
    if (tableFilters.assigned_to?.length) cf.assigned_to_in    = tableFilters.assigned_to.join(',');
    // Date column filters — use shared helper that correctly handles all modes
    applyDateColFilter(tableFilters.follow_up_date, 'follow_up_from', 'follow_up_to', null,             null,            cf);
    applyDateColFilter(tableFilters.created_at,     'created_from',   'created_to',   'created_before', 'created_after', cf);
    applyDateColFilter(tableFilters.updated_at,     'updated_from',   'updated_to',   'updated_before', 'updated_after', cf);
    // Only update state (and thus trigger the "reset to page 1" effect) when the
    // filters actually changed — Table's onChange fires on every interaction
    // (including plain pagination clicks), and a fresh {} object on every call
    // would otherwise reset currentPage back to 1 on every page click.
    setColumnFilters(prev => (JSON.stringify(prev) === JSON.stringify(cf) ? prev : cf));
  }, []);

  const deleteMutation = useMutation({
    mutationFn: (id) => leadsAPI.delete(id),
    onSuccess: () => { message.success('Lead deleted!'); queryClient.invalidateQueries({ queryKey: ['leads'] }); },
    onError: (e) => {
      const detail = e.response?.data?.detail;
      message.error(`Delete failed: ${detail || e.message || 'Unknown error'}`);
    },
  });

  const bulkMutation = useMutation({
    mutationFn: ({ leadIds, updates }) => leadsAPI.bulkUpdate(leadIds, updates),
    onSuccess: (_, { leadIds }) => { 
      message.success(`${selectedRows.length} leads updated!`); 
      setSelectedRows([]); 
      setBulkDrawerVisible(false); 
      bulkForm.resetFields(); 
      queryClient.invalidateQueries({ queryKey: ['leads'] }); 
      // Invalidate each individual lead cache
      leadIds.forEach(leadId => queryClient.invalidateQueries({ queryKey: ['lead', leadId] }));
    },
    onError: (e) => {
      console.error('Bulk update error:', e);
      const detail = e.response?.data?.detail;
      if (Array.isArray(detail)) {
        const msgs = detail.map(d => `${d.loc?.slice(-1)[0] || 'field'}: ${d.msg}`).join('; ');
        message.error(`Bulk update failed: ${msgs}`);
      } else {
        message.error(`Bulk update failed: ${detail || e.message}`);
      }
    },
  });

  // ── Bulk Import with Field Mapping ────────────────────────────────────────
  const handleFileRead = (file) => {
    const ext = file.name.split('.').pop().toLowerCase();
    const isCsv = ext === 'csv';
    const reader = new FileReader();
    reader.onload = (e) => {
      try {
        const rows = parseSpreadsheet(e.target.result, !isCsv);
        if (!rows || rows.length === 0) {
          message.warning('No data found in file');
          return;
        }
        
        // Extract columns and store raw data
        const columns = Object.keys(rows[0]);
        setRawFileData({ columns, rows });
        
        // Show field mapping modal
        setImportVisible(false);
        setMappingVisible(true);
        
      } catch (err) {
        console.error('File parse error:', err);
        message.error('Could not parse file. Please check the format and try again.');
      }
    };
    if (isCsv) {
      reader.readAsText(file);
    } else {
      reader.readAsBinaryString(file);
    }
    return false;
  };

  const handleMappingConfirm = (mapping) => {
    setFieldMapping(mapping);
    setMappingVisible(false);
    
    // Process rows with the user-confirmed mapping
    processImportRowsWithMapping(rawFileData.rows, mapping);
    
    // Show import modal with processed data
    setImportVisible(true);
  };

  const processImportRowsWithMapping = (rows, mapping) => {
    if (!rows || rows.length === 0) {
      message.warning('No data found in file');
      return;
    }
    
    const errors = [];
    const valid = [];
    
    rows.forEach((row, i) => {
      const mappedLead = {};
      
      // Apply user-defined mapping
      Object.entries(mapping).forEach(([excelCol, crmField]) => {
        if (crmField && row[excelCol] !== undefined) {
          const value = String(row[excelCol] ?? '').trim();
          if (value) {
            mappedLead[crmField] = value;
          }
        }
      });
      
      // Validate required fields
      const name = mappedLead.full_name || '';
      const phone = mappedLead.phone || '';
      
      if (!name || !phone) {
        errors.push({ 
          row: i + 2, 
          msg: `Missing required: ${!name ? 'Full Name ' : ''}${!phone ? 'Phone' : ''}`.trim() 
        });
        return;
      }
      
      // Ensure defaults and fallbacks
      // Only include fields accepted by LeadCreate schema
      const lead = {
        full_name:        mappedLead.full_name,
        phone:            mappedLead.phone,
        email:            mappedLead.email            || undefined,
        whatsapp:         mappedLead.whatsapp         || mappedLead.phone,
        country:          mappedLead.country          || 'India',
        source:           normalizeSource(mappedLead.source) || 'Website',
        course_interested: mappedLead.course_interested || 'Not Specified',
        qualification:    mappedLead.qualification    || undefined,
        company:          mappedLead.company          || undefined,
        // Use the value from the file; fall back to 'Fresh' only if not provided
        status:           mappedLead.status           || 'Fresh',
        expected_revenue: mappedLead.expected_revenue
          ? parseFloat(mappedLead.expected_revenue) || undefined
          : undefined,
        assigned_to: isCounselor
          ? (authUser?.full_name || undefined)
          : (mappedLead.assigned_to || undefined),
        notes: mappedLead.notes || undefined,
        utm_source:   mappedLead.utm_source   || undefined,
        utm_medium:   mappedLead.utm_medium   || undefined,
        utm_campaign: mappedLead.utm_campaign || undefined,
      };
      
      // Remove undefined/empty keys
      Object.keys(lead).forEach(k => { 
        if (lead[k] === undefined || lead[k] === '') delete lead[k]; 
      });
      
      valid.push(lead);
    });
    
    setImportData(valid);
    setImportErrors(errors);
    setImportStep(1);
  };

  const handleImportSubmit = async () => {
    if (!importData.length) return;
    setImportStep(2);
    setImportProgress(0);
    
    // Simulate progress while waiting for backend
    const progressInterval = setInterval(() => {
      setImportProgress(prev => {
        if (prev >= 90) return prev; // Stop at 90% until real response
        return prev + 10;
      });
    }, 200);
    
    try {
      // Use bulk create endpoint for efficiency
      const response = await leadsAPI.bulkCreate(
        importCompany ? importData.map(l => ({ ...l, company: importCompany })) : importData
      );
      clearInterval(progressInterval);
      
      const { results } = response.data;
      
      setImportProgress(100);
      setImportStep(3);
      
      // Update import errors with failed leads
      if (results.failed && results.failed.length > 0) {
        const failedErrors = results.failed.map(f => ({
          row: f.index + 2,
          name: f.name,
          msg: `${f.name}: ${f.error}`,
          duplicate: f.duplicate || false,
          existing_lead_id: f.existing_lead_id || '',
          existing_owner: f.existing_owner || '',
          existing_status: f.existing_status || '',
        }));
        setImportErrors(prev => [...prev, ...failedErrors]);
      }
      
      queryClient.invalidateQueries({ queryKey: ['leads'] });
      
      if (results.failed.length === 0) {
        message.success(`All ${results.success.length} leads imported successfully!`);
      } else {
        message.warning(`${results.success.length} succeeded, ${results.failed.length} failed. Check errors below.`);
      }
    } catch (error) {
      clearInterval(progressInterval);
      console.error('Bulk import error:', error);
      setImportStep(1);
      
      // Handle validation errors properly
      let errorMsg = 'Import failed';
      if (error.response?.data?.detail) {
        const detail = error.response.data.detail;
        if (Array.isArray(detail)) {
          // FastAPI validation errors
          errorMsg = detail.map(e => `${e.loc?.join('.') || 'field'}: ${e.msg}`).join('; ');
        } else if (typeof detail === 'string') {
          errorMsg = detail;
        } else {
          errorMsg = JSON.stringify(detail);
        }
      } else if (error.message) {
        errorMsg = error.message;
      }
      
      message.error(`Import failed: ${errorMsg}`);
    }
  };

  const resetImport = () => { 
    setImportStep(0); 
    setImportData([]); 
    setImportErrors([]); 
    setImportProgress(0);
    setRawFileData({ columns: [], rows: [] });
    setFieldMapping({});
    setImportCompany(null);
  };

  // ── Export helpers ──────────────────────────────────────────────────────────
  const [isExporting, setIsExporting] = React.useState(false);

  const buildCsv = (rows) => {
    if (!rows.length) return null;
    const mapped = rows.map(l => ({
      'Lead ID': l.lead_id, Name: l.full_name, Email: l.email, Phone: l.phone,
      Country: l.country, Qualification: l.qualification || '',
      Course: l.course_interested, Status: l.status,
      Segment: l.ai_segment, Score: l.ai_score, Source: l.source,
      'Ad Name': l.ad_name || '',
      'Assigned To': l.assigned_to, 'Follow Up': l.follow_up_date,
      Revenue: l.status === 'Enrolled' ? l.actual_revenue : l.expected_revenue,
      Created: l.created_at,
    }));
    return [
      Object.keys(mapped[0]).join(','),
      ...mapped.map(r => Object.values(r).map(v => `"${String(v ?? '').replace(/"/g, '""')}"`).join(',')),
    ].join('\n');
  };

  const triggerDownload = (csv, filename) => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
    a.download = filename;
    a.click();
  };

  // Export current page only
  const handleExport = () => {
    if (!filteredLeads.length) { message.warning('No leads to export'); return; }
    const csv = buildCsv(filteredLeads);
    if (csv) {
      triggerDownload(csv, `leads_page_${dayjs().format('YYYY-MM-DD')}.csv`);
      message.success(`Exported ${filteredLeads.length} leads (current page)`);
    }
  };

  // Export ALL leads matching current filters — fetches every page from the API
  const handleExportAll = async () => {
    if (isExporting) return;
    setIsExporting(true);
    const hide = message.loading('Fetching all leads for export…', 0);
    try {
      const PAGE = 1000; // max per request
      let allLeads = [];
      let skip = 0;
      let hasMore = true;
      while (hasMore) {
        const res = await leadsAPI.getAll({ ...leadQueryParams, skip, limit: PAGE });
        const batch = res.data?.leads || [];
        allLeads = [...allLeads, ...batch];
        const total = res.data?.total || 0;
        skip += PAGE;
        hasMore = skip < total;
      }
      hide();
      if (!allLeads.length) { message.warning('No leads to export'); return; }
      const csv = buildCsv(allLeads);
      if (csv) {
        triggerDownload(csv, `leads_all_${dayjs().format('YYYY-MM-DD')}.csv`);
        message.success(`Exported all ${allLeads.length} leads`);
      }
    } catch (err) {
      hide();
      message.error('Export failed: ' + (err.message || 'Unknown error'));
    } finally {
      setIsExporting(false);
    }
  };

  // ── MBG CSV export ────────────────────────────────────────────────────────
  const [isMbgExporting, setIsMbgExporting] = React.useState(false);
  const handleMbgExport = async () => {
    if (isMbgExporting) return;
    setIsMbgExporting(true);
    const hide = message.loading('Preparing MBG contacts CSV…', 0);
    try {
      const params = {};
      if (filters.status) params.status = filters.status;
      if (filters.assigned_to) params.assigned_to = filters.assigned_to;
      const res = await exportAPI.mbgContacts(params);
      hide();
      const url = URL.createObjectURL(new Blob([res.data], { type: 'text/csv' }));
      const a = document.createElement('a');
      a.href = url;
      a.download = `mbg_contacts_${dayjs().format('YYYY-MM-DD')}.csv`;
      a.click();
      URL.revokeObjectURL(url);
      message.success('MBG contacts CSV ready — import it on the MBG Contacts page');
    } catch (err) {
      hide();
      message.error('MBG export failed: ' + (err.message || 'Unknown error'));
    } finally {
      setIsMbgExporting(false);
    }
  };

  // ── Download template ──────────────────────────────────────────────────────
  const downloadTemplate = () => {
    const csv = 'full_name,email,phone,whatsapp,country,source,course_interested,qualification,company,status,assigned_to,expected_revenue\nJohn Doe,john@email.com,+919876543210,+919876543210,India,Website,MBBS MD,MBBS,MED,Fresh,,150000';
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
    a.download = 'leads_import_template.csv';
    a.click();
  };

  // ── Action menu (memoized with useCallback) ───────────────────────────────────────────────────────────
  const getActionMenu = useCallback((record) => ({
    items: [
      { key: 'view', icon: <EyeOutlined />, label: 'View Details', onClick: () => navigate(`/leads/${record.lead_id}`) },
      { key: 'edit', icon: <EditOutlined />, label: 'Edit', onClick: () => { form.setFieldsValue({ lead_id: record.lead_id, ...record, qualification: record.qualification || null, company: record.company || null, utm_source: record.utm_source || null, utm_medium: record.utm_medium || null, utm_campaign: record.utm_campaign || null, follow_up_date: record.follow_up_date ? parseDate(record.follow_up_date) : null }); setDrawerVisible(true); } },
      { key: 'whatsapp', icon: <WhatsAppOutlined />, label: 'WhatsApp', onClick: () => window.open(`https://wa.me/${record.phone?.replace(/[^0-9]/g, '')}`) },
      { key: 'wa-template', icon: <span>📋</span>, label: 'Send Template', onClick: () => setTemplateLead(record) },
      { key: 'email', icon: <MailOutlined />, label: 'Email', onClick: () => setEmailLead(record) },
      { type: 'divider' },
      { key: 'delete', icon: <DeleteOutlined />, label: 'Delete', danger: true, onClick: () => deleteMutation.mutate(record.lead_id) },
    ],
  }), [navigate, form, deleteMutation]);

  // ── Table columns (memoized to prevent recreation) ────────────────────────────────────────────────────
  const columns = useMemo(() => [
    {
      title: 'Lead',
      key: 'lead_info',
      fixed: 'left',
      width: 240,
      filteredValue: tableFilterState.lead_info || null,
      filterDropdown: ({ setSelectedKeys, selectedKeys, confirm, clearFilters }) => (
        <div style={{ padding: 8 }}>
          <Input placeholder="Search name / phone" value={selectedKeys[0]} onChange={e => setSelectedKeys([e.target.value])}
            onPressEnter={() => confirm()} style={{ marginBottom: 8, display: 'block' }} />
          <Space>
            <Button type="primary" size="small" onClick={() => confirm()}>Search</Button>
            <Button size="small" onClick={() => clearFilters()}>Reset</Button>
          </Space>
        </div>
      ),
      onFilter: (v, r) => (r.full_name + ' ' + r.phone).toLowerCase().includes(v.toLowerCase()),
      filterIcon: f => <SearchOutlined style={{ color: f ? '#1890ff' : undefined }} />,
      render: (_, r) => {
        // Compute decay risk badge
        let decayBadge = null;
        if (decayConfig?.enabled && r.last_contact_date && !isTerminalStatus(r.status)) {
          const hoursSilent = (Date.now() - new Date(r.last_contact_date).getTime()) / 3600000;
          if (r.ai_segment === 'Hot') {
            const threshold = decayConfig.hot_to_warm_hours || 48;
            if (hoursSilent >= threshold) {
              decayBadge = <Tooltip title={`No contact for ${Math.round(hoursSilent)}h — will decay to Warm on next engine cycle`}><Tag color="red" style={{ margin: '0 0 0 4px', fontSize: 10, cursor: 'help' }}>🔻 Overdue</Tag></Tooltip>;
            } else if (hoursSilent >= threshold * 0.75) {
              decayBadge = <Tooltip title={`${Math.round(threshold - hoursSilent)}h left before decay to Warm`}><Tag color="orange" style={{ margin: '0 0 0 4px', fontSize: 10, cursor: 'help' }}>⚠️ At Risk</Tag></Tooltip>;
            }
          } else if (r.ai_segment === 'Warm') {
            const threshold = decayConfig.warm_to_stale_hours || 168;
            if (hoursSilent >= threshold) {
              decayBadge = <Tooltip title={`No contact for ${Math.round(hoursSilent / 24)}d — will decay to Follow Up`}><Tag color="orange" style={{ margin: '0 0 0 4px', fontSize: 10, cursor: 'help' }}>🔻 Overdue</Tag></Tooltip>;
            } else if (hoursSilent >= threshold * 0.75) {
              decayBadge = <Tooltip title={`${Math.round((threshold - hoursSilent) / 24)}d left before decay to Follow Up`}><Tag style={{ margin: '0 0 0 4px', fontSize: 10, cursor: 'help', background: '#fef3c7', color: '#92400e', border: '1px solid #fde68a' }}>⚠️ At Risk</Tag></Tooltip>;
            }
          }
        }
        const editingName  = editingCell.leadId === r.lead_id && editingCell.field === 'full_name';
        const editingPhone = editingCell.leadId === r.lead_id && editingCell.field === 'phone';
        return (
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Avatar size={42} style={{ backgroundColor: r.status === 'Hot' ? '#ff4d4f' : r.status === 'Warm' ? '#faad14' : '#52c41a', flexShrink: 0 }}>
              {r.full_name?.charAt(0)?.toUpperCase()}
            </Avatar>
            <div style={{ minWidth: 0, flex: 1 }}>
              <div style={{ display: 'flex', alignItems: 'center', flexWrap: 'wrap', gap: 2 }}>
                {editingName ? (
                  <Input
                    autoFocus size="small" defaultValue={r.full_name}
                    style={{ width: 140, fontWeight: 600 }}
                    onPressEnter={e => commitEdit(r.lead_id, 'full_name', e.target.value)}
                    onBlur={e => commitEdit(r.lead_id, 'full_name', e.target.value)}
                  />
                ) : (
                  <>
                    <a onClick={() => navigate(`/leads/${r.lead_id}`)} style={{ fontWeight: 600, fontSize: 13 }}>{r.full_name}</a>
                    <EditOutlined
                      style={{ fontSize: 10, color: '#bbb', cursor: 'pointer', marginLeft: 2 }}
                      onClick={() => setEditingCell({ leadId: r.lead_id, field: 'full_name' })}
                    />
                  </>
                )}
                {decayBadge}
                {(r.is_repeated || (r.submission_count || 1) > 1 || repeatedLeadIds.has(r.lead_id)) && (
                  <Tooltip title={
                    `${r.submission_count || 2} submissions` +
                    (r.first_submission_at ? ` · first ${dayjs(r.first_submission_at).format('DD/MM')}` : '') +
                    (r.last_submission_at ? ` · last ${dayjs(r.last_submission_at).format('DD/MM')}` : '') +
                    ' · click to see full history'
                  }>
                    <Tag
                      color="volcano"
                      onClick={() => navigate(`/leads/${r.lead_id}`)}
                      style={{ fontSize: 10, margin: '0 0 0 2px', cursor: 'pointer', padding: '0 4px' }}
                    >
                      Repeated ×{r.submission_count || 2}
                    </Tag>
                  </Tooltip>
                )}
              </div>
              {editingPhone ? (
                <Input
                  autoFocus size="small" defaultValue={r.phone}
                  prefix={<PhoneOutlined />}
                  style={{ marginTop: 2, width: 150, fontSize: 11 }}
                  onPressEnter={e => commitEdit(r.lead_id, 'phone', e.target.value)}
                  onBlur={e => commitEdit(r.lead_id, 'phone', e.target.value)}
                />
              ) : (
                <div style={{ fontSize: 11, color: '#888', marginTop: 2, display: 'flex', alignItems: 'center', gap: 4 }}>
                  <PhoneOutlined /> {r.phone}
                  <EditOutlined
                    style={{ fontSize: 9, color: '#ccc', cursor: 'pointer' }}
                    onClick={() => setEditingCell({ leadId: r.lead_id, field: 'phone' })}
                  />
                </div>
              )}
            </div>
          </div>
        );
      },
    },
    {
      title: 'Email',
      dataIndex: 'email',
      key: 'email',
      width: 220,
      ellipsis: true,
      render: (email) => email
        ? <a href={`mailto:${email}`} onClick={(e) => e.stopPropagation()} style={{ fontSize: 12 }}>{email}</a>
        : <Text type="secondary">—</Text>,
    },
    {
      title: 'Country',
      dataIndex: 'country',
      key: 'country',
      width: 150,
      filteredValue: tableFilterState.country || null,
      filters: colFilter('country', uniqueCountries, tableFilterState.country),
      render: (c, r) => (
        <Select
          variant="borderless"
          value={c || undefined}
          placeholder={<Text type="secondary"><GlobalOutlined /> Country</Text>}
          size="small"
          style={{ width: '100%', minWidth: 120 }}
          showSearch
          allowClear
          filterOption={(input, opt) => opt.value.toLowerCase().includes(input.toLowerCase())}
          options={COUNTRIES.map(ct => ({ value: ct, label: ct }))}
          onChange={v => inlineUpdate(r.lead_id, 'country', v || null)}
        />
      ),
    },
    {
      title: 'Course',
      dataIndex: 'course_interested',
      key: 'course',
      width: 200,
      filteredValue: tableFilterState.course || null,
      filters: colFilter('course', uniqueCourses, tableFilterState.course),
      render: (c, r) => (
        <Select
          variant="borderless"
          value={c || undefined}
          placeholder={<Text type="secondary"><BookOutlined /> Course</Text>}
          size="small"
          style={{ width: '100%', minWidth: 160 }}
          showSearch
          allowClear
          searchValue={inlineCourseSearch}
          onSearch={setInlineCourseSearch}
          filterOption={(input, opt) => opt.label.toLowerCase().includes(input.toLowerCase())}
          options={uniqueCourses.map(co => ({ value: co, label: co }))}
          onChange={v => { inlineUpdate(r.lead_id, 'course_interested', v || null); setInlineCourseSearch(''); }}
          dropdownRender={menu => (
            <>
              {menu}
              {inlineCourseSearch.trim() && !uniqueCourses.some(co => co.toLowerCase() === inlineCourseSearch.trim().toLowerCase()) && (
                <>
                  <Divider style={{ margin: '4px 0' }} />
                  <div
                    style={{ padding: '6px 12px', cursor: 'pointer', color: '#1677ff' }}
                    onMouseDown={e => e.preventDefault()}
                    onClick={() => {
                      inlineUpdate(r.lead_id, 'course_interested', inlineCourseSearch.trim());
                      setInlineCourseSearch('');
                    }}
                  >
                    <PlusOutlined /> Add "{inlineCourseSearch.trim()}" as new course
                  </div>
                </>
              )}
            </>
          )}
        />
      ),
    },
    {
      title: 'Source',
      dataIndex: 'source',
      key: 'source',
      width: 140,
      filteredValue: tableFilterState.source || null,
      filters: colFilter('source', uniqueSources, tableFilterState.source),
      render: (s, r) => (
        <Select
          variant="borderless"
          value={s || undefined}
          placeholder={<Text type="secondary">Source</Text>}
          size="small"
          style={{ width: '100%', minWidth: 110 }}
          allowClear
          options={SOURCE_OPTIONS.map(o => ({ value: o, label: o }))}
          onChange={v => inlineUpdate(r.lead_id, 'source', v || null)}
        />
      ),
    },
    {
      title: 'Ad Name',
      dataIndex: 'ad_name',
      key: 'ad_name',
      width: 180,
      ellipsis: true,
      filteredValue: tableFilterState.ad_name || null,
      filters: colFilter('ad_name', uniqueAdNames, tableFilterState.ad_name),
      render: (adName) => adName
        ? <Tooltip title={adName}><Text style={{ fontSize: 12 }}>{adName}</Text></Tooltip>
        : <Text type="secondary" style={{ fontSize: 12 }}>—</Text>,
    },
    {
      title: 'Assigned To',
      dataIndex: 'assigned_to',
      key: 'assigned_to',
      width: 160,
      filteredValue: tableFilterState.assigned_to || null,
      filters: [
        ...((!facetCounts.assigned_to || facetCount('assigned_to', '__none__') > 0 || (tableFilterState.assigned_to || []).includes('__none__'))
          ? [{ text: facetCounts.assigned_to ? `Unassigned (${facetCount('assigned_to', '__none__').toLocaleString('en-IN')})` : 'Unassigned', value: '__none__' }] : []),
        ...colFilter('assigned_to', uniqueAssigned, tableFilterState.assigned_to),
      ],
      render: (val, r) => (
        <Select value={val || undefined} placeholder="Assign..." size="small" style={{ width: '100%' }} allowClear
          disabled={isCounselor}
          loading={!isCounselor && (!users || users.length === 0)}
          onChange={v => inlineUpdate(r.lead_id, 'assigned_to', v || null)}
          options={isCounselor
            ? (authUser?.full_name ? [{ label: authUser.full_name, value: authUser.full_name }] : [])
            : (users || []).map(u => ({ label: u.full_name, value: u.full_name }))} />
      ),
    },
    {
      title: 'Status',
      dataIndex: 'status',
      key: 'status',
      width: 160,
      filteredValue: tableFilterState.status || null,
      filters: colFilter('status', uniqueStatuses, tableFilterState.status),
      render: (s, r) => (
        <Select
          variant="borderless"
          value={s || undefined}
          size="small"
          style={{ width: '100%', minWidth: 130 }}
          onChange={v => {
            if (v === 'Enrolled') {
              setEnrollmentLead(r); // open enrollment modal
            } else if (missingFollowUp(v, r.follow_up_date)) {
              setNeedDate({ lead: r, status: v });
            } else {
              inlineUpdate(r.lead_id, 'status', v);
            }
          }}
          options={STATUS_OPTIONS.map(opt => ({
            value: opt,
            label: <Tag color={STATUS_COLOR_MAP[opt] || 'default'} style={{ marginRight: 0 }}>{opt}</Tag>,
          }))}
        />
      ),
    },
    {
      title: 'Company',
      dataIndex: 'company',
      key: 'company',
      width: 120,
      filteredValue: tableFilterState.company || null,
      filters: colFilter('company', COMPANY_OPTIONS, tableFilterState.company),
      render: (c, r) => (
        <Select
          variant="borderless"
          value={c || undefined}
          placeholder={<Text type="secondary">Company</Text>}
          size="small"
          style={{ width: '100%', minWidth: 90 }}
          allowClear
          options={COMPANY_OPTIONS.map(o => ({ value: o, label: o }))}
          onChange={v => inlineUpdate(r.lead_id, 'company', v || null)}
        />
      ),
    },
    {
      title: 'AI Score',
      dataIndex: 'ai_score',
      key: 'ai_score',
      width: 130,
      sorter: (a, b) => (a.ai_score || 0) - (b.ai_score || 0),
      render: (score) => (
        <div>
          <Progress percent={score || 0} size="small"
            strokeColor={{ '0%': '#108ee9', '50%': '#87d068', '100%': '#ff4d4f' }}
            format={p => `${p?.toFixed(0)}`} />
        </div>
      ),
    },
    {
      title: 'Revenue',
      key: 'revenue',
      width: 120,
      sorter: (a, b) => {
        const aR = a.status === 'Enrolled' ? a.actual_revenue : a.expected_revenue;
        const bR = b.status === 'Enrolled' ? b.actual_revenue : b.expected_revenue;
        return (aR || 0) - (bR || 0);
      },
      render: (_, r) => {
        const isEnrolled = r.status === 'Enrolled';
        const field = isEnrolled ? 'actual_revenue' : 'expected_revenue';
        const rev = isEnrolled ? r.actual_revenue : r.expected_revenue;
        const isEditingRev = editingCell.leadId === r.lead_id && editingCell.field === field;
        if (isEditingRev) {
          return (
            <InputNumber
              autoFocus
              size="small"
              defaultValue={rev || 0}
              style={{ width: 100 }}
              min={0}
              formatter={v => `₹ ${v}`.replace(/\B(?=(\d{3})+(?!\d))/g, ',')}
              parser={v => v.replace(/₹\s?|(,*)/g, '')}
              onChange={v => setEditingValue(v)}
              onPressEnter={() => commitEdit(r.lead_id, field, editingValue ?? rev ?? 0)}
              onBlur={() => commitEdit(r.lead_id, field, editingValue ?? rev ?? 0)}
            />
          );
        }
        return (
          <div
            style={{ cursor: 'pointer' }}
            onClick={() => { setEditingCell({ leadId: r.lead_id, field }); setEditingValue(rev || 0); }}
          >
            <div style={{ fontWeight: 600, color: isEnrolled ? '#52c41a' : '#faad14', display: 'flex', alignItems: 'center', gap: 4 }}>
              ₹{((rev || 0) / 1000).toFixed(0)}K
              <EditOutlined style={{ fontSize: 10, color: '#ccc' }} />
            </div>
            <Text type="secondary" style={{ fontSize: 11 }}>{isEnrolled ? 'Actual' : 'Expected'}</Text>
          </div>
        );
      },
    },
    {
      title: 'Follow Up',
      dataIndex: 'follow_up_date',
      key: 'follow_up_date',
      width: 140,
      filteredValue: tableFilterState.follow_up_date || null,
      sorter: (a, b) => new Date(a.follow_up_date || 0) - new Date(b.follow_up_date || 0),
      ...makeDateFilter('follow_up_date'),
      render: (date, r) => {
        // Terminal leads (Enrolled / Junk / Not Interested) have no follow-up cycle.
        if (isTerminalStatus(r.status)) {
          return <Text type="secondary" style={{ fontSize: 12 }}>—</Text>;
        }
        const d = date ? parseDate(date) : null;
        const overdue = d && d.isBefore(dayjs(), 'day');
        const isToday  = d && d.isSame(dayjs(), 'day');
        return (
          <DatePicker
            variant="borderless"
            value={d}
            showTime={{ format: 'hh:mm A', use12Hours: true }}
            format="DD/MM hh:mm A"
            size="small"
            placeholder="Set follow-up"
            style={{
              width: '100%', minWidth: 150,
              color: overdue ? '#ff4d4f' : isToday ? '#faad14' : undefined,
            }}
            allowClear
            onChange={v => inlineUpdate(r.lead_id, 'follow_up_date', v ? v.toISOString() : null)}
            renderExtraFooter={() =>
              d ? (
                <div style={{ fontSize: 11, color: '#888', padding: '2px 4px' }}>
                  {d.fromNow()}
                  {overdue && <Tag color="red" style={{ marginLeft: 6, fontSize: 10 }}>Overdue</Tag>}
                  {isToday && <Tag color="orange" style={{ marginLeft: 6, fontSize: 10 }}>Today</Tag>}
                </div>
              ) : null
            }
          />
        );
      },
    },
    {
      title: 'Created',
      dataIndex: 'created_at',
      key: 'created_at',
      width: 140,
      filteredValue: tableFilterState.created_at || null,
      sorter: (a, b) => new Date(a.created_at) - new Date(b.created_at),
      ...makeDateFilter('created_at'),
      render: (d) => {
        const parsed = parseDate(d);
        return (
          <Tooltip title={parsed ? parsed.format('DD/MM/YYYY, hh:mm A') : '—'}>
            <Text type="secondary">{parsed ? parsed.fromNow() : '—'}</Text>
          </Tooltip>
        );
      },
    },
    {
      title: 'Last Updated',
      dataIndex: 'updated_at',
      key: 'updated_at',
      width: 140,
      filteredValue: tableFilterState.updated_at || null,
      sorter: (a, b) => new Date(a.updated_at || a.created_at) - new Date(b.updated_at || b.created_at),
      ...makeDateFilter('updated_at'),
      render: (d, r) => {
        const date = d || r.created_at;
        const parsed = parseDate(date);
        return (
          <Tooltip title={parsed ? parsed.format('DD/MM/YYYY, hh:mm A') : '—'}>
            <Text type="secondary">{parsed ? parsed.fromNow() : '—'}</Text>
          </Tooltip>
        );
      },
    },
    {
      title: 'Actions',
      key: 'actions',
      fixed: 'right',
      width: 120,
      render: (_, r) => (
        <Space>
          <Button type="primary" size="small" icon={<EyeOutlined />}
            aria-label={`View ${r.full_name || 'lead'}`}
            onClick={() => navigate(`/leads/${r.lead_id}`)} />
          <Tooltip title="WhatsApp Chat">
            <Button
              size="small"
              icon={<MessageOutlined />}
              aria-label={`WhatsApp chat with ${r.full_name || 'lead'}`}
              style={{ background: '#25d366', borderColor: '#25d366', color: '#fff' }}
              onClick={() => {
                if (isFeatureEnabled('WHATSAPP_CHAT')) { setChatLead(r); return; }
                const url = whatsappUrl(r);
                if (url) window.open(url, '_blank', 'noopener'); else message.warning('This lead has no usable phone number');
              }}
            />
          </Tooltip>
          <Dropdown menu={getActionMenu(r)} trigger={['click']}>
            <Button size="small" icon={<MoreOutlined />} aria-label={`More actions for ${r.full_name || 'lead'}`} />
          </Dropdown>
        </Space>
      ),
    },
  ], [uniqueCountries, uniqueCourses, uniqueSources, uniqueStatuses, uniqueAssigned, uniqueAdNames, facetCounts, isCounselor, authUser, users, navigate, decayConfig, updateMutation, inlineUpdate, handleTableChange, getActionMenu, editingCell, setEditingCell, commitEdit, setEditingValue, tableFilterState, repeatedLeadIds, inlineCourseSearch]);

  // Only the columns the user has chosen (+ the always-on Lead/Actions columns).
  const visibleColumns = useMemo(
    () => columns.filter((c) => MANDATORY_LEAD_COLUMNS.includes(c.key) || visibleColumnKeys.includes(c.key)),
    [columns, visibleColumnKeys]
  );

  const activeAdvFilters = Object.values(advFilters).filter(v => v && (Array.isArray(v) ? v.length > 0 : true)).length;

  // ── Render ─────────────────────────────────────────────────────────────────
  return (
    <div style={{ padding: 24, background: '#f0f2f5', minHeight: '100vh' }}>

      {/* ══════════════════════════════════════════════════════════════════════
          FIELD MAPPING MODAL (NEW)
      ══════════════════════════════════════════════════════════════════════ */}
      <FieldMappingModal
        visible={mappingVisible}
        onCancel={() => {
          setMappingVisible(false);
          setRawFileData({ columns: [], rows: [] });
        }}
        fileColumns={rawFileData.columns}
        previewData={rawFileData.rows}
        onConfirm={handleMappingConfirm}
      />

      {/* ── Stats Row ── */}
      <Row gutter={[12, 12]} style={{ marginBottom: 20 }}>
        {[
          { label: 'Total Leads', value: stats.total, icon: <TeamOutlined />, color: '#1890ff' },
          { label: 'Hot 🔥', value: stats.hot, icon: <FireOutlined />, color: '#ff4d4f' },
          { label: 'Warm ⚡', value: stats.warm, icon: <ThunderboltOutlined />, color: '#faad14' },
          { label: 'Enrolled ✅', value: stats.enrolled, icon: <StarOutlined />, color: '#52c41a' },
          { label: 'Follow-up Today', value: stats.followUpToday, icon: <CalendarOutlined />, color: '#722ed1' },
          { label: 'Overdue ⚠️', value: stats.overdue, icon: <ClockCircleOutlined />, color: stats.overdue > 0 ? '#ff4d4f' : '#8c8c8c' },
          { label: 'Avg Score', value: stats.avgScore == null ? null : `${stats.avgScore}`, icon: null, color: '#13c2c2' },
          { label: 'Revenue', value: stats.revenue == null ? null : `₹${(stats.revenue / 1000).toFixed(0)}K`, icon: null, color: '#52c41a' },
        ].map(({ label, value, icon, color }) => (
          <Col xs={12} sm={8} md={6} lg={3} key={label}>
            <Card size="small" hoverable style={{ textAlign: 'center', cursor: 'pointer' }}>
              <Statistic title={<span style={{ fontSize: 11 }}>{label}</span>} value={value == null ? (summaryFailed ? '–' : '…') : value}
                prefix={icon} valueStyle={{ color, fontSize: 20, opacity: value == null || (isFetching && !summaryFresh) ? 0.45 : 1 }} />
            </Card>
          </Col>
        ))}
      </Row>

      {/* ── Main Card ── */}
      <Card
        title={
          <Space>
            <Title level={4} style={{ margin: 0 }}>Lead Management</Title>
            <Badge count={totalLeads} style={{ backgroundColor: '#1890ff' }} />
            {isFetching && !isLoading && (
              <span style={{ fontSize: 12, color: '#1890ff', fontWeight: 400 }}>
                <SyncOutlined spin style={{ marginRight: 4 }} />refreshing…
              </span>
            )}
          </Space>
        }
        extra={
          <Space wrap>
            <Segmented value={quickFilter} onChange={v => { setQuickFilter(v); try { sessionStorage.setItem('leadsEnhanced_quickFilter', v); } catch {} }}
              options={[
                ['all', 'All'], ['fresh', '🆕 Fresh'], ['hot', '🔥 Hot'], ['warm', '⚡ Warm'], ['followup', '🔄 Follow Up'],
                ['today', '📅 Created Today'], ['followup_today', '📞 Follow-up Today'], ['overdue', '⚠️ Overdue'],
              ].map(([value, label]) => {
                const n = summary?.tabs?.[value];
                return { value, label: n == null ? label : `${label} (${n.toLocaleString('en-IN')})` };
              })} />
            <Input.Search 
              placeholder="Search name / email / phone..." 
              allowClear 
              style={{ width: 240 }}
              value={searchText}
              onChange={e => { setSearchText(e.target.value); try { sessionStorage.setItem('leadsEnhanced_searchText', e.target.value); } catch {} }} 
              prefix={<SearchOutlined />}
              suffix={searchText !== debouncedSearch && <SyncOutlined spin style={{ color: '#1890ff' }} />}
            />
            <Tooltip title={activeAdvFilters ? `${activeAdvFilters} filters active` : 'Advanced Filters'}>
              <Badge count={activeAdvFilters} size="small">
                <Button icon={<FunnelPlotOutlined />} type={activeAdvFilters ? 'primary' : 'default'}
                  onClick={() => setFilterDrawerVisible(true)}>Filters</Button>
              </Badge>
            </Tooltip>
            <Button icon={<SyncOutlined />} onClick={() => { setAdvFilters({}); setFilters({}); setSearchText(''); setQuickFilter('all'); setTableFilterState({}); setColumnFilters({}); try { sessionStorage.removeItem('leadsEnhanced_tableFilterState'); sessionStorage.removeItem('leadsEnhanced_quickFilter'); sessionStorage.removeItem('leadsEnhanced_searchText'); sessionStorage.removeItem('leadsEnhanced_advFilters'); } catch {} message.success('Filters cleared'); }}>Clear</Button>
            <Button icon={<DownloadOutlined />} onClick={downloadTemplate}>Template</Button>
            <Button icon={<ImportOutlined />} onClick={() => { resetImport(); setImportVisible(true); }}>Import</Button>
            <Button icon={<ImportOutlined />} onClick={() => { resetImport(); setImportCompany('Satish'); setImportVisible(true); }}>Import Satish</Button>
            <Dropdown
              menu={{
                items: [
                  { key: 'page', label: `Export current page (${filteredLeads.length})`, icon: <ExportOutlined />, onClick: handleExport },
                  { key: 'all', label: `Export all ${totalLeads} leads`, icon: <DownloadOutlined />, onClick: handleExportAll },
                  { type: 'divider' },
                  { key: 'mbg', label: 'Export for MBG (WhatsApp import)', icon: <WhatsAppOutlined style={{ color: '#25D366' }} />, onClick: handleMbgExport },
                ],
              }}
            >
              <Button icon={<ExportOutlined />} loading={isExporting || isMbgExporting}>Export</Button>
            </Dropdown>
            <Popover
              trigger="click"
              placement="bottomRight"
              open={columnPickerOpen}
              onOpenChange={(open) => { setColumnPickerOpen(open); if (open) setDraftColumns(visibleColumnKeys); }}
              title="Columns to show"
              content={
                <div style={{ width: 260 }}>
                  {LEAD_COLUMN_GROUPS.map((group) => (
                    <div key={group} style={{ marginBottom: 8 }}>
                      <Text type="secondary" style={{ fontSize: 11, textTransform: 'uppercase' }}>{group}</Text>
                      <div style={{ display: 'flex', flexDirection: 'column' }}>
                        {LEAD_COLUMN_OPTIONS.filter((c) => c.group === group).map((c) => (
                          <Checkbox
                            key={c.key}
                            checked={draftColumns.includes(c.key)}
                            onChange={(e) => setDraftColumns((prev) => (
                              e.target.checked ? [...prev, c.key] : prev.filter((k) => k !== c.key)
                            ))}
                          >
                            {c.label}
                          </Checkbox>
                        ))}
                      </div>
                    </div>
                  ))}
                  <Divider style={{ margin: '8px 0' }} />
                  <Space style={{ width: '100%', justifyContent: 'space-between' }}>
                    <Button size="small" onClick={() => setDraftColumns(DEFAULT_VISIBLE_LEAD_COLUMNS)}>Reset to default</Button>
                    <Button size="small" type="primary" loading={saveColumnsMutation.isPending}
                      onClick={() => saveColumnsMutation.mutate(draftColumns)}>
                      Save
                    </Button>
                  </Space>
                </div>
              }
            >
              <Button icon={<SettingOutlined />}>Columns</Button>
            </Popover>
            <Button icon={<ReloadOutlined />} aria-label="Refresh leads" onClick={() => refetch()} />
            <Badge
              count={repeatedData?.total || repeatedLeadIds.size || 0}
              size="small" color="volcano"
              title={repeatedData ? undefined : 'Open to load the full count'}
            >
              <Button
                icon={<WarningOutlined />}
                danger={(repeatedData?.total || repeatedLeadIds.size || 0) > 0}
                onClick={() => setRepeatDrawerVisible(true)}
              >
                Repeated Leads
              </Button>
            </Badge>
            <Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); form.setFieldsValue({ assigned_to: authUser?.full_name || null }); setDrawerVisible(true); }}>Add Lead</Button>
          </Space>
        }
      >
        {/* Error Alert */}
        {isError && (
          <Alert
            style={{ marginBottom: 16 }}
            message={
              error?.code === 'ECONNABORTED' || error?.message?.includes('timeout')
                ? '⏳ Server is waking up — please wait a moment'
                : 'Failed to load leads'
            }
            description={
              error?.code === 'ECONNABORTED' || error?.message?.includes('timeout')
                ? 'The backend server on Render went to sleep due to inactivity. It takes about 30–60 seconds to restart. Click Retry or wait — it will auto-retry in 15 seconds.'
                : error?.message || 'An error occurred while fetching leads. Please try again.'
            }
            type={error?.code === 'ECONNABORTED' || error?.message?.includes('timeout') ? 'warning' : 'error'}
            showIcon
            action={
              <Space>
                <Button size="small" type="primary" onClick={() => refetch()}>
                  Retry Now
                </Button>
                {(error?.code === 'ECONNABORTED' || error?.message?.includes('timeout')) && (
                  <AutoRetryCountdown onRetry={refetch} seconds={15} />
                )}
              </Space>
            }
            closable
          />
        )}

        {/* Bulk bar */}
        {selectedRows.length > 0 && (
          <Alert style={{ marginBottom: 12 }}
            message={
              <Space>
                <Text strong>{selectedRows.length} selected</Text>
                <Button size="small" onClick={() => setSelectedRows(filteredLeads.map(l => l.lead_id))}>Select All {filteredLeads.length}</Button>
                <Button size="small" onClick={() => setSelectedRows([])}>Clear</Button>
                <Button size="small" type="primary" onClick={() => setBulkDrawerVisible(true)}>Bulk Update</Button>
                <Button size="small" icon={<MailOutlined />} onClick={() => setBulkEmailOpen(true)}>Email</Button>
                <Button size="small" danger onClick={() => {
                  Modal.confirm({
                    title: `Delete ${selectedRows.length} leads?`,
                    content: 'This action cannot be undone.',
                    onOk: async () => {
                      const total = selectedRows.length;
                      const results = await Promise.allSettled(
                        selectedRows.map(id => leadsAPI.delete(id))
                      );
                      const failed = results.filter(r => r.status === 'rejected').length;
                      setSelectedRows([]);
                      queryClient.invalidateQueries({ queryKey: ['leads'] });
                      if (failed === 0) {
                        message.success(`Successfully deleted ${total} leads!`);
                      } else {
                        message.warning(`Deleted ${total - failed} leads. ${failed} failed.`);
                      }
                    },
                  });
                }}>Bulk Delete</Button>
              </Space>
            } type="info" showIcon />
        )}

        <Table
          columns={visibleColumns}
          dataSource={filteredLeads}
          loading={{
            spinning: isLoading || isFetching,
            tip: isLoading ? '⏳ Loading leads… (if slow, server is waking up — takes ~30s)' : 'Refreshing…',
          }}
          rowKey="lead_id"
          scroll={{ x: 1800 }}
          size="middle"
          onChange={handleTableChange}
          rowSelection={{
            selectedRowKeys: selectedRows,
            onChange: (keys) => setSelectedRows(keys),
            preserveSelectedRowKeys: true,
          }}
          pagination={{
            total: totalLeads,
            pageSize: pageSize,
            current: currentPage,
            showSizeChanger: true,
            pageSizeOptions: ['25','50','100','250','500'],
            showTotal: (t, range) => `${range[0]}-${range[1]} of ${t} leads`,
            position: ['bottomCenter'],
            onChange: (page, size) => {
              setCurrentPage(page);
              if (size !== pageSize) {
                setPageSize(size);
                setCurrentPage(1);
              }
            },
            showQuickJumper: true,
          }}
          locale={{ emptyText: <Empty description="No leads found"><Button type="primary" icon={<PlusOutlined />} onClick={() => { form.resetFields(); form.setFieldsValue({ assigned_to: authUser?.full_name || null }); setDrawerVisible(true); }}>Add First Lead</Button></Empty> }}
          rowClassName={r => isActiveOverdue(r) ? 'overdue-row' : ''}
        />
      </Card>

      {/* ══════════════════════════════════════════════════════════════════════
          IMPORT MODAL
      ══════════════════════════════════════════════════════════════════════ */}
      <Modal
        title={<Space><ImportOutlined /> Bulk Import Leads{importCompany && <Tag color="purple">Company: {importCompany}</Tag>}</Space>}
        open={importVisible}
        onCancel={() => { setImportVisible(false); resetImport(); }}
        footer={null}
        width={700}
      >
        <Steps current={importStep} style={{ marginBottom: 24 }}
          items={[{ title: 'Upload' }, { title: 'Preview' }, { title: 'Importing' }, { title: 'Done' }]} />

        {/* Step 0: Upload */}
        {importStep === 0 && (
          <div>
            <Alert type="info" showIcon style={{ marginBottom: 16 }}
              message="Supported Formats: CSV, Excel (.xlsx, .xls), ODS"
              description={
                <div>
                  Required columns: <Text code>full_name</Text>, <Text code>phone</Text><br />
                  Optional: email, country, source, course_interested, status, assigned_to, expected_revenue, whatsapp<br />
                  <Button size="small" type="link" icon={<DownloadOutlined />} onClick={downloadTemplate} style={{ padding: 0, marginTop: 4 }}>
                    Download template CSV
                  </Button>
                </div>
              }
            />
            <Dragger beforeUpload={handleFileRead} accept=".csv,.xlsx,.xls,.ods" showUploadList={false}>
              <p className="ant-upload-drag-icon"><UploadOutlined style={{ fontSize: 48, color: '#1890ff' }} /></p>
              <p className="ant-upload-text">Click or drag file here to upload</p>
              <p className="ant-upload-hint">Supports CSV, Excel (.xlsx, .xls), and ODS. Max 5,000 rows.</p>
            </Dragger>
          </div>
        )}

        {/* Step 1: Preview */}
        {importStep === 1 && (
          <div>
            <Row gutter={16} style={{ marginBottom: 16 }}>
              <Col span={8}>
                <Card size="small" style={{ textAlign: 'center', background: '#f6ffed', border: '1px solid #b7eb8f' }}>
                  <Statistic title="Valid Rows" value={importData.length} prefix={<CheckCircleOutlined style={{ color: '#52c41a' }} />} valueStyle={{ color: '#52c41a' }} />
                </Card>
              </Col>
              <Col span={8}>
                <Card size="small" style={{ textAlign: 'center', background: '#fff2f0', border: '1px solid #ffccc7' }}>
                  <Statistic title="Errors" value={importErrors.length} prefix={<CloseCircleOutlined style={{ color: '#ff4d4f' }} />} valueStyle={{ color: '#ff4d4f' }} />
                </Card>
              </Col>
              <Col span={8}>
                <Card size="small" style={{ textAlign: 'center' }}>
                  <Statistic title="Total Rows" value={importData.length + importErrors.length} />
                </Card>
              </Col>
            </Row>

            {importErrors.length > 0 && (
              <Alert type="warning" showIcon style={{ marginBottom: 12 }}
                message={`${importErrors.length} rows skipped`}
                description={<ul style={{ marginBottom: 0 }}>{importErrors.slice(0, 5).map((e, i) => <li key={i}>Row {e.row}: {e.msg}</li>)}{importErrors.length > 5 && <li>...and {importErrors.length - 5} more</li>}</ul>}
              />
            )}

            <Table
              size="small"
              scroll={{ x: 600, y: 300 }}
              dataSource={importData.slice(0, 10)}
              rowKey={(_, i) => i}
              pagination={false}
              columns={[
                { title: 'Name', dataIndex: 'full_name', width: 150 },
                { title: 'Phone', dataIndex: 'phone', width: 130 },
                { title: 'Email', dataIndex: 'email', width: 160, ellipsis: true },
                { title: 'Country', dataIndex: 'country', width: 100 },
                { title: 'Course', dataIndex: 'course_interested', width: 150, ellipsis: true },
                { title: 'Status', dataIndex: 'status', width: 100, render: s => <Tag>{s}</Tag> },
              ]}
            />
            {importData.length > 10 && <Text type="secondary" style={{ fontSize: 12 }}>Showing first 10 of {importData.length} rows</Text>}

            <Divider />
            <Space>
              <Button onClick={() => setImportStep(0)}>Back</Button>
              <Button type="primary" onClick={handleImportSubmit} disabled={!importData.length}
                icon={<UploadOutlined />}>
                Import {importData.length} Leads
              </Button>
            </Space>
          </div>
        )}

        {/* Step 2: Importing */}
        {importStep === 2 && (
          <div style={{ textAlign: 'center', padding: 40 }}>
            <Progress type="circle" percent={importProgress} status={importProgress < 100 ? 'active' : 'success'} />
            <p style={{ marginTop: 16, fontSize: 16 }}>
              {importProgress < 100 ? 'Processing bulk import...' : 'Import complete!'}
            </p>
            <p style={{ color: '#8c8c8c' }}>Importing {importData.length} leads with AI scoring</p>
          </div>
        )}

        {/* Step 3: Done */}
        {importStep === 3 && (
          <div>
            <div style={{ textAlign: 'center', padding: '20px 0' }}>
              <CheckCircleOutlined style={{ fontSize: 64, color: '#52c41a' }} />
              <Title level={3} style={{ marginTop: 16 }}>Import Complete!</Title>
              <p style={{ fontSize: 16, marginBottom: 24 }}>
                <Text strong>{importData.length - importErrors.filter(e => e.msg.includes(':')).length}</Text> leads imported successfully
                {importErrors.filter(e => e.msg.includes(':')).length > 0 && (
                  <span>, <Text type="danger" strong>{importErrors.filter(e => e.msg.includes(':')).length}</Text> failed</span>
                )}
              </p>
            </div>
            
            {importErrors.filter(e => e.msg.includes(':')).length > 0 && (
              <>
                <Divider />
                {/* Duplicates section */}
                {importErrors.filter(e => e.duplicate).length > 0 && (
                  <Alert
                    type="warning"
                    showIcon
                    icon={<WarningOutlined />}
                    message={`${importErrors.filter(e => e.duplicate).length} duplicate lead(s) — already in CRM`}
                    description={
                      <div style={{ maxHeight: 250, overflow: 'auto', marginTop: 8 }}>
                        {importErrors.filter(e => e.duplicate).map((e, i) => (
                          <div key={i} style={{
                            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
                            padding: '8px 12px', marginBottom: 6,
                            background: '#fffbeb', border: '1px solid #fde68a', borderRadius: 8,
                          }}>
                            <div>
                              <Text strong style={{ fontSize: 13 }}>{e.name}</Text>
                              <span style={{ marginLeft: 8, fontSize: 12, color: '#6b7280' }}>Row {e.row}</span>
                              {e.existing_lead_id && (
                                <Tag style={{ marginLeft: 8 }} color="blue">{e.existing_lead_id}</Tag>
                              )}
                            </div>
                            <div style={{ textAlign: 'right' }}>
                              <div style={{ fontSize: 12, color: '#374151' }}>
                                <span style={{ fontWeight: 600 }}>Owner: </span>
                                <Tag color={e.existing_owner && e.existing_owner !== 'Unassigned' ? 'purple' : 'default'}>
                                  {e.existing_owner || 'Unassigned'}
                                </Tag>
                              </div>
                              {e.existing_status && (
                                <Tag color="green" style={{ marginTop: 4 }}>{e.existing_status}</Tag>
                              )}
                            </div>
                          </div>
                        ))}
                      </div>
                    }
                    style={{ marginBottom: 16, textAlign: 'left' }}
                  />
                )}
                {/* Other errors section */}
                {importErrors.filter(e => e.msg.includes(':') && !e.duplicate).length > 0 && (
                  <Alert
                    type="error"
                    showIcon
                    message={`${importErrors.filter(e => e.msg.includes(':') && !e.duplicate).length} leads failed to import`}
                    description={
                      <div style={{ maxHeight: 200, overflow: 'auto' }}>
                        <ul style={{ marginBottom: 0, paddingLeft: 20 }}>
                          {importErrors.filter(e => e.msg.includes(':') && !e.duplicate).map((e, i) => (
                            <li key={i} style={{ marginBottom: 4 }}>
                              <Text code>Row {e.row}</Text>: {e.msg.split(':').slice(1).join(':').trim()}
                            </li>
                          ))}
                        </ul>
                      </div>
                    }
                    style={{ marginBottom: 24, textAlign: 'left' }}
                  />
                )}
              </>
            )}
            
            <Space style={{ justifyContent: 'center', display: 'flex' }}>
              <Button onClick={() => { setImportVisible(false); resetImport(); }}>Close</Button>
              <Button type="primary" onClick={() => { setImportVisible(false); resetImport(); refetch(); }}>View Leads</Button>
            </Space>
          </div>
        )}
      </Modal>

      {/* ══════════════════════════════════════════════════════════════════════
          ADD / EDIT LEAD DRAWER
      ══════════════════════════════════════════════════════════════════════ */}
      <Drawer
        title={form.getFieldValue('lead_id') ? 'Edit Lead' : '➕ Add New Lead'}
        width={620}
        open={drawerVisible}
        onClose={() => { setDrawerVisible(false); form.resetFields(); }}
        extra={
          <Space>
            <Button onClick={() => { setDrawerVisible(false); form.resetFields(); }}>Cancel</Button>
            <Button type="primary" onClick={() => form.submit()} loading={createMutation.isPending}>Save</Button>
          </Space>
        }
      >
        <Form form={form} layout="vertical"
          onFinish={async v => {
            // Only check duplicates when creating (no lead_id on form = new record)
            const isNew = !v.lead_id;
            // Normalize phone: prepend dial code if user entered only local digits
            const _normalizePhone = (rawPhone, country) => {
              if (!rawPhone) return rawPhone;
              const stripped = rawPhone.trim();
              if (stripped.startsWith('+')) return stripped;
              const dialCode = COUNTRY_DIAL_CODES[country];
              if (dialCode && !stripped.startsWith(dialCode)) return `+${dialCode}${stripped}`;
              return `+${stripped}`;
            };
            const _phone    = _normalizePhone(v.phone, v.country);
            const _whatsapp = _normalizePhone(v.whatsapp || v.phone, v.country);

            const leadData = {
              full_name: v.full_name,
              email: v.email || null,
              phone: _phone,
              whatsapp: _whatsapp,
              country: v.country,
              source: v.source || 'Direct',
              course_interested: v.course_interested,
              // Always default to the logged-in user's name if not explicitly assigned
              assigned_to: v.assigned_to || authUser?.full_name || null,
              qualification: v.qualification || null,
              company: v.company || null,
              status: v.status || 'Fresh',
              follow_up_date: v.follow_up_date ? v.follow_up_date.toISOString() : null,
              notes: v.notes || null,
              expected_revenue: v.expected_revenue != null ? Number(v.expected_revenue) : null,
              actual_revenue:   v.actual_revenue   != null ? Number(v.actual_revenue)   : null,
              utm_source:   v.utm_source   || null,
              utm_medium:   v.utm_medium   || null,
              utm_campaign: v.utm_campaign || null,
            };

            // If enrolling — show payment details modal first
            if (leadData.status === 'Enrolled') {
              setPendingFormData({ leadData, isNew, leadId: v.lead_id });
              // The lead_id makes the form load the payments already recorded; without it an enrolled
              // student's plan opened blank and saving replaced it
              setEnrollmentLead({ full_name: leadData.full_name, lead_id: isNew ? undefined : v.lead_id, _fromForm: true });
              return;
            }

            if (isNew) {
              try {
                const res = await duplicatesAPI.check({
                  phone: leadData.phone,
                  email: leadData.email,
                  full_name: leadData.full_name,
                  country: leadData.country,
                });
                const dupes = res.data?.duplicates || [];
                if (dupes.length > 0) {
                  setPendingLeadData(leadData);
                  setDupCandidates(dupes);
                  setDupModalOpen(true);
                  return;
                }
              } catch {
                // If duplicate-check fails, proceed with creation normally
              }
              createMutation.mutate(leadData);
            } else {
              // Update existing lead
              updateMutation.mutate({ leadId: v.lead_id, data: leadData });
              setDrawerVisible(false);
              form.resetFields();
            }
          }}>
          <Form.Item name="lead_id" hidden>
            <Input />
          </Form.Item>
          <Form.Item name="full_name" label="Full Name" rules={[{ required: true }]}>
            <Input prefix={<UserOutlined />} placeholder="John Doe" size="large" />
          </Form.Item>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="email" label="Email">
                <Input prefix={<MailOutlined />} placeholder="john@email.com" />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="phone" label="Phone" rules={[{ required: true }]}>
                <Input
                  addonBefore={formDialCode || <PhoneOutlined />}
                  placeholder="9876543210"
                />
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="country" label="Country" rules={[{ required: true, message: 'Please select or enter a country' }]}>
                <AutoComplete
                  placeholder="Search or type a country…"
                  allowClear
                  filterOption={(input, option) =>
                    option.value.toLowerCase().includes(input.toLowerCase())
                  }
                  options={COUNTRIES.map(c => ({ value: c, label: c }))}
                />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="source" label="Source">
                <Select placeholder="Lead source">
                  {['Website','Facebook','Google Ads','Instagram','WhatsApp','Referral','Direct','LinkedIn','YouTube','PG-NEET'].map(s => <Option key={s} value={s}>{s}</Option>)}
                </Select>
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={16}>
            <Col span={16}>
              <Form.Item name="course_interested" label="Course Interested" rules={[{ required: true }]}>
                <Select placeholder="Select or type a course" showSearch
                  loading={!courses || courses.length === 0}
                  notFoundContent={!courses || courses.length === 0 ? "Loading courses..." : "No matching course — type to add a custom one"}
                  searchValue={addCourseSearch}
                  onSearch={setAddCourseSearch}
                  onChange={() => setAddCourseSearch('')}
                  onBlur={() => {
                    const typed = addCourseSearch.trim();
                    if (typed && !form.getFieldValue('course_interested')) {
                      const known = (courses || []).find(c => c.course_name.toLowerCase() === typed.toLowerCase());
                      form.setFieldsValue({ course_interested: known ? known.course_name : typed });
                    }
                    setAddCourseSearch('');
                  }}
                  onInputKeyDown={e => {
                    const typed = addCourseSearch.trim();
                    if (e.key === 'Enter' && typed && !(courses || []).some(c => c.course_name.toLowerCase().includes(typed.toLowerCase()))) {
                      form.setFieldsValue({ course_interested: typed });
                      setAddCourseSearch('');
                    }
                  }}
                  filterOption={(i, o) => String(o?.value ?? '').toLowerCase().includes(i.toLowerCase())}
                  dropdownRender={menu => (
                    <>
                      {menu}
                      {addCourseSearch.trim() && !(courses || []).some(c => c.course_name.toLowerCase() === addCourseSearch.trim().toLowerCase()) && (
                        <>
                          <Divider style={{ margin: '4px 0' }} />
                          <div
                            style={{ padding: '6px 12px', cursor: 'pointer', color: '#1677ff' }}
                            onMouseDown={e => e.preventDefault()}
                            onClick={() => {
                              form.setFieldsValue({ course_interested: addCourseSearch.trim() });
                              setAddCourseSearch('');
                            }}
                          >
                            <PlusOutlined /> Add "{addCourseSearch.trim()}" as new course
                          </div>
                        </>
                      )}
                    </>
                  )}>
                  {(courses || []).map(c => <Option key={c.id} value={c.course_name}>{c.course_name} — ₹{(c.price/1000).toFixed(0)}K</Option>)}
                </Select>
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="qualification" label="Qualification">
                <Select placeholder="Select" allowClear showSearch>
                  {QUALIFICATION_OPTIONS.map(q => <Option key={q} value={q}>{q}</Option>)}
                </Select>
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="company" label="Company">
                <Select placeholder="Select company" allowClear>
                  {COMPANY_OPTIONS.map(c => <Option key={c} value={c}>{c}</Option>)}
                </Select>
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="status" label="Status" initialValue="Fresh">
                <Select>{STATUS_OPTIONS.map(s => <Option key={s} value={s}>{s}</Option>)}</Select>
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item noStyle shouldUpdate={(p, c) => p.status !== c.status}>
                {({ getFieldValue }) => isTerminalStatus(getFieldValue('status')) ? (
                  <Form.Item label="Follow-up Date & Time">
                    <Text type="secondary" style={{ fontSize: 12 }}>
                      Not applicable for {getFieldValue('status')} leads
                    </Text>
                  </Form.Item>
                ) : (
                  <Form.Item name="follow_up_date" label="Follow-up Date & Time">
                    <DatePicker
                      showTime={{ format: 'hh:mm A', use12Hours: true }}
                      format="DD/MM/YYYY hh:mm A"
                      style={{ width: '100%' }}
                      placeholder="Select date and time"
                    />
                  </Form.Item>
                )}
              </Form.Item>
            </Col>
          </Row>
          <Row gutter={16}>
            <Col span={12}>
              <Form.Item name="expected_revenue" label="Expected Revenue (₹)">
                <InputNumber style={{ width: '100%' }} min={0} formatter={v => `₹ ${v}`.replace(/\B(?=(\d{3})+(?!\d))/g, ',')} parser={v => v.replace(/₹\s?|(,*)/g, '')} />
              </Form.Item>
            </Col>
            <Col span={12}>
              <Form.Item name="actual_revenue" label="Actual Revenue (₹)">
                <InputNumber style={{ width: '100%' }} min={0} formatter={v => `₹ ${v}`.replace(/\B(?=(\d{3})+(?!\d))/g, ',')} parser={v => v.replace(/₹\s?|(,*)/g, '')} />
              </Form.Item>
            </Col>
          </Row>
          <Form.Item name="assigned_to" label="Assign To">
            <Select placeholder="Select counselor" allowClear showSearch
              disabled={isCounselor}
              loading={!isCounselor && (!users || users.length === 0)}
              notFoundContent={!users || users.length === 0 ? "Loading users..." : "No users found"}
              filterOption={(i, o) => o?.label?.toLowerCase().includes(i.toLowerCase())}
              options={isCounselor
                ? (authUser?.full_name ? [{ label: `${authUser.full_name} (Counselor)`, value: authUser.full_name }] : [])
                : (users || []).map(u => ({ label: `${u.full_name} (${u.role})`, value: u.full_name }))} />
          </Form.Item>
          <Form.Item name="notes" label="Notes">
            <Input.TextArea rows={3} placeholder="Initial notes..." showCount maxLength={500} />
          </Form.Item>
          <Row gutter={16}>
            <Col span={8}>
              <Form.Item name="utm_source" label="UTM Source">
                <Input placeholder="google, facebook…" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="utm_medium" label="UTM Medium">
                <Input placeholder="cpc, organic…" />
              </Form.Item>
            </Col>
            <Col span={8}>
              <Form.Item name="utm_campaign" label="UTM Campaign">
                <Input placeholder="mbbs_jan26…" />
              </Form.Item>
            </Col>
          </Row>
        </Form>
      </Drawer>

      {/* ══════════════════════════════════════════════════════════════════════
          BULK UPDATE DRAWER
      ══════════════════════════════════════════════════════════════════════ */}
      {/* Email one lead from the row menu, or all selected leads from the bulk bar */}
      <EmailComposeModal open={!!emailLead} onClose={() => setEmailLead(null)} lead={emailLead} leadId={emailLead?.lead_id} />
      <EmailComposeModal open={bulkEmailOpen} onClose={() => setBulkEmailOpen(false)} leadIds={selectedRows} />

      <Drawer
        title={`✏️ Bulk Update — ${selectedRows.length} leads`}
        width={440}
        open={bulkDrawerVisible}
        onClose={() => setBulkDrawerVisible(false)}
        extra={
          <Space>
            <Button onClick={() => setBulkDrawerVisible(false)}>Cancel</Button>
            <Button type="primary" onClick={() => bulkForm.submit()}>Apply to All</Button>
          </Space>
        }
      >
        <Alert message="Only filled fields will be updated. Blank fields stay unchanged." type="warning" showIcon style={{ marginBottom: 16 }} />
        <Form form={bulkForm} layout="vertical"
          onFinish={v => {
            const updates = {};
            if (v.status)           updates.status           = v.status;
            if (v.assigned_to)      updates.assigned_to      = v.assigned_to;
            if (v.follow_up_date)   updates.follow_up_date   = v.follow_up_date.toISOString();
            if (v.source)           updates.source           = v.source;
            if (v.country)          updates.country          = v.country;
            if (v.course_interested) updates.course_interested = v.course_interested;
            if (v.qualification)    updates.qualification    = v.qualification;
            if (v.ai_segment)       updates.ai_segment       = v.ai_segment;
            if (v.utm_campaign)     updates.utm_campaign     = v.utm_campaign;
            if (v.utm_source)       updates.utm_source       = v.utm_source;
            if (v.utm_medium)       updates.utm_medium       = v.utm_medium;

            if (Object.keys(updates).length === 0) {
              message.warning('Please fill at least one field to update');
              return;
            }

            bulkMutation.mutate({ leadIds: selectedRows, updates });
          }}>
          <Form.Item name="status" label="Status">
            <Select placeholder="Keep unchanged" allowClear>
              {STATUS_OPTIONS.map(s => <Option key={s} value={s}>{s}</Option>)}
            </Select>
          </Form.Item>
          <Form.Item name="assigned_to" label="Assign To">
            <Select placeholder="Keep unchanged" allowClear showSearch
              loading={!users || users.length === 0}
              notFoundContent={!users || users.length === 0 ? "Loading users..." : "No users found"}
              options={(users || []).map(u => ({ label: `${u.full_name} (${u.role})`, value: u.full_name }))} />
          </Form.Item>
          <Form.Item noStyle shouldUpdate={(p, c) => p.status !== c.status}>
            {({ getFieldValue }) => isTerminalStatus(getFieldValue('status')) ? (
              <Form.Item label="Follow-up Date & Time">
                <Text type="secondary" style={{ fontSize: 12 }}>
                  Cleared automatically — {getFieldValue('status')} leads have no follow-up
                </Text>
              </Form.Item>
            ) : (
              <Form.Item name="follow_up_date" label="Follow-up Date & Time">
                <DatePicker
                  showTime={{ format: 'hh:mm A', use12Hours: true }}
                  format="DD/MM/YYYY hh:mm A"
                  style={{ width: '100%' }}
                  placeholder="Select date and time"
                />
              </Form.Item>
            )}
          </Form.Item>
          <Form.Item name="source" label="Source">
            <Select placeholder="Keep unchanged" allowClear>
              {uniqueSources.map(s => <Option key={s} value={s}>{s}</Option>)}
            </Select>
          </Form.Item>
          <Form.Item name="country" label="Country">
            <Select placeholder="Keep unchanged" allowClear showSearch>
              {COUNTRIES.map(c => <Option key={c} value={c}>{c}</Option>)}
            </Select>
          </Form.Item>
          <Form.Item name="course_interested" label="Course Interested">
            <Select placeholder="Keep unchanged" allowClear showSearch
              searchValue={bulkCourseSearch}
              onSearch={setBulkCourseSearch}
              onChange={() => setBulkCourseSearch('')}
              dropdownRender={menu => (
                <>
                  {menu}
                  {bulkCourseSearch.trim() && !uniqueCourses.some(c => c.toLowerCase() === bulkCourseSearch.trim().toLowerCase()) && (
                    <>
                      <Divider style={{ margin: '4px 0' }} />
                      <div
                        style={{ padding: '6px 12px', cursor: 'pointer', color: '#1677ff' }}
                        onMouseDown={e => e.preventDefault()}
                        onClick={() => {
                          bulkForm.setFieldsValue({ course_interested: bulkCourseSearch.trim() });
                          setBulkCourseSearch('');
                        }}
                      >
                        <PlusOutlined /> Add "{bulkCourseSearch.trim()}" as new course
                      </div>
                    </>
                  )}
                </>
              )}>
              {uniqueCourses.map(c => <Option key={c} value={c}>{c}</Option>)}
            </Select>
          </Form.Item>
          <Form.Item name="qualification" label="Qualification">
            <Select placeholder="Keep unchanged" allowClear>
              {QUALIFICATION_OPTIONS.map(q => <Option key={q} value={q}>{q}</Option>)}
            </Select>
          </Form.Item>
          <Form.Item name="ai_segment" label="AI Segment / Priority">
            <Select placeholder="Keep unchanged" allowClear>
              {uniqueSegments.map(s => <Option key={s} value={s}>{s}</Option>)}
            </Select>
          </Form.Item>
          <Form.Item name="utm_campaign" label="UTM Campaign">
            <Input placeholder="e.g. mbbs_jan26 (keep blank to skip)" allowClear />
          </Form.Item>
          <Form.Item name="utm_source" label="UTM Source">
            <Input placeholder="e.g. google (keep blank to skip)" allowClear />
          </Form.Item>
          <Form.Item name="utm_medium" label="UTM Medium">
            <Input placeholder="e.g. cpc (keep blank to skip)" allowClear />
          </Form.Item>
        </Form>
      </Drawer>

      {/* ══════════════════════════════════════════════════════════════════════
          ADVANCED FILTER DRAWER
      ══════════════════════════════════════════════════════════════════════ */}
      <Drawer
        title={<Space><FunnelPlotOutlined /> Advanced Filters</Space>}
        width={400}
        open={filterDrawerVisible}
        onClose={() => setFilterDrawerVisible(false)}
        extra={
          <Button onClick={() => { setAdvFilters({}); try { sessionStorage.removeItem('leadsEnhanced_advFilters'); } catch {} setFilterDrawerVisible(false); message.success('Filters cleared'); }}>
            Clear All
          </Button>
        }
      >
        <Space direction="vertical" style={{ width: '100%' }} size={16}>

          <div>
            <Text strong>Status</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any status"
              value={advFilters.status || []} onChange={v => setAdvFilters(f => ({ ...f, status: v }))}>
              {countOptions('status', STATUS_OPTIONS, advFilters.status || [])}
            </Select>
          </div>

          <div>
            <Text strong>Country</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any country" showSearch
              value={advFilters.country || []} onChange={v => setAdvFilters(f => ({ ...f, country: v }))}>
              {countOptions('country', COUNTRIES, advFilters.country || [])}
            </Select>
          </div>

          <div>
            <Text strong>Qualification</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any qualification" showSearch
              value={advFilters.qualification || []} onChange={v => setAdvFilters(f => ({ ...f, qualification: v }))}>
              {countOptions('qualification', QUALIFICATION_OPTIONS, advFilters.qualification || [])}
            </Select>
          </div>

          <div>
            <Text strong>Course</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any course" showSearch
              value={advFilters.course || []} onChange={v => setAdvFilters(f => ({ ...f, course: v }))}>
              {countOptions('course', uniqueCourses, advFilters.course || [])}
            </Select>
          </div>

          <div>
            <Text strong>Source</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any source"
              value={advFilters.source || []} onChange={v => setAdvFilters(f => ({ ...f, source: v }))}>
              {countOptions('source', uniqueSources, advFilters.source || [])}
            </Select>
          </div>

          <div>
            <Text strong>Company</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any company"
              value={advFilters.company || []} onChange={v => setAdvFilters(f => ({ ...f, company: v }))}>
              {countOptions('company', COMPANY_OPTIONS, advFilters.company || [])}
            </Select>
          </div>

          <div>
            <Text strong>UTM Source</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any UTM source" showSearch allowClear
              value={advFilters.utmSource || []} onChange={v => setAdvFilters(f => ({ ...f, utmSource: v }))}>
              {countOptions('utm_source', uniqueUtmSources, advFilters.utmSource || [])}
            </Select>
          </div>

          <div>
            <Text strong>UTM Medium</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any UTM medium" showSearch allowClear
              value={advFilters.utmMedium || []} onChange={v => setAdvFilters(f => ({ ...f, utmMedium: v }))}>
              {countOptions('utm_medium', uniqueUtmMediums, advFilters.utmMedium || [])}
            </Select>
          </div>

          <div>
            <Text strong>UTM Campaign</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any UTM campaign" showSearch allowClear
              value={advFilters.utmCampaign || []} onChange={v => setAdvFilters(f => ({ ...f, utmCampaign: v }))}>
              {countOptions('utm_campaign', uniqueUtmCampaigns, advFilters.utmCampaign || [])}
            </Select>
          </div>

          <div>
            <Text strong>Assigned To</Text>
            <Select mode="multiple" style={{ width: '100%', marginTop: 6 }} placeholder="Any counselor" showSearch
              disabled={isCounselor}
              value={advFilters.assigned || []} onChange={v => setAdvFilters(f => ({ ...f, assigned: v }))}>
              {(facetCounts.assigned_to == null || facetCount('assigned_to', '__none__') > 0 || (advFilters.assigned || []).includes('__none__')) && (
                <Option key="__none__" value="__none__">{facetCounts.assigned_to ? `— Unassigned — (${facetCount('assigned_to', '__none__').toLocaleString('en-IN')})` : '— Unassigned —'}</Option>
              )}
              {countOptions('assigned_to', uniqueAssigned, advFilters.assigned || [])}
            </Select>
          </div>

          <div>
            <Text strong>AI Score Range</Text>
            <Row gutter={8} style={{ marginTop: 6 }}>
              <Col span={12}><InputNumber placeholder="Min (0)" min={0} max={100} style={{ width: '100%' }} value={advFilters.minScore} onChange={v => setAdvFilters(f => ({ ...f, minScore: v }))} /></Col>
              <Col span={12}><InputNumber placeholder="Max (100)" min={0} max={100} style={{ width: '100%' }} value={advFilters.maxScore} onChange={v => setAdvFilters(f => ({ ...f, maxScore: v }))} /></Col>
            </Row>
          </div>

          <div>
            <Text strong>Follow-up Date</Text>
            <Select style={{ width: '100%', marginTop: 6 }} placeholder="Any time" allowClear
              value={advFilters.followUp?.mode}
              onChange={v => setAdvFilters(f => ({ ...f, followUp: v ? { mode: v } : null }))}>
              <Option value="today">Today</Option>
              <Option value="overdue">Overdue</Option>
              <Option value="on">On exact date</Option>
              <Option value="before">Before date</Option>
              <Option value="after">After date</Option>
              <Option value="between">Between dates</Option>
            </Select>
            {advFilters.followUp?.mode === 'between' && (
              <RangePicker style={{ width: '100%', marginTop: 6 }}
                onChange={r => setAdvFilters(f => ({ ...f, followUp: { ...f.followUp, range: r?.map(d => d.format('YYYY-MM-DD')) } }))} />
            )}
            {['on','before','after'].includes(advFilters.followUp?.mode) && (
              <DatePicker style={{ width: '100%', marginTop: 6 }}
                onChange={d => setAdvFilters(f => ({ ...f, followUp: { ...f.followUp, date: d?.format('YYYY-MM-DD') } }))} />
            )}
          </div>

          <div>
            <Text strong>Created Date</Text>
            <Select style={{ width: '100%', marginTop: 6 }} placeholder="Any time" allowClear
              value={advFilters.createdDate?.mode}
              onChange={v => setAdvFilters(f => ({ ...f, createdDate: v ? { mode: v } : null }))}>
              <Option value="today">Today</Option>
              <Option value="week">Last 7 days</Option>
              <Option value="month">Last 30 days</Option>
              <Option value="on">On exact date</Option>
              <Option value="before">Before date</Option>
              <Option value="after">After date</Option>
              <Option value="between">Between dates</Option>
            </Select>
            {advFilters.createdDate?.mode === 'between' && (
              <RangePicker style={{ width: '100%', marginTop: 6 }}
                onChange={r => setAdvFilters(f => ({ ...f, createdDate: { ...f.createdDate, range: r?.map(d => d.format('YYYY-MM-DD')) } }))} />
            )}
            {['on','before','after'].includes(advFilters.createdDate?.mode) && (
              <DatePicker style={{ width: '100%', marginTop: 6 }}
                onChange={d => setAdvFilters(f => ({ ...f, createdDate: { ...f.createdDate, date: d?.format('YYYY-MM-DD') } }))} />
            )}
          </div>

          <div>
            <Text strong>Last Updated Date</Text>
            <Select style={{ width: '100%', marginTop: 6 }} placeholder="Any time" allowClear
              value={advFilters.updatedDate?.mode}
              onChange={v => setAdvFilters(f => ({ ...f, updatedDate: v ? { mode: v } : null }))}>
              <Option value="today">Today</Option>
              <Option value="week">Last 7 days</Option>
              <Option value="month">Last 30 days</Option>
              <Option value="on">On exact date</Option>
              <Option value="before">Before date</Option>
              <Option value="after">After date</Option>
              <Option value="between">Between dates</Option>
            </Select>
            {advFilters.updatedDate?.mode === 'between' && (
              <RangePicker style={{ width: '100%', marginTop: 6 }}
                onChange={r => setAdvFilters(f => ({ ...f, updatedDate: { ...f.updatedDate, range: r?.map(d => d.format('YYYY-MM-DD')) } }))} />
            )}
            {['on','before','after'].includes(advFilters.updatedDate?.mode) && (
              <DatePicker style={{ width: '100%', marginTop: 6 }}
                onChange={d => setAdvFilters(f => ({ ...f, updatedDate: { ...f.updatedDate, date: d?.format('YYYY-MM-DD') } }))} />
            )}
          </div>

          <Button type="primary" block onClick={() => setFilterDrawerVisible(false)}>
            Apply Filters ({activeAdvFilters} active)
          </Button>
        </Space>
      </Drawer>

      <style>{`.overdue-row { background: #fff2f0 !important; }`}</style>

      {/* Enrollment Modal — triggered when status set to Enrolled (inline OR form) */}
      <EnrollmentModal
        open={!!enrollmentLead}
        lead={enrollmentLead}
        loading={createMutation.isPending || updateMutation.isPending}
        onCancel={() => { setEnrollmentLead(null); setPendingFormData(null); }}
        onSave={enrollData => {
          if (enrollmentLead?._fromForm && pendingFormData) {
            // Came from the create/edit form — merge enrollment data into leadData
            const mergedData = { ...pendingFormData.leadData, ...enrollData };
            const { isNew, leadId } = pendingFormData;
            if (isNew) {
              createMutation.mutate(mergedData, {
                onSuccess: () => {
                  setEnrollmentLead(null); setPendingFormData(null);
                  setDrawerVisible(false); form.resetFields();
                  message.success('Lead created and enrolled');
                },
              });
            } else {
              updateMutation.mutate({ leadId, data: mergedData }, {
                onSuccess: () => {
                  setEnrollmentLead(null); setPendingFormData(null);
                  setDrawerVisible(false); form.resetFields();
                  message.success('Lead enrolled successfully');
                },
              });
            }
          } else {
            // Came from inline status change
            updateMutation.mutate(
              { leadId: enrollmentLead.lead_id, data: enrollData },
              { onSuccess: () => { setEnrollmentLead(null); message.success('Lead enrolled successfully'); } }
            );
          }
        }}
      />

      {/* WhatsApp Chat Drawer */}
      {needDate && (
        <NextFollowUpModal
          name={needDate.lead.full_name} status={needDate.status} saving={updateMutation.isPending}
          onCancel={() => setNeedDate(null)}
          onSave={(date) => updateMutation.mutate(
            { leadId: needDate.lead.lead_id, data: { status: needDate.status, follow_up_date: date } },
            { onSuccess: () => setNeedDate(null) },
          )}
        />
      )}

      <ChatDrawer lead={chatLead} onClose={() => setChatLead(null)} />

      {/* WhatsApp Template Drawer (from table row action) */}
      <WhatsAppTemplateDrawer
        open={!!templateLead}
        onClose={() => setTemplateLead(null)}
        lead={templateLead}
      />

      {/* Duplicate Detection Modal */}
      <DuplicateDetectionModal
        open={dupModalOpen}
        onClose={() => { setDupModalOpen(false); setPendingLeadData(null); setDupCandidates([]); }}
        newLead={pendingLeadData}
        duplicates={dupCandidates}
        onCreateAnyway={(leadData) => {
          createMutation.mutate(leadData);
        }}
        onMerged={() => {
          setDrawerVisible(false);
          form.resetFields();
          queryClient.invalidateQueries({ queryKey: ['leads'] });
        }}
      />

      {/* ── Repeated Leads Drawer ──────────────────────────────────────────── */}
      <Drawer
        title={
          <Space>
            <WarningOutlined style={{ color: '#f5222d' }} />
            <span>Repeated Leads</span>
            <Tag color="volcano">{repeatedData?.total || 0}</Tag>
          </Space>
        }
        open={repeatDrawerVisible}
        onClose={() => setRepeatDrawerVisible(false)}
        width={780}
        extra={
          <Button size="small" icon={<ReloadOutlined />} loading={repeatRefreshing} disabled={repeatRefreshing} onClick={async () => {
            setRepeatRefreshing(true);
            try {
              const res = await duplicatesAPI.refreshRepeated();
              queryClient.invalidateQueries({ queryKey: ['repeated-leads'] });
              queryClient.invalidateQueries({ queryKey: ['leads'] });
              if (res?.data?.running) message.info('A refresh is already running - try again in a minute');
              else message.success('Repeated leads refreshed');
            } catch { message.error('Refresh failed'); }
            finally { setRepeatRefreshing(false); }
          }}>Refresh</Button>
        }
      >
        {(repeatedData?.total || 0) === 0 ? (
          <div style={{ textAlign: 'center', padding: '60px 0', color: '#6b7280' }}>
            <CheckCircleOutlined style={{ fontSize: 48, color: '#10b981', marginBottom: 12 }} />
            <div style={{ fontSize: 16, fontWeight: 600 }}>No repeated leads</div>
            <div style={{ fontSize: 13, marginTop: 4 }}>Nobody has submitted an enquiry more than once yet.</div>
          </div>
        ) : (
          <div>
            <Alert
              type="info"
              showIcon
              style={{ marginBottom: 16 }}
              message={`${repeatedData?.total || 0} ${(repeatedData?.total || 0) === 1 ? 'person has' : 'people have'} submitted more than once`}
              description={
                <>
                  Each stays on its original lead with the first owner — no duplicate row is created. Expand a lead to see every submission: when it came in, from which campaign, and who owned it at the time.
                  {repeatedData?.capped && (
                    <div style={{ marginTop: 6, fontWeight: 600 }}>
                      Showing the {repeatedLeadsList.length} most recently re-submitted. Use the Leads filters for the rest.
                    </div>
                  )}
                </>
              }
            />
            <Collapse
              accordion
              items={repeatedLeadsList.map((lead) => {
                const statusColor = lead.status === 'Enrolled' ? 'green'
                  : lead.status === 'Fresh' ? 'blue'
                  : lead.status === 'Not Interested' ? 'red' : 'default';
                return {
                  key: String(lead.lead_id),
                  extra: (
                    <a onClick={(e) => { e.stopPropagation(); setRepeatDrawerVisible(false); navigate(`/leads/${lead.lead_id}`); }}>
                      Open lead
                    </a>
                  ),
                  label: (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                      <Avatar size={28} style={{ background: '#1677ff', flexShrink: 0 }}>
                        {(lead.full_name || '?')[0].toUpperCase()}
                      </Avatar>
                      <span style={{ fontWeight: 600, fontSize: 13 }}>{lead.full_name}</span>
                      <Tag color="volcano" style={{ fontSize: 11 }}>Repeated ×{lead.submission_count || 2}</Tag>
                      <Tag color={statusColor} style={{ fontSize: 11 }}>{lead.status}</Tag>
                      <span style={{ fontSize: 11, color: '#6b7280' }}>
                        <UserOutlined /> {lead.assigned_to || 'Unassigned'}
                      </span>
                      {lead.last_submission_at && (
                        <span style={{ fontSize: 11, color: '#9ca3af' }}>
                          last {dayjs(lead.last_submission_at).fromNow()}
                        </span>
                      )}
                    </div>
                  ),
                  children: (
                    <>
                      <div style={{ fontSize: 12, color: '#6b7280', marginBottom: 10, lineHeight: 1.9 }}>
                        {lead.phone && <span style={{ marginRight: 12 }}>📞 {lead.phone}</span>}
                        {lead.email && <span style={{ marginRight: 12 }}>✉ {lead.email}</span>}
                        {lead.course_interested && <span style={{ marginRight: 12 }}>📚 {lead.course_interested}</span>}
                        <br />
                        First: <b>{lead.first_submission_at ? dayjs(lead.first_submission_at).format('DD/MM/YYYY') : '—'}</b>
                        {'  ·  '}
                        Last: <b>{lead.last_submission_at ? dayjs(lead.last_submission_at).format('DD/MM/YYYY') : '—'}</b>
                        {lead.last_submission_campaign && <span>{'  ·  '}via {lead.last_submission_campaign}</span>}
                        {Array.isArray(lead.repeat_channels) && lead.repeat_channels.length > 0 && (
                          <span>{'  ·  '}channels: {lead.repeat_channels.join(', ')}</span>
                        )}
                      </div>
                      <SubmissionTimeline leadId={lead.lead_id} />
                    </>
                  ),
                };
              })}
            />
          </div>
        )}
      </Drawer>
    </div>
  );
};

export default LeadsPageEnhanced;
