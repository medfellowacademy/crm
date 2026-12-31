import React, { useState, useCallback, useEffect } from 'react';
import { useNavigate, useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { motion } from 'framer-motion';
import { Drawer, Dropdown } from 'antd';
import {
  Users,
  Menu,
  ChevronDown,
  CalendarClock,
  GitBranch,
  DollarSign,
  MapPin,
  Phone,
  Search,
  LogOut,
  Settings,
  ClipboardList,
} from 'lucide-react';
import { useClay } from '../../theme';
import SmartNotifications from '../../features/notifications/SmartNotifications';
import { isFeatureEnabled } from '../../config/featureFlags';
import { authAPI, aiSearchAPI, usersAPI, dashboardAPI, coursesAPI, systemAPI } from '../../api/api';
import {
  DEPARTMENTS, GENERAL_PAGES, userDepartments, accessibleDeptPages,
} from '../../config/departments';


// Global Search Component
const SearchBar = () => {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const navigate = useNavigate();

  const handleSearch = async (value) => {
    if (value.trim().length === 0) {
      setResults([]);
      setDrawerOpen(false);
      return;
    }

    setSearching(true);
    try {
      const response = await aiSearchAPI.search(value);
      setResults(response.data?.leads || []);
      setDrawerOpen(true);
    } catch (error) {
      console.error('Search error:', error);
      setResults([]);
    } finally {
      setSearching(false);
    }
  };

  const handleResultClick = (leadId) => {
    navigate(`/leads/${leadId}`);
    setDrawerOpen(false);
    setQuery('');
  };

  return (
    <>
      <div className="bar-search">
        <Search size={16} style={{ color: 'var(--text-tertiary)' }} aria-hidden="true" />
        <input
          type="search"
          aria-label="Search leads"
          placeholder="Search leads..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              handleSearch(query);
            }
          }}
        />
      </div>

      <Drawer
        title="Search Results"
        placement="right"
        onClose={() => setDrawerOpen(false)}
        open={drawerOpen}
        width={400}
      >
        {searching ? (
          <div style={{ textAlign: 'center', padding: '24px' }}>
            <p>Searching...</p>
          </div>
        ) : results.length === 0 ? (
          <div style={{ textAlign: 'center', padding: '24px', color: 'var(--text-secondary)' }}>
            {query ? 'No results found' : 'Enter a search query'}
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: '12px' }}>
            {results.map((result) => (
              <motion.button
                key={result.lead_id}
                type="button"
                whileHover={{ x: 4 }}
                onClick={() => handleResultClick(result.lead_id)}
                style={{
                  padding: '12px',
                  background: 'var(--bg-secondary)',
                  borderRadius: '8px',
                  cursor: 'pointer',
                  border: '1px solid var(--border-color)',
                  textAlign: 'left',
                  width: '100%',
                  font: 'inherit',
                  color: 'inherit',
                }}
              >
                <div style={{ fontWeight: '600', marginBottom: '4px' }}>
                  {result.full_name}
                </div>
                <div style={{ fontSize: '12px', color: 'var(--text-secondary)', marginBottom: '4px' }}>
                  {result.course_interested || 'No course'}
                </div>
                {result.score && (
                  <div style={{ fontSize: '11px', color: 'var(--text-tertiary)' }}>
                    Match score: {(result.score * 100).toFixed(0)}%
                  </div>
                )}
              </motion.button>
            ))}
          </div>
        )}
      </Drawer>
    </>
  );
};

