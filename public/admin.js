const bannerBox = document.getElementById('bannerBox');
const summaryStats = document.getElementById('summaryStats');
const adminGrid = document.getElementById('adminGrid');
const logsBody = document.getElementById('logsBody');
const messageBox = document.getElementById('messageBox');
const adminPill = document.getElementById('adminPill');
const refreshButton = document.getElementById('refreshButton');
const logoutButton = document.getElementById('logoutButton');
const testNotificationButton = document.getElementById('testNotificationButton');

let auth = null;
let overviewCache = null;

function renderStats(overview) {
  summaryStats.innerHTML = `
    <div class="stat-box">
      <span class="label">総団体数</span>
      <span class="value">${overview.totals.total}</span>
    </div>
    <div class="stat-box">
      <span class="label">白札</span>
      <span class="value">${overview.totals.white}</span>
    </div>
    <div class="stat-box">
      <span class="label">赤札</span>
      <span class="value">${overview.totals.red}</span>
    </div>
    <div class="stat-box">
      <span class="label">全赤達成時刻</span>
      <span class="value" style="font-size:1.1rem;line-height:1.4;">${AppCommon.escapeHtml(AppCommon.formatDateTime(overview.allRedAt))}</span>
    </div>
  `;
}

function renderAdminGrid(overview) {
  overviewCache = overview;
  bannerBox.innerHTML = AppCommon.renderOverviewBanner(overview);
  renderStats(overview);

  adminGrid.innerHTML = overview.organizations
    .map((org) => {
      const whiteDisabled = org.current_status === 'white' ? 'disabled' : '';
      const redDisabled = org.current_status === 'red' ? 'disabled' : '';
      return `
        <article class="status-card ${AppCommon.escapeHtml(org.current_status)}">
          <div class="status-card-header">
            <h3 class="status-card-title">${AppCommon.escapeHtml(org.name)}</h3>
            <span class="status-chip">${AppCommon.escapeHtml(org.current_status === 'red' ? '赤' : '白')}</span>
          </div>
          <div class="status-card-body">
            <div class="status-meta">
              <div>現在状態: ${AppCommon.escapeHtml(AppCommon.statusLabel(org.current_status))}</div>
              <div>最終更新: ${AppCommon.escapeHtml(AppCommon.formatDateTime(org.updated_at))}</div>
              <div>最終操作者: ${AppCommon.escapeHtml(org.updated_by)} (${AppCommon.escapeHtml(org.updated_by_type)})</div>
            </div>
            <div class="field">
              <label for="note-${org.id}">メモ（任意）</label>
              <input id="note-${org.id}" type="text" placeholder="外から修正した理由など" maxlength="120" />
            </div>
            <div class="status-actions">
              <button class="neutral-btn" type="button" data-action="white" data-org-id="${org.id}" ${whiteDisabled}>白にする</button>
              <button class="danger-btn" type="button" data-action="red" data-org-id="${org.id}" ${redDisabled}>赤にする</button>
              <button class="secondary-btn" type="button" data-action="toggle" data-org-id="${org.id}">反転</button>
            </div>
          </div>
        </article>
      `;
    })
    .join('');

  for (const button of adminGrid.querySelectorAll('[data-org-id]')) {
    button.addEventListener('click', async () => {
      const orgId = button.getAttribute('data-org-id');
      const action = button.getAttribute('data-action');
      const note = document.getElementById(`note-${orgId}`)?.value || '';
      await updateOrganization(orgId, action, note, button);
    });
  }
}

function renderLogs(items) {
  if (items.length === 0) {
    logsBody.innerHTML = '<tr><td colspan="5">まだ変更履歴はありません。</td></tr>';
    return;
  }

  logsBody.innerHTML = items
    .map((item) => {
      const changeText = `${item.before_status === 'white' ? '白' : '赤'} → ${item.after_status === 'white' ? '白' : '赤'}`;
      return `
        <tr>
          <td>${AppCommon.escapeHtml(AppCommon.formatDateTime(item.changed_at))}</td>
          <td>${AppCommon.escapeHtml(item.org_name)}</td>
          <td>${AppCommon.escapeHtml(changeText)}</td>
          <td>${AppCommon.escapeHtml(item.changed_by)} (${AppCommon.escapeHtml(item.changed_by_type)})</td>
          <td>${AppCommon.escapeHtml(item.note || '—')}</td>
        </tr>
      `;
    })
    .join('');
}

async function loadOverview() {
  const overview = await AppCommon.apiFetch('/api/statuses', { method: 'GET' });
  renderAdminGrid(overview);
}

async function loadLogs() {
  const result = await AppCommon.apiFetch('/api/logs?limit=200', { method: 'GET' });
  renderLogs(result.items || []);
}

async function refreshAll() {
  await Promise.all([loadOverview(), loadLogs()]);
}

async function updateOrganization(orgId, action, note, button) {
  messageBox.innerHTML = '';
  button.disabled = true;

  try {
    let overview;
    if (action === 'toggle') {
      overview = await AppCommon.apiFetch(`/api/organizations/${orgId}/toggle`, {
        method: 'POST',
        body: JSON.stringify({ note }),
      });
    } else {
      overview = await AppCommon.apiFetch(`/api/organizations/${orgId}/set`, {
        method: 'POST',
        body: JSON.stringify({ status: action, note }),
      });
    }

    renderAdminGrid(overview);
    await loadLogs();
    AppCommon.showToast('状態を更新しました。');
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  } finally {
    button.disabled = false;
  }
}

refreshButton.addEventListener('click', async () => {
  try {
    await refreshAll();
    AppCommon.showToast('最新状態を読み込みました。');
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  }
});

logoutButton.addEventListener('click', () => {
  AppCommon.logout();
});

testNotificationButton.addEventListener('click', async () => {
  messageBox.innerHTML = '';
  testNotificationButton.disabled = true;
  try {
    const result = await AppCommon.apiFetch('/api/admin/notifications/test', {
      method: 'POST',
      body: JSON.stringify({}),
    });

    const statusText = result.status === 'sent'
      ? '通知を送信しました。'
      : result.status === 'no_channel'
        ? '通知先が未設定のため、送信は行われませんでした。'
        : '送信結果を確認してください。';

    messageBox.innerHTML = `<div class="success-box">${AppCommon.escapeHtml(statusText)}</div>`;
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  } finally {
    testNotificationButton.disabled = false;
  }
});

(async () => {
  try {
    auth = await AppCommon.loadAuth({ allowRoles: ['admin'] });
    if (!auth) return;
    adminPill.textContent = `管理者: ${auth.displayName}`;
    await refreshAll();
    window.setInterval(() => {
      refreshAll().catch(() => {
        // ignore intermittent refresh errors
      });
    }, 15000);
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  }
})();
