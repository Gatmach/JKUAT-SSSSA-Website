from django.contrib import admin
from django.urls import path, include

from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)

from accounts.views import (
    ActivateAccountView,
    ResendActivationEmailView,
    LogoutView,
    CurrentUserView,
)

urlpatterns = [
    path("admin/", admin.site.urls),
    path(
        "api/accounts/me/",
        CurrentUserView.as_view(),
        name="account-me",
    ),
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
    path(
        "api/accounts/login/",
        TokenObtainPairView.as_view(),
        name="token-obtain-pair",
    ),
    path(
        "api/accounts/token/refresh/",
        TokenRefreshView.as_view(),
        name="token-refresh",
    ),
    path(
        "api/accounts/logout/",
        LogoutView.as_view(),
        name="account-logout",
    ),
    path(
    "api/events/",
    include("events.urls"),
    ),
    path(
        "api/memberships/",
        include("memberships.urls"),
    ),
]