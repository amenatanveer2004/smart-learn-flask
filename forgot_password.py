"""
Forgot Password Backend Module

This module handles the forgot password functionality for the SmartLearn LMS.
It provides routes for users to reset their passwords via email.
"""

from flask import Blueprint, render_template, request, redirect, url_for
from models import db, User

# Create Blueprint for forgot password routes
forgot_password_bp = Blueprint('forgot_password', __name__)


@forgot_password_bp.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    """
    Handle forgot password requests.
    
    GET: Display the forgot password form
    POST: Process the password reset request
    """
    if request.method == 'POST':
        email = request.form.get('email')
        
        if not email:
            return render_template('forgot_password.html', error='Email address is required')
        
        # Check if user exists with this email
        user = User.query.filter_by(email=email).first()
        
        if not user:
            # For security reasons, don't reveal if email exists or not
            # Show same message whether email exists or not
            return render_template('forgot_password.html', 
                                    success='If an account exists with this email, you will receive password reset instructions shortly.')
        
        # In a production application, you would:
        # 1. Generate a unique reset token
        # 2. Store it in the database with expiration time
        # 3. Send an email with the reset link containing the token
        # 4. User clicks link and is taken to a reset form
        
        # For now, we'll show a success message
        return render_template('forgot_password.html', 
                                success='If an account exists with this email, you will receive password reset instructions shortly.')
    
    return render_template('forgot_password.html')


@forgot_password_bp.route('/reset_password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    """
    Handle password reset with token.
    
    This is a placeholder for the actual password reset functionality.
    In production, you would:
    1. Validate the token
    2. Check if token is expired
    3. Show password reset form
    4. Update the user's password
    """
    # Placeholder - implement token validation and password reset
    return render_template('forgot_password.html', 
                          error='Password reset functionality is under development. Please contact support.')
