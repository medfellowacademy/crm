import React from 'react';
import { useNavigate } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  Users,
  TrendingUp,
  Target,
  DollarSign,
  AlertCircle,
  CheckCircle,
  Clock,
  Activity,
  ArrowUp,
  ArrowDown,
} from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { AreaChart, Area, BarChart, Bar, PieChart, Pie, Cell, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, Legend } from 'recharts';
import api, { userStatsAPI, dashboardAPI, followupsAPI } from '../../api/api';

const CounselorDashboard = ({ user }) => {
  const navigate = useNavigate();

  // Fetch counselor's personal stats
  const { data: stats, isLoading: statsLoading } = useQuery({
    queryKey: ['counselor-stats', user.id],
    queryFn: () => userStatsAPI.getStats(user.id).then(res => res.data),
  });

  // Work these first: the server ranks this counselor's own leads and says why each one is there.
  const { data: followData, isLoading: followUpsLoading, isError: followUpsError } = useQuery({
    queryKey: ['dash-followups'],
    queryFn: async () => {
      const [queue, counts] = await Promise.all([
        followupsAPI.queue(15),
        followupsAPI.list({ tab: 'today', limit: 1 }),
      ]);
      return {
        items: queue.data.items,
        total: (counts.data.counts?.overdue || 0) + (counts.data.counts?.today || 0),
        overdue: counts.data.counts?.overdue || 0,
      };
    },
    staleTime: 60 * 1000,
  });
  const followUps = followData?.items || [];
  const followUpTotal = followData?.total ?? 0;

  // Fetch performance trend (last 7 days)
  const { data: performanceTrend = [] } = useQuery({
    queryKey: ['performance-trend', user.id],
    queryFn: () => userStatsAPI.getPerformance(user.id, 7)
      .then(res => Array.isArray(res.data) ? res.data : []),
  });

  const statCards = [
    {
      title: 'My Leads',
      value: stats?.total_leads || 0,
      icon: Users,
      color: '#c25100',
      trend: stats?.leads_trend || 0,
    },
    {
      title: 'Late + due today',
      value: followUpTotal,
      icon: Clock,
      color: '#f59e0b',
      urgent: followData?.overdue || 0,
    },
    {
      title: 'Conversion Rate',
      value: `${stats?.conversion_rate || 0}%`,
      icon: Target,
      color: '#10b981',
      trend: stats?.conversion_trend || 0,
    },
    {
      title: 'My Revenue',
      value: `₹${(stats?.total_revenue || 0).toLocaleString()}`,
      icon: DollarSign,
      color: '#8a4b2a',
      trend: stats?.revenue_trend || 0,
    },
  ];

  return (
    <div>
      <div style={{ marginBottom: 'var(--space-6)' }}>
        <h1 style={{ fontSize: 'var(--text-2xl)', fontWeight: '600', marginBottom: 'var(--space-2)' }}>
          Welcome back, {user.full_name}
        </h1>
        <p style={{ color: 'var(--text-secondary)', fontSize: 'var(--text-base)' }}>
          Here's your performance overview
        </p>
      </div>

      {/* Work these first */}
      <div style={{
        background: 'var(--panel)', boxShadow: 'var(--panel-shadow)', borderRadius: 22, padding: 'var(--space-4)',
        border: '1px solid var(--border-color)', marginBottom: 'var(--space-6)',
      }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', flexWrap: 'wrap', gap: 8, marginBottom: 'var(--space-3)' }}>
          <h3 style={{ fontSize: 'var(--text-lg)', fontWeight: '600', margin: 0 }}>Work these first</h3>
          <button type="button" onClick={() => navigate('/followups')}
            style={{ background: 'none', border: 'none', color: '#c25100', cursor: 'pointer', fontWeight: 600 }}>
            All follow-ups ({followUpTotal.toLocaleString('en-IN')})
          </button>
        </div>
        {followUpsLoading ? (
          <p style={{ color: 'var(--text-tertiary)' }}>Loading your list…</p>
        ) : followUpsError ? (
          <p style={{ color: 'var(--text-tertiary)' }}>Couldn't load your list. Refresh the page to try again.</p>
        ) : followUps.length === 0 ? (
          <div style={{ textAlign: 'center', padding: 'var(--space-6)', color: 'var(--text-tertiary)' }}>
            <CheckCircle size={40} style={{ margin: '0 auto var(--space-3)', opacity: 0.3 }} />
            <p>All caught up. Nothing is waiting for you.</p>
          </div>
        ) : followUps.map((f, i) => (
          <button key={f.id} type="button" onClick={() => navigate(`/leads/${f.lead_id}`)}
            style={{
              display: 'flex', alignItems: 'center', gap: 12, width: '100%', textAlign: 'left', font: 'inherit', color: 'inherit',
              padding: '10px 4px', background: 'none', border: 'none', borderTop: i ? '1px solid var(--border-color)' : 'none', cursor: 'pointer',
            }}>
            <span style={{ width: 24, color: 'var(--text-tertiary)', fontWeight: 600 }}>{i + 1}</span>
            <span style={{ flex: 1, minWidth: 0 }}>
              <span style={{ fontWeight: 600 }}>{f.full_name}</span>
              <span style={{ color: 'var(--text-secondary)', fontSize: 13 }}> · {f.status}{f.course_interested ? ` · ${f.course_interested}` : ''}</span>
              <span style={{ display: 'block', fontSize: 13, color: f.days_overdue > 0 || f.due_passed ? '#b91c1c' : 'var(--text-secondary)' }}>{f.reason}</span>
            </span>
            <span style={{ fontSize: 13, whiteSpace: 'nowrap' }}>{f.phone}</span>
          </button>
        ))}
      </div>

      {/* Stat Cards */}
      <div style={{ 
        display: 'grid', 
        gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
        gap: 'var(--space-4)',
        marginBottom: 'var(--space-6)',
      }}>
        {statCards.map((stat, index) => (
          <motion.div
            key={stat.title}
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: index * 0.1 }}
            whileHover={{ y: -4 }}
            style={{
              background: 'var(--panel)', boxShadow: 'var(--panel-shadow)',
              borderRadius: 22,
              padding: 'var(--space-4)',
              border: '1px solid var(--border-color)',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'start', marginBottom: 'var(--space-3)' }}>
              <div>
                <div style={{ fontSize: 'var(--text-sm)', color: 'var(--text-secondary)', marginBottom: 'var(--space-1)' }}>
                  {stat.title}
                </div>
                <div style={{ fontSize: 'var(--text-xl)', fontWeight: '700', color: 'var(--text-primary)' }}>
                  {stat.value}
                </div>
              </div>
              <div
                style={{
                  width: '48px',
                  height: '48px',
                  borderRadius: 22,
                  background: `${stat.color}15`,
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <stat.icon size={24} color={stat.color} />
              </div>
            </div>
            
            {stat.trend !== undefined && (
              <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-1)' }}>
                {stat.trend > 0 ? (
                  <>
                    <ArrowUp size={14} color="#10b981" />
                    <span style={{ fontSize: 'var(--text-sm)', color: '#10b981', fontWeight: '500' }}>
                      {stat.trend}% vs last week
                    </span>
                  </>
                ) : stat.trend < 0 ? (
                  <>
                    <ArrowDown size={14} color="#ef4444" />
                    <span style={{ fontSize: 'var(--text-sm)', color: '#ef4444', fontWeight: '500' }}>
                      {Math.abs(stat.trend)}% vs last week
                    </span>
                  </>
                ) : (
                  <span style={{ fontSize: 'var(--text-sm)', color: 'var(--text-tertiary)' }}>
                    No change
                  </span>
                )}
              </div>
            )}

            {stat.urgent !== undefined && stat.urgent > 0 && (
              <div style={{ 
                marginTop: 'var(--space-2)',
                padding: 'var(--space-2)',
                background: '#ef444415',
                borderRadius: '6px',
                fontSize: 'var(--text-xs)',
                color: '#ef4444',
                fontWeight: '500',
              }}>
                {stat.urgent.toLocaleString('en-IN')} already late
              </div>
            )}
          </motion.div>
        ))}
      </div>

      <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 'var(--space-4)', marginBottom: 'var(--space-4)' }}>
        {/* Performance Trend */}
        <div style={{
          background: 'var(--panel)', boxShadow: 'var(--panel-shadow)',
          borderRadius: 22,
          padding: 'var(--space-4)',
          border: '1px solid var(--border-color)',
        }}>
          <h3 style={{ fontSize: 'var(--text-lg)', fontWeight: '600', marginBottom: 'var(--space-4)' }}>
            Your Performance (Last 7 Days)
          </h3>
          <ResponsiveContainer width="100%" height={250}>
            <AreaChart data={performanceTrend}>
              <defs>
                <linearGradient id="colorConversions" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#c25100" stopOpacity={0.3}/>
                  <stop offset="95%" stopColor="#c25100" stopOpacity={0}/>
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border-color)" />
              <XAxis dataKey="day" stroke="var(--text-tertiary)" style={{ fontSize: '12px' }} />
              <YAxis stroke="var(--text-tertiary)" style={{ fontSize: '12px' }} />
              <Tooltip
                contentStyle={{
                  background: 'var(--bg-secondary)',
                  border: '1px solid var(--border-color)',
                  borderRadius: '8px',
                }}
              />
              <Area type="monotone" dataKey="enrolled" name="Enrolled" stroke="#c25100" fillOpacity={1} fill="url(#colorConversions)" />
            </AreaChart>
          </ResponsiveContainer>
        </div>

        {/* Lead Distribution */}
        <div style={{
          background: 'var(--panel)', boxShadow: 'var(--panel-shadow)',
          borderRadius: 22,
          padding: 'var(--space-4)',
          border: '1px solid var(--border-color)',
        }}>
          <h3 style={{ fontSize: 'var(--text-lg)', fontWeight: '600', marginBottom: 'var(--space-4)' }}>
            My Lead Distribution
          </h3>
          <ResponsiveContainer width="100%" height={250}>
            <PieChart>
              <Pie
                data={stats?.lead_distribution || []}
                cx="50%"
                cy="50%"
                innerRadius={60}
                outerRadius={90}
                dataKey="value"
                label
              >
                {(stats?.lead_distribution || []).map((entry, index) => (
                  <Cell key={`cell-${index}`} fill={entry.color} />
                ))}
              </Pie>
              <Tooltip />
              <Legend />
            </PieChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
};

export default CounselorDashboard;
