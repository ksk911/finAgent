/**
 * Arth - Common JavaScript
 * Shared utilities and authentication logic
 */

const $ = id => document.getElementById(id);

const safeJson = r => {
  if (r.ok) return r.json();
  if (r.status === 401) {
    if (window.location.pathname !== '/') window.location.href = '/';
    return Promise.reject(new Error('Unauthenticated'));
  }
  if (r.status === 403) {
    // Waitlisted user trying to access protected resource — redirect to waitlist
    window.location.href = '/waitlist';
    return Promise.reject(new Error('Waitlisted'));
  }
  return Promise.reject(new Error(`Server error: ${r.status}`));
};

// Formatting utilities
const INR = v => '₹' + Math.abs(v).toLocaleString('en-IN', { maximumFractionDigits: 0 });
const INR_SHORT = v => {
  const s = v < 0 ? '-' : '';
  const abs = Math.abs(v);
  let res = '';
  if (abs >= 10000000) res = (abs / 10000000).toFixed(2).replace(/\.00$/, '') + ' Cr';
  else if (abs >= 100000) res = (abs / 100000).toFixed(2).replace(/\.00$/, '') + ' L';
  else if (abs >= 1000) res = (abs / 1000).toFixed(1).replace(/\.0$/, '') + ' K';
  else res = abs.toFixed(0);
  return s + '₹' + res;
};
const sign = v => v >= 0 ? '+' : '';

// Password visibility toggle
function togglePasswordVisibility(inputId, btn) {
  const input = $(inputId);
  if (!input) return;
  if (input.type === 'password') {
    input.type = 'text';
    btn.textContent = '🙈';
    btn.setAttribute('aria-label', 'Hide password');
  } else {
    input.type = 'password';
    btn.textContent = '👁️';
    btn.setAttribute('aria-label', 'Show password');
  }
}

// Authentication logic
async function handleGoogleCredential(response) {
  try {
    const res = await fetch('/auth/google', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ credential: response.credential })
    });
    const data = await res.json();
    if (data.status === 'ok') {
      if (typeof trackEvent === 'function') trackEvent('sign_in', { method: 'google' });
      if (data.access === 'active') {
        window.location.href = '/app';
      } else if (data.access === 'blocked') {
        window.location.href = '/';
      } else {
        window.location.href = '/waitlist';
      }
    } else {
      console.error('Login failed:', data.error);
    }
  } catch (e) {
    console.error('Auth error:', e);
  }
}

async function logout() {
  try {
    await fetch('/auth/logout', { method: 'POST' });
    window.location.href = '/';
  } catch (e) {
    console.error('Logout failed:', e);
    window.location.href = '/';
  }
}

function showUser(user) {
  const signinBtn = $('signin-btn');
  const userBtn = $('user-btn');
  const userAvatar = $('user-avatar');
  const userName = $('user-name');
  const userEmail = $('user-email');

  if (signinBtn) signinBtn.classList.add('hidden');
  if (userBtn) {
    userBtn.classList.remove('hidden');
    userBtn.classList.add('flex');
  }
  if (userAvatar) userAvatar.src = user.picture || '';
  if (userName) userName.textContent = user.name?.split(' ')[0] || '';
  if (userEmail) userEmail.textContent = user.email || '';
}

function renderSignIn() {
  const signinBtn = $('signin-btn');
  const userBtn = $('user-btn');
  if (signinBtn) signinBtn.classList.remove('hidden');
  if (userBtn) userBtn.classList.add('hidden');
}

// Check session on load
// On post-login pages (/app, /demo), redirects waitlisted users to /waitlist
async function checkSession() {
  try {
    const resp = await fetch('/auth/me');
    if (!resp.ok) {
      if (resp.status === 401 && window.location.pathname !== '/') {
        window.location.href = '/';
      }
      renderSignIn();
      return null;
    }
    const data = await resp.json();
    if (data.status === 'ok') {
      // Gate: if user is on a protected page but still waitlisted, redirect
      const protectedPages = ['/app', '/demo'];
      if (protectedPages.includes(window.location.pathname) && data.access !== 'active') {
        window.location.href = '/waitlist';
        // Throw to stop any further execution in the caller
        throw new Error('Waitlisted');
      }
      showUser(data.user);
      return data.user;
    } else {
      renderSignIn();
    }
  } catch (e) {
    if (e.message === 'Waitlisted') throw e; // re-throw so caller's catch handles it
    renderSignIn();
  }
  return null;
}
