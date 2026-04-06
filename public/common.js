const TIMEZONE = 'Asia/Tokyo';

async function apiFetch(path, options = {}) {
  const response = await fetch(path, {
    credentials: 'same-origin',
    headers: {
      'Content-Type': 'application/json',
      ...(options.headers || {}),
    },
    ...options,
  });

  const contentType = response.headers.get('content-type') || '';
  const payload = contentType.includes('application/json') ? await response.json() : await response.text();

  if (!response.ok) {
    const message = typeof payload === 'string' ? payload : payload?.error || '通信に失敗しました。';
    throw new Error(message);
  }

  return payload;
}

function formatDateTime(value) {
  if (!value) {
    return '—';
  }

  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return '—';
  }

  return new Intl.DateTimeFormat('ja-JP', {
    timeZone: TIMEZONE,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(date);
}

function statusLabel(status) {
  return status === 'red' ? '赤（最終退室済）' : '白（在室中）';
}

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function showToast(message) {
  let toast = document.querySelector('.toast');
  if (!toast) {
    toast = document.createElement('div');
    toast.className = 'toast';
    document.body.appendChild(toast);
  }

  toast.textContent = message;
  toast.classList.add('show');
  window.clearTimeout(showToast._timer);
  showToast._timer = window.setTimeout(() => {
    toast.classList.remove('show');
  }, 2200);
}

async function loadAuth({ allowRoles = [] } = {}) {
  const data = await apiFetch('/api/me', { method: 'GET' });
  if (!data.authenticated || !data.auth) {
    window.location.href = '/login';
    return null;
  }

  if (allowRoles.length > 0 && !allowRoles.includes(data.auth.role)) {
    window.location.href = data.auth.role === 'admin' ? '/admin' : '/reception';
    return null;
  }

  return data.auth;
}

async function logout() {
  await apiFetch('/api/logout', { method: 'POST' });
  window.location.href = '/login';
}

function renderOverviewBanner(overview) {
  if (overview.allRed) {
    return `
      <div class="banner banner-danger">
        <strong>全団体退室済です。ALSOK警備を確認してください。</strong>
        <p>最終全赤達成時刻: ${escapeHtml(formatDateTime(overview.allRedAt || overview.generatedAt))}</p>
      </div>
    `;
  }

  return '';
}

window.AppCommon = {
  apiFetch,
  formatDateTime,
  statusLabel,
  escapeHtml,
  showToast,
  loadAuth,
  logout,
  renderOverviewBanner,
};
