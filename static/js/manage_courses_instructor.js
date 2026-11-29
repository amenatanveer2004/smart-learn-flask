document.addEventListener('DOMContentLoaded', function () {
    var form = document.getElementById('create-course-form');
    if (!form) {
        return;
    }

    var showBtn = document.querySelector('[data-show-create-course]');
    var hideBtn = document.querySelector('[data-hide-create-course]');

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