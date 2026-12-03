const state = {
  token: '',
  mode: 'register',
  user: null,
  pendingContact: null,
};

const authSection = document.getElementById('authSection');
const authForm = document.getElementById('authForm');
const loginToggle = document.getElementById('loginToggle');
const resendCodeButton = document.getElementById('resendCodeButton');
const logoutButton = document.getElementById('logoutButton');
const pageTitle = document.getElementById('pageTitle');
const views = document.querySelectorAll('.view');
const navLinks = document.querySelectorAll('.nav-item, .utility-link, .mobile-menu-link[data-view]');

const pageLabels = {
  dashboard: 'Dashboard',
  transactions: 'Transactions',
  accounts: 'My Money',
  budgets: 'Budgets',
  goals: 'Savings',
  debts: 'Debts',
  bills: 'Bills & Payments',
  reports: 'Reports',
  insights: 'Insights',
  receipts: 'Receipts',
  settings: 'Settings',
  notifications: 'Notifications',
  chat: 'AI Assistant',
};

function setView(name) {
  views.forEach((view) => {
    view.classList.toggle('active', view.id === `${name}View`);
  });
  pageTitle.textContent = pageLabels[name] || name.charAt(0).toUpperCase() + name.slice(1);
  navLinks.forEach((button) => {
    button.classList.toggle('active', button.dataset.view === name);
  });
}

function updateProfile(user) {
  state.user = user;
  const name = user?.full_name || user?.email || 'Account';
  const initials = user
    ? name.split(/[\s@._-]+/).filter(Boolean).slice(0, 2).map((part) => part[0].toUpperCase()).join('') || 'M'
    : 'M';
  document.getElementById('profileInitials').textContent = initials;
  document.getElementById('profileName').textContent = user?.full_name || 'Account';
  document.getElementById('accountSummaryName').textContent = user?.full_name || 'Your account';
  document.getElementById('accountEmail').textContent = user?.email || user?.phone || 'Sign in to MANI';
  document.getElementById('mobileAccountName').textContent = user?.full_name || 'Sign in to MANI';
  document.getElementById('mobileAccountEmail').textContent = user?.email || user?.phone || '';
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  localStorage.setItem('mani_theme', theme);
  document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
    button.textContent = theme === 'dark' ? 'Use light theme' : 'Use dark theme';
  });
}

function setAuthMode(isLogin) {
  setAuthStep(isLogin ? 'login' : 'register');
}

function setAuthStep(mode) {
  state.mode = mode;
  const submitButton = authForm.querySelector('button[type="submit"]');
  const fullNameInput = document.getElementById('fullName');
  const identifierInput = document.getElementById('loginEmail');
  const passwordInput = document.getElementById('loginPassword');
  const verificationCodeInput = document.getElementById('verificationCode');
  const isRegister = mode === 'register';
  const isLogin = mode === 'login';
  const isVerifying = mode === 'verify';
  if (submitButton) {
    submitButton.textContent = isVerifying ? 'Verify code' : isLogin ? 'Log in' : 'Create account';
  }
  fullNameInput.hidden = !isRegister;
  fullNameInput.required = isRegister;
  identifierInput.hidden = isVerifying;
  identifierInput.required = !isVerifying;
  passwordInput.hidden = isVerifying;
  passwordInput.required = !isVerifying;
  verificationCodeInput.hidden = !isVerifying;
  verificationCodeInput.required = isVerifying;
  loginToggle.hidden = isVerifying;
  loginToggle.textContent = isLogin ? 'Create account' : 'Use existing account';
  resendCodeButton.hidden = !(isLogin || isVerifying);
}

function contactPayload(identifier) {
  const value = identifier.trim();
  return value.includes('@') ? { email: value } : { phone: value };
}

function showAuthStatus(message, isError = false) {
  const status = document.getElementById('authStatus');
  status.textContent = message;
  status.classList.toggle('error', isError);
  status.hidden = !message;
}

function applyDataStyles(root = document) {
  root.querySelectorAll('[data-meter]').forEach((el) => {
    el.style.setProperty('--meter-value', el.dataset.meter);
  });
}

new MutationObserver(() => applyDataStyles()).observe(document.body, {
  childList: true,
  subtree: true,
});

function updateCustomFrequencyVisibility() {
  const select = document.getElementById('txRecurring');
  const field = document.getElementById('customFrequencyField');
  const input = document.getElementById('txCustomFrequency');
  const show = select.value === 'custom';
  field.hidden = !show;
  input.required = show;
}

async function updateAuthVisibility() {
  try {
    const user = await apiFetch('/api/auth/me');
    authSection.style.display = 'none';
    updateProfile(user);
    setView('dashboard');
    await loadDashboard();
  } catch (error) {
    state.token = '';
    updateProfile(null);
    authSection.style.display = 'block';
    setAuthMode(true);
  }
}

async function apiFetch(url, options = {}) {
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  };

  if (state.token) {
    headers.Authorization = `Bearer ${state.token}`;
  }

  const response = await fetch(url, { ...options, headers, credentials: 'same-origin' });
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.msg).join(', ')
      : data.detail;
    throw new Error(detail || 'Request failed');
  }

  return data;
}

