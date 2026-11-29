// register_validation.js - Client-side validation for registration form

document.addEventListener('DOMContentLoaded', function () {
    const form = document.getElementById('registerForm');
    const errorBox = document.getElementById('error-message');

    form.addEventListener('submit', function (e) {
        const errors = validateForm();
        if (errors.length > 0) {
            e.preventDefault();
            errorBox.textContent = errors.join(' ');
            errorBox.style.display = 'block';
        } else {
            errorBox.style.display = 'none';
        }
    });

    // Real-time validation on blur
    const fields = ['fullname', 'email', 'username', 'password', 'confirm-password'];
    fields.forEach(fieldId => {
        const field = document.getElementById(fieldId);
        field.addEventListener('blur', function () {
            const error = validateField(fieldId);
            if (error) {
                showFieldError(fieldId, error);
            } else {
                clearFieldError(fieldId);
            }
        });
    });
});

function validateForm() {
    const errors = [];
    const fields = ['fullname', 'email', 'username', 'password', 'confirm-password'];

    fields.forEach(fieldId => {
        const error = validateField(fieldId);
        if (error) {
            errors.push(error);
        }
    });

    return errors;
}

function validateField(fieldId) {
    const field = document.getElementById(fieldId);
    const value = field.value.trim();

    switch (fieldId) {
        case 'fullname':
            if (!value) return 'Full name is required.';
            if (value.length > 100) return 'Full name must be 100 characters or less.';
            if (!/^[a-zA-Z\s]+$/.test(value)) return 'Full name can only contain letters and spaces.';
            break;

        case 'email':
            if (!value) return 'Email is required.';
            if (value.length > 120) return 'Email must be 120 characters or less.';
            const emailRegex = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
            if (!emailRegex.test(value)) return 'Please enter a valid email address.';
            break;

        case 'username':
            if (!value) return 'Username is required.';
            if (value.length > 80) return 'Username must be 80 characters or less.';
            if (!/^[a-zA-Z0-9_]+$/.test(value)) return 'Username can only contain letters, numbers, and underscores.';
            break;

        case 'password':
            if (!value) return 'Password is required.';
            if (value.length < 8) return 'Password must be at least 8 characters long.';
            if (!/(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&])[A-Za-z\d@$!%*?&]/.test(value)) {
                return 'Password must contain at least one uppercase letter, one lowercase letter, one number, and one special character.';
            }
            break;

        case 'confirm-password':
            const password = document.getElementById('password').value;
            if (!value) return 'Please confirm your password.';
            if (value !== password) return 'Passwords do not match.';
            break;
    }

    return null;
}

function showFieldError(fieldId, error) {
    const field = document.getElementById(fieldId);
    let errorElement = field.parentNode.querySelector('.field-error');
    if (!errorElement) {
        errorElement = document.createElement('div');
        errorElement.className = 'field-error';
        errorElement.style.color = 'red';
        errorElement.style.fontSize = '0.9em';
        errorElement.style.marginTop = '5px';
        field.parentNode.appendChild(errorElement);
    }
    errorElement.textContent = error;
}

function clearFieldError(fieldId) {
    const field = document.getElementById(fieldId);
    const errorElement = field.parentNode.querySelector('.field-error');
    if (errorElement) {
        errorElement.remove();
    }
}
