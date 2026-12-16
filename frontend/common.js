window.FollowupAPI = (() => {
  let tokenKey = 'followup_admin_token';
  let token = sessionStorage.getItem(tokenKey) || '';
  function useRole(role) { tokenKey = role === 'staff' ? 'followup_staff_token' : 'followup_admin_token'; token = sessionStorage.getItem(tokenKey) || ''; }
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  async function request(path, options = {}) {
    const headers = {...options.headers, Authorization: 'Bearer ' + token};
    if (options.body && !(options.body instanceof FormData) && !(options.body instanceof Blob) && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
    const response = await fetch('/api/v1' + path, {...options, headers});
    if (!response.ok) {
      let detail = `请求失败 (${response.status})`;
      try { const body = await response.json(); detail = typeof body.detail === 'string' ? body.detail : detail; } catch {}
      const error = new Error(detail);
      error.status = response.status;
      throw error;
    }
    const type = response.headers.get('content-type') || '';
    return type.includes('application/json') ? response.json() : response.blob();
  }
  function setToken(value) { token = value; sessionStorage.setItem(tokenKey, value); }
  async function login(role) {
    useRole(role);
    const overlay = document.getElementById('loginOverlay');
    async function check() {
      if (!token) return null;
      try { const user = await request('/me'); if (user.role !== 'admin') throw Error('需要管理员账户'); overlay.style.display='none'; return user; }
      catch { setToken(''); return null; }
    }
    const cached = await check(); if (cached) return cached;
    return new Promise(resolve => {
      document.getElementById('loginForm').onsubmit = async event => {
        event.preventDefault();
        const error = document.getElementById('loginError'); error.textContent = '';
        try {
          const result = await request('/auth/login', {method:'POST', body:JSON.stringify({username:document.getElementById('username').value.trim(), password:document.getElementById('password').value})});
          setToken(result.access_token);
          const user = await check();
          if (!user) throw Error('此账户无权访问');
          resolve(user);
        } catch(e) { error.textContent = e.message; }
      };
    });
  }
  return {request, login, useRole, setToken, esc};
})();