async function downloadReport(format) {
  const status = document.getElementById('reportDownloadStatus');
  const params = new URLSearchParams();
  const start = document.getElementById('reportStartDate').value;
  const end = document.getElementById('reportEndDate').value;
  if (start) params.set('start', `${start}T00:00:00`);
  if (end) params.set('end', `${end}T23:59:59`);
  const query = params.toString();
  const response = await fetch(`/api/reports/export/${format}${query ? `?${query}` : ''}`, {
    headers: state.token ? { Authorization: `Bearer ${state.token}` } : {},
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.detail || `Could not download ${format.toUpperCase()} report`);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `mani-report.${format}`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  status.textContent = `${format.toUpperCase()} report downloaded.`;
}

function formatMoney(value) {
  const amount = Number(value || 0);
  return `KSh ${amount.toLocaleString('en-KE', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, (character) => ({
    '&': '&amp;',
    '<': '&lt;',
    '>': '&gt;',
    '"': '&quot;',
    "'": '&#39;',
  })[character]);
}

function renderCashFlowChart(transactions) {
  const chart = document.getElementById('cashFlowChart');
  if (!chart) return;
  const now = new Date();
  const months = [];
  for (let offset = 5; offset >= 0; offset -= 1) {
    const date = new Date(now.getFullYear(), now.getMonth() - offset, 1);
    months.push({
      key: `${date.getFullYear()}-${date.getMonth()}`,
      label: date.toLocaleDateString('en-KE', { month: 'short' }),
      income: 0,
      expense: 0,
    });
  }

  transactions.forEach((tx) => {
    if (!tx.transaction_date || tx.transfer_id) return;
    const date = new Date(tx.transaction_date);
    if (Number.isNaN(date.getTime())) return;
    const month = months.find((item) => item.key === `${date.getFullYear()}-${date.getMonth()}`);
    if (!month) return;
    month[tx.type === 'income' ? 'income' : 'expense'] += Number(tx.amount || 0);
  });

  const maxValue = Math.max(
    1,
    ...months.flatMap((month) => [month.income, month.expense]),
  );
  chart.innerHTML = `
    <div class="chart-plot">
      ${[100, 75, 50, 25, 0].map((level) => `<span class="chart-gridline" data-bottom="${level}%"></span>`).join('')}
      ${months.map((month) => {
        const incomeHeight = (month.income / maxValue) * 100;
        const expenseHeight = (month.expense / maxValue) * 100;
        return `
          <div class="chart-month">
            <div class="chart-bars">
              <span class="chart-bar income" data-height="${incomeHeight}%">
                <span class="chart-tooltip">${escapeHtml(month.label)} income: ${formatMoney(month.income)}</span>
              </span>
              <span class="chart-bar expense" data-height="${expenseHeight}%">
                <span class="chart-tooltip">${escapeHtml(month.label)} expenses: ${formatMoney(month.expense)}</span>
              </span>
            </div>
            <span class="chart-label">${escapeHtml(month.label)}</span>
          </div>
        `;
      }).join('')}
    </div>
  `;
  chart.querySelectorAll('[data-bottom]').forEach((el) => el.style.setProperty('bottom', el.dataset.bottom));
  chart.querySelectorAll('[data-height]').forEach((el) => el.style.setProperty('height', el.dataset.height));
}

function renderSpendingChart(transactions) {
  const donut = document.getElementById('spendingDonut');
  const legend = document.getElementById('spendingLegend');
  if (!donut || !legend) return;

  const now = new Date();
  const totals = {};
  transactions.forEach((tx) => {
    if (!tx.transaction_date || tx.type !== 'expense' || tx.transfer_id) return;
    const date = new Date(tx.transaction_date);
    if (Number.isNaN(date.getTime())) return;
    if (date.getFullYear() !== now.getFullYear() || date.getMonth() !== now.getMonth()) return;
    const category = tx.category || 'Other';
    totals[category] = (totals[category] || 0) + Number(tx.amount || 0);
  });

  const items = Object.entries(totals)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5);
  const total = items.reduce((sum, [, amount]) => sum + amount, 0);
  const colors = ['#2b8874', '#173c34', '#d48a1f', '#6f8fa8', '#a3443d'];

  if (!items.length) {
    donut.style.background = 'var(--surface-raised)';
    donut.innerHTML = '<span><strong>0%</strong><small>No expenses</small></span>';
    legend.innerHTML = '<div class="spending-empty">No expense records this month.</div>';
    return;
  }

  let cursor = 0;
  const stops = items.map(([, amount], index) => {
    const start = cursor;
    cursor += total ? (amount / total) * 100 : 0;
    return `${colors[index]} ${start}% ${cursor}%`;
  });
  donut.style.background = `conic-gradient(${stops.join(', ')})`;
  donut.innerHTML = `<span><strong>${formatMoney(total)}</strong><small>Total spent</small></span>`;
  legend.innerHTML = items.map(([category, amount], index) => {
    const percentage = total ? (amount / total) * 100 : 0;
    return `
      <div class="spending-legend-row">
        <span class="legend-category"><i data-legend-color="${colors[index]}"></i>${escapeHtml(category)}</span>
        <span class="legend-value">${percentage.toFixed(1)}%</span>
        <strong>${formatMoney(amount)}</strong>
      </div>
    `;
  }).join('');
  legend.querySelectorAll('[data-legend-color]').forEach((el) => el.style.setProperty('background', el.dataset.legendColor));
}

function renderInsights(dashboard, report, transactions) {
  const summary = document.getElementById('insightSummary');
  const insightList = document.getElementById('insightList');
  const topCategory = dashboard.top_category;
  const income = Number(report.monthly_cash_flow.total_inflow);
  const expenses = Number(report.monthly_cash_flow.total_outflow);
  const balance = Number(report.monthly_cash_flow.net_cash_flow);
  const budgets = dashboard.budget_rows || [];
  const goals = dashboard.savings_goals || [];
  const observations = [];

  summary.innerHTML = `
    <div class="insight-stat"><span>Income recorded</span><strong>${formatMoney(income)}</strong></div>
    <div class="insight-stat"><span>Expenses recorded</span><strong>${formatMoney(expenses)}</strong></div>
    <div class="insight-stat"><span>Current net balance</span><strong>${formatMoney(balance)}</strong></div>
  `;

  if (!transactions.length) {
    observations.push(['START HERE', 'Add your first income or expense to give MANI records to analyze.']);
  } else {
    observations.push(['CASH FLOW', balance >= 0
      ? `Recorded income exceeds expenses by <strong>${formatMoney(balance)}</strong>.`
      : `Recorded expenses exceed income by <strong>${formatMoney(Math.abs(balance))}</strong>.`]);
    if (topCategory) {
      observations.push(['SPENDING', `<strong>${escapeHtml(topCategory)}</strong> is your largest recorded expense category.`]);
    }
    const pressuredBudget = budgets.find((budget) => Number(budget.percent_used) >= Number(budget.warning_threshold || 80));
    if (pressuredBudget) {
      observations.push(['BUDGET', `<strong>${escapeHtml(pressuredBudget.category)}</strong> has used ${escapeHtml(pressuredBudget.percent_used)}% of its recorded limit.`]);
    } else if (budgets.length) {
      observations.push(['BUDGET', 'No budget has reached its warning threshold in the current summary.']);
    }
    const activeGoal = goals.find((goal) => Number(goal.target_amount) > 0);
    if (activeGoal) {
      observations.push(['SAVINGS', `<strong>${escapeHtml(activeGoal.name)}</strong> is ${escapeHtml(activeGoal.progress)}% of its target.`]);
    }
  }

  insightList.innerHTML = observations.map(([tag, copy]) => `
    <div class="insight-row"><span class="insight-tag">${escapeHtml(tag)}</span><div class="insight-copy">${copy}</div></div>
  `).join('');
}

async function loadDashboard() {
  const dashboard = await apiFetch('/api/dashboard');
  const monthly = dashboard.monthly_summary;
  const comparison = dashboard.month_comparison;
  document.getElementById('dashboardPeriod').textContent = monthly.period_label;
  const summaryCards = document.getElementById('summaryCards');
  summaryCards.innerHTML = `
    <button class="metric-card metric-action" type="button" data-dashboard-view="transactions"><p>Income</p><h3>${formatMoney(monthly.income)}</h3><span>Recorded this month</span></button>
    <button class="metric-card metric-action" type="button" data-dashboard-view="transactions"><p>Expenses</p><h3>${formatMoney(monthly.expenses)}</h3><span>Recorded this month</span></button>
    <button class="metric-card metric-action" type="button" data-dashboard-view="reports"><p>Net cash flow</p><h3>${formatMoney(monthly.net_cash_flow)}</h3><span>Recorded this month</span></button>
    <button class="metric-card metric-action" type="button" data-dashboard-view="reports"><p>Savings rate</p><h3>${monthly.savings_rate}%</h3><span>Based on recorded income and net cash flow</span></button>
  `;
  const incomeChange = comparison.income_change_percent;
  const expensesChange = comparison.expenses_change_percent;
  const changeLabel = (value) => value === null
    ? 'No previous-month baseline'
    : `${Number(value) > 0 ? '+' : ''}${Number(value).toFixed(1)}% vs ${escapeHtml(comparison.previous_period_label)}`;
  document.getElementById('monthComparison').innerHTML = `
    Compared with ${escapeHtml(comparison.previous_period_label)}:
    income ${changeLabel(incomeChange)} · expenses ${changeLabel(expensesChange)}.
  `;
  document.getElementById('availableToSpendTitle').textContent = dashboard.available_to_spend.amount
    ? formatMoney(dashboard.available_to_spend.amount)
    : 'Not calculated';
  document.getElementById('availableToSpendReason').textContent = dashboard.available_to_spend.reason;

  const budgetRows = document.getElementById('budgetRows');
  budgetRows.innerHTML = (dashboard.budget_rows || []).map((row) => `
    <div class="list-item">
      <strong>${escapeHtml(row.category)}</strong>
      <div>${row.period_type === 'annual' ? 'Annual' : 'Monthly'} budget · ${escapeHtml(row.period_start)} to ${escapeHtml(row.period_end)}</div>
      <div>Budget: ${formatMoney(row.limit)}</div>
      <div>Spent: ${formatMoney(row.spent)}</div>
      <div>Remaining: ${formatMoney(row.remaining)}</div>
      <div>Used: ${row.percent_used}%</div>
      <div class="budget-meter ${Number(row.percent_used) >= 100 ? 'danger' : Number(row.percent_used) >= Number(row.warning_threshold || 80) ? 'warning' : ''}" role="progressbar" aria-label="${escapeHtml(row.category)} budget used" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.min(100, Number(row.percent_used))}" data-meter="${Math.min(100, Number(row.percent_used))}%"><span></span></div>
    </div>
  `).join('') || '<div class="list-item">No budgets yet. Create one to track category spending.</div>';

  const goalRows = document.getElementById('goalRows');
  goalRows.innerHTML = (dashboard.savings_goals || []).map((goal) => `
    <a class="list-item dashboard-goal-link" href="#goals" data-goal-open="${goal.id}">
      <strong>${escapeHtml(goal.name)}${goal.completed ? ' · Goal reached' : ''}</strong>
      <div>Progress: ${goal.progress}%</div>
      <div>Current: ${formatMoney(goal.current_amount)}</div>
      <div>Target: ${formatMoney(goal.target_amount)}</div>
      <div class="budget-meter goal-progress" role="progressbar" aria-label="${escapeHtml(goal.name)} savings progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.min(100, Number(goal.progress))}" data-meter="${Math.min(100, Number(goal.progress))}%"><span></span></div>
      <span class="goal-action-hint">Open goal to update savings</span>
    </a>
  `).join('') || '<div class="list-item">No savings goals yet. Create a goal to follow your progress.</div>';

  const [transactions, report] = await Promise.all([
    apiFetch('/api/transactions'),
    apiFetch('/api/reports'),
  ]);
  renderCashFlowChart(transactions);
  renderSpendingChart(transactions);
  renderInsights(dashboard, report, transactions);
  await Promise.all([
    loadTransactions(transactions),
    loadAccounts(),
    loadBudgets(),
    loadGoals(),
    loadBills(),
    loadReceipts(),
    loadNotificationPreferences(),
    loadReports(report),
    loadNotifications(),
  ]);
}

async function loadTransactions(transactions = null) {
  const list = transactions || await apiFetch('/api/transactions');
  const transactionList = document.getElementById('transactionList');
  transactionList.innerHTML = list.map((tx) => `
    <div class="list-item transaction-item">
      <div>
        <strong>${escapeHtml(tx.type.toUpperCase())} · ${escapeHtml(tx.category)}</strong>
        <div>${escapeHtml(tx.description || 'No description')}</div>
        <div>${formatMoney(tx.amount)}</div>
        ${tx.recurring_rule && tx.recurring_rule !== 'once'
          ? `<div>Frequency: ${escapeHtml(tx.recurring_rule === 'custom' ? tx.recurring_frequency_details || 'Custom' : tx.recurring_rule)}</div>`
          : ''}
      </div>
      <button class="danger-button delete-transaction" data-id="${tx.id}" type="button">Delete</button>
    </div>
  `).join('') || '<div class="empty-inline">No transactions yet. Start by recording your first income or expense.</div>';
}

async function loadAccounts() {
  const accounts = await apiFetch('/api/accounts');
  document.getElementById('accountList').innerHTML = accounts.map((account) => `
    <div class="list-item">
      <strong>${escapeHtml(account.name)}</strong>
      <div>${escapeHtml(account.type.toUpperCase())}</div>
      <div>Balance: ${formatMoney(account.balance)}</div>
    </div>
  `).join('') || '<div class="empty-inline">No accounts yet. Create a cash, M-Pesa or bank account.</div>';
  const options = accounts.map((account) =>
    `<option value="${account.id}">${escapeHtml(account.name)} · ${formatMoney(account.balance)}</option>`
  ).join('');
  document.getElementById('transferFrom').innerHTML = options;
  document.getElementById('transferTo').innerHTML = options;
  document.getElementById('billAccount').innerHTML = '<option value="">No account selected</option>' + options;
  document.getElementById('txAccount').innerHTML = '<option value="">No account selected</option>' + options;
}

async function loadBills() {
  const bills = await apiFetch('/api/bills');
  document.getElementById('billList').innerHTML = bills.map((bill) => `
    <div class="list-item bill-entry" data-bill-id="${bill.id}">
      <strong>${escapeHtml(bill.name)} · ${bill.status === 'paid' ? 'Paid' : 'Pending'}</strong>
      <div>${formatMoney(bill.amount)} · Due ${escapeHtml(bill.due_date)}</div>
      <div>${escapeHtml(bill.recurrence)} · ${escapeHtml(bill.category)}</div>
      ${bill.status !== 'paid' ? `
        <div class="button-row">
          <button type="button" class="secondary-button mark-bill-paid" data-id="${bill.id}">Mark as paid</button>
          <button type="button" class="primary-button pay-bill" data-id="${bill.id}">Pay Now</button>
        </div>
      ` : ''}
    </div>
  `).join('') || '<div class="empty-inline">No bills yet. Add a bill to track its due date.</div>';
}

async function loadReceipts() {
  const receipts = await apiFetch('/api/receipts');
  document.getElementById('receiptList').innerHTML = receipts.map((receipt) => `
    <div class="list-item">
      <strong>${escapeHtml(receipt.original_name)}</strong>
      <div>${escapeHtml(receipt.status)} · ${receipt.total_amount ? formatMoney(receipt.total_amount) : 'Amount not extracted'}</div>
      ${receipt.status === 'approved'
        ? `<a class="secondary-button" href="/api/receipts/${receipt.id}/pdf" target="_blank">Download PDF receipt</a>`
        : `<button type="button" class="secondary-button approve-receipt" data-id="${receipt.id}">Review and approve</button>`}
    </div>
  `).join('') || '<div class="empty-inline">No receipts uploaded.</div>';
}

async function loadNotificationPreferences() {
  const preferences = await apiFetch('/api/settings/notifications');
  const form = document.getElementById('notificationPreferenceForm');
  Object.entries(preferences).forEach(([name, enabled]) => {
    const input = form.elements[name];
    if (input) input.checked = Boolean(enabled);
  });
}

async function loadAIAnalysis() {
  const [insights, forecast] = await Promise.all([
    apiFetch('/api/ai/insights'),
    apiFetch('/api/ai/forecast'),
  ]);
  document.getElementById('insightSummary').innerHTML = `
    <div class="insight-stat"><span>Projected income</span><strong>${formatMoney(forecast.projected_income)}</strong></div>
    <div class="insight-stat"><span>Projected expenses</span><strong>${formatMoney(forecast.projected_expenses)}</strong></div>
    <div class="insight-stat"><span>Projected net</span><strong>${formatMoney(forecast.projected_net)}</strong></div>
  `;
  document.getElementById('insightList').innerHTML = insights.map((insight) => `
    <div class="insight-row">
      <span class="insight-tag">${escapeHtml(insight.kind)}</span>
      <div class="insight-copy"><strong>${escapeHtml(insight.title)}</strong><div>${escapeHtml(insight.message)}</div></div>
    </div>
  `).join('');
}

async function uploadReceipt(event) {
  event.preventDefault();
  const file = document.getElementById('receiptFile').files[0];
  if (!file) return;
  const formData = new FormData();
  formData.append('file', file);
  const response = await fetch('/api/receipts/upload', {
    method: 'POST',
    headers: state.token ? { Authorization: `Bearer ${state.token}` } : {},
    body: formData,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || 'Receipt upload failed');
  document.getElementById('receiptExtraction').innerHTML = `
    <div class="list-item">
      <strong>Extracted details</strong>
      <div>Total: ${formatMoney(data.total_amount)}</div>
      <div>Tax: ${formatMoney(data.tax_amount)}</div>
      <pre>${escapeHtml(data.extracted_text || 'No text could be extracted. Review the source receipt before approving.')}</pre>
    </div>
  `;
  await loadReceipts();
  event.target.reset();
}

async function loadBudgets() {
  const budgets = await apiFetch('/api/budgets');
  const budgetList = document.getElementById('budgetList');
  budgetList.innerHTML = budgets.map((budget) => `
    <div class="list-item budget-entry">
      <strong>${escapeHtml(budget.category)}</strong>
      <div>${budget.period_type === 'annual' ? 'Annual' : 'Monthly'} budget · ${escapeHtml(budget.period_label)}</div>
      <div>Spent: ${formatMoney(budget.spent)} of ${formatMoney(budget.limit_amount)}</div>
      <div>Remaining: ${formatMoney(budget.remaining)} · ${Number(budget.percent_used).toFixed(1)}% used</div>
      <div class="budget-meter ${Number(budget.percent_used) >= 100 ? 'danger' : Number(budget.percent_used) >= Number(budget.warning_threshold || 80) ? 'warning' : ''}" role="progressbar" aria-label="${escapeHtml(budget.category)} budget spent" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.min(100, Number(budget.percent_used))}" data-meter="${Math.min(100, Number(budget.percent_used))}%"><span></span></div>
      <details class="budget-settings">
        <summary>Edit budget period and reminders</summary>
        <form class="budget-settings-form" data-id="${budget.id}">
          <label for="budget-limit-${budget.id}">Budget limit (KSh)</label>
          <input id="budget-limit-${budget.id}" name="limit_amount" type="number" min="0.01" step="0.01" value="${escapeHtml(budget.limit_amount)}" required />
          <label for="budget-period-${budget.id}">Budget period</label>
          <select id="budget-period-${budget.id}" name="period_type">
            <option value="monthly" ${budget.period_type === 'monthly' ? 'selected' : ''}>Monthly</option>
            <option value="annual" ${budget.period_type === 'annual' ? 'selected' : ''}>Annual</option>
          </select>
          <fieldset class="reminder-options">
            <legend>Remind me before the period ends</legend>
            ${[14, 7, 3, 1, 0].map((days) => `
              <label><input type="checkbox" name="reminder_days" value="${days}" ${budget.reminder_days.includes(days) ? 'checked' : ''} /> ${days === 0 ? 'On the final day' : `${days} days before`}</label>
            `).join('')}
          </fieldset>
          <button type="submit" class="secondary-button">Save budget settings</button>
        </form>
      </details>
      <form class="record-spending-form" data-category="${escapeHtml(budget.category)}">
        <label for="spend-${budget.id}">Add spending (KSh)</label>
        <input id="spend-${budget.id}" name="amount" type="number" min="0.01" step="0.01" placeholder="Amount spent" required />
        <button type="submit" class="secondary-button">Update spending</button>
      </form>
    </div>
  `).join('') || '<div class="empty-inline">No budgets yet. Create a budget to set a spending limit.</div>';
}

async function loadNotifications() {
  const notificationList = document.getElementById('notificationList');
  try {
    const notifications = await apiFetch('/api/notifications');
    const count = document.getElementById('notificationCount');
    count.textContent = String(notifications.length);
    count.hidden = notifications.length === 0;
    notificationList.innerHTML = notifications.map((notification) => `
      <div class="list-item notification-item ${notification.kind === 'warning' ? 'notification-warning' : ''}">
        <strong>${escapeHtml(notification.title)}</strong>
        <div>${escapeHtml(notification.message)}</div>
      </div>
    `).join('') || '<div class="empty-inline">No budget reminders right now. Your selected reminders will appear here on the dates you chose.</div>';
  } catch (error) {
    notificationList.innerHTML = `<div class="empty-inline notification-error">${escapeHtml(error.message)}</div>`;
  }
}

async function loadGoals() {
  const goals = await apiFetch('/api/goals');
  const goalList = document.getElementById('goalList');
  goalList.innerHTML = goals.map((goal) => `
    <details class="list-item goal-entry" id="goal-${goal.id}">
      <summary>
        <strong>${escapeHtml(goal.name)}${Number(goal.current_amount) >= Number(goal.target_amount) ? ' · Goal reached' : ''}</strong>
        <span>Saved: ${formatMoney(goal.current_amount)} of ${formatMoney(goal.target_amount)} · ${Number(goal.progress).toFixed(1)}% complete</span>
        <span class="goal-action-hint">Click to add savings or edit the saved total</span>
      </summary>
      <div class="budget-meter goal-progress" role="progressbar" aria-label="${escapeHtml(goal.name)} savings progress" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${Math.min(100, Number(goal.progress))}" data-meter="${Math.min(100, Number(goal.progress))}%"><span></span></div>
      <div class="goal-entry-details">
        <p>Target: ${formatMoney(goal.target_amount)}${Number(goal.current_amount) >= Number(goal.target_amount) ? ' · Target reached' : ' · ' + formatMoney(Math.max(0, Number(goal.target_amount) - Number(goal.current_amount))) + ' remaining'}</p>
        <form class="goal-contribution-form" data-id="${goal.id}">
          <label for="contribution-${goal.id}">Add savings (KSh)</label>
          <input id="contribution-${goal.id}" name="amount" type="number" min="0.01" step="0.01" placeholder="New contribution" required />
          <button type="submit" class="primary-button">Add to saved amount</button>
        </form>
        <form class="goal-progress-form" data-id="${goal.id}">
          <label for="saved-${goal.id}">Edit total amount saved (KSh)</label>
          <input id="saved-${goal.id}" name="current_amount" type="number" min="0" step="0.01" value="${escapeHtml(goal.current_amount)}" required />
          <button type="submit" class="secondary-button">Save corrected total</button>
        </form>
      </div>
    </details>
  `).join('') || '<div class="empty-inline">No savings goals yet. Create one to start tracking progress.</div>';
}

async function loadReports(report = null) {
  report = report || await apiFetch('/api/reports');
  const reportSummary = document.getElementById('reportSummary');
  reportSummary.innerHTML = `
    <div class="list-item"><strong>Monthly cash flow</strong><div>Inflow: ${formatMoney(report.monthly_cash_flow.total_inflow)}</div><div>Outflow: ${formatMoney(report.monthly_cash_flow.total_outflow)}</div><div>Net: ${formatMoney(report.monthly_cash_flow.net_cash_flow)}</div></div>
    <div class="list-item"><strong>Savings rate</strong><div>${report.savings_rate}%</div></div>
  `;
}

async function handleAuthSubmit(event) {
  event.preventDefault();
  const identifier = document.getElementById('loginEmail').value;
  const password = document.getElementById('loginPassword').value;
  const fullName = document.getElementById('fullName').value;
  showAuthStatus('');

  try {
    if (state.mode === 'verify') {
      const response = await apiFetch('/api/auth/verify', {
        method: 'POST',
        body: JSON.stringify({
          ...state.pendingContact,
          code: document.getElementById('verificationCode').value.trim(),
        }),
      });
      setAuthMode(true);
      document.getElementById('verificationCode').value = '';
      showAuthStatus(response.message);
      return;
    }

    const contact = contactPayload(identifier);
    const payload = state.mode === 'register'
      ? { ...contact, password, full_name: fullName }
      : { ...contact, password };
    const endpoint = state.mode === 'register' ? '/api/auth/register' : '/api/auth/login';
    const response = await apiFetch(endpoint, {
      method: 'POST',
      body: JSON.stringify(payload),
    });

    if (state.mode === 'login') {
      state.token = response.access_token;
      updateProfile(response.user);
      await updateAuthVisibility();
      return;
    }

    state.pendingContact = contact;
    setAuthStep('verify');
    showAuthStatus(response.message);
  } catch (error) {
    showAuthStatus(error.message, true);
  }
}

async function handleResendCode() {
  const contact = state.pendingContact || contactPayload(document.getElementById('loginEmail').value);
  showAuthStatus('');
  try {
    const response = await apiFetch('/api/auth/verify/resend', {
      method: 'POST',
      body: JSON.stringify(contact),
    });
    state.pendingContact = contact;
    setAuthStep('verify');
    showAuthStatus(response.message);
  } catch (error) {
    showAuthStatus(error.message, true);
  }
}

async function handleTransactionSubmit(event) {
  event.preventDefault();
  const accountValue = document.getElementById('txAccount').value;
  const payload = {
    type: document.getElementById('txType').value,
    category: document.getElementById('txCategory').value,
    amount: Number(document.getElementById('txAmount').value),
    description: document.getElementById('txDescription').value,
    notes: '',
    account_id: accountValue ? Number(accountValue) : null,
    recurring_rule: document.getElementById('txRecurring').value,
    recurring_frequency_details: document.getElementById('txCustomFrequency').value.trim() || null,
  };
  await apiFetch('/api/transactions', { method: 'POST', body: JSON.stringify(payload) });
  event.target.reset();
  updateCustomFrequencyVisibility();
  await loadDashboard();
}

async function handleBudgetSubmit(event) {
  event.preventDefault();
  const payload = {
    category: document.getElementById('budgetCategory').value,
    limit_amount: Number(document.getElementById('budgetLimit').value),
    period_type: document.getElementById('budgetPeriod').value,
    reminder_days: Array.from(document.querySelectorAll('[name="budgetReminder"]:checked'))
      .map((input) => Number(input.value)),
    warning_threshold: 80,
  };
  if (payload.reminder_days.length === 0) {
    alert('Choose at least one reminder date.');
    return;
  }
  await apiFetch('/api/budgets', { method: 'POST', body: JSON.stringify(payload) });
  event.target.reset();
  await loadDashboard();
}

async function handleGoalSubmit(event) {
  event.preventDefault();
  const payload = {
    name: document.getElementById('goalName').value,
    target_amount: Number(document.getElementById('goalTarget').value),
    current_amount: Number(document.getElementById('goalCurrent').value),
  };
  await apiFetch('/api/goals', { method: 'POST', body: JSON.stringify(payload) });
  event.target.reset();
  await loadDashboard();
}

async function handleDebtSubmit(event) {
  event.preventDefault();
  await apiFetch('/api/debt', {
    method: 'POST',
    body: JSON.stringify({
      name: document.getElementById('debtName').value,
      debt_type: document.getElementById('debtType').value,
      original_principal: Number(document.getElementById('debtOriginal').value),
      outstanding_principal: Number(document.getElementById('debtOutstanding').value),
      interest_rate: Number(document.getElementById('debtInterest').value),
      interest_method: 'unknown',
      repayment_frequency: 'monthly',
      minimum_repayment: Number(document.getElementById('debtMinimum').value),
    }),
  });
  event.target.reset();
  await loadDebts();
}

async function handleAccountSubmit(event) {
  event.preventDefault();
  await apiFetch('/api/accounts', {
    method: 'POST',
    body: JSON.stringify({
      name: document.getElementById('newAccountName').value,
      type: document.getElementById('accountType').value,
      opening_balance: Number(document.getElementById('accountOpeningBalance').value),
    }),
  });
  event.target.reset();
  await loadDashboard();
}

async function handleTransferSubmit(event) {
  event.preventDefault();
  await apiFetch('/api/transfers', {
    method: 'POST',
    body: JSON.stringify({
      from_account_id: Number(document.getElementById('transferFrom').value),
      to_account_id: Number(document.getElementById('transferTo').value),
      amount: Number(document.getElementById('transferAmount').value),
      description: document.getElementById('transferDescription').value,
    }),
  });
  event.target.reset();
  await loadDashboard();
}

async function handleBillSubmit(event) {
  event.preventDefault();
  const accountValue = document.getElementById('billAccount').value;
  await apiFetch('/api/bills', {
    method: 'POST',
    body: JSON.stringify({
      name: document.getElementById('billName').value,
      amount: Number(document.getElementById('billAmount').value),
      due_date: new Date(document.getElementById('billDueDate').value).toISOString(),
      category: document.getElementById('billCategory').value,
      recurrence: document.getElementById('billRecurrence').value,
      account_id: accountValue ? Number(accountValue) : null,
    }),
  });
  event.target.reset();
  await loadDashboard();
}

async function loadDebts() {
  const debts = await apiFetch('/api/debt');
  const list = document.getElementById('debtList');
  list.innerHTML = debts.length ? debts.map((debt) => `
    <div class="list-item">
      <div>
        <strong>${escapeHtml(debt.name)}</strong>
        <div>${debt.debt_type.replace('_', ' ')}</div>
      </div>
      <div>
        <strong>KSh ${Number(debt.outstanding_principal).toLocaleString()}</strong>
        <div>Remaining</div>
      </div>
    </div>
  `).join('') : '<p class="form-hint">No active debts recorded.</p>';
}

async function handleChatSubmit(event) {
  event.preventDefault();
  const input = document.getElementById('chatInput');
  const message = input.value.trim();
  if (!message) return;

  const chatMessages = document.getElementById('chatMessages');
  const userMessage = document.createElement('div');
  userMessage.className = 'chat-bubble user';
  userMessage.textContent = message;
  chatMessages.appendChild(userMessage);
  input.value = '';
  const pending = document.createElement('div');
  pending.className = 'chat-bubble assistant-pending';
  pending.setAttribute('role', 'status');
  pending.textContent = 'Reviewing your records…';
  chatMessages.appendChild(pending);
  chatMessages.scrollTop = chatMessages.scrollHeight;

  try {
    const response = await apiFetch('/api/ai/chat', { method: 'POST', body: JSON.stringify({ message }) });
    pending.textContent = response.reply;
    pending.classList.remove('assistant-pending');
  } catch (error) {
    pending.textContent = error.message;
    pending.classList.add('assistant-error');
  }
  chatMessages.scrollTop = chatMessages.scrollHeight;
}

function signOut() {
  fetch('/api/auth/logout', { method: 'POST', credentials: 'same-origin' }).catch(() => {});
  state.token = '';
  updateProfile(null);
  authSection.style.display = 'block';
  setAuthMode(false);
  setView('dashboard');
}

function attachEvents() {
  authForm.addEventListener('submit', handleAuthSubmit);
  loginToggle.addEventListener('click', () => {
    if (state.mode !== 'verify') {
      setAuthMode(state.mode !== 'login');
      showAuthStatus('');
    }
  });
  resendCodeButton.addEventListener('click', handleResendCode);
  logoutButton.addEventListener('click', signOut);
  document.getElementById('mobileLogoutButton').addEventListener('click', signOut);

  const menuToggle = document.querySelector('.mobile-nav-toggle');
  const primaryNav = document.getElementById('primaryNavigation');
  if (menuToggle && primaryNav) {
    menuToggle.addEventListener('click', () => {
      const isOpen = primaryNav.classList.toggle('open');
      menuToggle.setAttribute('aria-expanded', String(isOpen));
    });
  }

  document.querySelectorAll('[data-theme-toggle]').forEach((button) => {
    button.addEventListener('click', () => {
      const nextTheme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      setTheme(nextTheme);
    });
  });

  const brandLink = document.querySelector('.brand');
  brandLink.addEventListener('click', (event) => {
    event.preventDefault();
    setView('dashboard');
    primaryNav.classList.remove('open');
    menuToggle.setAttribute('aria-expanded', 'false');
  });

  navLinks.forEach((button) => {
    button.addEventListener('click', () => {
      setView(button.dataset.view);
      if (button.dataset.view === 'notifications') loadNotifications();
      if (button.dataset.view === 'receipts') loadReceipts();
      if (button.dataset.view === 'settings') loadNotificationPreferences();
      if (button.dataset.view === 'insights') loadAIAnalysis();
      if (button.dataset.view === 'debts') loadDebts();
      primaryNav.classList.remove('open');
      menuToggle.setAttribute('aria-expanded', 'false');
    });
  });

  document.getElementById('summaryCards').addEventListener('click', (event) => {
    const button = event.target.closest('[data-dashboard-view]');
    if (button) setView(button.dataset.dashboardView);
  });

  document.getElementById('transactionForm').addEventListener('submit', handleTransactionSubmit);
  document.getElementById('txRecurring').addEventListener('change', updateCustomFrequencyVisibility);
  document.getElementById('budgetForm').addEventListener('submit', handleBudgetSubmit);
  document.getElementById('goalForm').addEventListener('submit', handleGoalSubmit);
  document.getElementById('debtForm').addEventListener('submit', handleDebtSubmit);
  document.getElementById('accountForm').addEventListener('submit', handleAccountSubmit);
  document.querySelectorAll('.report-download').forEach((button) => {
    button.addEventListener('click', () => {
      downloadReport(button.dataset.format).catch((error) => {
        document.getElementById('reportDownloadStatus').textContent = error.message;
      });
    });
  });
  document.getElementById('transferForm').addEventListener('submit', handleTransferSubmit);
  document.getElementById('billForm').addEventListener('submit', handleBillSubmit);
  document.getElementById('receiptForm').addEventListener('submit', (event) => {
    uploadReceipt(event).catch((error) => {
      document.getElementById('receiptExtraction').innerHTML =
        `<div class="empty-inline notification-error">${escapeHtml(error.message)}</div>`;
    });
  });
  document.getElementById('notificationPreferenceForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    const form = new FormData(event.target);
    await apiFetch('/api/settings/notifications', {
      method: 'PUT',
      body: JSON.stringify({
        upcoming_bills: form.has('upcoming_bills'),
        budget_thresholds: form.has('budget_thresholds'),
        savings_milestones: form.has('savings_milestones'),
        ai_recommendations: form.has('ai_recommendations'),
      }),
    });
  });
  document.getElementById('chatForm').addEventListener('submit', handleChatSubmit);
  document.getElementById('goalRows').addEventListener('click', (event) => {
    const button = event.target.closest('[data-goal-open]');
    if (!button) return;
    event.preventDefault();
    setView('goals');
    const goal = document.getElementById(`goal-${button.dataset.goalOpen}`);
    if (goal) {
      goal.open = true;
      goal.scrollIntoView({ behavior: 'smooth', block: 'center' });
      goal.querySelector('summary').focus();
    }
  });
  document.getElementById('budgetList').addEventListener('submit', async (event) => {
    const settingsForm = event.target.closest('.budget-settings-form');
    if (settingsForm) {
      event.preventDefault();
      const formData = new FormData(settingsForm);
      const reminderDays = formData.getAll('reminder_days').map(Number);
      if (reminderDays.length === 0) {
        alert('Choose at least one reminder date.');
        return;
      }
      await apiFetch(`/api/budgets/${settingsForm.dataset.id}`, {
        method: 'PATCH',
        body: JSON.stringify({
          limit_amount: Number(formData.get('limit_amount')),
          period_type: formData.get('period_type'),
          reminder_days: reminderDays,
        }),
      });
      await loadDashboard();
      return;
    }
    const form = event.target.closest('.record-spending-form');
    if (!form) return;
    event.preventDefault();
    const amount = Number(new FormData(form).get('amount'));
    await apiFetch('/api/transactions', {
      method: 'POST',
      body: JSON.stringify({
        type: 'expense',
        category: form.dataset.category,
        amount,
        description: 'Budget spending',
      }),
    });
    await loadDashboard();
  });
  document.getElementById('goalList').addEventListener('submit', async (event) => {
    const contributionForm = event.target.closest('.goal-contribution-form');
    if (contributionForm) {
      event.preventDefault();
      const amount = Number(new FormData(contributionForm).get('amount'));
      await apiFetch(`/api/goals/${contributionForm.dataset.id}/contributions`, {
        method: 'POST',
        body: JSON.stringify({ amount }),
      });
      await loadDashboard();
      const goal = document.getElementById(`goal-${contributionForm.dataset.id}`);
      if (goal) goal.open = true;
      return;
    }
    const form = event.target.closest('.goal-progress-form');
    if (!form) return;
    event.preventDefault();
    const currentAmount = Number(new FormData(form).get('current_amount'));
    await apiFetch(`/api/goals/${form.dataset.id}`, {
      method: 'PATCH',
      body: JSON.stringify({ current_amount: currentAmount }),
    });
    await loadDashboard();
    const goal = document.getElementById(`goal-${form.dataset.id}`);
    if (goal) goal.open = true;
  });
  document.getElementById('billList').addEventListener('click', async (event) => {
    const paidButton = event.target.closest('.mark-bill-paid');
    if (paidButton) {
      await apiFetch(`/api/bills/${paidButton.dataset.id}/mark-paid`, { method: 'PATCH' });
      await loadDashboard();
      return;
    }
    const payButton = event.target.closest('.pay-bill');
    if (payButton) {
      if (!window.confirm('Initiate the payment now? This is an explicit Pay Now action.')) return;
      const provider = window.prompt('Payment provider (mpesa or card):', 'mpesa');
      if (!provider || !['mpesa', 'card'].includes(provider.toLowerCase())) return;
      const initiated = await apiFetch(`/api/bills/${payButton.dataset.id}/pay`, {
        method: 'POST',
        body: JSON.stringify({ provider: provider.toLowerCase() }),
      });
      alert(`${initiated.message}\nPayment status: ${initiated.status}`);
      await loadDashboard();
    }
  });
  document.getElementById('receiptList').addEventListener('click', async (event) => {
    const button = event.target.closest('.approve-receipt');
    if (!button) return;
    const merchant = window.prompt('Merchant name:', '') || '';
    const amount = window.prompt('Verified total amount (KSh):', '0');
    if (!amount || Number(amount) <= 0) return;
    await apiFetch(`/api/receipts/${button.dataset.id}/approve`, {
      method: 'POST',
      body: JSON.stringify({
        merchant_name: merchant,
        total_amount: Number(amount),
        tax_amount: 0,
        category: 'Shopping',
        account_id: null,
        description: merchant ? `Receipt purchase at ${merchant}` : 'Approved receipt expense',
      }),
    });
    await loadDashboard();
  });
  document.getElementById('transactionList').addEventListener('click', async (event) => {
    const button = event.target.closest('.delete-transaction');
    if (!button) return;
    const txId = Number(button.dataset.id);
    if (!txId) return;
    await apiFetch(`/api/transactions/${txId}`, { method: 'DELETE' });
    await loadDashboard();
  });
}

setTheme(localStorage.getItem('mani_theme') || 'light');
setAuthMode(false);
updateCustomFrequencyVisibility();
attachEvents();
updateAuthVisibility();
