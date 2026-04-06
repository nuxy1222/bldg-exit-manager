const form = document.getElementById('loginForm');
const roleSelect = document.getElementById('role');
const displayNameInput = document.getElementById('displayName');
const passwordInput = document.getElementById('password');
const messageBox = document.getElementById('messageBox');
const submitButton = document.getElementById('submitButton');

roleSelect.addEventListener('change', () => {
  if (roleSelect.value === 'admin' && displayNameInput.value === '受付タブレット') {
    displayNameInput.value = '管理者';
  }
  if (roleSelect.value === 'tablet' && displayNameInput.value === '管理者') {
    displayNameInput.value = '受付タブレット';
  }
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  messageBox.innerHTML = '';
  submitButton.disabled = true;

  try {
    const result = await AppCommon.apiFetch('/api/login', {
      method: 'POST',
      body: JSON.stringify({
        role: roleSelect.value,
        displayName: displayNameInput.value,
        password: passwordInput.value,
      }),
    });

    AppCommon.showToast('ログインしました。');
    window.location.href = result.redirectTo;
  } catch (error) {
    messageBox.innerHTML = `<div class="error-box">${AppCommon.escapeHtml(error.message)}</div>`;
  } finally {
    submitButton.disabled = false;
  }
});

(async () => {
  try {
    const me = await AppCommon.apiFetch('/api/me', { method: 'GET' });
    if (me.authenticated && me.auth) {
      window.location.href = me.auth.role === 'admin' ? '/admin' : '/reception';
    }
  } catch {
    // ignore
  }
})();
