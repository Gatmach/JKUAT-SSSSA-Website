
from urllib.parse import urlencode

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

def send_account_activation_email(user):
    """Send an account activation link to an inactive user."""

    if user.is_active:
        return False

    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)

    query = urlencode({
        "uid": uid,
        "token": token,
    })

    activation_url = (
        f"{settings.FRONTEND_URL.rstrip('/')}/activate-account?{query}"
    )

    subject = "Activate your JKUAT-SSSSA account"

    message = (
        f"Hello {user.first_name},\n\n"
        "Your JKUAT-SSSSA membership application has been approved, "
        "and an account has been created for you.\n\n"
        "Set your password and activate your account using this link:\n"
        f"{activation_url}\n\n"
        "This link expires in one hour and can only be used once.\n\n"
        "If you did not submit this application, please contact "
        "the JKUAT-SSSSA administration."
    )

    return send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )