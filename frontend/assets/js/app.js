const $ = s => document.querySelector(s), $$ = s => document.querySelectorAll(s);
const api = async (u, o = {}) => {
  const headers = window.getAuthHeaders ? window.getAuthHeaders(o.headers || {}) : (o.headers || {});
  let r;
  try {
    r = await fetch(u, { ...o, headers });
  } catch {
    throw Error('Could not reach Smart Study. Check your connection and try again.');
  }
  const raw = await r.text();
  let d = null;
  if (raw) {
    try {
      d = JSON.parse(raw);
    } catch {
      d = null;
    }
  }
  if (!r.ok) {
    throw Error((typeof d?.detail === 'string' && d.detail) || (r.status === 502 || r.status === 503 || r.status === 504 ? 'The server is busy or took too long to respond. Please try again.' : `Request failed (${r.status}).`));
  }
  if (!d) {
    throw Error('The server returned an incomplete response. Please try again.');
  }
  return d;
};
const formatDate = value => {
  if (!value) return '';
  const normalized = String(value).includes('T') || String(value).endsWith('Z') ? value : value + 'Z';
  const parsed = new Date(normalized);
  return Number.isNaN(parsed.getTime()) ? String(value) : parsed.toLocaleDateString();
};
const fileUrl = id => {
  const token = window.getAuthToken ? window.getAuthToken() : '';
  return `/api/documents/${id}/file` + (token ? `?token=${encodeURIComponent(token)}` : '');
};
const esc = s => String(s).replace(/[&<>'"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#39;', '"': '&quot;' }[c]));
const docLabel = d => d.file_type === 'image' ? 'Image' : `${d.pages} ${d.pages === 1 ? 'page' : 'pages'}`;

function toast(s) {
  const e = $('#toast');
  e.textContent = s;
  e.style.display = 'block';
  setTimeout(() => e.style.display = 'none', 2800);
}

function page(id) {
  $$('.page').forEach(x => x.classList.toggle('active', x.id === id));
  $$('.nav').forEach(x => x.classList.toggle('active', x.dataset.page === id));
  $('#title').textContent = ({ dashboard: 'Good to see you', library: 'My Library', tutor: 'AI Tutor', quiz: 'Quiz Center', timer: 'Focus Timer', flashcards: 'Flashcards', planner: 'Study Planner', settings: 'Settings' })[id];
  if (id === 'library') docs();
  if (id === 'planner') tasks();
}
$$('.nav').forEach(b => b.onclick = () => page(b.dataset.page));
$$('.jump').forEach(b => b.onclick = () => page(b.dataset.target));

async function dashboard() {
  const d = await api('/api/dashboard');
  $('#stats').innerHTML = [['Study documents', d.documents, '▣'], ['Quizzes completed', d.quizzes, '✓'], ['Flashcards', d.flashcards, '▤'], ['Open tasks', d.tasks, '□']]
    .map(x => `<div class="stat"><span>${x[2]} &nbsp;${x[0]}</span><b>${x[1]}</b></div>`).join('');
  $('#recent-docs').innerHTML = d.recent_documents.length
    ? d.recent_documents.map(x => `<div class="list-item"><b>${esc(x.title)}</b><span>${docLabel(x)}</span></div>`).join('')
    : 'Your library is waiting for its first document.';
  $('#next-tasks').innerHTML = d.tasks_list.length
    ? d.tasks_list.map(x => `<div class="list-item"><b>${esc(x.title)}</b><span>${x.due_date || 'No due date'}</span></div>`).join('')
    : 'No upcoming tasks. Add one in Study Planner.';
}

