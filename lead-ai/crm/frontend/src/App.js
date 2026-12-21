import React, { lazy, Suspense } from 'react';
import { BrowserRouter as Router, Routes, Route, Navigate } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ConfigProvider } from 'antd';
import enUS from 'antd/locale/en_US';
import ProfessionalLayout from './components/Layout/ProfessionalLayout';
// Lazy-loaded pages — each becomes its own JS chunk (code splitting)
const RoleBasedDashboard  = lazy(() => import('./pages/RoleBasedDashboard'));
const LeadsPageEnhanced   = lazy(() => import('./pages/LeadsPageEnhanced'));
const LeadDetails         = lazy(() => import('./pages/LeadDetails'));
const HospitalsPage       = lazy(() => import('./pages/HospitalsPage'));
const ClinicalTrainingPage       = lazy(() => import('./pages/ClinicalTrainingPage'));
const CoursesPageEnhanced = lazy(() => import('./pages/CoursesPageEnhanced'));
const AnalyticsPage       = lazy(() => import('./pages/AnalyticsPage'));
const UsersPage           = lazy(() => import('./pages/UsersPage'));
const DragDropPipeline    = lazy(() => import('./features/pipeline/DragDropPipeline'));
const UserActivityPage    = lazy(() => import('./pages/UserActivityPage'));
const LeadAnalysisPage    = lazy(() => import('./pages/LeadAnalysisPage'));
const AuditLogs           = lazy(() => import('./features/audit/AuditLogs'));
const LoginPage           = lazy(() => import('./pages/LoginPage'));
const FollowupTodayPage   = lazy(() => import('./pages/FollowupTodayPage'));
const PaymentsPage        = lazy(() => import('./pages/PaymentsPage'));
const SettingsPage        = lazy(() => import('./pages/SettingsPage'));
const ConversionTimePage  = lazy(() => import('./pages/ConversionTimePage'));
const CohortAnalysisPage  = lazy(() => import('./pages/CohortAnalysisPage'));
const LeadUpdateActivityPage    = lazy(() => import('./pages/LeadUpdateActivityPage'));
const MetaLeadsPage             = lazy(() => import('./pages/MetaLeadsPage'));
const WebsiteLeadsPage          = lazy(() => import('./pages/WebsiteLeadsPage'));
const AIChatPage                = lazy(() => import('./pages/AIChatPage'));
const TeamPerformancePage       = lazy(() => import('./pages/TeamPerformancePage'));
const AttendancePage            = lazy(() => import('./pages/AttendancePage'));
const CallsPage                 = lazy(() => import('./pages/CallsPage'));
const DepartmentsPage           = lazy(() => import('./pages/DepartmentsPage'));
const BrochuresPage             = lazy(() => import('./pages/BrochuresPage'));
const LeadRecoveryPage          = lazy(() => import('./pages/LeadRecoveryPage'));
const EmployeePerformancePage   = lazy(() => import('./pages/EmployeePerformancePage'));
const ConsolidatedReportsPage   = lazy(() => import('./pages/ConsolidatedReportsPage'));
const VacancyBoardPage          = lazy(() => import('./pages/VacancyBoardPage'));
const SalesTargetsPage          = lazy(() => import('./pages/SalesTargetsPage'));
const OfficeScreenPage          = lazy(() => import('./pages/OfficeScreenPage'));
const FunnelReportsPage         = lazy(() => import('./pages/FunnelReportsPage'));
const PeopleReportsPage         = lazy(() => import('./pages/PeopleReportsPage'));
const ActivityReportsPage       = lazy(() => import('./pages/ActivityReportsPage'));
import { isFeatureEnabled } from './config/featureFlags';
import ErrorBoundary from './components/ErrorBoundary';
import { AuthProvider, useAuth } from './context/AuthContext';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      retry: 1,
      staleTime: 2 * 60 * 1000,    // 2 min — lead data must stay current in a live CRM
      gcTime: 15 * 60 * 1000,      // 15 min — keep data in memory between page navigations
      refetchOnMount: true,         // always check freshness when a page mounts
    },
  },
});

// Minimal skeleton shown while a lazy chunk is downloading (only on first visit)
function PageLoader() {
  return (
    <div style={{
      display: 'flex', alignItems: 'center', justifyContent: 'center',
      height: '100%', minHeight: 300,
    }}>
      <div style={{
        width: 32, height: 32, borderRadius: '50%',
        border: '3px solid #e5e7eb',
        borderTopColor: '#3b82f6',
        animation: 'spin 0.6s linear infinite',
      }} />
      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
    </div>
  );
}

