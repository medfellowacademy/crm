import axios from 'axios';

const API_BASE_URL = process.env.REACT_APP_API_URL || 'http://localhost:8000';

const api = axios.create({
  baseURL: API_BASE_URL,
  // Render free tier cold-starts can take 30-60 s.
  // 60 s gives the server time to wake up without the user seeing a timeout error.
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
  },
});

// Attach the JWT token from localStorage to every outgoing request.
api.interceptors.request.use((config) => {
  try {
    const stored = localStorage.getItem('user');
    const token = stored ? JSON.parse(stored)?.token : null;
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
  } catch {
    // localStorage unavailable or JSON malformed — continue without token
  }
  return config;
});

// Redirect to login if server returns 401 (expired or invalid token).
// We clear localStorage directly here because the interceptor runs outside
// React's render cycle (no access to AuthContext).  AuthContext reads from
// localStorage on mount and will reflect the cleared state after redirect.
api.interceptors.response.use(
  (response) => response,
  async (error) => {
    // A client-side timeout (ECONNABORTED) OR a transient 502/503/504 on
    // Render's free tier almost always means the request itself woke a
    // spun-down dyno (or hit it mid-cold-start). The dyno is warm by the time
    // we'd retry, so one automatic retry (after a short back-off for the
    // 5xx case) turns what would be a hard-fail — or a spurious bounce to
    // login — into a few extra seconds of wait.
    const _transient5xx = [502, 503, 504].includes(error.response?.status);
    if ((error.code === 'ECONNABORTED' || _transient5xx) && error.config && !error.config._retried) {
      error.config._retried = true;
      try {
        if (_transient5xx) await new Promise(r => setTimeout(r, 1500));
        return await api(error.config);
      } catch (retryError) {
        error = retryError;
      }
    }

    // Only clear session on a genuine auth failure (invalid/expired token).
    // 503 means the server is temporarily unavailable (e.g. DB under load during sync)
    // — do NOT log the user out for transient server errors.
    if (error.response?.status === 401) {
      localStorage.removeItem('user');
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

// Auth API
export const authAPI = {
  login: (username, password) =>
    api.post('/api/auth/login', { username, password }),
  logout: () => {
    localStorage.removeItem('user');
    window.location.href = '/login';
  },
};

// Leads API
const LEADS_PAGE = 5000;

export const leadsAPI = {
  getAll: (params) => api.get('/api/leads', { params }),
  // EVERY lead matching the filters (one request returns 10,000 at most). For reports that count leads in the browser.
  getEvery: async (params) => {
    const page = (skip) => api.get('/api/leads', { params: { ...params, limit: LEADS_PAGE, skip }, timeout: 120000 }).then(r => r.data);
    const first = await page(0);
    const rest = [];
    for (let skip = LEADS_PAGE; skip < (first.total || 0); skip += LEADS_PAGE) rest.push(page(skip));
    const seen = new Map();
    [first, ...(await Promise.all(rest))].forEach(p => (p.leads || []).forEach(l => seen.set(l.lead_id, l)));
    return [...seen.values()];
  },
  getFilterOptions: () => api.get('/api/leads/filter-options'),
  // Cards, tab counts and filter-list counts over every lead the current filters leave
  getSummary: (params) => api.get('/api/leads/summary', { params }),
  getById: (leadId) => api.get(`/api/leads/${leadId}`),
  // Straight from the database, for forms that save the whole payment plan back
  getFresh: (leadId) => api.get(`/api/leads/${leadId}`, { params: { fresh: true } }),
  create: (data) => api.post('/api/leads', data),
  bulkCreate: (leads) => api.post('/api/leads/bulk-create', leads),
  update: (leadId, data) => api.put(`/api/leads/${leadId}`, data),
  delete: (leadId) => api.delete(`/api/leads/${leadId}`),
  bulkUpdate: (leadIds, updates) => api.post('/api/leads/bulk-update', { lead_ids: leadIds, updates }),

  // Notes
  getNotes: (leadId) => api.get(`/api/leads/${leadId}/notes`),
  addNote: (leadId, data) => api.post(`/api/leads/${leadId}/notes`, data),

  // Activities timeline
  getActivities: (leadId, type) =>
    api.get(`/api/leads/${leadId}/activities`, type ? { params: { type } } : {}),

  // AI summary
  getAiSummary: (leadId) => api.get(`/api/leads/${leadId}/ai-summary`),

  // Communication
  sendWhatsApp: (leadId, message) => api.post(`/api/leads/${leadId}/send-whatsapp`, { message }),
  sendEmail: (leadId, subject, body, bodyHtml, extra = {}) => api.post(`/api/leads/${leadId}/send-email`, { subject, body, body_html: bodyHtml, ...extra }),

  // Automation sequences
  triggerWelcome: (leadId) => api.post(`/api/leads/${leadId}/trigger-welcome`),
  triggerFollowup: (leadId, data) => api.post(`/api/leads/${leadId}/trigger-followup`, data),

  // Assignment
  assign: (leadId, counselorName) => api.post(`/api/leads/${leadId}/assign`, { counselor_name: counselorName }),
  reassign: (leadId, counselorName, reason) =>
    api.post(`/api/leads/${leadId}/reassign`, { new_counselor: counselorName, reason }),
  assignAll: () => api.post('/api/leads/assign-all'),

  // Live Chat (WhatsApp)
  getChatMessages: (leadId) => api.get(`/api/leads/${leadId}/chat`),
  sendChatMessage: (leadId, data) => api.post(`/api/leads/${leadId}/chat`, data),
};

// Brochures API — shared PDF library, all roles
export const brochuresAPI = {
  getAll: (search) => api.get('/api/brochures', { params: search ? { search } : {} }),
  upload: (name, file) => {
    const form = new FormData();
    form.append('name', name);
    form.append('file', file);
    // Brochures can be up to 200 MB — override the default 60 s timeout.
    return api.post('/api/brochures', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 15 * 60 * 1000,
    });
  },
  delete: (id) => api.delete(`/api/brochures/${id}`),
};

// Follow-ups work list
export const invoicesAPI = {
  settings: () => api.get('/api/invoices/settings'),
  saveSettings: (data) => api.put('/api/invoices/settings', data),
  pending: (days) => api.get('/api/invoices/pending', { params: { days } }),
  register: (month) => api.get('/api/invoices/register', { params: month ? { month } : {} }),
  forLead: (leadId) => api.get(`/api/invoices/lead/${leadId}`),
  preview: (data) => api.post('/api/invoices/preview', data, { responseType: 'blob' }),
  send: (data) => api.post('/api/invoices/send', data, { timeout: 120000 }),
  pdf: (id) => api.get(`/api/invoices/${id}/pdf`, { responseType: 'blob' }),
  cancel: (id, reason) => api.post(`/api/invoices/${id}/cancel`, { reason }),
};

export const enrollmentsAPI = {
  list: (leadId) => api.get(`/api/leads/${leadId}/enrollments`),
  add: (leadId, data) => api.post(`/api/leads/${leadId}/enrollments`, data),
  link: (leadId, otherLeadId) => api.post(`/api/leads/${leadId}/enrollments/link`, { other_lead_id: otherLeadId }),
  unlink: (leadId) => api.post(`/api/leads/${leadId}/enrollments/unlink`),
};

export const emailAPI = {
  account: () => api.get('/api/email/account'),
  save: (data) => api.put('/api/email/account', data),
  test: () => api.post('/api/email/account/test'),
  disconnect: () => api.delete('/api/email/account'),
  templates: () => api.get('/api/email/templates'),
  forLead: (leadId) => api.get(`/api/email/lead/${leadId}`),
  schedule: (data) => api.post('/api/email/schedule', data),
  scheduled: (leadId) => api.get('/api/email/scheduled', { params: { lead_id: leadId } }),
  cancelScheduled: (id) => api.delete(`/api/email/scheduled/${id}`),
  uploadAttachment: (file) => {
    const form = new FormData();
    form.append('file', file);
    return api.post('/api/email/attachments', form, { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 120000 });
  },
  removeAttachment: (id) => api.delete(`/api/email/attachments/${id}`),
  bulkPreview: (leadIds) => api.post('/api/email/bulk/preview', { lead_ids: leadIds }),
  bulk: (data) => api.post('/api/email/bulk', data),
  batch: (id) => api.get(`/api/email/batches/${id}`),
};

export const callsAPI = {
  summary: (params) => api.get('/api/calls/summary', { params }),
  devices: () => api.get('/api/calls/devices'),
  pair: (label) => api.post('/api/calls/devices', { label }),
  revoke: (id) => api.delete(`/api/calls/devices/${id}`),
  forLead: (leadId) => api.get(`/api/calls/lead/${leadId}`),
  rematch: () => api.post('/api/calls/rematch'),
};

export const followupsAPI = {
  list: (params) => api.get('/api/followups', { params }),
  team: () => api.get('/api/followups/team'),
  queue: (limit = 15) => api.get('/api/followups/queue', { params: { limit } }),
};

// Pipeline board
export const pipelineAPI = {
  board: (params) => api.get('/api/pipeline/board', { params }),
  stage: (stageId, params) => api.get(`/api/pipeline/stage/${encodeURIComponent(stageId)}`, { params }),
};

// Upload API
export const uploadAPI = {
  uploadFile: (file) => {
    const form = new FormData();
    form.append('file', file);
    return api.post('/api/upload', form, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  uploadNoteImage: (leadId, file) => {
    const form = new FormData();
    form.append('file', file);
    return api.post(`/api/leads/${leadId}/note-images`, form, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  uploadLeadDocument: (leadId, file, docType = 'document') => {
    const form = new FormData();
    form.append('file', file);
    return api.post(`/api/leads/${leadId}/upload-document?doc_type=${docType}`, form,
      { headers: { 'Content-Type': 'multipart/form-data' } });
  },
};

// Departments KPI API
export const departmentsAPI = {
  getKpis: () => api.get('/api/departments/kpis'),
};

// MBG / Export API
export const exportAPI = {
  mbgContacts: (params) =>
    api.get('/api/export/mbg-contacts', { params, responseType: 'blob' }),
};

// Dashboard API
export const dashboardAPI = {
  getStats: (params) => api.get('/api/dashboard/stats', { params }),
  getFollowupsToday: (assignedTo) =>
    api.get('/api/leads/followups/today', assignedTo ? { params: { assigned_to: assignedTo } } : {}),
  getNotifications: () => api.get('/api/notifications'),
};

// Analytics API
export const analyticsAPI = {
  getBreakdown: (params) => api.get('/api/analytics/breakdown', { params }),
  getRevenueByCountry: (params) => api.get('/api/analytics/revenue-by-country', { params }),
  getConversionFunnel: (params) => api.get('/api/analytics/conversion-funnel', { params }),
};

// Hospitals API
export const hospitalsAPI = {
  getAll: (params) => api.get('/api/hospitals', { params }),
  create: (data) => api.post('/api/hospitals', data),
  update: (id, data) => api.put('/api/hospitals/' + id, data),
  delete: (id) => api.delete('/api/hospitals/' + id),

  // Clinical-practice students
  getStudents: (id) => api.get(`/api/hospitals/${id}/students`),
  addStudent: (id, data) => api.post(`/api/hospitals/${id}/students`, data),
  updateStudent: (id, sid, data) => api.put(`/api/hospitals/${id}/students/${sid}`, data),
  deleteStudent: (id, sid) => api.delete(`/api/hospitals/${id}/students/${sid}`),

  // Linked leads
  getLeads: (id) => api.get(`/api/hospitals/${id}/leads`),
  linkLead: (id, data) => api.post(`/api/hospitals/${id}/leads`, data),
  unlinkLead: (id, leadId) => api.delete(`/api/hospitals/${id}/leads/${leadId}`),
};

// Operations -> Clinical Training
export const clinicalAPI = {
  list: () => api.get('/api/clinical-training'),
  saveMany: (data) => api.post('/api/clinical-training/bulk', data),
  save: (leadId, data) => api.put(`/api/clinical-training/${leadId}`, data),
  remove: (leadId, recordId) => api.delete(`/api/clinical-training/${leadId}/${recordId}`),
};

// Courses API
export const coursesAPI = {
  getAll: (params) => api.get('/api/courses', { params }),
  create: (data) => api.post('/api/courses', data),
  update: (id, data) => api.put('/api/courses/' + id, data),
  delete: (id) => api.delete('/api/courses/' + id),
};

// Counselors API
export const counselorsAPI = {
  getAll: () => api.get('/api/counselors'),
  getPerformance: () => api.get('/api/counselors/performance'),
  getPerformanceComparison: (params) => api.get('/api/counselors/performance-comparison', { params }),
  getWorkload: () => api.get('/api/counselors/workload'),
};

// Employee sales performance — month/week/overall revenue, conversions, country/course strengths
export const employeePerformanceAPI = {
  get: (params) => api.get('/api/employees/performance', { params }),
};

// Consolidated Reports — monthly growth, sales, revenue, breakdowns
export const restrictionsAPI = {
  me: () => api.get('/api/restrictions/me'),
  get: (userId) => api.get(`/api/users/${userId}/restrictions`),
  set: (userId, data) => api.put(`/api/users/${userId}/restrictions`, data),
};

export const vacancyAPI = {
  list: () => api.get('/api/vacancy-boards'),
  create: (data) => api.post('/api/vacancy-boards', data),
  update: (id, data) => api.patch(`/api/vacancy-boards/${id}`, data),
  toggleSeat: (id, seat) => api.post(`/api/vacancy-boards/${id}/seats/${seat}/toggle`),
  remove: (id) => api.delete(`/api/vacancy-boards/${id}`),
};

export const targetsAPI = {
  progress: (month) => api.get('/api/targets/progress', { params: { month } }),
  get: (month) => api.get('/api/targets', { params: { month } }),
  save: (month, items) => api.put('/api/targets', { items }, { params: { month } }),
  screen: () => api.get('/api/targets/screen'),
  newScreen: (reset = false) => api.post('/api/targets/screen', null, { params: reset ? { reset: true } : {} }),
  revokeScreen: () => api.delete('/api/targets/screen'),
  saveScreenSettings: (settings) => api.put('/api/targets/screen/settings', settings),
  film: () => api.get('/api/targets/film'),
  voice: (codes) => api.get('/api/targets/voice', { params: { codes: codes.join(',') } }),
  avatar: (userId) => api.get(`/api/targets/avatars/${userId}`, { responseType: 'blob' }),
  setAvatar: (userId, image) => api.put(`/api/targets/avatars/${userId}`, { image }),
  removeAvatar: (userId) => api.delete(`/api/targets/avatars/${userId}`),
};

// The office TV has no login: the secret in the URL is the credential. A bare
// axios call (not `api`) so a 404 for a revoked link can never trigger the
// "401 -> bounce to /login" handling.
export const displayAPI = {
  feed: (token) => axios.get(`${API_BASE_URL}/api/display/${encodeURIComponent(token)}`, { timeout: 20000 }),
  film: (token) => axios.get(`${API_BASE_URL}/api/display/${encodeURIComponent(token)}/film`, { timeout: 20000 }),
  voice: (token, codes) => axios.get(`${API_BASE_URL}/api/display/${encodeURIComponent(token)}/voice`, { params: { codes: codes.join(',') }, timeout: 20000 }),
  // <img> can't send headers, so the secret travels in the path; ?v busts the cache when a photo changes
  avatarUrl: (token, userId, v) => `${API_BASE_URL}/api/display/${encodeURIComponent(token)}/avatar/${userId}?v=${v || 0}`,
};

export const paymentsAPI = {
  overview: (params) => api.get('/api/payments/enrolled', { params }),
  overdue: () => api.get('/api/payments/overdue'),
  emis: (params) => api.get('/api/payments/emis', { params }),
  markEmiPaid: (leadId, index, data) => api.post(`/api/payments/${leadId}/emis/${index}/pay`, data),
  addFollowup: (leadId, data) => api.post(`/api/payments/${leadId}/followups`, data),
  history: (leadId) => api.get(`/api/payments/${leadId}/followups`),
  drop: (leadId, data) => api.post(`/api/payments/${leadId}/drop`, data),
  restore: (leadId) => api.post(`/api/payments/${leadId}/restore`),
  dropped: () => api.get('/api/payments/dropped'),
};

export const consolidatedReportsAPI = {
  get: (params) => api.get('/api/reports/consolidated', { params }),
  leads: (params) => api.get('/api/reports/consolidated/leads', { params }),
  setAdSpend: (data) => api.post('/api/reports/consolidated/ad-spend', data),
};

// Users API
export const usersAPI = {
  getAll: () => api.get('/api/users'),
  getById: (userId) => api.get(`/api/users/${userId}`),
  create: (data) => api.post('/api/users', data),
  update: (userId, data) => api.put(`/api/users/${userId}`, data),
  delete: (userId) => api.delete(`/api/users/${userId}`),
  resetPassword: (userId, newPassword) => api.put(`/api/users/${userId}/admin-reset-password`, { new_password: newPassword }),
};

// Per-user UI preferences — saved to the account, e.g. which Leads columns to show
export const preferencesAPI = {
  get: () => api.get('/api/users/me/preferences'),
  set: (key, value) => api.put('/api/users/me/preferences', { key, value }),
};

// Stale/abandoned lead recovery automation
export const reengagementAPI = {
  getStats: () => api.get('/api/leads/reengagement/stats'),
  getAll: (status) => api.get('/api/leads/reengagement', { params: status ? { status } : {} }),
  runNow: () => api.post('/api/leads/reengagement/run'),
};


// Admin API
export const adminAPI = {
  getStats: () => api.get('/api/admin/stats'),
  getTeamPerformance: () => api.get('/api/admin/team-performance'),
  getFunnelAnalysis: () => api.get('/api/admin/funnel-analysis'),
  getRevenueTrend: (days = 30) => api.get(`/api/admin/revenue-trend?days=${days}`),
};

// User Stats API
export const userStatsAPI = {
  getStats: (userId) => api.get(`/api/users/${userId}/stats`),
  getPerformance: (userId, days = 7) => api.get(`/api/users/${userId}/performance?days=${days}`),
  changePassword: (userId, data) => api.put(`/api/users/${userId}/password`, data),
};

// Notification actions API
export const notificationActionsAPI = {
  markRead: (id) => api.patch(`/api/notifications/${id}/read`),
  snooze: (id, hours = 1) => api.patch(`/api/notifications/${id}/snooze?hours=${hours}`),
  markAllRead: () => api.post('/api/notifications/read-all'),
};

// AI Search API
export const aiSearchAPI = {
  search: (query) => api.post('/api/ai/search', { query }),
};

// Full AI Features API
export const aiAPI = {
  search: (query) => api.post('/api/ai/search', { query }),
  status: () => api.get('/api/ai/status'),
  smartReply: (leadId, context) =>
    api.post(`/api/ai/smart-reply/${leadId}`, null, { params: { context } }),
  summarizeNotes: (leadId) => api.get(`/api/ai/summarize-notes/${leadId}`),
  nextAction: (leadId) => api.get(`/api/ai/next-action/${leadId}`),
  conversionBarriers: (leadId) => api.get(`/api/ai/conversion-barriers/${leadId}`),
  recommendCourse: (leadId) => api.post(`/api/ai/recommend-course/${leadId}`),
  coachingTip: (leadId) => api.get(`/api/ai/coaching-tip/${leadId}`),
};

// MedFellow AI Chat API
export const aiChatAPI = {
  // Knowledge base documents
  listDocuments: (params) => api.get('/api/ai-chat/documents', { params }),
  uploadDocument: (file, title, category) => {
    const form = new FormData();
    form.append('file', file);
    form.append('title', title);
    form.append('category', category);
    return api.post('/api/ai-chat/documents', form, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
  deleteDocument: (id) => api.delete(`/api/ai-chat/documents/${id}`),

  // Chat sessions
  createSession: (data) => api.post('/api/ai-chat/sessions', data || {}),
  listSessions: () => api.get('/api/ai-chat/sessions'),
  getMessages: (sessionId) => api.get(`/api/ai-chat/sessions/${sessionId}/messages`),
  sendMessage: (sessionId, content) => api.post(`/api/ai-chat/sessions/${sessionId}/messages`, { content }),
  deleteSession: (sessionId) => api.delete(`/api/ai-chat/sessions/${sessionId}`),
  attachFile: (sessionId, file) => {
    const form = new FormData();
    form.append('file', file);
    return api.post(`/api/ai-chat/sessions/${sessionId}/attach`, form, { headers: { 'Content-Type': 'multipart/form-data' } });
  },
};

// ML Model API
export const mlAPI = {
  getModelInfo: () => api.get('/api/ml/model-info'),
};

// Source Attribution API
export const sourceAnalyticsAPI = {
  getSourceAnalytics: (params) => api.get('/api/admin/source-analytics', { params }),
};

// Conversion Time API
export const conversionTimeAPI = {
  getConversionTime: (params) => api.get('/api/admin/conversion-time', { params }),
};

// Cohort Analysis API
export const cohortAPI = {
  getCohorts: () => api.get('/api/admin/cohort-analysis'),
};

// SLA API
export const slaAPI = {
  getConfig:     ()     => api.get('/api/admin/sla-config'),
  updateConfig:  (data) => api.put('/api/admin/sla-config', data),
};

// Call Timing API
export const callTimingAPI = {
  getCallTiming: (country) =>
    api.get('/api/analytics/call-timing', country ? { params: { country } } : {}),
};

// Duplicate Detection API
export const duplicatesAPI = {
  check:           (data)    => api.post('/api/leads/check-duplicates', data),
  merge:           (payload) => api.post('/api/leads/merge', payload),
  repeated:        ()        => api.get('/api/leads-repeated'),
  refreshRepeated: ()        => api.post('/api/leads/refresh-repeated'),
  cleanup:         ()        => api.post('/api/leads/cleanup-duplicates'),
  // Full submission timeline (first submission + every repeat) for one lead
  submissions:     (leadId)  => api.get(`/api/leads/${leadId}/submissions`),
};

// Google Sheets / Meta Leads Sync API
export const sheetsAPI = {
  sync:       ()       => api.post('/api/sheets/sync'),
  status:     ()       => api.get('/api/sheets/status'),
  adsets:     ()       => api.get('/api/sheets/adsets'),
  tabs:       ()       => api.get('/api/sheets/tabs'),
  dailyStats: (params) => api.get('/api/sheets/daily-stats', { params }),
};

// Score Decay Engine API
export const decayAPI = {
  getConfig:   ()       => api.get('/api/admin/decay-config'),
  updateConfig:(data)   => api.put('/api/admin/decay-config', data),
  runNow:      ()       => api.post('/api/admin/run-decay'),
  getLog:      (params) => api.get('/api/admin/decay-log', { params }),
  getPreview:  ()       => api.get('/api/admin/decay-preview'),
};

// WhatsApp Template Library API
export const waTemplatesAPI = {
  list:        (category) => api.get('/api/wa-templates', category ? { params: { category } } : {}),
  create:      (data)     => api.post('/api/wa-templates', data),
  update:      (id, data) => api.put(`/api/wa-templates/${id}`, data),
  delete:      (id)       => api.delete(`/api/wa-templates/${id}`),
  send:        (leadId, payload) => api.post(`/api/leads/${leadId}/send-wa-template`, payload),
};

// Communication History API
export const communicationAPI = {
  getHistory:   (leadId)  => api.get(`/api/communications/${leadId}/history`),
  sendWhatsApp: (data)    => api.post('/api/communications/whatsapp/send', data),
  sendEmail:    (data)    => api.post('/api/communications/email/send', data),
  getTrainingData: ()     => api.get('/api/communications/training-data'),
  markTraining: (id, data) => api.post(`/api/communications/mark-training`, { id, ...data }),
};

// Payroll: stored salaries, incentive rules/maths, server-side slip maths (Super Admin)
export const payrollAPI = {
  employees:         ()                   => api.get('/api/payroll/employees'),
  setSalary:         (userId, salary)     => api.put(`/api/payroll/employees/${userId}/salary`, { monthly_salary: salary }),
  incentiveSettings: ()                   => api.get('/api/payroll/incentive-settings'),
  saveIncentiveSettings: (body)           => api.put('/api/payroll/incentive-settings', body),
  incentive:         (month, userEmail)   => api.get('/api/payroll/incentive', { params: { month, user_email: userEmail } }),
  calc:              (body)               => api.post('/api/payroll/calc', body),
  duplicateSlips:    ()                   => api.get('/api/payroll/duplicate-slips'),
  incentives:        (month, userEmail)   => api.get('/api/payroll/incentives', { params: { month, user_email: userEmail } }),
  saveIncentive:     (body)               => api.put('/api/payroll/incentives', body),
  deleteIncentive:   (id)                 => api.delete(`/api/payroll/incentives/${id}`),
};

// Attendance API (geofenced check-in/check-out)
export const attendanceAPI = {
  today:      ()             => api.get('/api/attendance/today'),
  checkIn:    (lat, lng)     => api.post('/api/attendance/check-in', { lat, lng }),
  checkOut:   (lat, lng)     => api.post('/api/attendance/check-out', { lat, lng }),
  history:    (days = 30)    => api.get('/api/attendance/history', { params: { days } }),
  team:       (date)         => api.get('/api/attendance/team', date ? { params: { date } } : {}),
  report:     (dateFrom, dateTo, userEmail) => api.get('/api/attendance/report', { params: { date_from: dateFrom, date_to: dateTo, ...(userEmail ? { user_email: userEmail } : {}) } }),
  exportCsv:  (dateFrom, dateTo, userEmail) => api.get('/api/attendance/export-csv', { params: { date_from: dateFrom, date_to: dateTo, ...(userEmail ? { user_email: userEmail } : {}) }, responseType: 'blob' }),
  saveSlip:      (payload)                       => api.post('/api/attendance/salary-slips', payload),
  listSlips:     (month, userEmail)              => api.get('/api/attendance/salary-slips', { params: { ...(month ? { month } : {}), ...(userEmail ? { user_email: userEmail } : {}) } }),
  deleteSlip:    (id)                            => api.delete(`/api/attendance/salary-slips/${id}`),
  getLeaveBalance: (userEmail, month)            => api.get('/api/attendance/leave-balance', { params: { user_email: userEmail, month } }),
  saveLeaveBalance: (payload)                    => api.post('/api/attendance/leave-balance', payload),
  listAdvances:  (userEmail, status)             => api.get('/api/attendance/advances', { params: { ...(userEmail ? { user_email: userEmail } : {}), ...(status ? { status } : {}) } }),
  createAdvance: (payload)                       => api.post('/api/attendance/advances', payload),
  markAdvanceDeducted: (id)                      => api.patch(`/api/attendance/advances/${id}`),
  deleteAdvance:       (id)                      => api.delete(`/api/attendance/advances/${id}`),
  adminMark:           (payload)                  => api.put('/api/attendance/admin-mark', payload),
  listFestivals:  (dateFrom, dateTo)             => api.get('/api/attendance/festivals', { params: { ...(dateFrom ? { date_from: dateFrom } : {}), ...(dateTo ? { date_to: dateTo } : {}) } }),
  addFestival:    (payload)                       => api.post('/api/attendance/festivals', payload),
  deleteFestival: (id)                            => api.delete(`/api/attendance/festivals/${id}`),
};

// Audit Logs API
export const auditLogsAPI = {
  getLogs: (params) => api.get('/api/audit-logs', { params }),
};

// Workflows API
export const workflowsAPI = {
  trigger: (data) => api.post('/api/workflows/trigger', data),
};

// Cache Management API (admin use)
export const cacheAPI = {
  getStats: () => api.get('/api/cache/stats'),
  clear:    () => api.post('/api/cache/clear'),
};

// Health / System API
export const systemAPI = {
  health:     () => api.get('/health'),
  ready:      () => api.get('/ready'),
  aiStatus:   () => api.get('/api/ai/status'),
  mlModelInfo:() => api.get('/api/ml/model-info'),
};


export default api;
