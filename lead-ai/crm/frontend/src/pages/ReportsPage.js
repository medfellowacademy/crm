import React, { lazy } from 'react';
import ReportHub from './ReportHub';
import { useAuth } from '../context/AuthContext';
import { userAccessiblePages } from '../config/departments';

const MONTHLY = { key: 'monthly', label: 'Monthly report', Component: lazy(() => import('./ConsolidatedReportsPage')) };
const ANALYTICS = { key: 'analytics', label: 'Detailed analytics', Component: lazy(() => import('./AnalyticsPage')) };

/** One Reports page: the monthly report for everyone, plus the analytics tab for people with Analytics access. */
export default function ReportsPage() {
  const { user } = useAuth();
  const tabs = userAccessiblePages(user).has('/analytics') ? [MONTHLY, ANALYTICS] : [MONTHLY];
  return <ReportHub title="Reports" subtitle="Leads, sales and revenue by month, source, country and counselor." tabs={tabs} />;
}
