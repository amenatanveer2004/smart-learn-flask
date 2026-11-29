document.addEventListener('DOMContentLoaded', function () {
    var form = document.getElementById('add-video-form');
    if (!form) {
        return;
    }

    var showBtn = document.querySelector('[data-show-add-video]');
    var hideBtn = document.querySelector('[data-hide-add-video]');

    if (showBtn) {
        showBtn.addEventListener('click', function () {
            form.classList.remove('hidden');
        });
    }

    if (hideBtn) {
        hideBtn.addEventListener('click', function () {
            form.classList.add('hidden');
        });
    }
});