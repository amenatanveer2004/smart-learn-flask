/* Floating proctoring for exam_take page (frontend-only demo)
   - Auto starts on "exam:start" event
   - Captures snapshots on unusual movement
   - Detects window/tab switching and logs events
   - Stores evidence in localStorage for instructor demo review page
*/

(function () {
    var root = document.querySelector('[data-proctor-float]');
    if (!root) return;

    var minBtn = document.querySelector('[data-proctor-min]');
    var dot = document.querySelector('[data-proctor-dot]');
    var meta = document.querySelector('[data-proctor-meta]');
    var body = document.querySelector('[data-proctor-body]');
    var videoEl = document.querySelector('[data-proctor-video]');
    var warnEl = document.querySelector('[data-proctor-warning]');
    var motionEl = document.querySelector('[data-proctor-motion]');
    var capturesEl = document.querySelector('[data-proctor-captures]');
    var switchesEl = document.querySelector('[data-proctor-switches]');

    var stream = null;
    var timerId = null;
    var canvas = document.createElement('canvas');
    var ctx = canvas.getContext('2d', { willReadFrequently: true });
    var prevFrame = null;

    var attemptId = null;
    var captureCount = 0;
    var switchCount = 0;
    var lastCaptureAt = 0;
    var consecutiveSpikes = 0;
    var isLive = false;

    var settings = {
        fps: 2,
        motionThreshold: 0.18,
        consecutiveRequired: 2,
        captureCooldownMs: 15000,
        maxCaptures: 10,
        snapshotMaxWidth: 360,
        snapshotJpegQuality: 0.72
    };

    function setHidden(el, hidden) {
        if (!el) return;
        el.classList.toggle('hidden', !!hidden);
    }

    function setWarn(text) {
        if (!warnEl) return;
        warnEl.textContent = text || '';
        setHidden(warnEl, !text);
    }

    function safeJsonParse(text, fallback) {
        try { return JSON.parse(text); } catch (_) { return fallback; }
    }

    function storageGet(key, fallback) {
        return safeJsonParse(localStorage.getItem(key) || '', fallback);
    }

    function storageSet(key, value) {
        localStorage.setItem(key, JSON.stringify(value));
    }

    function getMeta() {
        var id = (window.EXAM_TAKE && window.EXAM_TAKE.examId) ? String(window.EXAM_TAKE.examId) : '';
        return { courseId: '', examId: id, page: 'exam_take' };
    }

    function recordEvent(ev) {
        var events = storageGet('proctor_events_demo', []);
        events.unshift(ev);
        storageSet('proctor_events_demo', events.slice(0, 500));
    }

    function sendEventsToBackend(events) {
        if (!attemptId) return Promise.resolve(false);
        return fetch('/api/exam_attempts/' + encodeURIComponent(String(attemptId)) + '/events', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ events: events })
        }).then(function (r) {
            if (!r.ok) return false;
            return r.json().then(function (data) {
                if (data && data.closed) {
                    window.dispatchEvent(new CustomEvent('exam:auto_close', { detail: { attemptId: attemptId, status: data.status } }));
                }
                return true;
            }).catch(function () { return true; });
        }).catch(function () { return false; });
    }

    function sendSnapshotToBackend(dataUrl, reason, score) {
        if (!attemptId) return Promise.resolve(false);
        return fetch('/api/exam_attempts/' + encodeURIComponent(String(attemptId)) + '/snapshot', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ data_url: dataUrl, reason: reason, score: score })
        }).then(function (r) { return r.ok; }).catch(function () { return false; });
    }

    function updateUi() {
        if (capturesEl) capturesEl.textContent = String(captureCount);
        if (switchesEl) switchesEl.textContent = String(switchCount);
    }

    function downscaleToDataUrl(sourceCanvas) {
        var w = sourceCanvas.width;
        var h = sourceCanvas.height;
        var scale = Math.min(1, settings.snapshotMaxWidth / Math.max(1, w));
        var outW = Math.max(1, Math.round(w * scale));
        var outH = Math.max(1, Math.round(h * scale));
        var out = document.createElement('canvas');
        out.width = outW;
        out.height = outH;
        var outCtx = out.getContext('2d');
        outCtx.drawImage(sourceCanvas, 0, 0, outW, outH);
        return out.toDataURL('image/jpeg', settings.snapshotJpegQuality);
    }

    function motionScore(cur, prev) {
        if (!cur || !prev) return 0;
        var a = cur.data;
        var b = prev.data;
        var len = Math.min(a.length, b.length);
        var changed = 0;
        var total = 0;
        for (var i = 0; i < len; i += 16) {
            var da = (a[i] * 0.2126 + a[i + 1] * 0.7152 + a[i + 2] * 0.0722);
            var db = (b[i] * 0.2126 + b[i + 1] * 0.7152 + b[i + 2] * 0.0722);
            if (Math.abs(da - db) > 18) changed++;
            total++;
        }
        return total ? (changed / total) : 0;
    }

    function captureSnapshot(reason, score) {
        if (captureCount >= settings.maxCaptures) return;
        var now = Date.now();
        if (now - lastCaptureAt < settings.captureCooldownMs) return;

        lastCaptureAt = now;
        captureCount++;
        updateUi();

        var dataUrl = downscaleToDataUrl(canvas);
        var ev = {
            attemptId: attemptId,
            ts: new Date().toISOString(),
            type: 'motion_spike',
            severity: 'medium',
            score: Number(score.toFixed(4)),
            reason: reason
        };
        recordEvent(Object.assign({ snapshot: dataUrl }, ev));
        sendSnapshotToBackend(dataUrl, reason, Number(score.toFixed(4)));
        sendEventsToBackend([ev]);
        setWarn('Unusual movement detected. Snapshot captured.');
        setTimeout(function () { setWarn(''); }, 3500);
    }

    function stopSampling() {
        if (timerId) {
            clearInterval(timerId);
            timerId = null;
        }
    }

    function startSampling() {
        var vw = videoEl.videoWidth || 640;
        var vh = videoEl.videoHeight || 360;
        canvas.width = Math.max(1, vw);
        canvas.height = Math.max(1, vh);
        prevFrame = null;
        consecutiveSpikes = 0;

        var intervalMs = Math.max(200, Math.round(1000 / settings.fps));
        timerId = setInterval(function () {
            if (!stream) return;
            try {
                ctx.drawImage(videoEl, 0, 0, canvas.width, canvas.height);
                var cur = ctx.getImageData(0, 0, canvas.width, canvas.height);
                var score = motionScore(cur, prevFrame);
                prevFrame = cur;

                if (motionEl) motionEl.textContent = (score * 100).toFixed(1) + '%';
                if (score >= settings.motionThreshold) {
                    consecutiveSpikes++;
                    if (consecutiveSpikes >= settings.consecutiveRequired) {
                        consecutiveSpikes = 0;
                        captureSnapshot('motion_threshold', score);
                    }
                } else {
                    consecutiveSpikes = Math.max(0, consecutiveSpikes - 1);
                }
            } catch (_) { }
        }, intervalMs);
    }

    function setLive(live) {
        isLive = live;
        if (dot) dot.classList.toggle('live', !!live);
        if (meta) meta.textContent = live ? 'Live' : 'Idle';
    }

    async function startProctoring() {
        if (isLive) return;
        setHidden(root, false);
        setHidden(body, false);
        root.classList.remove('minimized');
        setWarn('');
        captureCount = 0;
        switchCount = 0;
        updateUi();
        setLive(false);

        try {
            stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false });
            videoEl.srcObject = stream;
            await videoEl.play();
            setLive(true);
            var startEv = {
                attemptId: attemptId,
                ts: new Date().toISOString(),
                type: 'session_started',
                severity: 'info',
                meta: getMeta()
            };
            recordEvent(startEv);
            sendEventsToBackend([startEv]);

            if (videoEl.readyState >= 2) {
                startSampling();
            } else {
                videoEl.addEventListener('loadedmetadata', function onMeta() {
                    videoEl.removeEventListener('loadedmetadata', onMeta);
                    startSampling();
                });
            }
        } catch (err) {
            setLive(false);
            setWarn('Camera permission is required for proctoring.');
            var errEv = {
                attemptId: attemptId,
                ts: new Date().toISOString(),
                type: 'session_error',
                severity: 'high',
                message: String(err && err.message ? err.message : err)
            };
            recordEvent(errEv);
            sendEventsToBackend([errEv]);
        }
    }

    function stopProctoring(reason) {
        stopSampling();
        if (stream) {
            stream.getTracks().forEach(function (t) { t.stop(); });
            stream = null;
        }
        videoEl.srcObject = null;
        setLive(false);
        setWarn('');

        if (attemptId) {
            var stopEv = {
                attemptId: attemptId,
                ts: new Date().toISOString(),
                type: 'session_stopped',
                severity: 'info',
                reason: reason || ''
            };
            recordEvent(stopEv);
            sendEventsToBackend([stopEv]);
        }
    }

    function recordSwitch(type) {
        if (!attemptId) return;
        switchCount++;
        updateUi();
        var ev = {
            attemptId: attemptId,
            ts: new Date().toISOString(),
            type: type,
            severity: 'medium'
        };
        recordEvent(ev);
        sendEventsToBackend([ev]);
        setWarn('Do not switch tabs/windows during the exam.');
        setTimeout(function () { setWarn(''); }, 3500);
    }

    document.addEventListener('visibilitychange', function () {
        if (!isLive) return;
        if (document.hidden) {
            recordSwitch('tab_hidden');
        }
    });

    window.addEventListener('blur', function () {
        if (!isLive) return;
        recordSwitch('window_blur');
    });

    document.addEventListener('fullscreenchange', function () {
        if (!isLive) return;
        if (!document.fullscreenElement) {
            recordSwitch('fullscreen_exit');
        }
    });

    if (minBtn) {
        minBtn.addEventListener('click', function () {
            root.classList.toggle('minimized');
        });
    }

    window.addEventListener('exam:start', function (e) {
        attemptId = (e && e.detail && e.detail.attemptId) ? e.detail.attemptId : null;
        startProctoring();
    });

    window.addEventListener('exam:finish', function (e) {
        stopProctoring((e && e.detail && e.detail.auto) ? 'auto_finish' : 'manual_finish');
    });
})();
