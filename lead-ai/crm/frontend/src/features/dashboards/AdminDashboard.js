import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { AreaChart, Area, BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend } from 'recharts';
import { adminAPI } from '../../api/api';
import { useNavigate } from 'react-router-dom';
import TeamBehindCard from '../../components/leads/TeamBehindCard';

const AdminDashboard = () => {
  const navigate = useNavigate();
  const hour = new Date().getHours();
  const greeting = hour < 12 ? 'Good morning' : hour < 17 ? 'Good afternoon' : 'Good evening';
  const firstName = (JSON.parse(localStorage.getItem('user') || '{}').full_name || '').split(' ')[0];
  // Fetch admin stats
  const { data: stats, isError: statsFailed } = useQuery({
    queryKey: ['admin-stats'],
    queryFn: () => adminAPI.getStats().then(res => res.data),
  });

  // Fetch team performance
  const { data: teamPerformance = [] } = useQuery({
    queryKey: ['team-performance'],
    queryFn: () => adminAPI.getTeamPerformance().then(res => Array.isArray(res.data) ? res.data : []),
  });

  // Fetch funnel leakage analysis
  const { data: funnelLeakage = [] } = useQuery({
    queryKey: ['funnel-leakage'],
    queryFn: () => adminAPI.getFunnelAnalysis().then(res => res.data?.funnel || []),
  });

  // Fetch revenue trend
  const { data: revenueTrend = [] } = useQuery({
    queryKey: ['revenue-trend'],
    queryFn: () => adminAPI.getRevenueTrend(30).then(res => Array.isArray(res.data) ? res.data : []),
  });

  const statCards = [
    {
      title: 'Total Fees (enrolled)',
      value: `₹${((stats?.total_revenue || 0) / 100000).toFixed(1)}L`,
      trend: stats?.revenue_trend || 0,
      subtitle: `All time, ₹${((stats?.revenue_this_month || 0) / 100000).toFixed(1)}L this month`,
    },
    {
      title: 'Total Leads',
      value: (stats?.total_leads || 0).toLocaleString('en-IN'),
      trend: stats?.leads_trend || 0,
      subtitle: `All time, ${(stats?.this_month_leads || 0).toLocaleString('en-IN')} this month`,
    },
    {
      title: 'Conversion Rate',
      value: `${stats?.avg_conversion_rate || 0}%`,
      trend: stats?.conversion_trend || 0,
      subtitle: `${stats?.enrolled || 0} enrolled, ${stats?.enrolled_this_month || 0} this month`,
    },
    {
      title: 'Active Users',
      value: stats?.active_users || 0,
      subtitle: `${stats?.total_users || 0} total`,
    },
  ];

  return (
    <div>
      <h1 style={{ fontSize: 30, margin: '4px 4px 18px' }}>{greeting}{firstName ? `, ${firstName}` : ''}</h1>

      <div className="stats">
        {statCards.map((stat, index) => (
          <div key={stat.title} className={`stat ${['is-main', 'is-soft'][index] || ''}`}>
            <p>{stat.title}</p>
            <b>{stats ? stat.value : statsFailed ? '—' : '…'}</b>
            <p>{stats ? stat.subtitle : statsFailed ? "Couldn't load, please refresh" : 'Loading'}</p>
            {stats && stat.trend !== undefined && (
              <p className={stat.trend > 0 ? 'up' : stat.trend < 0 ? 'down' : ''}>
                {stat.trend ? `${stat.trend > 0 ? 'Up' : 'Down'} ${Math.abs(stat.trend)}% on the same days last month` : 'Same as last month'}
              </p>
            )}
          </div>
        ))}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '2fr 1fr', gap: 'var(--space-4)', marginBottom: 'var(--space-4)' }}>
        {/* Revenue Trend */}
        <div style={{
          background: 'var(--panel)', boxShadow: 'var(--panel-shadow)',
          borderRadius: 22,
          padding: 'var(--space-4)',
        }}>
          <h3 style={{ fontSize: 'var(--text-lg)', fontWeight: '600', marginBottom: 'var(--space-4)' }}>
            Fees of new enrollments (last 30 days)
          </h3>
          <ResponsiveContainer width="100%" height={300}>
            <AreaChart data={revenueTrend}>
              <defs>
                <linearGradient id="colorRevenue" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#ff8527" stopOpacity={0.3}/>
                  <stop offset="95%" stopColor="#ff8527" stopOpacity={0}/>
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-color)" />
              <XAxis dataKey="date" tickFormatter={(d) => `${d.slice(8)}/${d.slice(5, 7)}`} stroke="var(--text-tertiary)" style={{ fontSize: '12px' }} />
              <YAxis stroke="var(--text-tertiary)" style={{ fontSize: '12px' }} />
              <Tooltip 
                contentStyle={{ 
                  background: '#fff', 
                  border: '1px solid var(--border-color)',
                  borderRadius: '8px',
                }}
              />
              <Area type="monotone" dataKey="revenue" stroke="#d95f00" fillOpacity={1} fill="url(#colorRevenue)" />
            </AreaChart>
          </ResponsiveContainer>
        </div>

        {/* Funnel Leakage */}
        <div style={{
          background: 'var(--panel)', boxShadow: 'var(--panel-shadow)',
          borderRadius: 22,
          padding: 'var(--space-4)',
        }}>
          <h3 style={{ fontSize: 'var(--text-lg)', fontWeight: '600', marginBottom: 'var(--space-4)' }}>
            Funnel Leakage Analysis
          </h3>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 'var(--space-3)' }}>
            {funnelLeakage.map((stage) => (
              <div key={stage.stage}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 'var(--space-1)' }}>
                  <span style={{ fontSize: 'var(--text-sm)', fontWeight: '500' }}>{stage.stage}</span>
                  <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)' }}>
                    {stage.drop_rate}% drop
                  </span>
                </div>
                <div style={{ 
                  height: '8px', 
                  background: 'var(--bg-tertiary)', 
                  borderRadius: '4px',
                  overflow: 'hidden',
                }}>
                  <div
                    style={{
                      width: `${100 - stage.drop_rate}%`,
                      height: '100%',
                      background: stage.drop_rate > 30 ? '#ef4444' : stage.drop_rate > 15 ? '#f59e0b' : '#10b981',
                      borderRadius: '4px',
                    }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Team Performance */}
      <div>
        <div style={{
          background: 'var(--panel)', boxShadow: 'var(--panel-shadow)',
          borderRadius: 22,
          padding: 'var(--space-4)',
        }}>
          <h3 style={{ fontSize: 'var(--text-lg)', fontWeight: '600', marginBottom: 'var(--space-4)' }}>
            Team Performance Comparison
          </h3>
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={teamPerformance}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-color)" />
              <XAxis dataKey="name" stroke="var(--text-tertiary)" style={{ fontSize: '12px' }} />
              <YAxis yAxisId="n" stroke="var(--text-tertiary)" style={{ fontSize: '12px' }} />
              <YAxis yAxisId="fee" orientation="right" stroke="var(--text-tertiary)" style={{ fontSize: '12px' }} tickFormatter={(v) => `₹${v / 100000}L`} />
              <Tooltip
                formatter={(v, name) => [name.startsWith('Fees') ? `₹${Number(v).toLocaleString('en-IN')}` : Number(v).toLocaleString('en-IN'), name]}
                contentStyle={{
                  background: '#fff',
                  border: '1px solid var(--border-color)',
                  borderRadius: '8px',
                }}
              />
              <Legend />
              <Bar yAxisId="n" dataKey="total_leads" name="Leads" fill="#ffc08c" radius={[4, 4, 0, 0]} />
              <Bar yAxisId="n" dataKey="conversions" name="Enrolled" fill="#2f8a55" radius={[4, 4, 0, 0]} />
              <Bar yAxisId="fee" dataKey="revenue" name="Fees (right scale)" fill="#d95f00" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>

      </div>

      <div style={{ marginTop: 'var(--space-4)' }}>
        <TeamBehindCard onSelect={(name) => navigate(name ? `/followups?person=${encodeURIComponent(name)}` : '/followups')} />
      </div>
    </div>
  );
};

export default AdminDashboard;
