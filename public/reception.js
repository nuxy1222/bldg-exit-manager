const bannerBox = document.getElementById('bannerBox');
const receptionGrid = document.getElementById('receptionGrid');
const messageBox = document.getElementById('messageBox');
const operatorPill = document.getElementById('operatorPill');
const clockPill = document.getElementById('clockPill');
const refreshButton = document.getElementById('refreshButton');
const logoutButton = document.getElementById('logoutButton');

let auth = null;
let loading = false;

function renderReceptionTags(overview) {
  bannerBox.innerHTML = overview.allRed
    ? `
      <div class="banner banner-danger reception-all-red-banner">
        <strong>全団体退室済</strong>
        <p>ALSOK警備を確認してください。</p>
      </div>
    `
    : '';

  receptionGrid.innerHTML = overview.organizations
    .map((org) => {
      const nextLabel = org.current_status === 'white' ? '不在にする' : '在室にする';
      const statusText = org.current_status === 'white' ? '在室' : '不在';

      return `
        <button class="tag-card ${AppCommon.escapeHtml(org.current_status)}" data-org-id="${org.id}" type="button">
          <span class="tag-card-inner">
            <span class="tag-card-surface">
              <span class="tag-card-name-wrap">
                <span class="tag-card-name">${AppCommon.escapeHtml(org.name)}</span>
                <span class="tag-card-status">【${AppCommon.escapeHtml(statusText)}】</span>
              </span>
            </span>
            <span class="tag-card-meta">
              <span>${AppCommon.escapeHtml(AppCommon.formatDateTime(org.updated_at))}</span>
              <span>${AppCommon.escapeHtml(org.updated_by)}</span>
            </span>
            <span class="tag-card-action">${AppCommon.escapeHtml(nextLabel)}</span>
          </span>
        </button>
      `;
    })
    .join('');

  for (const button of receptionGrid.querySelectorAll('[data-org-id]')) {
    button.addEventListener('click', async () => {
      if (loading) return;
      const orgId = button.getAttribute('data-org-id');
      await toggleOrganization(orgId, button);
    });
  }
}

async function loadStatuses() {
  const overview = await AppCommon.apiFetch('/api/statuses', { method: 'GET' });
  renderReceptionTags(overview);
}

async function toggleOrganization(orgId, button) {
  loading = true;
  messageBox.innerHTML = '';
  if (button) button.disabled = true;

  try {
    const overview = await AppCommon.apiFetch(`/api/organizations/${orgId}/toggle`, {
      method: 'POST',
      body: JSON.stringify({}),
    });
    renderReceptionTags(overview);
    AppCommon.showToast('札を更新しました。');
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  } finally {
    loading = false;
    if (button) button.disabled = false;
  }
}

refreshButton.addEventListener('click', async () => {
  try {
    await loadStatuses();
    AppCommon.showToast('最新状態を読み込みました。');
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  }
});

logoutButton.addEventListener('click', () => {
  AppCommon.logout();
});

function tickClock() {
  clockPill.textContent = `現在時刻: ${AppCommon.formatDateTime(new Date().toISOString())}`;
}

(async () => {
  try {
    auth = await AppCommon.loadAuth({ allowRoles: ['admin', 'tablet'] });
    if (!auth) return;
    operatorPill.textContent = `操作名: ${auth.displayName}`;
    tickClock();
    window.setInterval(tickClock, 1000);
    await loadStatuses();
    window.setInterval(() => {
      loadStatuses().catch(() => {
        // ignore intermittent refresh errors
      });
    }, 15000);
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  }
})();
