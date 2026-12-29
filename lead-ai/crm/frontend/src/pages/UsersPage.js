import React, { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Card,
  Table,
  Button,
  Tag,
  Space,
  Drawer,
  Form,
  Input,
  Select,
  DatePicker,
  message,
  Popconfirm,
  Avatar,
  Typography,
  Row,
  Col,
  Statistic,
  Tree,
  Tabs,
  Badge,
  Tooltip,
  Divider,
  Modal,
  Alert,
  Checkbox,
} from 'antd';
import dayjs from 'dayjs';
import {
  UserOutlined,
  PlusOutlined,
  EditOutlined,
  DeleteOutlined,
  TeamOutlined,
  CrownOutlined,
  SafetyCertificateOutlined,
  PhoneOutlined,
  MailOutlined,
  LockOutlined,
  EyeOutlined,
  UsergroupAddOutlined,
  ApartmentOutlined,
  StarOutlined,
  DollarOutlined,
  BulbOutlined,
} from '@ant-design/icons';
import { leadsAPI, usersAPI } from '../api/api';
import { DEPARTMENT_OPTIONS, DEPARTMENTS } from '../config/departments';
import RestrictionsPanel from '../components/users/RestrictionsPanel';

const { Title, Text } = Typography;
const { Option } = Select;
const { TabPane } = Tabs;

