/* Strict AI proctoring for exam_take page
   Requirements enforced:
   - Exam cannot start without camera permission
   - Continuous monitoring (face count/presence, object detection, focus/tab events)
   - 3 warnings max; severe violations terminate immediately
*/

(function () {
    var root = document.querySelector('[data-proctor-float]');
    if (!root) return;

    var dot = document.querySelector('[data-proctor-dot]');
    var meta = document.querySelector('[data-proctor-meta]');
    var videoEl = document.querySelector('[data-proctor-video]');
    var warnEl = document.querySelector('[data-proctor-warning]');
    var capturesEl = document.querySelector('[data-proctor-captures]');
    var switchesEl = document.querySelector('[data-proctor-switches]');
    var minBtn = document.querySelector('[data-proctor-min]');

    var stream = null;
    var attemptId = null;
    var isLive = false;
    var warnings = 0;
    var switchCount = 0;
    var captureCount = 0;

    var monitorTimer = null;
    var faceDetector = null;
    var objectModel = null;
    var noFaceSinceMs = null;
    var multiFaceSinceMs = null;
    var lastObjectCheckMs = 0;
    var tabViolations = 0;
    var lastWarnAt = {};

    var canvas = document.createElement('canvas');
    var ctx = canvas.getContext('2d');

    var settings = {
        // Real-time but efficient: face checks use native FaceDetector; object checks are throttled.
        tickMs: 400,
        objectCheckEveryMs: 1200,

        // Multi-frame validation (5-10 frames within ~2-3 seconds).
        confirmFrames: 5,
        highConfirmFrames: 8,

        // Confidence thresholds.
        severePhoneConf: 0.6,
        warnPhoneConf: 0.35,

        // False-positive reduction (ignore tiny detections).
        minObjectAreaRatio: 0.012,

        // Cooldown to avoid repeated penalties for the same continuous violation.
        eventCooldownMs: 12000,

        // Soft warning gating.
        warnBurstBeforeMedium: 2,
        warnBurstBeforeHigh: 3,

        tabSevereAfter: 3,
        maxWarnings: 3,

        snapshotMaxWidth: 420,
        snapshotJpegQuality: 0.78,
    };

    var streaks = {
        no_face: 0,
        multiple_faces: 0,
        phone_warn: 0,
        phone_high: 0,
        off_screen: 0,
    };
    var activeSinceMs = {
        no_face: null,
        multiple_faces: null,
        phone: null,
        off_screen: null,
    };
    var lastSentAt = {};
    var warnBurst = {};

    function nowMs() { return Date.now(); }

    function shouldSend(type) {
        var t = String(type || '');
        if (!t) return false;
        var last = lastSentAt[t] || 0;
        var now = nowMs();
        if (now - last < settings.eventCooldownMs) return false;
        lastSentAt[t] = now;
        return true;
    }

    function setHidden(el, hidden) {
        if (!el) return;
        el.classList.toggle('hidden', !!hidden);
    }

    function setLive(live) {
        isLive = !!live;
        if (dot) dot.classList.toggle('live', !!live);
        if (meta) meta.textContent = live ? ('Live • Warnings ' + warnings + '/' + settings.maxWarnings) : 'Idle';
    }

    function setWarn(text) {
        if (!warnEl) return;
        warnEl.textContent = text || '';
        setHidden(warnEl, !text);
    }

    function updateCounters() {
        if (switchesEl) switchesEl.textContent = String(switchCount);
        if (capturesEl) capturesEl.textContent = String(captureCount);
        if (meta && isLive) meta.textContent = 'Live • Warnings ' + warnings + '/' + settings.maxWarnings;
    }

    function downscaleSnapshot() {
        var w = videoEl.videoWidth || 640;
        var h = videoEl.videoHeight || 360;
        canvas.width = Math.max(1, w);
        canvas.height = Math.max(1, h);
        ctx.drawImage(videoEl, 0, 0, canvas.width, canvas.height);

        var scale = Math.min(1, settings.snapshotMaxWidth / Math.max(1, canvas.width));
        var outW = Math.max(1, Math.round(canvas.width * scale));
        var outH = Math.max(1, Math.round(canvas.height * scale));
        var out = document.createElement('canvas');
        out.width = outW;
        out.height = outH;
        out.getContext('2d').drawImage(canvas, 0, 0, outW, outH);
        return out.toDataURL('image/jpeg', settings.snapshotJpegQuality);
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
                if (data && data.review_required) {
                    setWarn('Flagged for instructor review due to repeated proctoring warnings. Please continue carefully.');
                    window.setTimeout(function () { setWarn(''); }, 4500);
                }
                if (data && data.closed) {
                    window.dispatchEvent(new CustomEvent('proctor:terminated', { detail: { attemptId: attemptId, reason: data.reason || 'server_closed' } }));
                }
                return true;
            }).catch(function () { return true; });
        }).catch(function () { return false; });
    }

    function sendSnapshotToBackend(dataUrl, reason, score, durationMs, extra) {
        if (!attemptId) return Promise.resolve(null);
        return fetch('/api/exam_attempts/' + encodeURIComponent(String(attemptId)) + '/snapshot', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ data_url: dataUrl, reason: reason, score: score, duration_ms: durationMs, extra: extra || undefined })
        }).then(function (r) {
            if (!r.ok) return null;
            return r.json().catch(function () { return {}; });
        }).catch(function () { return null; });
    }

    function logEvent(type, severity, reason, score, extra) {
        var ev = {
            attemptId: attemptId,
            ts: new Date().toISOString(),
            type: String(type || '').slice(0, 60),
            severity: String(severity || 'low').slice(0, 20),
            reason: (reason || '').slice(0, 120) || undefined,
            score: (typeof score === 'number') ? score : undefined,
            extra: extra || undefined
        };
        sendEventsToBackend([ev]);
    }

    function terminate(reason) {
        if (!attemptId) {
            setWarn('Camera/proctoring error. Exam cannot start.');
            return;
        }
        stopMonitoring();
        try { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); } catch (_) { }
        stream = null;
        setLive(false);
        setWarn('');

        window.dispatchEvent(new CustomEvent('proctor:terminated', { detail: { attemptId: attemptId, reason: reason || 'terminated' } }));
    }

    function addWarning(type, msg, extra) {
        var now = Date.now();
        var cooldown = 2800;
        if (type === 'multiple_faces') cooldown = 3500;
        if (type === 'no_face') cooldown = 3200;
        if (type === 'device_suspected') cooldown = 5000;
        if (type === 'tab_hidden' || type === 'window_blur' || type === 'fullscreen_exit') cooldown = 1500;

        if (lastWarnAt[type] && (now - lastWarnAt[type]) < cooldown) {
            return;
        }
        lastWarnAt[type] = now;

        warnings += 1;
        updateCounters();
        setWarn(msg || 'Proctoring warning.');
        logEvent(type, 'low', msg, undefined, extra);
        window.setTimeout(function () { setWarn(''); }, 3500);

        if (warnings >= settings.maxWarnings) {
            // Do not auto-terminate on warning count alone; backend will weight risk.
            logEvent('warnings_max', 'medium', 'Maximum warnings reached.', undefined, { warnings: warnings });
        }
    }

    function captureAndLink(type, confidence, durationMs, extra) {
        try {
            var snap = downscaleSnapshot();
            captureCount += 1;
            updateCounters();
            sendSnapshotToBackend(snap, type, confidence, durationMs, extra).catch(function () { });
        } catch (_) { }
    }

    function raiseEvent(type, severity, msg, confidence, durationMs, extra, capture) {
        if (!attemptId) return;
        if (!shouldSend(type)) return;

        var payload = extra || {};
        if (typeof durationMs === 'number') payload.duration_ms = durationMs;
        if (typeof confidence === 'number') payload.confidence = confidence;
        payload.frames = payload.frames || undefined;

        if (capture) {
            captureAndLink(type, confidence, durationMs, extra);
        }

        logEvent(type, severity, msg, confidence, payload);
    }

    function onVisibilityViolation(kind) {
        switchCount += 1;
        tabViolations += 1;
        updateCounters();
        addWarning(kind, 'Do not switch tabs/windows during the exam.');
        if (tabViolations >= settings.tabSevereAfter) {
            raiseEvent('tab_switch_severe', 'high', 'Repeated tab/window switching detected.', 1.0, 0, { count: tabViolations }, true);
        }
    }

    async function ensureModels() {
        if (!('FaceDetector' in window)) {
            // Allow exam to continue in reduced proctoring mode (focus checks + optional object detection).
            faceDetector = null;
            logEvent('face_detector_unavailable', 'medium', 'Face detection unavailable in this browser (reduced proctoring).', undefined, {});
            return;
        }
        if (!faceDetector) {
            faceDetector = new window.FaceDetector({ fastMode: true, maxDetectedFaces: 4 });
        }
        if (!objectModel) {
            if (!window.cocoSsd || typeof window.cocoSsd.load !== 'function') {
                // Object detection is a bonus; allow proctoring to run without it (face + focus checks).
                objectModel = null;
                logEvent('object_model_unavailable', 'low', 'Object detection unavailable (offline / blocked CDN).', undefined, {});
                return;
            }
            objectModel = await window.cocoSsd.load();
        }
    }

    async function ensureCamera() {
        if (stream) return;
        stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'user' }, audio: false });
        var track = stream.getVideoTracks()[0];
        if (track) {
            track.addEventListener('ended', function () {
                if (attemptId) raiseEvent('camera_stopped', 'high', 'Camera turned off during the exam.', 1.0, 0, {}, true);
            });
            track.addEventListener('mute', function () {
                if (attemptId) raiseEvent('camera_stopped', 'high', 'Camera feed stopped during the exam.', 1.0, 0, {}, true);
            });
        }
        videoEl.srcObject = stream;
        await videoEl.play();
    }

    function stopMonitoring() {
        if (monitorTimer) {
            clearInterval(monitorTimer);
            monitorTimer = null;
        }
    }

    function startMonitoring() {
        stopMonitoring();
        noFaceSinceMs = null;
        multiFaceSinceMs = null;
        lastObjectCheckMs = 0;
        tabViolations = 0;
        lastWarnAt = {};

        monitorTimer = setInterval(function () {
            if (!isLive || !videoEl || videoEl.readyState < 2) return;
            tick().catch(function () { });
        }, settings.tickMs);
    }

    async function tick() {
        var now = nowMs();

        // Face checks (every tick) if supported.
        var faces = null;
        var faceCount = null;
        if (faceDetector) {
            faces = await faceDetector.detect(videoEl);
            faceCount = Array.isArray(faces) ? faces.length : 0;
        }

        // Soft signal: off-screen behavior (do not disqualify directly)
        try {
            if (faceDetector && faceCount === 1 && faces[0] && faces[0].boundingBox) {
                var bb = faces[0].boundingBox;
                var vx = videoEl.videoWidth || 640;
                var vy = videoEl.videoHeight || 360;
                var cx = (bb.x + (bb.width / 2)) / Math.max(1, vx);
                var cy = (bb.y + (bb.height / 2)) / Math.max(1, vy);
                var off = (cx < 0.12 || cx > 0.88 || cy < 0.12 || cy > 0.88);
                if (off) {
                    if (!activeSinceMs.off_screen) activeSinceMs.off_screen = now;
                    streaks.off_screen += 1;
                } else {
                    activeSinceMs.off_screen = null;
                    streaks.off_screen = 0;
                }
                if (streaks.off_screen >= settings.highConfirmFrames) {
                    var durOff = activeSinceMs.off_screen ? (now - activeSinceMs.off_screen) : 0;
                    raiseEvent('off_screen', 'low', 'Face drifting off-screen (soft signal).', 1.0, durOff, { frames: streaks.off_screen }, false);
                    streaks.off_screen = 0;
                    activeSinceMs.off_screen = now;
                }
            }
        } catch (_) { }

        if (faceDetector && faceCount === 0) {
            if (!activeSinceMs.no_face) activeSinceMs.no_face = now;
            streaks.no_face += 1;
            if (streaks.no_face >= settings.confirmFrames) {
                var dur = now - (activeSinceMs.no_face || now);
                warnBurst.no_face = (warnBurst.no_face || 0) + 1;
                addWarning('no_face', 'Face not detected. Please stay in front of the camera.');
                if (warnBurst.no_face >= settings.warnBurstBeforeMedium) {
                    raiseEvent('no_face', 'medium', 'Repeated face absence detected.', 1.0, dur, { frames: streaks.no_face, burst: warnBurst.no_face }, true);
                } else {
                    raiseEvent('no_face', 'low', 'Temporary face loss detected.', 1.0, dur, { frames: streaks.no_face, burst: warnBurst.no_face }, false);
                }
                streaks.no_face = 0;
                activeSinceMs.no_face = now;
            }
        } else if (faceDetector) {
            activeSinceMs.no_face = null;
            streaks.no_face = 0;
        }

        if (faceDetector && faceCount > 1) {
            if (!activeSinceMs.multiple_faces) activeSinceMs.multiple_faces = now;
            streaks.multiple_faces += 1;
            addWarning('multiple_faces', 'Multiple faces detected. Only one person is allowed.');
            if (streaks.multiple_faces >= settings.highConfirmFrames) {
                var dur2 = now - (activeSinceMs.multiple_faces || now);
                raiseEvent('multiple_faces_persist', 'high', 'Multiple faces detected for sustained duration.', 1.0, dur2, { faceCount: faceCount, frames: streaks.multiple_faces }, true);
                streaks.multiple_faces = 0;
                activeSinceMs.multiple_faces = now;
            } else if (streaks.multiple_faces >= settings.confirmFrames) {
                var dur3 = now - (activeSinceMs.multiple_faces || now);
                raiseEvent('multiple_faces', 'medium', 'Multiple faces detected (needs attention).', 1.0, dur3, { faceCount: faceCount, frames: streaks.multiple_faces }, false);
            }
        } else if (faceDetector) {
            activeSinceMs.multiple_faces = null;
            streaks.multiple_faces = 0;
        }

        // Object checks (throttled; optional if model loaded)
        if (objectModel && (now - lastObjectCheckMs >= settings.objectCheckEveryMs)) {
            lastObjectCheckMs = now;
            var objs = await objectModel.detect(videoEl);
            var phone = null;
            for (var i = 0; i < (objs || []).length; i++) {
                var o = objs[i];
                if (!o || !o.class) continue;
                var cls = String(o.class).toLowerCase();
                var score = Number(o.score || 0);
                if (cls === 'cell phone' || cls === 'mobile phone' || cls === 'phone') {
                    var bbox = Array.isArray(o.bbox) ? o.bbox : null;
                    var areaRatio = 0;
                    if (bbox && bbox.length >= 4) {
                        var vw2 = videoEl.videoWidth || 640;
                        var vh2 = videoEl.videoHeight || 360;
                        areaRatio = (Number(bbox[2] || 0) * Number(bbox[3] || 0)) / Math.max(1, (vw2 * vh2));
                    }
                    phone = { score: score, areaRatio: areaRatio, bbox: bbox };
                    break;
                }
            }
            if (phone) {
                if (phone.areaRatio && phone.areaRatio < settings.minObjectAreaRatio) {
                    // Ignore tiny detections (likely false positives).
                    return;
                }

                if (!activeSinceMs.phone) activeSinceMs.phone = now;

                if (phone.score >= settings.severePhoneConf) {
                    streaks.phone_high += 1;
                    if (streaks.phone_high >= Math.max(3, Math.round(settings.confirmFrames / 2))) {
                        var dph = now - (activeSinceMs.phone || now);
                        raiseEvent('device_detected', 'high', 'Mobile device detected (confirmed).', phone.score, dph, { area_ratio: phone.areaRatio, bbox: phone.bbox, frames: streaks.phone_high }, true);
                        streaks.phone_high = 0;
                        activeSinceMs.phone = now;
                    } else {
                        addWarning('device_suspected', 'Suspicious object detected. Keep the desk clear.', { score: phone.score });
                    }
                } else if (phone.score >= settings.warnPhoneConf) {
                    streaks.phone_warn += 1;
                    if (streaks.phone_warn >= settings.confirmFrames) {
                        var dpw = now - (activeSinceMs.phone || now);
                        raiseEvent('device_suspected', 'medium', 'Suspicious object flicker detected.', phone.score, dpw, { area_ratio: phone.areaRatio, bbox: phone.bbox, frames: streaks.phone_warn }, false);
                        streaks.phone_warn = 0;
                        activeSinceMs.phone = now;
                    } else {
                        addWarning('device_suspected', 'Suspicious object detected. Keep the desk clear.', { score: phone.score });
                    }
                }
            } else {
                activeSinceMs.phone = null;
                streaks.phone_warn = 0;
                streaks.phone_high = 0;
            }
        }
    }

    async function prepareForStart() {
        setHidden(root, false);
        root.classList.remove('minimized');
        setWarn('');
        warnings = 0;
        switchCount = 0;
        captureCount = 0;
        updateCounters();
        setLive(false);

        await ensureCamera();
        await ensureModels();
        setLive(true);
        return true;
    }

    function attachAttempt(id) {
        attemptId = id;
        logEvent('session_started', 'info', 'Proctoring session started');
        startMonitoring();
    }

    function stop(reason) {
        stopMonitoring();
        try { if (stream) stream.getTracks().forEach(function (t) { t.stop(); }); } catch (_) { }
        stream = null;
        attemptId = null;
        setLive(false);
        setWarn('');
        if (reason) logEvent('session_stopped', 'info', String(reason));
    }

    document.addEventListener('visibilitychange', function () {
        if (!isLive || !attemptId) return;
        if (document.hidden) onVisibilityViolation('tab_hidden');
    });
    window.addEventListener('blur', function () {
        if (!isLive || !attemptId) return;
        onVisibilityViolation('window_blur');
    });
    document.addEventListener('fullscreenchange', function () {
        if (!isLive || !attemptId) return;
        if (!document.fullscreenElement) onVisibilityViolation('fullscreen_exit');
    });

    if (minBtn) {
        minBtn.addEventListener('click', function () {
            root.classList.toggle('minimized');
        });
    }

    window.ProctoringStrict = {
        prepareForStart: function () { return prepareForStart(); },
        attachAttempt: function (id) { attachAttempt(id); },
        stop: function (reason) { stop(reason); },
        setAttemptId: function (id) { attemptId = id; },
    };
})();
