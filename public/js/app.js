document.addEventListener('DOMContentLoaded', () => {
  const loginForm = document.getElementById('loginForm');
  const startBtn = document.getElementById('startBtn');
  const stopBtn = document.getElementById('stopBtn');
  const terminal = document.getElementById('terminal');
  const progressBar = document.getElementById('progressBar');
  const progressText = document.getElementById('progressText');
  const statusBadge = document.getElementById('statusBadge');
  const statusDesc = document.getElementById('statusDesc');

  const statChapters = document.getElementById('statChapters');
  const statTalks = document.getElementById('statTalks');
  const statTests = document.getElementById('statTests');
  const bankInfo = document.getElementById('bankInfo');

  let eventSource = null;
  let isRunning = false;

  const scopeSelect = document.getElementById('scopeSelect');
  const courseSelect = document.getElementById('courseSelect');
  const customChaptersGroup = document.getElementById('customChaptersGroup');
  const chaptersInput = document.getElementById('chapters');

  if (courseSelect && scopeSelect) {
    courseSelect.addEventListener('change', () => {
      const isPy = courseSelect.value === 'python_grade2';
      if (isPy) {
        scopeSelect.innerHTML = `
          <option value="python_all" selected>👑 حل منهج بايثون كاملاً بنسبة 100% (جميع الـ 25 مستوى - الدروس والتحديات والاختبارات)</option>
          <option value="python15">🚀 حل المستويات من 1 إلى 15 كاملة (15 مستوى)</option>
          <option value="python16_25">⭐ حل المستويات من 16 إلى 25 كاملة (10 مستويات)</option>
          <option value="custom">✏️ تحديد مستويات/فصول مخصصة يدويًا...</option>
        `;
        if (chaptersInput) chaptersInput.placeholder = 'مثال: 511001-511025 أو 1-25';
      } else {
        scopeSelect.innerHTML = `
          <option value="all" selected>👑 حل المنهج كاملاً بنسبة 100% (جميع الـ 42 فصلاً - بنك معتمد بالكامل)</option>
          <option value="30">🚀 حل الفصول من 1 إلى 30</option>
          <option value="20">⭐ حل الفصول من 1 إلى 20</option>
          <option value="term1">⭐ حل لحد الفصل 17 (الترم الأول بالكامل - 17 فصلاً)</option>
          <option value="custom">✏️ تحديد فصول مخصصة يدويًا...</option>
        `;
        if (chaptersInput) chaptersInput.placeholder = 'مثال: 90001-90006 أو 1-5';
      }
      if (customChaptersGroup) {
        customChaptersGroup.style.display = scopeSelect.value === 'custom' ? 'flex' : 'none';
      }
    });
  }

  if (scopeSelect && customChaptersGroup) {
    scopeSelect.addEventListener('change', () => {
      customChaptersGroup.style.display = scopeSelect.value === 'custom' ? 'flex' : 'none';
    });
  }

  // Fetch initial stats
  fetchStats();

  loginForm.addEventListener('submit', async (e) => {
    e.preventDefault();

    const studentId = document.getElementById('studentId').value.trim();
    const password = document.getElementById('password').value.trim();
    const course = courseSelect ? courseSelect.value : 'javascript_grade1';
    const scope = scopeSelect ? scopeSelect.value : (course === 'python_grade2' ? 'python15' : 'term1');
    let chapters = '';

    if (scope === 'term1') {
      chapters = 'term1';
    } else if (scope === 'python15') {
      chapters = '511001-511015';
    } else if (scope === 'python_all') {
      chapters = '511001-511025';
    } else if (scope === 'custom') {
      chapters = chaptersInput ? chaptersInput.value.trim() : '';
    } else {
      chapters = 'all';
    }

    if (!studentId || !password) {
      alert('يرجى إدخال كود الطالب وكلمة المرور.');
      return;
    }

    const engineSelect = document.getElementById('engineMode');
    const mode = engineSelect ? engineSelect.value : 'browser';

    setRunningState(true);
    const scopeLabel = scope === 'python15' ? 'بايثون المستويات 1-15 كاملة 🐍' :
      (scope === 'python_all' ? 'بايثون كاملاً (25 فصلاً) 🐍' :
      (scope === 'term1' ? 'الترم الأول (الفصول 1 إلى 17)' :
      (scope === 'all' ? 'المنهج كاملاً (42 فصلاً)' : `فصول مخصصة (${chapters})`)));
    const modeLabel = mode === 'browser' ? 'وضع المتصفح والمحرر الفعلي 🖥️' : 'وضع الـ API السريع ⚡';
    const courseLabel = course === 'python_grade2' ? 'بايثون (ثانية بكالوريا)' : 'جافاسكريبت (أولى بكالوريا)';
    addLogLine(`[نظام] بدء طلب الحل لحساب: ${studentId} [المسار: ${courseLabel}] [النطاق: ${scopeLabel}] [المحرك: ${modeLabel}]...`, 'info');

    try {
      const res = await fetch('api.php?action=start', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ student_id: studentId, password, chapters, scope, mode, course })
      });
      const data = await res.json();
      if (!data.ok) {
        alert(data.error || 'حدث خطأ أثناء البدء.');
        setRunningState(false);
      } else {
        connectStream(studentId);
      }
    } catch (err) {
      alert('فشل الاتصال بالخادم المحلي.');
      setRunningState(false);
    }
  });

  stopBtn.addEventListener('click', async () => {
    if (!confirm('هل أنت متأكد من رغبتك في إيقاف العملية الحالية؟')) return;
    try {
      await fetch('api.php?action=stop', { method: 'POST' });
      addLogLine('[نظام] تم إرسال أمر الإيقاف.', 'warn');
    } catch (err) {
      console.error(err);
    }
  });

  function setRunningState(running) {
    isRunning = running;
    startBtn.disabled = running;
    stopBtn.disabled = !running;

    if (running) {
      statusBadge.className = 'status-badge status-running';
      statusBadge.innerHTML = '● جاري الحل';
    } else {
      statusBadge.className = 'status-badge status-idle';
      statusBadge.innerHTML = '● متوقف';
    }
  }

  function connectStream(studentId) {
    if (eventSource) {
      eventSource.close();
    }

    eventSource = new EventSource(`stream.php?student_id=${encodeURIComponent(studentId)}`);

    eventSource.onmessage = (e) => {
      try {
        const payload = JSON.parse(e.data);
        updateUI(payload.state, payload.logs);
      } catch (err) {
        console.error('SSE parse error:', err);
      }
    };

    eventSource.onerror = () => {
      // Fallback to polling every 2s if SSE drops
      setTimeout(() => fetchStatus(), 2000);
    };
  }

  async function fetchStatus() {
    try {
      const res = await fetch('api.php?action=status');
      const data = await res.json();
      if (data.ok) {
        updateUI(data.state, data.recent_logs);
      }
    } catch (e) {
      console.error(e);
    }
  }

  async function fetchStats() {
    try {
      const res = await fetch('api.php?action=bank_stats');
      const data = await res.json();
      if (data.ok && bankInfo) {
        const jsAnswers = data.javascript_stats ? data.javascript_stats.total_answers : 0;
        const pyAnswers = data.python_stats ? data.python_stats.total_answers : 0;
        bankInfo.innerText = `جافاسكريبت: ${jsAnswers} إجابة | بايثون: ${pyAnswers} إجابة معتمدة`;
      }
    } catch (e) {}
  }

  let seenLogs = new Set();

  function updateUI(state, logs) {
    if (!state) return;

    // Progress
    const percent = Math.min(100, Math.max(0, state.progress_percent || 0));
    progressBar.style.width = `${percent}%`;
    progressText.innerText = `${percent}%`;

    // Status description
    statusDesc.innerText = state.status_text || 'جاهز للبدء';

    // Stats
    statChapters.innerText = state.solved_chapters || 0;
    statTalks.innerText = state.solved_talks_count || 0;
    statTests.innerText = state.solved_questions_count || 0;

    // Running flag
    if (state.running !== isRunning) {
      setRunningState(state.running);
    }

    // Append new logs
    if (Array.isArray(logs)) {
      logs.forEach(log => {
        const key = `${log.timestamp}-${log.message}`;
        if (!seenLogs.has(key)) {
          seenLogs.add(key);
          addLogLine(log.message, log.level, log.time_short);
        }
      });
    }
  }

  function addLogLine(text, level = 'info', time = null) {
    const timeStr = time || new Date().toLocaleTimeString('ar-EG');
    const line = document.createElement('div');
    line.className = 'terminal-line';

    const timeSpan = document.createElement('span');
    timeSpan.className = 'log-time';
    timeSpan.innerText = `[${timeStr}]`;

    const textSpan = document.createElement('span');
    textSpan.className = `log-${level}`;
    textSpan.innerText = ` ${text}`;

    line.appendChild(timeSpan);
    line.appendChild(textSpan);

    terminal.appendChild(line);
    terminal.scrollTop = terminal.scrollHeight;
  }
});
