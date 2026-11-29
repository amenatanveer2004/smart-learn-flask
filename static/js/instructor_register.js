document.addEventListener('DOMContentLoaded', function () {
    var form = document.getElementById('registerForm');
    var errorBox = document.getElementById('error-message');
    if (!form || !errorBox) {
        return;
    }

    form.addEventListener('submit', function (e) {
        var pass = document.getElementById('password').value;
        var confirmPass = document.getElementById('confirm-password').value;

        if (pass !== confirmPass) {
            e.preventDefault();
            errorBox.textContent = 'Passwords do not match.';
            errorBox.classList.remove('hidden');
        } else {
            errorBox.classList.add('hidden');
        }
    });
});