async function docs() {
  const data = await api('/api/documents?q=' + encodeURIComponent($('#search').value)), h = $('#documents');
  h.innerHTML = data.length
    ? data.map(d => {
      const thumb = d.file_type === 'image'
        ? `<img class="doc-thumb" src="${fileUrl(d.id)}" alt="${esc(d.title)}" loading="lazy">`
        : '<div class="icon">▣</div>';
      return `<article class="doc">${thumb}<h3>${esc(d.title)}</h3><small class="muted">${docLabel(d)} · ${formatDate(d.created_at)}</small><div class="doc-actions"><button class="link read" data-id="${d.id}">Read</button><button class="link danger del" data-id="${d.id}">Delete</button></div></article>`;
    }).join('')
    : '<div class="empty">Upload a PDF, JPG, or PNG to start building your study library.</div>';
  $$('.read').forEach(b => b.onclick = () => read(b.dataset.id));
  $$('.del').forEach(b => b.onclick = async () => {
    if (confirm('Delete this document and extracted text?')) {
      await api('/api/documents/' + b.dataset.id, { method: 'DELETE' });
      toast('Document deleted');
      refresh();
    }
  });
}

async function read(id) {
  const d = await api('/api/documents/' + id);
  const isImage = d.file_type === 'image';
  const imageMarkup = isImage
    ? `<img class="doc-reader-img" src="${fileUrl(d.id)}" alt="${esc(d.title)}">`
    : '';
  const bodyText = d.text_content
    ? esc(d.text_content)
    : (isImage
      ? 'Image uploaded. Select this image in AI Tutor or Quiz Center to analyze it with AI.'
      : 'No selectable text was found.');
  $('#documents').innerHTML = `<article class="doc" style="grid-column:1/-1"><button class="link" type="button" id="back-to-library">← Back to library</button><h2 style="margin:16px 0">${esc(d.title)}</h2>${imageMarkup}<p class="muted">${isImage ? 'Image · Extracted text & study notes' : `${docLabel(d)} · Extracted text`}</p><pre style="white-space:pre-wrap;font:14px/1.6 'DM Sans'">${bodyText}</pre></article>`;
  $('#back-to-library').onclick = docs;
}

$('#search').oninput = docs;
$('#pdf-file').onchange = async e => {
  const f = e.target.files[0];
  if (!f) return;
  const ext = (f.name.split('.').pop() || '').toLowerCase();
  if (!['pdf', 'jpg', 'jpeg', 'png'].includes(ext)) {
    toast('Please upload a PDF, JPG, or PNG file.');
    e.target.value = '';
    return;
  }
  $('#upload-status').textContent = ext === 'pdf' ? 'Extracting text…' : 'Analyzing image…';
  try {
    const fd = new FormData();
    fd.append('file', f);
    await api('/api/documents', { method: 'POST', body: fd });
    toast(ext === 'pdf' ? 'Document added' : 'Image added');
    e.target.value = '';
    refresh();
  } catch (x) {
    toast(x.message);
  } finally {
    $('#upload-status').textContent = '';
  }
};

async function context() {
  const d = await api('/api/documents');
  $('#context-doc').innerHTML = '<option value="">General knowledge</option>' + d.map(x => `<option value="${x.id}">${esc(x.title)}</option>`).join('');
}

async function requestTutor(payload) {
  const job = await api('/api/chat/jobs', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  const deadline = Date.now() + 180000;
  while (Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 1500));
    const status = await api('/api/chat/jobs/' + encodeURIComponent(job.job_id));
    if (status.status === 'complete') return status.result;
  }
  throw Error('The tutor is taking too long. Please try again.');
}

let tutorBusy = false;
$('#chat-form').onsubmit = async e => {
  e.preventDefault();
  const i = $('#question'), q = i.value.trim(), c = $('#chat');
  if (!q || tutorBusy) return;
  tutorBusy = true;
  c.insertAdjacentHTML('beforeend', `<div class="message user">${esc(q)}</div><div id="thinking" class="message assistant">Thinking…</div>`);
  i.value = '';
  try {
    const d = await requestTutor({ question: q, document_id: $('#context-doc').value || null });
    $('#thinking').outerHTML = `<div class="message assistant">${esc(d.answer)}${d.sources.length ? '\n\nSources: ' + d.sources.map(s => esc(s.document) + ' p. ' + s.page).join(', ') : ''}</div>`;
  } catch (x) {
    $('#thinking').textContent = x.message;
  } finally {
    tutorBusy = false;
  }
  c.scrollTop = c.scrollHeight;
};

