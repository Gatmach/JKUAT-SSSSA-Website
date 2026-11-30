from django.contrib import admin
from django.urls import path

from accounts.views import ActivateAccountView
from accounts.views import (
    ActivateAccountView,
    ResendActivationEmailView,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path(
        "api/accounts/activate/",
        ActivateAccountView.as_view(),
        name="account-activate",
    ),
    path(
        "api/accounts/resend-activation/",
        ResendActivationEmailView.as_view(),
        name="account-resend-activation",
    ),
]