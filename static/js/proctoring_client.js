/* Frontend-only proctoring demo:
   - Requests camera (and mic if available)
   - Detects unusual motion via frame differencing
   - Captures snapshot evidence on spikes
   - Stores events in localStorage (for instructor demo review)
*/

(function () {
    function $(sel) { return document.querySelector(sel); }

    var startBtn = document.querySelector('[data-proctor-start]');
    var stopBtn = document.querySelector('[data-proctor-stop]');
    var videoEl = document.querySelector('[data-proctor-video]');
    var badgeEl = document.querySelector('[data-proctor-badge]');
    var warnEl = document.querySelector('[data-proctor-warning]');
    var cameraStatus = document.querySelector('[data-proctor-camera]');
    var micStatus = document.querySelector('[data-proctor-mic]');
    var motionStatus = document.querySelector('[data-proctor-motion]');
    var captureCountEl = document.querySelector('[data-proctor-captures]');

    if (!startBtn || !stopBtn || !videoEl) {
        return;
    }

    var stream = null;
    var rafId = null;
    var timerId = null;
    var canvas = document.createElement('canvas');
    var ctx = canvas.getContext('2d', { willReadFrequently: true });
    var prevFrame = null;
    var captureCount = 0;
    var lastCaptureAt = 0;
    var consecutiveSpikes = 0;
    var attemptId = null;

    var settings = {
        fps: 2,                     // sampling rate
        motionThreshold: 0.18,      // 0..1 ratio of changed pixels
        consecutiveRequired: 2,     // spikes required before capture
        captureCooldownMs: 15000,   // minimum time between captures
        maxCaptures: 10,            // per attempt
        snapshotMaxWidth: 360,
        snapshotJpegQuality: 0.72
    };

    function safeJsonParse(text, fallback) {
        try { return JSON.parse(text); } catch (_) { return fallback; }
    }

    function getMeta() {
        var meta = (window.PROCTORING_DEMO && window.PROCTORING_DEMO.attemptMeta) ? window.PROCTORING_DEMO.attemptMeta : {};
        return {
            courseId: meta.courseId || '',
            examId: meta.examId || '',
            page: meta.page || '',
        };
    }

    function storageGet(key, fallback) {
        return safeJsonParse(localStorage.getItem(key) || '', fallback);
    }

    function storageSet(key, value) {
        localStorage.setItem(key, JSON.stringify(value));
    }

    function setHidden(el, hidden) {
        if (!el) return;
        el.classList.toggle('hidden', !!hidden);
    }

    function setWarn(text) {
        if (!warnEl) return;
        warnEl.textContent = text || '';
        setHidden(warnEl, !text);
    }

    function updateStatus() {
        if (captureCountEl) captureCountEl.textContent = String(captureCount);
    }

    function createAttempt() {
        var meta = getMeta();
        attemptId = 'att_' + Date.now() + '_' + Math.random().toString(16).slice(2);
        var attempts = storageGet('proctor_attempts_demo', []);
        attempts.unshift({
            attemptId: attemptId,
            createdAt: new Date().toISOString(),
            meta: meta,
        });
        storageSet('proctor_attempts_demo', attempts.slice(0, 50));
        return attemptId;
    }

    function recordEvent(event) {
        var events = storageGet('proctor_events_demo', []);
        events.unshift(event);
        storageSet('proctor_events_demo', events.slice(0, 500));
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

    function motionScore(currentImageData, previousImageData) {
        // Returns 0..1 (ratio of pixels that changed)
        if (!previousImageData || !currentImageData) return 0;
        var a = currentImageData.data;
        var b = previousImageData.data;
        var len = Math.min(a.length, b.length);
        var changed = 0;
        var total = 0;
        // Sample every 16 bytes => ~1/4 pixels (fast enough)
        for (var i = 0; i < len; i += 16) {
            // approximate luminance difference
            var da = (a[i] * 0.2126 + a[i + 1] * 0.7152 + a[i + 2] * 0.0722);
            var db = (b[i] * 0.2126 + b[i + 1] * 0.7152 + b[i + 2] * 0.0722);
            if (Math.abs(da - db) > 18) {
                changed++;
            }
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
        updateStatus();

        var dataUrl = downscaleToDataUrl(canvas);
        recordEvent({
            attemptId: attemptId,
            ts: new Date().toISOString(),
            type: 'motion_spike',
            severity: 'medium',
            score: Number(score.toFixed(4)),
            reason: reason,
            snapshot: dataUrl,
        });

        setWarn('Unusual movement detected. Snapshot captured for instructor review.');
        setTimeout(function () { setWarn(''); }, 4500);
    }

    function stopLoop() {
        if (timerId) {
            clearInterval(timerId);
            timerId = null;
        }
        if (rafId) {
            cancelAnimationFrame(rafId);
            rafId = null;
        }
    }

    function stopProctoring() {
        stopLoop();

        if (stream) {
            stream.getTracks().forEach(function (t) { t.stop(); });
            stream = null;
        }
        videoEl.srcObject = null;

        setHidden(badgeEl, true);
        setHidden(stopBtn, true);
        setHidden(startBtn, false);

        if (cameraStatus) cameraStatus.textContent = 'Status: Stopped';
        if (micStatus) micStatus.textContent = 'Status: Stopped';
        if (motionStatus) motionStatus.textContent = '—';
        setWarn('');
    }

    function startSampling() {
        // Set canvas to video dimensions once metadata is ready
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

                if (motionStatus) {
                    motionStatus.textContent = (score * 100).toFixed(1) + '%';
                }

                if (score >= settings.motionThreshold) {
                    consecutiveSpikes++;
                    if (consecutiveSpikes >= settings.consecutiveRequired) {
                        consecutiveSpikes = 0;
                        captureSnapshot('motion_threshold', score);
                    }
                } else {
                    consecutiveSpikes = Math.max(0, consecutiveSpikes - 1);
                }
            } catch (e) {
                // ignore transient frame errors
            }
        }, intervalMs);
    }

    async function startProctoring() {
        setWarn('');
        if (cameraStatus) cameraStatus.textContent = 'Status: Starting...';
        if (micStatus) micStatus.textContent = 'Status: Requesting...';

        attemptId = createAttempt();
        captureCount = 0;
        updateStatus();

        try {
            // Try video+audio; if audio fails, fallback to video only.
            try {
                stream = await navigator.mediaDevices.getUserMedia({
                    video: { facingMode: 'user' },
                    audio: true
                });
                if (micStatus) micStatus.textContent = 'Status: Active';
            } catch (audioErr) {
                stream = await navigator.mediaDevices.getUserMedia({
                    video: { facingMode: 'user' },
                    audio: false
                });
                if (micStatus) micStatus.textContent = 'Status: Disabled';
            }

            videoEl.srcObject = stream;
            await videoEl.play();

            if (cameraStatus) cameraStatus.textContent = 'Status: Active';
            setHidden(badgeEl, false);
            setHidden(startBtn, true);
            setHidden(stopBtn, false);

            recordEvent({
                attemptId: attemptId,
                ts: new Date().toISOString(),
                type: 'session_started',
                severity: 'info',
                meta: getMeta(),
            });

            // Ensure metadata is available before sampling
            if (videoEl.readyState >= 2) {
                startSampling();
            } else {
                videoEl.addEventListener('loadedmetadata', function onMeta() {
                    videoEl.removeEventListener('loadedmetadata', onMeta);
                    startSampling();
                });
            }
        } catch (err) {
            if (cameraStatus) cameraStatus.textContent = 'Status: Error';
            if (micStatus) micStatus.textContent = 'Status: Error';
            setWarn('Camera permission is required to start proctoring. Please allow camera access and try again.');

            recordEvent({
                attemptId: attemptId,
                ts: new Date().toISOString(),
                type: 'session_error',
                severity: 'high',
                message: String(err && err.message ? err.message : err),
            });
        }
    }

    startBtn.addEventListener('click', function () {
        startProctoring();
    });

    stopBtn.addEventListener('click', function () {
        recordEvent({
            attemptId: attemptId,
            ts: new Date().toISOString(),
            type: 'session_stopped',
            severity: 'info'
        });
        stopProctoring();
    });

    // Clean up if navigating away
    window.addEventListener('beforeunload', function () {
        try { stopProctoring(); } catch (_) { }
    });
})();

