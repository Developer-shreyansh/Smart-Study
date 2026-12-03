const SUPABASE_URL = 'https://zgsjdwpdhjbvsnztkskt.supabase.co';
const SUPABASE_ANON_KEY = 'PASTE_YOUR_ANON_PUBLIC_KEY_HERE';

window.supabaseClient = window.supabase.createClient(SUPABASE_URL, SUPABASE_ANON_KEY);
window.currentUser = null;

const authScreen = document.getElementById('auth-screen');
const appShell = document.getElementById('app-shell');
const authForm = document.getElementById('auth-form');
const authName = document.getElementById('auth-name');
const authEmail = document.getElementById('auth-email');
const authPassword = document.getElementById('auth-password');
const authSubmit = document.getElementById('auth-submit');
const authToggle = document.getElementById('auth-toggle');
const authHeading = document.getElementById('auth-heading');
const authError = document.getElementById('auth-error');

let isSignUpMode = false;

// Switch between Login and Sign Up
authToggle.addEventListener('click', () => {
  isSignUpMode = !isSignUpMode;
  authError.textContent = '';
  authName.style.display = isSignUpMode ? 'block' : 'none';
  authHeading.textContent = isSignUpMode ? 'Create your account' : 'Welcome back';
  authSubmit.textContent = isSignUpMode ? 'Sign Up' : 'Log In';
  authToggle.innerHTML = isSignUpMode
    ? 'Already have an account? <b>Log in</b>'
    : "Don't have an account? <b>Create one</b>";
});

// Handle Login / Sign Up form submit
authForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  authError.textContent = '';
  authSubmit.disabled = true;

  const email = authEmail.value.trim();
  const password = authPassword.value;

  if (isSignUpMode) {
    const fullName = authName.value.trim();
    const { data, error } = await window.supabaseClient.auth.signUp({
      email,
      password,
      options: { data: { name: fullName } }
    });

    if (error) {
      authError.textContent = error.message;
    } else if (data.user) {
      // Save profile row in your public `users` table
      await window.supabaseClient.from('users').upsert({
        id: data.user.id,
        email: email,
        name: fullName || email.split('@')[0]
      });
    }
  } else {
    const { error } = await window.supabaseClient.auth.signInWithPassword({
      email,
      password
    });
    if (error) authError.textContent = error.message;
  }

  authSubmit.disabled = false;
});

// Log out button
document.getElementById('logout-btn').addEventListener('click', async () => {
  await window.supabaseClient.auth.signOut();
});

// Listen for auth state changes (runs automatically on page load & login/logout)
window.supabaseClient.auth.onAuthStateChange((_event, session) => {
  if (session && session.user) {
    window.currentUser = session.user;
    authScreen.style.display = 'none';
    appShell.style.display = ''; // Restores original CSS flex/grid layout of .shell

    // Update header greeting & avatar initials
    const displayName = session.user.user_metadata?.name || session.user.email.split('@')[0];
    document.getElementById('title').textContent = `Good to see you, ${displayName}`;
    document.getElementById('user-avatar').textContent = displayName.slice(0, 2).toUpperCase();

    // Notify app.js that user is ready so it can load their cloud data
    window.dispatchEvent(new CustomEvent('user-logged-in', { detail: session.user }));
  } else {
    window.currentUser = null;
    authScreen.style.display = 'flex';
    appShell.style.display = 'none';
  }
});