const UsersPage = () => {
  const queryClient = useQueryClient();
  const [drawerVisible, setDrawerVisible] = useState(false);
  const [editingUser, setEditingUser] = useState(null);
  const [viewMode, setViewMode] = useState('table'); // table | hierarchy
  const [selectedUser, setSelectedUser] = useState(null);
  const [leadsModalVisible, setLeadsModalVisible] = useState(false);
  const [passwordModalVisible, setPasswordModalVisible] = useState(false);
  const [passwordTargetUser, setPasswordTargetUser] = useState(null);
  const [form] = Form.useForm();
  const [passwordResetForm] = Form.useForm();
  // Watch selected departments to show/hide the page-level grant checkboxes
  const watchedDepts = Form.useWatch('departments', form) || [];

  // Fetch users
  const { data: usersData, isLoading } = useQuery({
    queryKey: ['users'],
    queryFn: () => usersAPI.getAll().then(res => res.data)
  });
  
  // /api/users returns a plain array (not {users:[...]})
  const users = Array.isArray(usersData) ? usersData : (usersData?.users || []);

  // How many leads each person holds, counted by the server over every lead
  const { data: leadCounts = {} } = useQuery({
    queryKey: ['lead-counts-by-owner'],
    queryFn: () => leadsAPI.getSummary({}).then(res => res.data?.facets?.assigned_to || {}),
    staleTime: 60_000,
  });
  const leadCount = (name) => leadCounts[name] || 0;

  // One person's leads, a page at a time, when "View Leads" is opened
  const [leadsPage, setLeadsPage] = useState(1);
  const { data: ownerLeads, isLoading: ownerLeadsLoading } = useQuery({
    queryKey: ['owner-leads', selectedUser?.full_name, leadsPage],
    queryFn: () => leadsAPI.getAll({ assigned_to: selectedUser.full_name, limit: 10, skip: (leadsPage - 1) * 10 }).then(res => res.data),
    enabled: leadsModalVisible && !!selectedUser?.full_name,
    placeholderData: (prev) => prev,
  });

  // Mutations
  const createUserMutation = useMutation({
    mutationFn: (data) => usersAPI.create(data),
    onSuccess: () => {
      message.success('User created successfully! 🎉');
      setDrawerVisible(false);
      form.resetFields();
      queryClient.invalidateQueries({ queryKey: ['users'] });
    },
    onError: (error) => {
      const detail = error.response?.data?.detail;
      if (Array.isArray(detail)) {
        const msgs = detail.map(d => `${d.loc?.slice(-1)[0] ?? 'field'}: ${d.msg}`).join('; ');
        message.error(`Validation error — ${msgs}`);
      } else {
        message.error(detail || error.message || 'Failed to create user');
      }
    },
  });

  const updateUserMutation = useMutation({
    mutationFn: ({ id, data }) => usersAPI.update(id, data),
    onSuccess: () => {
      message.success('User updated successfully!');
      setDrawerVisible(false);
      setEditingUser(null);
      form.resetFields();
      queryClient.invalidateQueries({ queryKey: ['users'] });
    },
    onError: (error) => {
      const detail = error.response?.data?.detail;
      if (Array.isArray(detail)) {
        const msgs = detail.map(d => `${d.loc?.slice(-1)[0] ?? 'field'}: ${d.msg}`).join('; ');
        message.error(`Validation error — ${msgs}`);
      } else {
        message.error(detail || error.message || 'Failed to update user');
      }
    },
  });

  const deleteUserMutation = useMutation({
    mutationFn: (id) => usersAPI.delete(id),
    onSuccess: () => {
      message.success('User deleted successfully!');
      queryClient.invalidateQueries({ queryKey: ['users'] });
    },
    onError: (error) => {
      message.error(`Failed to delete user: ${error.message}`);
    },
  });

  const resetPasswordMutation = useMutation({
    mutationFn: ({ id, newPassword }) => usersAPI.resetPassword(id, newPassword),
    onSuccess: () => {
      message.success('Password reset successfully!');
      setPasswordModalVisible(false);
      setPasswordTargetUser(null);
      passwordResetForm.resetFields();
    },
    onError: (error) => {
      const detail = error.response?.data?.detail;
      message.error(detail || 'Failed to reset password');
    },
  });

  // Calculate stats
  const stats = {
    total: users.length,
    superAdmin: users.filter(u => u.role === 'Super Admin').length,
    manager: users.filter(u => u.role === 'Manager').length,
    teamLeader: users.filter(u => u.role === 'Team Leader').length,
    counselor: users.filter(u => u.role === 'Counselor').length,
    finance: users.filter(u => u.role === 'Finance').length,
    marketing: users.filter(u => u.role === 'Marketing').length,
  };

  // Get role color
  const getRoleColor = (role) => {
    const colors = {
      'Super Admin': '#ff4d4f',
      'Manager': '#722ed1',
      'Team Leader': '#1890ff',
      'Counselor': '#52c41a',
      'Finance': '#13c2c2',
      'Marketing': '#fa8c16',
    };
    return colors[role] || '#1890ff';
  };

  // Get role icon
  const getRoleIcon = (role) => {
    const icons = {
      'Super Admin': <CrownOutlined />,
      'Manager': <SafetyCertificateOutlined />,
      'Team Leader': <TeamOutlined />,
      'Counselor': <UserOutlined />,
      'Finance': <DollarOutlined />,
      'Marketing': <BulbOutlined />,
    };
    return icons[role] || <UserOutlined />;
  };

  // Get role hierarchy level
  const getRoleLevel = (role) => {
    const levels = {
      'Super Admin': 4,
      'Manager': 3,
      'Team Leader': 2,
      'Counselor': 1,
      'Finance': 1,
      'Marketing': 1,
    };
    return levels[role] || 0;
  };

  // Get subordinate roles
  const getSubordinateRoles = (role) => {
    if (role === 'Super Admin') return ['Manager', 'Team Leader', 'Counselor', 'Finance', 'Marketing'];
    if (role === 'Manager') return ['Team Leader', 'Counselor'];
    if (role === 'Team Leader') return ['Counselor'];
    return [];
  };

  // Build hierarchy tree
  const buildHierarchyTree = () => {
    const tree = [];
    const userMap = {};

    // Create user map
    users.forEach(user => {
      userMap[user.id] = {
        ...user,
        children: [],
      };
    });

    // Build tree structure
    users.forEach(user => {
      if (user.reports_to) {
        const parent = userMap[user.reports_to];
        if (parent) {
          parent.children.push(userMap[user.id]);
        }
      } else {
        tree.push(userMap[user.id]);
      }
    });

    return tree;
  };

  // Convert to Ant Design Tree format
  const convertToTreeData = (nodes) => {
    return nodes.map(node => {
      return {
        title: (
          <div style={{ padding: '8px 0' }}>
            <Space>
              <Avatar 
                style={{ backgroundColor: getRoleColor(node.role) }}
                icon={getRoleIcon(node.role)}
              />
              <div>
                <div>
                  <Text strong>{node.full_name}</Text>
                  <Tag 
                    color={getRoleColor(node.role)} 
                    style={{ marginLeft: 8 }}
                  >
                    {node.role}
                  </Tag>
                  <Badge 
                    count={leadCount(node.full_name)} overflowCount={99999}
                    style={{ marginLeft: 8 }}
                    title="Assigned Leads"
                  />
                </div>
                <Text type="secondary" style={{ fontSize: 12 }}>
                  {node.email} • {node.phone}
                </Text>
              </div>
            </Space>
          </div>
        ),
        key: node.id.toString(),
        children: node.children && node.children.length > 0 
          ? convertToTreeData(node.children) 
          : undefined,
      };
    });
  };

  // Show leads modal
  const showUserLeads = (user) => {
    setSelectedUser(user);
    setLeadsPage(1);
    setLeadsModalVisible(true);
  };

  // Handle form submit
  const handleSubmit = (values) => {
    const payload = {
      ...values,
      date_of_joining: values.date_of_joining ? values.date_of_joining.format('YYYY-MM-DD') : null,
    };
    if (editingUser) {
      updateUserMutation.mutate({ id: editingUser.id, data: payload });
    } else {
      createUserMutation.mutate(payload);
    }
  };

  // Handle edit
  const handleEdit = (user) => {
    setEditingUser(user);
    form.setFieldsValue({
      ...user,
      date_of_joining: user.date_of_joining ? dayjs(user.date_of_joining) : null,
    });
    setDrawerVisible(true);
  };

  // Handle delete
  const handleDelete = (id) => {
    deleteUserMutation.mutate(id);
  };

  // Table columns
  const columns = [
    {
      title: 'User',
      key: 'user',
      width: 250,
      fixed: 'left',
      render: (_, record) => (
        <Space>
          <Avatar 
            size={40}
            style={{ backgroundColor: getRoleColor(record.role) }}
            icon={getRoleIcon(record.role)}
          />
          <div>
            <div>
              <Text strong style={{ fontSize: 14 }}>{record.full_name}</Text>
              {record.restrictions && Object.values(record.restrictions).some(Boolean) && (
                <Tooltip title="Has access restrictions — open Edit to see them">
                  <Tag color="volcano" icon={<LockOutlined />} style={{ marginLeft: 8 }}>Restricted</Tag>
                </Tooltip>
              )}
            </div>
            <Text type="secondary" style={{ fontSize: 12 }}>
              ID: {record.id}
            </Text>
          </div>
        </Space>
      ),
    },
    {
      title: 'Role',
      dataIndex: 'role',
      key: 'role',
      width: 150,
      filters: [
        { text: 'All Roles', value: 'all' },
        { text: 'Super Admin', value: 'Super Admin' },
        { text: 'Manager', value: 'Manager' },
        { text: 'Team Leader', value: 'Team Leader' },
        { text: 'Counselor', value: 'Counselor' },
        { text: 'Finance', value: 'Finance' },
        { text: 'Marketing', value: 'Marketing' },
      ],
      onFilter: (value, record) => value === 'all' || record.role === value,
      render: (role) => (
        <Tag color={getRoleColor(role)} icon={getRoleIcon(role)}>
          {role}
        </Tag>
      ),
    },
    {
      title: 'Departments / Pages',
      dataIndex: 'departments',
      key: 'departments',
      width: 200,
      render: (departments, record) => {
        if (record.role === 'Super Admin') return <Tag color="gold">All</Tag>;
        const deps = Array.isArray(departments) ? departments.filter(d => DEPARTMENTS[d]) : [];
        const grants = Array.isArray(record.page_grants) ? record.page_grants : [];
        return (
          <div>
            {deps.length === 0
              ? <Text type="secondary" style={{ fontSize: 12 }}>Role defaults</Text>
              : <Space size={2} wrap>
                  {deps.map(d => (
                    <Tag key={d} color={DEPARTMENTS[d].color} style={{ marginBottom: 2 }}>
                      {DEPARTMENTS[d].name}
                    </Tag>
                  ))}
                </Space>
            }
            {grants.length > 0 && (
              <Tooltip title={grants.join(', ')}>
                <Tag style={{ marginTop: 3, fontSize: 11, cursor: 'default' }} color="blue">
                  {grants.length} page{grants.length !== 1 ? 's' : ''} restricted
                </Tag>
              </Tooltip>
            )}
          </div>
        );
      },
    },
    {
      title: 'Contact',
      key: 'contact',
      width: 220,
      render: (_, record) => (
        <div>
          <div style={{ marginBottom: 4 }}>
            <MailOutlined style={{ marginRight: 6, color: '#1890ff' }} />
            <Text>{record.email}</Text>
          </div>
          <div>
            <PhoneOutlined style={{ marginRight: 6, color: '#52c41a' }} />
            <Text>{record.phone}</Text>
          </div>
        </div>
      ),
    },
    {
      title: 'Reports To',
      dataIndex: 'reports_to',
      key: 'reports_to',
      width: 180,
      render: (reportsTo) => {
        if (!reportsTo) return <Text type="secondary">Top Level</Text>;
        const manager = users.find(u => u.id === reportsTo);
        return manager ? (
          <div>
            <Avatar 
              size="small" 
              style={{ backgroundColor: getRoleColor(manager.role), marginRight: 8 }}
              icon={getRoleIcon(manager.role)}
            />
            <Text>{manager.full_name}</Text>
          </div>
        ) : <Text type="secondary">-</Text>;
      },
    },
    {
      title: 'Team Members',
      key: 'team_members',
      width: 120,
      render: (_, record) => {
        const subordinates = users.filter(u => u.reports_to === record.id);
        return (
          <div style={{ textAlign: 'center' }}>
            <Badge 
              count={subordinates.length} 
              showZero 
              style={{ backgroundColor: '#722ed1' }}
            />
          </div>
        );
      },
    },
    {
      title: 'Assigned Leads',
      key: 'assigned_leads',
      width: 140,
      sorter: (a, b) => leadCount(a.full_name) - leadCount(b.full_name),
      render: (_, record) => {
        return (
          <div 
            style={{ cursor: 'pointer', textAlign: 'center' }}
            onClick={() => showUserLeads(record)}
          >
            <Badge 
              count={leadCount(record.full_name)} overflowCount={99999}
              showZero
              style={{ backgroundColor: '#52c41a' }}
            />
            <div>
              <Button 
                type="link" 
                size="small" 
                icon={<EyeOutlined />}
              >
                View Leads
              </Button>
            </div>
          </div>
        );
      },
    },
    {
      title: 'Status',
      dataIndex: 'is_active',
      key: 'is_active',
      width: 100,
      filters: [
        { text: 'All', value: 'all' },
        { text: 'Active', value: true },
        { text: 'Inactive', value: false },
      ],
      onFilter: (value, record) => value === 'all' || record.is_active === value,
      render: (isActive) => (
        <Tag color={isActive ? 'green' : 'red'}>
          {isActive ? 'Active' : 'Inactive'}
        </Tag>
      ),
    },
    {
      title: 'Actions',
      key: 'actions',
      fixed: 'right',
      width: 220,
      render: (_, record) => (
        <Space wrap>
          <Button
            type="primary"
            size="small"
            icon={<EditOutlined />}
            onClick={() => handleEdit(record)}
          >
            Edit
          </Button>
          <Button
            size="small"
            icon={<LockOutlined />}
            style={{ borderColor: '#faad14', color: '#faad14' }}
            onClick={() => {
              setPasswordTargetUser(record);
              setPasswordModalVisible(true);
            }}
          >
            Change Pwd
          </Button>
          <Popconfirm
            title="Are you sure you want to delete this user?"
            onConfirm={() => handleDelete(record.id)}
            okText="Yes"
            cancelText="No"
          >
            <Button
              danger
              size="small"
              icon={<DeleteOutlined />}
            />
          </Popconfirm>
        </Space>
      ),
    },
  ];

  const hierarchyTree = buildHierarchyTree();
  const treeData = convertToTreeData(hierarchyTree);

  return (
    <div style={{ padding: '24px', background: '#f0f2f5', minHeight: '100vh' }}>
      {/* Stats */}
      <Row gutter={[16, 16]} style={{ marginBottom: 24 }}>
        <Col xs={24} sm={12} md={6} lg={4}>
          <Card size="small">
            <Statistic
              title="Total Users"
              value={stats.total}
              prefix={<UsergroupAddOutlined />}
              valueStyle={{ color: '#1890ff', fontSize: 24 }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6} lg={5}>
          <Card size="small">
            <Statistic
              title="Super Admins"
              value={stats.superAdmin}
              prefix={<CrownOutlined />}
              valueStyle={{ color: '#ff4d4f', fontSize: 24 }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6} lg={5}>
          <Card size="small">
            <Statistic
              title="Managers"
              value={stats.manager}
              prefix={<SafetyCertificateOutlined />}
              valueStyle={{ color: '#722ed1', fontSize: 24 }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6} lg={5}>
          <Card size="small">
            <Statistic
              title="Team Leaders"
              value={stats.teamLeader}
              prefix={<TeamOutlined />}
              valueStyle={{ color: '#1890ff', fontSize: 24 }}
            />
          </Card>
        </Col>
        <Col xs={24} sm={12} md={6} lg={5}>
          <Card size="small">
            <Statistic
              title="Counselors"
              value={stats.counselor}
              prefix={<UserOutlined />}
              valueStyle={{ color: '#52c41a', fontSize: 24 }}
            />
          </Card>
        </Col>
      </Row>

      {/* Main Card */}
      <Card
        title={
          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <Title level={4} style={{ margin: 0 }}>
              <UsergroupAddOutlined /> User Management
            </Title>
            <Space>
              <Button
                type={viewMode === 'table' ? 'primary' : 'default'}
                icon={<TeamOutlined />}
                onClick={() => setViewMode('table')}
              >
                Table View
              </Button>
              <Button
                type={viewMode === 'hierarchy' ? 'primary' : 'default'}
                icon={<ApartmentOutlined />}
                onClick={() => setViewMode('hierarchy')}
              >
                Hierarchy
              </Button>
              <Button
                type="primary"
                icon={<PlusOutlined />}
                onClick={() => {
                  setEditingUser(null);
                  form.resetFields();
                  setDrawerVisible(true);
                }}
              >
                Add User
              </Button>
            </Space>
          </div>
        }
      >
        {viewMode === 'table' ? (
          <Table
            columns={columns}
            dataSource={users}
            loading={isLoading}
            rowKey="id"
            scroll={{ x: 1400 }}
            pagination={{
              pageSize: 20,
              showSizeChanger: true,
              showTotal: (total) => `Total ${total} users`,
            }}
          />
        ) : (
          <div style={{ padding: '20px 0' }}>
            <Alert
              message="Organization Hierarchy"
              description="This tree view shows the reporting structure of your organization. Click to expand/collapse teams."
              type="info"
              showIcon
              icon={<ApartmentOutlined />}
              style={{ marginBottom: 20 }}
            />
            {treeData.length > 0 ? (
              <Tree
                showLine={{ showLeafIcon: false }}
                defaultExpandAll
                treeData={treeData}
                style={{ background: 'white', padding: 20 }}
              />
            ) : (
              <div style={{ textAlign: 'center', padding: 40 }}>
                <Text type="secondary">No users to display in hierarchy</Text>
              </div>
            )}
          </div>
        )}
      </Card>

      {/* Add/Edit User Drawer */}
      <Drawer
        title={editingUser ? 'Edit User' : 'Add New User'}
        width={500}
        open={drawerVisible}
        onClose={() => {
          setDrawerVisible(false);
          setEditingUser(null);
          form.resetFields();
        }}
        extra={
          <Space>
            <Button onClick={() => {
              setDrawerVisible(false);
              setEditingUser(null);
              form.resetFields();
            }}>
              Cancel
            </Button>
            <Button type="primary" onClick={() => form.submit()}>
              {editingUser ? 'Update' : 'Create'}
            </Button>
          </Space>
        }
      >
        <Form
          form={form}
          layout="vertical"
          onFinish={handleSubmit}
          initialValues={{ is_active: true }}
        >
          <Form.Item
            name="full_name"
            label="Full Name"
            rules={[{ required: true, message: 'Please enter full name' }]}
          >
            <Input size="large" prefix={<UserOutlined />} placeholder="John Doe" />
          </Form.Item>

          <Form.Item
            name="email"
            label="Email"
            rules={[
              { required: true, message: 'Please enter email' },
              { type: 'email', message: 'Please enter valid email' }
            ]}
          >
            <Input size="large" prefix={<MailOutlined />} placeholder="john@example.com" />
          </Form.Item>

          <Form.Item
            name="phone"
            label="Phone (Optional)"
          >
            <Input size="large" prefix={<PhoneOutlined />} placeholder="+1 234 567 8900" />
          </Form.Item>

          <Form.Item
            name="date_of_joining"
            label="Date of Joining (Optional)"
          >
            <DatePicker size="large" style={{ width: '100%' }} format="DD/MM/YYYY"
              placeholder="When did they join?" />
          </Form.Item>

          {!editingUser && (
            <Form.Item
              name="password"
              label="Password"
              rules={[
                { required: true, message: 'Please enter password' },
                { min: 6, message: 'Password must be at least 6 characters' }
              ]}
            >
              <Input.Password size="large" prefix={<LockOutlined />} placeholder="••••••" />
            </Form.Item>
          )}

          <Form.Item
            name="role"
            label="Role"
            rules={[{ required: true, message: 'Please select role' }]}
          >
            <Select size="large" placeholder="Select role">
              <Option value="Super Admin">
                <CrownOutlined style={{ color: '#ff4d4f', marginRight: 8 }} />
                Super Admin
              </Option>
              <Option value="Manager">
                <SafetyCertificateOutlined style={{ color: '#722ed1', marginRight: 8 }} />
                Manager
              </Option>
              <Option value="Team Leader">
                <TeamOutlined style={{ color: '#1890ff', marginRight: 8 }} />
                Team Leader
              </Option>
              <Option value="Counselor">
                <UserOutlined style={{ color: '#52c41a', marginRight: 8 }} />
                Counselor
              </Option>
              <Option value="Finance">
                <DollarOutlined style={{ color: '#13c2c2', marginRight: 8 }} />
                Finance
              </Option>
              <Option value="Marketing">
                <BulbOutlined style={{ color: '#fa8c16', marginRight: 8 }} />
                Marketing
              </Option>
            </Select>
          </Form.Item>

          <Form.Item
            name="departments"
            label="Department Access"
            help="Which sections of the CRM this user can open. Leave empty to use the role's defaults. Super Admins always see everything."
          >
            <Select
              size="large"
              mode="multiple"
              allowClear
              placeholder="Role defaults (leave empty) or pick departments"
              options={DEPARTMENT_OPTIONS}
            />
          </Form.Item>

          {watchedDepts.length > 0 && (
            <Form.Item
              name="page_grants"
              label="Page Restrictions"
              help="Leave empty to grant all pages in the departments above. Check specific pages to restrict access to only those."
            >
              <Checkbox.Group style={{ width: '100%' }}>
                {watchedDepts.map(deptKey => {
                  const dept = DEPARTMENTS[deptKey];
                  if (!dept) return null;
                  const Icon = dept.icon;
                  return (
                    <div key={deptKey} style={{ marginBottom: 12 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
                        <Icon size={14} color={dept.color} />
                        <Text strong style={{ fontSize: 13, color: dept.color }}>{dept.name}</Text>
                      </div>
                      <Row gutter={[8, 4]}>
                        {dept.pages.map(page => (
                          <Col span={12} key={page.key}>
                            <Checkbox value={page.key}>
                              <Text style={{ fontSize: 12 }}>{page.label}</Text>
                            </Checkbox>
                          </Col>
                        ))}
                      </Row>
                    </div>
                  );
                })}
              </Checkbox.Group>
            </Form.Item>
          )}

          <Form.Item
            name="reports_to"
            label="Reports To"
            help="Select the manager this user reports to"
          >
            <Select 
              size="large" 
              placeholder="Select manager" 
              allowClear
              showSearch
              filterOption={(input, option) =>
                (option?.label ?? '').toLowerCase().includes(input.toLowerCase())
              }
            >
              {users
                .filter(u => u.id !== editingUser?.id) // Don't allow self-reporting
                .map(user => (
                  <Option key={user.id} value={user.id} label={`${user.full_name} (${user.role})`}>
                    <Avatar 
                      size="small" 
                      style={{ backgroundColor: getRoleColor(user.role), marginRight: 8 }}
                      icon={getRoleIcon(user.role)}
                    />
                    {user.full_name} ({user.role})
                  </Option>
                ))}
            </Select>
          </Form.Item>

          <Form.Item
            name="is_active"
            label="Status"
            rules={[{ required: true }]}
          >
            <Select size="large">
              <Option value={true}>Active</Option>
              <Option value={false}>Inactive</Option>
            </Select>
          </Form.Item>
        </Form>

        {editingUser && <RestrictionsPanel key={editingUser.id} user={editingUser} />}
      </Drawer>

      {/* User Leads Modal */}
      <Modal
        title={
          selectedUser ? (
            <Space>
              <Avatar 
                style={{ backgroundColor: getRoleColor(selectedUser.role) }}
                icon={getRoleIcon(selectedUser.role)}
              />
              <span>Leads assigned to {selectedUser.full_name}</span>
            </Space>
          ) : 'Assigned Leads'
        }
        open={leadsModalVisible}
        onCancel={() => setLeadsModalVisible(false)}
        footer={null}
        width={800}
      >
        {selectedUser && (
          <Table
            dataSource={ownerLeads?.leads || []}
            loading={ownerLeadsLoading}
            rowKey="lead_id"
            columns={[
              {
                title: 'Lead ID',
                dataIndex: 'lead_id',
                key: 'lead_id',
                width: 100,
              },
              {
                title: 'Name',
                dataIndex: 'full_name',
                key: 'full_name',
              },
              {
                title: 'Course',
                dataIndex: 'course_interested',
                key: 'course_interested',
              },
              {
                title: 'Status',
                dataIndex: 'status',
                key: 'status',
                render: (status) => (
                  <Tag color={
                    status === 'Enrolled' ? 'green' :
                    status === 'Hot' ? 'red' :
                    status === 'Warm' ? 'orange' : 'blue'
                  }>
                    {status}
                  </Tag>
                ),
              },
              {
                title: 'AI Score',
                dataIndex: 'ai_score',
                key: 'ai_score',
                render: (score) => (
                  <Tag color={score > 70 ? 'green' : score > 40 ? 'orange' : 'red'}>
                    {score?.toFixed(0)}%
                  </Tag>
                ),
              },
            ]}
            pagination={{ current: leadsPage, pageSize: 10, total: ownerLeads?.total || 0, showSizeChanger: false, onChange: setLeadsPage }}
          />
        )}
      </Modal>
      {/* Change Password Modal */}
      <Modal
        title={
          passwordTargetUser ? (
            <Space>
              <LockOutlined />
              <span>Change Password — {passwordTargetUser.full_name}</span>
            </Space>
          ) : 'Change Password'
        }
        open={passwordModalVisible}
        onCancel={() => {
          setPasswordModalVisible(false);
          setPasswordTargetUser(null);
          passwordResetForm.resetFields();
        }}
        onOk={() => passwordResetForm.submit()}
        okText="Reset Password"
        confirmLoading={resetPasswordMutation.isPending}
      >
        <Form
          form={passwordResetForm}
          layout="vertical"
          onFinish={(values) => {
            if (values.new_password !== values.confirm_password) {
              message.error('Passwords do not match');
              return;
            }
            resetPasswordMutation.mutate({ id: passwordTargetUser.id, newPassword: values.new_password });
          }}
        >
          <Form.Item
            name="new_password"
            label="New Password"
            rules={[
              { required: true, message: 'Please enter new password' },
              { min: 6, message: 'Password must be at least 6 characters' },
            ]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="New password" />
          </Form.Item>
          <Form.Item
            name="confirm_password"
            label="Confirm Password"
            rules={[{ required: true, message: 'Please confirm new password' }]}
          >
            <Input.Password prefix={<LockOutlined />} placeholder="Confirm new password" />
          </Form.Item>
        </Form>
      </Modal>

    </div>
  );
};

export default UsersPage;
