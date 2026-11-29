/* Frontend-only demo instructor view:
   Reads proctoring attempts/events from localStorage and renders them.
*/

(function () {
    function safeJsonParse(text, fallback) {
        try { return JSON.parse(text); } catch (_) { return fallback; }
    }

    function storageGet(key, fallback) {
        return safeJsonParse(localStorage.getItem(key) || '', fallback);
    }

    function formatTs(iso) {
        try {
            var d = new Date(iso);
            return d.toLocaleString();
        } catch (_) {
            return iso || '';
        }
    }

    var attemptList = document.querySelector('[data-attempt-list]');
    var eventList = document.querySelector('[data-event-list]');
    var emptyAttempts = document.querySelector('[data-proctor-empty]');
    var emptyEvents = document.querySelector('[data-event-empty]');
    var clearBtn = document.querySelector('[data-proctor-clear]');
    var actionsBar = document.querySelector('[data-review-actions]');
    var cleanBtn = document.querySelector('[data-decision-clean]');
    var disqBtn = document.querySelector('[data-decision-disqualify]');
    var decisionLabel = document.querySelector('[data-decision-label]');

    if (!attemptList || !eventList) return;

    var selectedAttemptId = null;

    function decisionGetAll() {
        return storageGet('proctor_decisions_demo', {});
    }

    function decisionSet(attemptId, value) {
        var map = decisionGetAll();
        map[attemptId] = {
            value: value,
            ts: new Date().toISOString()
        };
        localStorage.setItem('proctor_decisions_demo', JSON.stringify(map));
    }

    function decisionGet(attemptId) {
        var map = decisionGetAll();
        return map[attemptId] || null;
    }

    function groupEventsByAttempt(events) {
        var map = {};
        events.forEach(function (ev) {
            if (!ev || !ev.attemptId) return;
            if (!map[ev.attemptId]) map[ev.attemptId] = [];
            map[ev.attemptId].push(ev);
        });
        return map;
    }

    function countAlerts(events) {
        return events.filter(function (e) { return e.type === 'motion_spike'; }).length;
    }

    function renderAttempts() {
        var attempts = storageGet('proctor_attempts_demo', []);
        var events = storageGet('proctor_events_demo', []);
        var eventsByAttempt = groupEventsByAttempt(events);
        var decisions = decisionGetAll();

        attemptList.innerHTML = '';

        if (!attempts || attempts.length === 0) {
            if (emptyAttempts) emptyAttempts.classList.remove('hidden');
            if (emptyEvents) emptyEvents.textContent = 'No attempts yet.';
            eventList.classList.add('hidden');
            emptyEvents.classList.remove('hidden');
            return;
        }
        if (emptyAttempts) emptyAttempts.classList.add('hidden');

        attempts.forEach(function (att) {
            var attemptId = att.attemptId;
            var attEvents = (eventsByAttempt[attemptId] || []).slice().sort(function (a, b) {
                return String(b.ts || '').localeCompare(String(a.ts || ''));
            });
            var alerts = countAlerts(attEvents);
            var meta = att.meta || {};
            var decision = decisions[attemptId] ? decisions[attemptId].value : null;

            var item = document.createElement('div');
            item.className = 'attempt-item' + (attemptId === selectedAttemptId ? ' active' : '');
            item.tabIndex = 0;
            item.setAttribute('role', 'button');

            item.innerHTML =
                '<div class="attempt-top">' +
                '  <div class="attempt-id">' + attemptId + '</div>' +
                '  <div class="attempt-ts">' + formatTs(att.createdAt) + '</div>' +
                '</div>' +
                '<div class="attempt-meta">' +
                '  Course: ' + (meta.courseId || '—') + ' • Exam: ' + (meta.examId || '—') +
                '</div>' +
                '<div class="attempt-badges">' +
                '  <span class="badge">Events: ' + attEvents.length + '</span>' +
                '  <span class="badge' + (alerts ? ' alert' : '') + '">Motion: ' + alerts + '</span>' +
                (decision === 'disqualified' ? '  <span class="badge alert">DISQUALIFIED</span>' : '') +
                (decision === 'clean' ? '  <span class="badge">CLEAN</span>' : '') +
                '</div>';

            item.addEventListener('click', function () {
                selectedAttemptId = attemptId;
                renderAttempts();
                renderEvents(attemptId);
            });
            item.addEventListener('keydown', function (e) {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    item.click();
                }
            });

            attemptList.appendChild(item);
        });

        if (!selectedAttemptId) {
            selectedAttemptId = attempts[0].attemptId;
        }
        renderEvents(selectedAttemptId);
        renderAttemptsSelection();
    }

    function renderAttemptsSelection() {
        attemptList.querySelectorAll('.attempt-item').forEach(function (el) {
            var isActive = el.querySelector('.attempt-id') && el.querySelector('.attempt-id').textContent === selectedAttemptId;
            el.classList.toggle('active', isActive);
        });
    }

    function renderEvents(attemptId) {
        var events = storageGet('proctor_events_demo', []);
        var filtered = events.filter(function (e) { return e.attemptId === attemptId; });
        filtered.sort(function (a, b) { return String(b.ts || '').localeCompare(String(a.ts || '')); });

        eventList.innerHTML = '';
        if (actionsBar) actionsBar.classList.remove('hidden');

        var d = decisionGet(attemptId);
        if (decisionLabel) {
            if (!d) {
                decisionLabel.textContent = 'Decision: —';
            } else {
                decisionLabel.textContent = 'Decision: ' + d.value.toUpperCase() + ' • ' + formatTs(d.ts);
            }
        }
        if (!filtered || filtered.length === 0) {
            emptyEvents.textContent = 'No events for this attempt.';
            emptyEvents.classList.remove('hidden');
            eventList.classList.add('hidden');
            return;
        }
        emptyEvents.classList.add('hidden');
        eventList.classList.remove('hidden');

        filtered.forEach(function (ev) {
            var item = document.createElement('div');
            item.className = 'event-item';

            var detail = '';
            if (ev.type === 'motion_spike') {
                detail = 'Motion score: ' + (ev.score != null ? ev.score : '—') + (ev.reason ? ' • ' + ev.reason : '');
            } else if (ev.type === 'session_error') {
                detail = ev.message || 'Error';
            } else if (ev.type === 'session_started') {
                detail = 'Proctoring started';
            } else if (ev.type === 'session_stopped') {
                detail = 'Proctoring stopped';
            } else {
                detail = '';
            }

            item.innerHTML =
                '<div class="event-top">' +
                '  <div class="event-type">' + (ev.type || 'event') + '</div>' +
                '  <div class="event-ts">' + formatTs(ev.ts) + '</div>' +
                '</div>' +
                (detail ? '<div class="event-body">' + detail + '</div>' : '');

            if (ev.snapshot) {
                var snap = document.createElement('div');
                snap.className = 'event-snap';
                var img = document.createElement('img');
                img.src = ev.snapshot;
                img.alt = 'Proctor snapshot';
                snap.appendChild(img);
                item.appendChild(snap);
            }

            eventList.appendChild(item);
        });
    }

    function clearDemo() {
        localStorage.removeItem('proctor_attempts_demo');
        localStorage.removeItem('proctor_events_demo');
        localStorage.removeItem('proctor_decisions_demo');
        selectedAttemptId = null;
        renderAttempts();
    }

    if (clearBtn) {
        clearBtn.addEventListener('click', function () {
            if (window.confirm('Clear demo proctoring data stored in this browser?')) {
                clearDemo();
            }
        });
    }

    if (cleanBtn) {
        cleanBtn.addEventListener('click', function () {
            if (!selectedAttemptId) return;
            decisionSet(selectedAttemptId, 'clean');
            renderAttempts();
            renderEvents(selectedAttemptId);
        });
    }

    if (disqBtn) {
        disqBtn.addEventListener('click', function () {
            if (!selectedAttemptId) return;
            if (window.confirm('Disqualify this attempt? (Demo only)')) {
                decisionSet(selectedAttemptId, 'disqualified');
                renderAttempts();
                renderEvents(selectedAttemptId);
            }
        });
    }

    renderAttempts();
})();