// Redirect to /login if the user is not authenticated via AuthContext
function RequireAuth({ children }) {
  const { isAuthenticated } = useAuth();
  if (!isAuthenticated) return <Navigate to="/login" replace />;
  return children;
}

function AppRoutes() {
  return (
    <Router>
      <Routes>
        {/* Public login route */}
        <Route path="/login" element={<Suspense fallback={null}><LoginPage /></Suspense>} />

        {/* Office TV: no login, the secret link is the credential */}
        <Route path="/display/:token" element={<Suspense fallback={null}><OfficeScreenPage /></Suspense>} />

        {/* All protected routes wrapped in layout */}
        <Route
          path="/*"
          element={
            <RequireAuth>
              <ProfessionalLayout>
                <Suspense fallback={<PageLoader />}>
                  <Routes>
                    <Route path="/" element={<Navigate to="/dashboard" replace />} />
                    <Route path="/dashboard" element={<RoleBasedDashboard />} />
                    <Route path="/departments" element={<DepartmentsPage />} />
                    <Route path="/ai-chat" element={<AIChatPage />} />
                    <Route path="/brochures" element={<BrochuresPage />} />
                    <Route path="/lead-recovery" element={<LeadRecoveryPage />} />
                    <Route path="/employee-performance" element={<EmployeePerformancePage />} />
                    <Route path="/reports" element={<ConsolidatedReportsPage />} />
                    <Route path="/vacancy" element={<VacancyBoardPage />} />
                    <Route path="/targets" element={<SalesTargetsPage />} />
                    <Route path="/attendance" element={<AttendancePage />} />
                    <Route path="/calls" element={<CallsPage />} />
                    <Route path="/followups" element={<FollowupTodayPage />} />
                    <Route path="/leads" element={<LeadsPageEnhanced />} />
                    <Route path="/leads/:leadId" element={<LeadDetails />} />
                    <Route path="/pipeline" element={<DragDropPipeline />} />
                    <Route path="/funnel" element={<FunnelReportsPage />} />
                    <Route path="/people" element={<PeopleReportsPage />} />
                    <Route path="/activity" element={<ActivityReportsPage />} />
                    <Route path="/lead-analysis" element={<LeadAnalysisPage />} />
                    <Route path="/analytics" element={<AnalyticsPage />} />
                    <Route path="/clinical-training" element={<ClinicalTrainingPage />} />
                    <Route path="/hospitals" element={<HospitalsPage />} />
                    <Route path="/courses" element={<CoursesPageEnhanced />} />
                    <Route path="/users" element={<UsersPage />} />
                    <Route path="/team-performance" element={<TeamPerformancePage />} />
                    <Route path="/user-activity" element={<UserActivityPage />} />
                    <Route path="/lead-update-activity" element={<LeadUpdateActivityPage />} />
                    {isFeatureEnabled('AUDIT_LOGS') && (
                      <Route path="/audit-logs" element={<AuditLogs />} />
                    )}
                    <Route path="/payments" element={<PaymentsPage />} />
                    <Route path="/conversion-time" element={<ConversionTimePage />} />
                    <Route path="/cohort-analysis" element={<CohortAnalysisPage />} />
                    <Route path="/meta-leads" element={<MetaLeadsPage />} />
                    <Route path="/website-leads" element={<WebsiteLeadsPage />} />
                    <Route path="/settings" element={<SettingsPage />} />
                  </Routes>
                </Suspense>
              </ProfessionalLayout>
            </RequireAuth>
          }
        />
      </Routes>
    </Router>
  );
}

// Every date picker shows (and accepts typed) dates as day/month/year.
const DATE_LOCALE = {
  ...enUS,
  DatePicker: {
    ...enUS.DatePicker,
    lang: {
      ...enUS.DatePicker.lang,
      fieldDateFormat: 'DD/MM/YYYY',
      fieldDateTimeFormat: 'DD/MM/YYYY HH:mm',
      fieldMonthFormat: 'MM/YYYY',
    },
  },
};

function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ConfigProvider
          locale={DATE_LOCALE}
          theme={{
            token: {
              colorPrimary: '#3b82f6',
              borderRadius: 8,
              colorSuccess: '#10b981',
              colorWarning: '#f59e0b',
              colorError: '#ef4444',
              colorInfo: '#3b82f6',
              fontFamily: 'Inter, -apple-system, BlinkMacSystemFont, sans-serif',
            },
          }}
        >
          {/* AuthProvider wraps everything so any component can call useAuth() */}
          <AuthProvider>
            <AppRoutes />
          </AuthProvider>
        </ConfigProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}

export default App;
