document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-progress]').forEach(function (el) {
        var value = Number(el.dataset.progress || 0);
        if (Number.isNaN(value)) {
            value = 0;
        }
        value = Math.max(0, Math.min(100, value));
        el.style.width = value + '%';
    });

    document.querySelectorAll('[data-confirm]').forEach(function (el) {
        var prompt = el.dataset.confirm || 'Are you sure?';
        if (el.tagName === 'FORM') {
            el.addEventListener('submit', function (event) {
                if (!window.confirm(prompt)) {
                    event.preventDefault();
                }
            });
        } else {
            el.addEventListener('click', function (event) {
                if (!window.confirm(prompt)) {
                    event.preventDefault();
                }
            });
        }
    });

    document.querySelectorAll('[data-toggle-target]').forEach(function (trigger) {
        trigger.addEventListener('click', function () {
            var selector = trigger.dataset.toggleTarget;
            var action = trigger.dataset.toggleAction || 'toggle';
            var target = document.querySelector(selector);
            if (!target) {
                return;
            }

            if (action === 'show') {
                target.classList.remove('hidden');
            } else if (action === 'hide') {
                target.classList.add('hidden');
            } else {
                target.classList.toggle('hidden');
            }
        });
    });

    document.querySelectorAll('img[data-fallback-src]').forEach(function (img) {
        img.addEventListener('error', function () {
            if (img.src !== img.dataset.fallbackSrc) {
                img.src = img.dataset.fallbackSrc;
            }
        });
    });

    document.querySelectorAll('select[data-redirect-onchange="true"]').forEach(function (sel) {
        sel.addEventListener('change', function () {
            if (sel.value) {
                window.location.href = sel.value;
            }
        });
    });

    var searchInput = document.querySelector('[data-course-search-input]');
    if (searchInput) {
        var containers = document.querySelectorAll('[data-course-search-target]');
        searchInput.addEventListener('keyup', function () {
            var term = searchInput.value.toLowerCase().trim();
            containers.forEach(function (container) {
                container.querySelectorAll('.course-card').forEach(function (card) {
                    var titleEl = card.querySelector('h3');
                    var title = titleEl ? titleEl.textContent.toLowerCase() : '';
                    card.classList.toggle('hidden', !title.includes(term));
                });
            });
        });
    }
});