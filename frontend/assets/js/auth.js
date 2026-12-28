const SUPABASE_URL = 'https://yxvicpcbmmwymublvbpf.supabase.co';
const SUPABASE_PUBLISHABLE_KEY = 'sb_publishable_b81OOnuCugVgSPNGOEseXw_I_Q3paCL';

window.supabaseClient = window.supabase.createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY);
window.currentUser = null;
window.currentSession = null;

window.getAuthToken = () => window.currentSession?.access_token || '';
window.getAuthHeaders = (extra = {}) => {
  const token = window.getAuthToken();
  return token ? { ...extra, Authorization: `Bearer ${token}` } : { ...extra };
};

const authScreen = document.getElementById('auth-screen');
const appShell = document.getElementById('app-shell');
const authForm = document.getElementById('auth-form');
const authNameGroup = document.getElementById('auth-name-group');
const authName = document.getElementById('auth-name');
const authEmail = document.getElementById('auth-email');
const authPassword = document.getElementById('auth-password');
const authEye = document.getElementById('auth-eye');
const authSubmit = document.getElementById('auth-submit');
const authSubmitLabel = document.getElementById('auth-submit-label');
const authToggle = document.getElementById('auth-toggle');
const tabLogin = document.getElementById('tab-login');
const tabSignup = document.getElementById('tab-signup');
const authHeading = document.getElementById('auth-heading');
const authSubtitle = document.getElementById('auth-subtitle');
const authError = document.getElementById('auth-error');
const authInfo = document.getElementById('auth-info');

let isSignUpMode = false;

function showAuthMessage(el, msg) {
  el.textContent = msg || '';
  el.hidden = !msg;
}

function setAuthMode(signup) {
  isSignUpMode = signup;
  showAuthMessage(authError, '');
  showAuthMessage(authInfo, '');
  authNameGroup.style.display = isSignUpMode ? 'grid' : 'none';
  authPassword.setAttribute('autocomplete', isSignUpMode ? 'new-password' : 'current-password');
  authHeading.textContent = isSignUpMode ? 'Create your account' : 'Welcome back';
  authSubtitle.textContent = isSignUpMode
    ? 'Start organizing your notes, quizzes, and study plan.'
    : 'Sign in to continue to your study workspace.';
  authSubmitLabel.textContent = isSignUpMode ? 'Create Account' : 'Log In';
  tabLogin.classList.toggle('active', !isSignUpMode);
  tabLogin.setAttribute('aria-selected', String(!isSignUpMode));
  tabSignup.classList.toggle('active', isSignUpMode);
  tabSignup.setAttribute('aria-selected', String(isSignUpMode));
  authToggle.innerHTML = isSignUpMode
    ? 'Already have an account? <b>Log in</b>'
    : "Don't have an account? <b>Create one</b>";
}

authToggle.addEventListener('click', () => setAuthMode(!isSignUpMode));
tabLogin.addEventListener('click', () => setAuthMode(false));
tabSignup.addEventListener('click', () => setAuthMode(true));

authEye?.addEventListener('click', () => {
  const show = authPassword.type === 'password';
  authPassword.type = show ? 'text' : 'password';
  authEye.textContent = show ? 'Hide' : 'Show';
  authEye.setAttribute('aria-label', show ? 'Hide password' : 'Show password');
});

authForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  showAuthMessage(authError, '');
  showAuthMessage(authInfo, '');
  authSubmit.disabled = true;
  const prevLabel = authSubmitLabel.textContent;
  authSubmitLabel.textContent = isSignUpMode ? 'Creating account…' : 'Signing in…';

  const email = authEmail.value.trim();
  const password = authPassword.value;

  try {
    if (isSignUpMode) {
      const fullName = authName.value.trim();
      const { data, error } = await window.supabaseClient.auth.signUp({
        email,
        password,
        options: { data: { name: fullName || email.split('@')[0] } },
      });

      if (error) {
        showAuthMessage(authError, error.message);
      } else if (data.user && data.session) {
        await window.supabaseClient.from('users').upsert({
          id: data.user.id,
          email,
          name: fullName || email.split('@')[0],
        });
      } else if (data.user && !data.session) {
        showAuthMessage(authInfo, 'Account created! Please check your email to confirm your account, then log in.');
      }
    } else {
      const { error } = await window.supabaseClient.auth.signInWithPassword({ email, password });
      if (error) showAuthMessage(authError, error.message);
    }
  } catch (err) {
    showAuthMessage(authError, err?.message || 'Unable to connect to authentication service.');
  } finally {
    authSubmit.disabled = false;
    authSubmitLabel.textContent = prevLabel;
  }
});

document.getElementById('logout-btn').addEventListener('click', async () => {
  await window.supabaseClient.auth.signOut();
});

window.supabaseClient.auth.onAuthStateChange((_event, session) => {
  if (session && session.user) {
    window.currentSession = session;
    window.currentUser = session.user;
    authScreen.style.display = 'none';
    appShell.style.display = '';

    const displayName = session.user.user_metadata?.name || session.user.email.split('@')[0];
    document.getElementById('title').textContent = `Good to see you, ${displayName}`;
    document.getElementById('user-avatar').textContent = displayName.slice(0, 2).toUpperCase();

    window.dispatchEvent(new CustomEvent('user-logged-in', { detail: session.user }));
  } else {
    window.currentSession = null;
    window.currentUser = null;
    authScreen.style.display = 'flex';
    appShell.style.display = 'none';
    window.dispatchEvent(new CustomEvent('user-logged-out'));
  }
});
