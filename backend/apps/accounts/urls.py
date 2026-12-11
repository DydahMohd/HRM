from django.urls import path
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie

from apps.accounts.api import (
    CsrfTokenView,
    LoginView,
    LogoutView,
    PasswordResetConfirmView,
    PasswordResetRequestView,
    RefreshView,
)


def csrf_protected(view):
    protected_view = csrf_protect(view)
    if hasattr(protected_view, "csrf_exempt"):
        delattr(protected_view, "csrf_exempt")
    return protected_view


urlpatterns = [
    path("csrf/", ensure_csrf_cookie(CsrfTokenView.as_view()), name="csrf-token"),
    path("login/", csrf_protected(LoginView.as_view()), name="login"),
    path("refresh/", csrf_protected(RefreshView.as_view()), name="token-refresh"),
    path("logout/", csrf_protected(LogoutView.as_view()), name="logout"),
    path("password-reset/", csrf_protected(PasswordResetRequestView.as_view()), name="password-reset"),
    path(
        "password-reset/confirm/",
        csrf_protected(PasswordResetConfirmView.as_view()),
        name="password-reset-confirm",
    ),
]
