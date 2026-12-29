// Smart Study — Pomodoro Focus Timer
(() => {
  const RING_CIRCUMFERENCE = 2 * Math.PI * 112;
  const MODES = {
    focus: { label: 'FOCUS SESSION', minutes: 25, cta: 'Start Focus' },
    short: { label: 'SHORT BREAK', minutes: 5, cta: 'Start Break' },
    long: { label: 'LONG BREAK', minutes: 15, cta: 'Start Break' },
  };

  let mode = 'focus';
  let customFocusMins = 25;
  let totalSeconds = 25 * 60;
  let remainingSeconds = totalSeconds;
  let running = false;
  let endTime = null;
  let tickId = null;

  const displayEl = document.getElementById('timer-display');
  const modeLabelEl = document.getElementById('timer-mode-label');
  const progressEl = document.getElementById('timer-progress');
  const startBtn = document.getElementById('timer-start');
  const resetBtn = document.getElementById('timer-reset');
  const skipBtn = document.getElementById('timer-skip');
  const soundEl = document.getElementById('timer-sound');
  const cycleEl = document.getElementById('timer-cycle');
  const sessionsEl = document.getElementById('timer-sessions-today');
  const minutesEl = document.getElementById('timer-minutes-today');
  const streakEl = document.getElementById('timer-streak');
  const goalEl = document.getElementById('timer-goal');
  const modeBtns = document.querySelectorAll('.timer-mode');
  const presetBtns = document.querySelectorAll('.timer-preset');

  if (!displayEl || !progressEl || !startBtn) return;

  const storageKey = () => {
    const uid = window.currentUser?.id || 'guest';
    return `smart_study_pomodoro_${uid}`;
  };

  const todayKey = () => new Date().toISOString().slice(0, 10);

  function loadStats() {
    try {
      const raw = localStorage.getItem(storageKey());
      const data = raw ? JSON.parse(raw) : {};
      const today = todayKey();
      const yesterday = new Date(Date.now() - 86400000).toISOString().slice(0, 10);
      if (data.date !== today) {
        data.sessions = 0;
        data.minutes = 0;
        if (data.lastActiveDate !== yesterday && data.lastActiveDate !== today) {
          data.streak = 0;
        }
        data.date = today;
      }
      return {
        date: data.date || today,
        lastActiveDate: data.lastActiveDate || '',
        sessions: Number(data.sessions || 0),
        minutes: Number(data.minutes || 0),
        streak: Number(data.streak || 0),
        cycle: Number(data.cycle || 0),
      };
    } catch {
      return { date: todayKey(), lastActiveDate: '', sessions: 0, minutes: 0, streak: 0, cycle: 0 };
    }
  }

  function saveStats(stats) {
    try {
      localStorage.setItem(storageKey(), JSON.stringify(stats));
    } catch {}
  }

  function renderStats() {
    const stats = loadStats();
    sessionsEl.textContent = stats.sessions;
    minutesEl.textContent = stats.minutes;
    streakEl.textContent = `${stats.streak} ${stats.streak === 1 ? 'day' : 'days'}`;
    const dots = cycleEl.querySelectorAll('i');
    const filled = stats.cycle % 4;
    dots.forEach((dot, idx) => dot.classList.toggle('done', idx < filled));
  }

  function playChime() {
    if (!soundEl?.checked) return;
    try {
      const ctx = new (window.AudioContext || window.webkitAudioContext)();
      const now = ctx.currentTime;
      [523.25, 659.25, 783.99].forEach((freq, i) => {
        const osc = ctx.createOscillator();
        const gain = ctx.createGain();
        osc.type = 'sine';
        osc.frequency.setValueAtTime(freq, now + i * 0.14);
        gain.gain.setValueAtTime(0.001, now + i * 0.14);
        gain.gain.exponentialRampToValueAtTime(0.14, now + i * 0.14 + 0.04);
        gain.gain.exponentialRampToValueAtTime(0.001, now + i * 0.14 + 0.55);
        osc.connect(gain);
        gain.connect(ctx.destination);
        osc.start(now + i * 0.14);
        osc.stop(now + i * 0.14 + 0.6);
      });
    } catch {}
  }

  function formatTime(secs) {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  }

  function renderTimer() {
    displayEl.textContent = formatTime(remainingSeconds);
    const ratio = totalSeconds > 0 ? remainingSeconds / totalSeconds : 0;
    progressEl.style.strokeDashoffset = String(RING_CIRCUMFERENCE * (1 - ratio));
    modeLabelEl.textContent = MODES[mode].label;
    startBtn.textContent = running ? 'Pause' : MODES[mode].cta;
    if (running) {
      document.title = `${formatTime(remainingSeconds)} · Smart Study`;
    } else {
      document.title = 'Smart Study — Learn with clarity';
    }
  }

  function stopInterval() {
    if (tickId) {
      clearInterval(tickId);
      tickId = null;
    }
    running = false;
    endTime = null;
  }

  function setMode(nextMode) {
    stopInterval();
    mode = nextMode;
    const mins = nextMode === 'focus' ? customFocusMins : MODES[nextMode].minutes;
    totalSeconds = mins * 60;
    remainingSeconds = totalSeconds;
    modeBtns.forEach((btn) => btn.classList.toggle('active', btn.dataset.mode === nextMode));
    renderTimer();
  }

  function notify(message) {
    const toastEl = document.getElementById('toast');
    if (toastEl) {
      toastEl.textContent = message;
      toastEl.style.display = 'block';
      setTimeout(() => (toastEl.style.display = 'none'), 3400);
    }
  }

  function completeSession(countStats = true) {
    stopInterval();
    if (mode === 'focus') {
      const stats = loadStats();
      if (countStats) {
        const today = todayKey();
        const yesterday = new Date(Date.now() - 86400000).toISOString().slice(0, 10);
        stats.sessions += 1;
        stats.minutes += customFocusMins;
        stats.cycle += 1;
        if (stats.lastActiveDate !== today) {
          stats.streak = stats.lastActiveDate === yesterday ? stats.streak + 1 : 1;
          stats.lastActiveDate = today;
        }
        stats.date = today;
        saveStats(stats);
        renderStats();
        playChime();
        const goal = goalEl?.value.trim();
        notify(goal ? `Done! "${goal}" session complete.` : 'Focus session complete! Time for a break.');
      }
      const nextBreak = stats.cycle > 0 && stats.cycle % 4 === 0 ? 'long' : 'short';
      setMode(nextBreak);
    } else {
      if (countStats) {
        playChime();
        notify('Break finished! Ready for your next focus session.');
      }
      setMode('focus');
    }
  }

  startBtn.addEventListener('click', () => {
    if (running) {
      remainingSeconds = Math.max(0, Math.round((endTime - Date.now()) / 1000));
      stopInterval();
      renderTimer();
      return;
    }
    if (remainingSeconds <= 0) remainingSeconds = totalSeconds;
    running = true;
    endTime = Date.now() + remainingSeconds * 1000;
    renderTimer();
    tickId = setInterval(() => {
      remainingSeconds = Math.max(0, Math.round((endTime - Date.now()) / 1000));
      renderTimer();
      if (remainingSeconds <= 0) {
        completeSession(true);
      }
    }, 500);
  });

  resetBtn.addEventListener('click', () => {
    stopInterval();
    remainingSeconds = totalSeconds;
    renderTimer();
  });

  skipBtn.addEventListener('click', () => completeSession(false));

  modeBtns.forEach((btn) => {
    btn.addEventListener('click', () => setMode(btn.dataset.mode));
  });

  presetBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const mins = Number(btn.dataset.mins);
      customFocusMins = mins;
      presetBtns.forEach((b) => b.classList.toggle('active', b === btn));
      const focusTab = document.querySelector('.timer-mode[data-mode="focus"]');
      if (focusTab) focusTab.textContent = `Focus · ${mins}m`;
      if (mode === 'focus') setMode('focus');
    });
  });

  window.addEventListener('user-logged-in', renderStats);
  renderStats();
  renderTimer();
})();