async function tasks() {
  const d = await api('/api/tasks'), h = $('#task-list');
  h.innerHTML = d.length
    ? d.map(t => `<article class="task-card ${t.completed ? 'done' : ''}"><input type="checkbox" ${t.completed ? 'checked' : ''} data-task="${t.id}"><div><b>${esc(t.title)}</b><small>${esc(t.subject || 'General')} · ${esc(t.priority)} priority${t.due_date ? ' · due ' + t.due_date : ''}</small></div></article>`).join('')
    : '<div class="empty">Plan your next study session above.</div>';
  $$('[data-task]').forEach(x => x.onchange = async () => {
    await api('/api/tasks/' + x.dataset.task + '/toggle', { method: 'PATCH' });
    tasks();
    dashboard();
  });
}

$('#task-form').onsubmit = async e => {
  e.preventDefault();
  try {
    await api('/api/tasks', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ title: $('#task-title').value, subject: $('#task-subject').value, due_date: $('#task-date').value, priority: $('#task-priority').value }) });
    e.target.reset();
    toast('Study task added');
    tasks();
    dashboard();
  } catch (x) {
    toast(x.message);
  }
};

$('#theme').onclick = () => {
  document.body.classList.toggle('dark');
  localStorage.theme = document.body.classList.contains('dark') ? 'dark' : 'light';
};
if (localStorage.theme === 'dark') document.body.classList.add('dark');

async function refresh() {
  await Promise.all([dashboard(), docs(), context(), window.fillQuizDocuments ? window.fillQuizDocuments() : Promise.resolve()]);
}

function setAiPill(text, connected) {
  const pill = $('#ai-pill');
  if (!pill) return;
  pill.textContent = text;
  pill.classList.toggle('connected', Boolean(connected));
}

async function init(attempt = 1) {
  try {
    const h = await api('/api/health');
    if (h.ai_configured) {
      setAiPill(`${h.ai_provider || 'AI'} connected`, true);
      $('#ai-status').textContent = `${h.ai_provider || 'AI'} is configured and ready.`;
    } else {
      setAiPill('AI setup needed', false);
      $('#ai-status').textContent = 'AI is currently unavailable. Document help remains available.';
    }
    if (window.currentUser) {
      await refresh();
    }
  } catch (e) {
    if (attempt < 3) {
      setAiPill('Waking up AI…', false);
      setTimeout(() => init(attempt + 1), 3000);
      return;
    }
    setAiPill('AI offline', false);
    toast('Cannot reach Smart Study backend.');
  }
}
window.addEventListener('user-logged-in', () => {
  init();
});
if (window.currentUser) {
  init();
}
window.addEventListener('user-logged-out', () => {
  $('#stats').innerHTML = '';
  $('#recent-docs').innerHTML = 'Your library is waiting for its first document.';
  $('#next-tasks').innerHTML = 'No upcoming tasks. Add one in Study Planner.';
  $('#documents').innerHTML = 'Upload a PDF, JPG, or PNG to start building your study library.';
});

if ('serviceWorker' in navigator) window.addEventListener('load', () => navigator.serviceWorker.register('/service-worker.js').catch(() => {}));
let installPrompt;
window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  installPrompt = event;
  const button = document.querySelector('#install-app');
  if (button) button.hidden = false;
});
document.querySelector('#install-app')?.addEventListener('click', async () => {
  if (!installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null;
  document.querySelector('#install-app').hidden = true;
});
window.addEventListener('appinstalled', () => {
  installPrompt = null;
  const button = document.querySelector('#install-app');
  if (button) button.hidden = true;
});