const ProfessionalLayout = ({ children }) => {
  useClay();
  const [menuOpen, setMenuOpen] = useState(false);   // small screens only
  const navigate = useNavigate();
  const location = useLocation();
  const queryClient = useQueryClient();

  const currentUser = JSON.parse(localStorage.getItem('user') || '{}');
  const initials = currentUser.full_name
    ? currentUser.full_name.split(' ').map(n => n[0]).join('').slice(0, 2).toUpperCase()
    : 'U';

  // ── Keep the Render backend warm while any user has the app open ──────────
  // Render free tier spins down after 15 min of inactivity.
  // Ping /health every 4 minutes so the server never cold-starts mid-session.
  useEffect(() => {
    // Immediate ping on mount so the server wakes up as soon as user logs in
    systemAPI.health().catch(() => {});
    const id = setInterval(() => {
      systemAPI.health().catch(() => {});
    }, 4 * 60 * 1000); // every 4 minutes
    return () => clearInterval(id);
  }, []);

  const handleLogout = () => {
    authAPI.logout();
  };

  const userRole = JSON.parse(localStorage.getItem('user') || '{}')?.role;

  // Prefetch the most-used data when user hovers a nav item
  const prefetchRoute = useCallback((route) => {
    const stale = 10 * 60 * 1000;
    if (route === '/dashboard' || route === '/followups') {
      queryClient.prefetchQuery({
        queryKey: ['prefetch', 'dashboard-stats'],
        queryFn: () => dashboardAPI.getStats().then(r => r.data),
        staleTime: stale,
      });
    }
    if (route === '/users' || route === '/activity' || route === '/funnel') {
      queryClient.prefetchQuery({
        queryKey: ['prefetch', 'users'],
        queryFn: () => usersAPI.getAll().then(r => r.data),
        staleTime: stale,
      });
    }
    if (route === '/courses') {
      queryClient.prefetchQuery({
        queryKey: ['prefetch', 'courses'],
        queryFn: () => coursesAPI.getAll().then(r => r.data),
        staleTime: stale,
      });
    }
  }, [queryClient]);

  // ── Department-grouped navigation ──────────────────────────────────────────
  // The sidebar used to be one flat ~24-item list filtered by role, which made
  // "which page do I need?" a scavenger hunt. Now it renders the GENERAL pages
  // flat, then one collapsible group per department the user can access
  // (explicit per-user grants from the Team page, falling back to role
  // defaults) — the same config that drives the Departments hub.
  const accessibleDepts = userDepartments(currentUser);

  // Counselors keep their day-to-day pages flat (no groups to dig through).
  const counselorItems = userRole === 'Counselor' ? [
    { key: '/attendance', icon: MapPin, label: 'Attendance' },
    { key: '/calls', icon: Phone, label: 'Calls' },
    { key: '/followups', icon: CalendarClock, label: 'Follow-ups' },
    { key: '/leads', icon: Users, label: 'Leads' },
    { key: '/pipeline', icon: GitBranch, label: 'Pipeline' },
    { key: '/payments', icon: DollarSign, label: 'Payments' },
    { key: '/lead-update-activity', icon: ClipboardList, label: 'Lead Updates' },
  ] : [];

  const generalItems = [...GENERAL_PAGES.slice(0, 3), ...counselorItems, ...GENERAL_PAGES.slice(3)];

  const deptGroups = accessibleDepts.map(key => {
    const dept = DEPARTMENTS[key];
    return {
      ...dept,
      // Counselors already have their daily pages above, and Analytics is a tab of Reports.
      pages: accessibleDeptPages(currentUser, key).filter(p =>
        p.key !== '/analytics' && !counselorItems.some(c => c.key === p.key)
      ),
    };
  }).filter(g => g.pages.length > 0);

  // The top bar: Home, the daily pages of a counselor (or one entry per department), then the rest.
  const [home, ...others] = generalItems;
  const daily = counselorItems.filter((i) => i.key !== '/lead-update-activity' && i.key !== '/attendance');
  const rest = others.filter((i) => !daily.includes(i));
  const sections = [
    { key: 'home', label: 'Home', pages: [home] },
    ...daily.map((i) => ({ key: i.key, label: i.label, pages: [i] })),
    ...deptGroups.map((g) => ({ key: g.key, label: g.pages.length === 1 ? g.pages[0].label : g.name, name: g.name, pages: g.pages })),
    { key: 'more', label: 'More', name: 'More', pages: rest },
  ].filter((x) => x.pages.length > 0);
  const path = location.pathname.startsWith('/leads/') ? '/leads' : location.pathname;
  const current = sections.find((x) => x.pages.some((p) => p.key === path));

  const go = (to) => { navigate(to); setMenuOpen(false); };
  const pageMenu = (pages) => ({
    selectedKeys: [path],
    onClick: ({ key }) => go(key),
    items: pages.map((p) => ({ key: p.key, label: p.label, icon: <p.icon size={16} aria-hidden="true" /> })),
  });

  return (
    <div className="shell">
      <header className="bar">
        <button type="button" className="bar-burger" aria-label="Open menu" onClick={() => setMenuOpen(true)}><Menu size={20} aria-hidden="true" /></button>
        <button type="button" className="bar-logo" onClick={() => go(home.key)} aria-label="Home"><img src="/logo-menu.png" alt="MedFellow Academy" /></button>
        <nav className="bar-nav" aria-label="Primary">
          {sections.map((x) => {
            const on = x === current;
            if (x.pages.length === 1) {
              const p = x.pages[0];
              return <button key={x.key} type="button" className={on ? 'is-on' : ''} aria-current={on ? 'page' : undefined}
                onClick={() => go(p.key)} onMouseEnter={() => prefetchRoute(p.key)}>{x.label}</button>;
            }
            return (
              <Dropdown key={x.key} menu={pageMenu(x.pages)} trigger={['hover', 'click']}>
                <button type="button" className={on ? 'is-on' : ''} aria-haspopup="menu">{x.label}<ChevronDown size={15} aria-hidden="true" /></button>
              </Dropdown>
            );
          })}
        </nav>
        <div className="bar-tools">
          <SearchBar />
          {isFeatureEnabled('SMART_NOTIFICATIONS') && <SmartNotifications />}
          <Dropdown trigger={['click']} menu={{
            onClick: ({ key }) => (key === 'logout' ? handleLogout() : key === 'settings' && go('/settings')),
            items: [
              { key: 'who', disabled: true, label: <span style={{ color: 'var(--text-primary)' }}><b style={{ fontWeight: 500 }}>{currentUser.full_name || 'User'}</b><br />{currentUser.role || ''}</span> },
              { type: 'divider' },
              { key: 'settings', label: 'Settings', icon: <Settings size={16} aria-hidden="true" /> },
              { key: 'logout', label: 'Log out', icon: <LogOut size={16} aria-hidden="true" /> },
            ],
          }}>
            <button type="button" className="bar-face" aria-label={`Account: ${currentUser.full_name || 'User'}`}>{initials}</button>
          </Dropdown>
        </div>
      </header>

      {current && current.pages.length > 1 && (
        <nav className="pages" aria-label={`${current.label} pages`}>
          {current.pages.map((p) => (
            <button key={p.key} type="button" className={p.key === path ? 'is-on' : ''} aria-current={p.key === path ? 'page' : undefined}
              onClick={() => go(p.key)} onMouseEnter={() => prefetchRoute(p.key)}>{p.label}</button>
          ))}
        </nav>
      )}

      <main className="shell-page">{children}</main>

      <Drawer title="Menu" placement="left" width={300} open={menuOpen} onClose={() => setMenuOpen(false)} styles={{ body: { padding: 12 } }}>
        <nav className="side-list" aria-label="All pages">
          {sections.map((x) => (
            <React.Fragment key={x.key}>
              {x.name && <h2>{x.name}</h2>}
              {x.pages.map((p) => (
                <button key={p.key} type="button" className={p.key === path ? 'is-on' : ''} onClick={() => go(p.key)}>
                  <p.icon size={18} aria-hidden="true" />{x.pages.length > 1 ? p.label : x.label}
                </button>
              ))}
            </React.Fragment>
          ))}
        </nav>
      </Drawer>
    </div>
  );
};

export default ProfessionalLayout;
