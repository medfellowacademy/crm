import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { Alert, Spin, Tabs, Typography } from 'antd';
import { restrictionsAPI } from '../api/api';
import AdvancesPanel from '../components/payroll/AdvancesPanel';
import PayrollRun from '../components/payroll/PayrollRun';
import PayrollSetup from '../components/payroll/PayrollSetup';
import SalarySlips from '../components/payroll/SalarySlips';

const { Title, Text } = Typography;

export default function PayrollPage() {
  const { data: flags, isLoading } = useQuery({
    queryKey: ['restrictions-me'],
    queryFn: () => restrictionsAPI.me().then(r => r.data.flags),
    staleTime: 60 * 1000,
  });
  if (isLoading) return <Spin />;
  if ((flags || []).includes('hide_payroll')) {
    return <Alert type="info" showIcon message="Your access to salaries has been restricted by another Super Admin." />;
  }
  return (
    <div>
      <div style={{ marginBottom: 16 }}>
        <Title level={3} style={{ margin: 0 }}>Payroll</Title>
        <Text type="secondary">Check the month, lock it, and mark salaries as paid.</Text>
      </div>
      <Tabs items={[
        { key: 'run',        label: 'Monthly payroll', children: <PayrollRun /> },
        { key: 'slips',      label: 'Salary slips',    children: <SalarySlips /> },
        { key: 'advances',   label: 'Advances',        children: <AdvancesPanel /> },
        { key: 'salaries',   label: 'Salaries',        children: <PayrollSetup part="salaries" /> },
        { key: 'incentives', label: 'Incentives',      children: <PayrollSetup part="incentives" /> },
      ]} />
    </div>
  );
}
