/* Student exam-taking UI (frontend behavior)
   - Start overlay => requests fullscreen and enables navigation
   - One-question-at-a-time navigation + autosave (localStorage)
   - Finish button exits fullscreen and returns to /exams (backend submit later)
*/

(function () {
    var config = window.EXAM_TAKE || {};
    var shell = document.querySelector('[data-exam-shell]');
    if (!shell) return;

    var startOverlay = document.querySelector('[data-exam-start]');
    var startStatus = document.querySelector('[data-exam-start-status]');
    var terminatedOverlay = document.querySelector('[data-exam-terminated]');
    var terminatedMsg = document.querySelector('[data-exam-terminated-msg]');
    var beginBtn = document.querySelector('[data-exam-begin]');
    var finishBtnTop = document.querySelector('[data-exam-finish]');
    var finishBtn = document.querySelector('[data-exam-finish2]');
    var nextBtn = document.querySelector('[data-exam-next]');
    var prevBtn = document.querySelector('[data-exam-prev]');
    var nextBtn2 = document.querySelector('[data-exam-next2]');
    var prevBtn2 = document.querySelector('[data-exam-prev2]');
    var timerEl = document.querySelector('[data-exam-timer]');
    var progressEl = document.querySelector('[data-exam-progress]');
    var qCountEl = document.querySelector('[data-q-count]');
    var qCard = document.querySelector('[data-exam-question]');
    var consentEl = document.querySelector('[data-exam-consent]');
    var nav = document.querySelector('[data-exam-nav]');
    var panels = Array.prototype.slice.call(document.querySelectorAll('.question-panel'));
    var navItems = Array.prototype.slice.call(document.querySelectorAll('.exam-nav-item'));

    var examStorageKey = 'exam_attempt_exam_' + String(config.examId || 'unknown');
    var examMetaKey = 'exam_attempt_meta_' + String(config.examId || 'unknown');
    var attemptStorageKey = examStorageKey;
    var durationMs = (Number(config.durationMinutes || 30) * 60 * 1000);
    var tickId = null;
    var currentIndex = 0;
    var startedAt = null;
    var expiresAt = null;
    var hasBegun = false;
    var isTerminated = false;

    function setHidden(el, hidden) {
        if (!el) return;
        el.classList.toggle('hidden', !!hidden);
    }

    function clamp(n, a, b) { return Math.max(a, Math.min(b, n)); }

    function now() { return Date.now(); }

    function fmt(ms) {
        var total = Math.max(0, Math.floor(ms / 1000));
        var m = Math.floor(total / 60);
        var s = total % 60;
        return String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
    }

    function loadAttemptByKey(key) {
        try {
            return JSON.parse(localStorage.getItem(key) || '');
        } catch (_) {
            return null;
        }
    }

    function loadAttempt() {
        return loadAttemptByKey(attemptStorageKey);
    }

    function saveAttempt(data) {
        localStorage.setItem(attemptStorageKey, JSON.stringify(data));
    }

    function getAnswerMap() {
        var saved = loadAttempt();
        return (saved && saved.answers) ? saved.answers : {};
    }

    function setAnswer(qid, optionId) {
        var saved = loadAttempt() || { answers: {}, events: [] };
        saved.answers = saved.answers || {};
        saved.answers[String(qid)] = String(optionId);
        saveAttempt(saved);
        updateAnsweredStates();

        if (config.attemptId) {
            fetch('/api/exam_attempts/' + encodeURIComponent(String(config.attemptId)) + '/answer', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ question_id: qid, option_id: optionId })
            }).catch(function () { });
        }
    }

    function answeredCount() {
        var map = getAnswerMap();
        return Object.keys(map).length;
    }

    function updateAnsweredStates() {
        var map = getAnswerMap();
        navItems.forEach(function (item) {
            var idx = Number(item.dataset.qIndex || 0);
            var panel = panels[idx];
            if (!panel) return;
            var input = panel.querySelector('input[type="radio"][data-qid]');
            var qid = input ? input.dataset.qid : null;
            var answered = qid && map[String(qid)];
            item.classList.toggle('answered', !!answered);
            var st = item.querySelector('[data-q-state]');
            if (st) st.textContent = answered ? 'Answered' : 'Not answered';
        });

        if (progressEl) progressEl.textContent = answeredCount() + ' / ' + panels.length;
        var enableFinish = hasBegun && panels.length > 0;
        if (finishBtnTop) finishBtnTop.disabled = !enableFinish;
        if (finishBtn) finishBtn.disabled = !enableFinish;
    }

    function showQuestion(index) {
        currentIndex = clamp(index, 0, Math.max(0, panels.length - 1));
        panels.forEach(function (p) { setHidden(p, true); });
        if (panels[currentIndex]) setHidden(panels[currentIndex], false);

        navItems.forEach(function (it) { it.classList.toggle('active', Number(it.dataset.qIndex) === currentIndex); });

        var label = 'Question ' + (currentIndex + 1) + ' of ' + panels.length;
        if (qCountEl) qCountEl.textContent = label;

        var hasPrev = currentIndex > 0;
        var hasNext = currentIndex < panels.length - 1;
        if (prevBtn) prevBtn.disabled = !hasPrev;
        if (prevBtn2) prevBtn2.disabled = !hasPrev;
        if (nextBtn) nextBtn.disabled = !hasNext;
        if (nextBtn2) nextBtn2.disabled = !hasNext;
    }

    async function requestFullscreen() {
        var el = document.documentElement;
        if (document.fullscreenElement) return true;
        try {
            await el.requestFullscreen();
            return true;
        } catch (_) {
            return false;
        }
    }

    function setStartStatus(text, kind) {
        if (!startStatus) return;
        startStatus.textContent = String(text || '');
        startStatus.classList.toggle('error-text', kind === 'error');
        startStatus.classList.toggle('success-text', kind === 'ok');
    }

    function lockExamUi() {
        try {
            document.querySelectorAll('input,button,select,textarea').forEach(function (el) {
                if (el && !el.closest('[data-exam-terminated]')) el.disabled = true;
            });
        } catch (_) { }
    }

    function startTimer() {
        // Prefer server-backed expiry (UTC epoch ms) to avoid timezone parsing issues.
        if (config.expiresAtMs) {
            expiresAt = Number(config.expiresAtMs);
            startedAt = now();
        } else {
            var saved = loadAttempt();
            if (saved && saved.startedAt) {
                startedAt = new Date(saved.startedAt).getTime();
            } else {
                startedAt = now();
                saveAttempt({ startedAt: new Date(startedAt).toISOString(), answers: getAnswerMap(), events: [] });
            }
        }

        function tick() {
            var remaining = null;
            if (expiresAt) {
                remaining = expiresAt - now();
            } else {
                var elapsed = now() - startedAt;
                remaining = durationMs - elapsed;
            }
            if (timerEl) timerEl.textContent = fmt(remaining);
            if (remaining <= 0) {
                finishExam(true);
            }
        }
        tick();
        tickId = setInterval(tick, 500);
    }

    function stopTimer() {
        if (tickId) {
            clearInterval(tickId);
            tickId = null;
        }
    }

    function finishExam(auto) {
        if (finishExam._done) return;
        finishExam._done = true;

        stopTimer();
        window.dispatchEvent(new CustomEvent('exam:finish', { detail: { auto: !!auto, attemptId: config.attemptId || null } }));
        if (config.attemptId) {
            fetch('/api/exam_attempts/' + encodeURIComponent(String(config.attemptId)) + '/submit', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ auto: !!auto })
            }).catch(function () { });
        }

        // Exit fullscreen if possible, then go back to exams list.
        var backUrl = '/exams';
        try {
            if (document.fullscreenElement) {
                document.exitFullscreen().finally(function () {
                    window.location.href = backUrl;
                });
                return;
            }
        } catch (_) { }
        window.location.href = backUrl;
    }

    function bindInputs() {
        document.querySelectorAll('input[type="radio"][data-qid]').forEach(function (input) {
            input.addEventListener('change', function () {
                setAnswer(input.dataset.qid, input.value);
            });
        });
    }

    function restoreSelections() {
        var map = getAnswerMap();
        document.querySelectorAll('input[type="radio"][data-qid]').forEach(function (input) {
            var qid = input.dataset.qid;
            if (map[String(qid)] && map[String(qid)] === String(input.value)) {
                input.checked = true;
            }
        });
    }

    async function beginExamFlow() {
        if (!panels.length) return;
        if (consentEl && !consentEl.checked) {
            alert('You must consent to camera-based proctoring to start this exam.');
            return;
        }

        if (config.requireCamera && window.ProctoringStrict && typeof window.ProctoringStrict.prepareForStart === 'function') {
            if (beginBtn) beginBtn.disabled = true;
            setStartStatus('Requesting camera permission…', 'info');
            try {
                await window.ProctoringStrict.prepareForStart();
                setStartStatus('Camera ready. Starting exam…', 'ok');
            } catch (e) {
                try { if (window.ProctoringStrict && typeof window.ProctoringStrict.stop === 'function') window.ProctoringStrict.stop('init_failed'); } catch (_) { }
                var msg = 'Camera permission is required. Please allow camera access to start.';
                try {
                    var raw = (e && (e.message || e.name)) ? String(e.message || e.name) : '';
                    var low = raw.toLowerCase();
                    if (low.includes('facedetector')) {
                        msg = 'Face detection is not supported in this browser. Please use Chrome or Edge.';
                    } else if (low.includes('object detection')) {
                        msg = 'Proctoring model failed to load (network/CDN blocked). Check internet access and refresh.';
                    } else if (low.includes('notallowed') || low.includes('permission')) {
                        msg = 'Camera permission is required. Please allow camera access to start.';
                    } else if (low.includes('notfound') || low.includes('device')) {
                        msg = 'No camera device found. Please connect a camera and refresh.';
                    } else if (raw) {
                        msg = raw;
                    }
                } catch (_) { }
                setStartStatus(msg, 'error');
                if (beginBtn) beginBtn.disabled = true;
                return;
            }
        }

        var ok = await requestFullscreen();
        if (!ok) {
            alert('Fullscreen is required to start the exam. Please allow fullscreen and try again.');
            if (beginBtn) beginBtn.disabled = false;
            return;
        }

        try {
            var resp = await fetch('/api/exams/' + encodeURIComponent(String(config.examId)) + '/attempt/start', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({})
            });
            if (resp.ok) {
                var data = await resp.json();
                config.attemptId = data.attempt_id;
                config.expiresAt = data.expires_at || null;
                config.expiresAtMs = (typeof data.expires_at_ms === 'number') ? data.expires_at_ms : (data.expires_at_ms ? Number(data.expires_at_ms) : null);
                expiresAt = config.expiresAtMs ? Number(config.expiresAtMs) : null;

                // Switch storage to per-attempt key and avoid leaking answers across attempts.
                var previousAnswers = getAnswerMap();
                var attemptKey = 'exam_attempt_' + String(config.attemptId);
                localStorage.setItem(examMetaKey, JSON.stringify({ lastAttemptId: config.attemptId }));

                if (data.resumed && (!previousAnswers || Object.keys(previousAnswers).length === 0)) {
                    var resumedSaved = loadAttemptByKey(attemptKey);
                    if (resumedSaved && resumedSaved.answers) previousAnswers = resumedSaved.answers;
                }
                attemptStorageKey = 'exam_attempt_' + String(config.attemptId);
                var carryAnswers = !!data.resumed;
                saveAttempt({ answers: carryAnswers ? previousAnswers : {}, events: [] });
            } else {
                var errJson = null;
                try { errJson = await resp.json(); } catch (_) { }
                var msg = (errJson && errJson.error) ? String(errJson.error) : ('HTTP ' + resp.status);
                if (errJson && typeof errJson.max_attempts === 'number') {
                    msg = 'No attempts left for this exam (max ' + String(errJson.max_attempts) + ').';
                }
                alert('Unable to start exam: ' + msg);
                try { if (document.fullscreenElement) await document.exitFullscreen(); } catch (_) { }
                window.location.href = '/exams';
                return;
            }
        } catch (e) {
            alert('Unable to start exam attempt. Please check your connection and try again.');
            try { if (document.fullscreenElement) await document.exitFullscreen(); } catch (_) { }
            window.location.href = '/exams';
            return;
        }

        setHidden(startOverlay, true);
        setHidden(qCard, false);
        hasBegun = true;

        startTimer();
        restoreSelections();
        updateAnsweredStates();
        showQuestion(0);

        // Start proctoring automatically
        if (window.ProctoringStrict && typeof window.ProctoringStrict.attachAttempt === 'function') {
            try { window.ProctoringStrict.attachAttempt(config.attemptId); } catch (_) { }
        }
        window.dispatchEvent(new CustomEvent('exam:start', { detail: { examId: config.examId, attemptId: config.attemptId } }));
    }

    if (beginBtn) {
        beginBtn.addEventListener('click', beginExamFlow);
    }

    function onNavIndex(idx) {
        showQuestion(idx);
    }

    navItems.forEach(function (item) {
        item.addEventListener('click', function () {
            onNavIndex(Number(item.dataset.qIndex || 0));
        });
    });

    if (nextBtn) nextBtn.addEventListener('click', function () { showQuestion(currentIndex + 1); });
    if (prevBtn) prevBtn.addEventListener('click', function () { showQuestion(currentIndex - 1); });
    if (nextBtn2) nextBtn2.addEventListener('click', function () { showQuestion(currentIndex + 1); });
    if (prevBtn2) prevBtn2.addEventListener('click', function () { showQuestion(currentIndex - 1); });

    function confirmFinish(auto) {
        if (auto) return true;
        var answered = answeredCount();
        var total = panels.length;
        return window.confirm('Finish exam now? Answers saved: ' + answered + '/' + total);
    }

    if (finishBtnTop) finishBtnTop.addEventListener('click', function () {
        if (confirmFinish(false)) finishExam(false);
    });
    if (finishBtn) finishBtn.addEventListener('click', function () {
        if (confirmFinish(false)) finishExam(false);
    });

    // Guard: log if fullscreen is exited during exam.
    document.addEventListener('fullscreenchange', function () {
        if (startOverlay && startOverlay.classList.contains('hidden')) {
            if (!document.fullscreenElement && !finishExam._done) {
                alert('Fullscreen exited. Please return to fullscreen to continue your exam.');
                requestFullscreen();
            }
        }
    });

    window.addEventListener('exam:auto_close', function () {
        if (finishExam._done) return;
        alert('Exam closed automatically due to repeated proctoring violations.');
        finishExam(true);
    });

    window.addEventListener('proctor:terminated', function (e) {
        if (finishExam._done || isTerminated) return;
        isTerminated = true;

        var reason = (e && e.detail && e.detail.reason) ? String(e.detail.reason) : 'Proctoring violation';
        lockExamUi();
        setHidden(startOverlay, true);
        setHidden(qCard, true);
        if (terminatedMsg) terminatedMsg.textContent = 'This attempt was terminated: ' + reason;
        setHidden(terminatedOverlay, false);

        if (config.attemptId) {
            fetch('/api/exam_attempts/' + encodeURIComponent(String(config.attemptId)) + '/terminate', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ reason: reason })
            }).catch(function () { });
        }

        try {
            if (document.fullscreenElement) {
                document.exitFullscreen().catch(function () { });
            }
        } catch (_) { }
    });

    window.addEventListener('beforeunload', function (e) {
        if (hasBegun && !finishExam._done) {
            e.preventDefault();
            e.returnValue = '';
        }
    });

    bindInputs();
    updateAnsweredStates();
    setHidden(qCard, true);

    if (config.requireCamera && (!window.ProctoringStrict || typeof window.ProctoringStrict.prepareForStart !== 'function')) {
        if (beginBtn) beginBtn.disabled = true;
        setStartStatus('Proctoring module failed to load. Please refresh or use a supported browser.', 'error');
    }

    if (consentEl && beginBtn && !beginBtn.disabled) {
        beginBtn.disabled = !consentEl.checked;
        setStartStatus(consentEl.checked ? 'Ready. Camera permission will be requested on start.' : 'Please provide consent to enable Start Exam.', consentEl.checked ? 'info' : 'error');
        consentEl.addEventListener('change', function () {
            if (finishExam._done) return;
            beginBtn.disabled = !consentEl.checked;
            setStartStatus(consentEl.checked ? 'Ready. Camera permission will be requested on start.' : 'Please provide consent to enable Start Exam.', consentEl.checked ? 'info' : 'error');
        });
    }

    // Anti-cheat UI hardening (best-effort; not foolproof)
    document.addEventListener('contextmenu', function (e) {
        if (hasBegun && !finishExam._done) e.preventDefault();
    });
    document.addEventListener('copy', function (e) {
        if (hasBegun && !finishExam._done) e.preventDefault();
    });
    document.addEventListener('cut', function (e) {
        if (hasBegun && !finishExam._done) e.preventDefault();
    });
    document.addEventListener('paste', function (e) {
        if (hasBegun && !finishExam._done) e.preventDefault();
    });
    document.addEventListener('keydown', function (e) {
        if (!hasBegun || finishExam._done) return;
        var key = String(e.key || '').toLowerCase();
        var ctrl = !!(e.ctrlKey || e.metaKey);
        if (ctrl && (key === 'c' || key === 'v' || key === 'x' || key === 'a' || key === 's' || key === 'p')) {
            e.preventDefault();
            e.stopPropagation();
        }
        if (key === 'f12') {
            e.preventDefault();
            e.stopPropagation();
        }
    }, true);
})();
