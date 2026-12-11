from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from rest_framework.test import APIClient
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken, UntypedToken

from apps.core.test_utils import create_member, create_organization

User = get_user_model()


class AuthenticationApiTests(TestCase):
    def setUp(self):
        cache.clear()
        self.organization = create_organization()
        self.user, _membership = create_member(
            self.organization,
            "admin@example.test",
            "super_administrator",
            first_name="Sam",
            last_name="Admin",
        )
        self.client = APIClient()

    def login(self):
        return self.client.post(
            "/api/v1/auth/login/",
            {
                "email": self.user.email,
                "password": "T3st-Password-Only-For-Suites!",
                "organization_slug": self.organization.slug,
            },
            format="json",
        )

    def test_login_returns_access_token_and_httponly_refresh_cookie(self):
        response = self.login()

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertNotIn("refresh", response.data)
        self.assertEqual(response.data["user"]["email"], self.user.email)
        self.assertEqual(response.data["user"]["roles"], ["Super Administrator"])
        cookie = response.cookies["smarthr_refresh"]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertNotIn("password", response.data["user"])
        self.assertNotIn("password", str(response.data))

    def test_invalid_credentials_do_not_issue_tokens(self):
        response = self.client.post(
            "/api/v1/auth/login/",
            {"email": self.user.email, "password": "incorrect"},
            format="json",
        )

        self.assertEqual(response.status_code, 401)
        self.assertNotIn("access", response.data)
        self.assertNotIn("smarthr_refresh", response.cookies)

    def test_refresh_rotates_and_logout_blacklists_the_refresh_token(self):
        login = self.login()
        self.client.cookies["smarthr_refresh"] = login.cookies["smarthr_refresh"].value
        old_token = self.client.cookies["smarthr_refresh"].value
        old_jti = UntypedToken(old_token)["jti"]

        refreshed = self.client.post("/api/v1/auth/refresh/", {}, format="json")
        self.assertEqual(refreshed.status_code, 200)
        new_token = refreshed.cookies["smarthr_refresh"].value
        self.assertNotEqual(old_token, new_token)
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=old_jti).exists())

        self.client.cookies["smarthr_refresh"] = new_token
        new_jti = UntypedToken(new_token)["jti"]
        logout = self.client.post("/api/v1/auth/logout/", {}, format="json")
        self.assertEqual(logout.status_code, 204)
        self.assertIn("smarthr_refresh", logout.cookies)
        self.assertEqual(logout.cookies["smarthr_refresh"]["max-age"], 0)
        self.assertTrue(BlacklistedToken.objects.filter(token__jti=new_jti).exists())
        self.assertGreaterEqual(OutstandingToken.objects.filter(user=self.user).count(), 2)

    def test_csrf_is_required_for_cookie_auth_endpoints(self):
        client = Client(enforce_csrf_checks=True)
        payload = {
            "email": self.user.email,
            "password": "T3st-Password-Only-For-Suites!",
            "organization_slug": self.organization.slug,
        }
        rejected = client.post("/api/v1/auth/login/", payload, content_type="application/json")
        self.assertEqual(rejected.status_code, 403)

        client.get("/api/v1/auth/csrf/")
        csrf = client.cookies["csrftoken"].value
        accepted = client.post(
            "/api/v1/auth/login/",
            payload,
            content_type="application/json",
            HTTP_X_CSRFTOKEN=csrf,
        )
        self.assertEqual(accepted.status_code, 200)

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_password_reset_is_non_enumerating_and_changes_password(self):
        login = self.login()
        unknown = self.client.post(
            "/api/v1/auth/password-reset/",
            {"email": "missing@example.test"},
            format="json",
        )
        existing = self.client.post(
            "/api/v1/auth/password-reset/",
            {"email": self.user.email},
            format="json",
        )

        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(unknown.data, existing.data)
        self.assertEqual(len(mail.outbox), 1)
        reset_url = next(
            line for line in mail.outbox[0].body.splitlines() if "/reset-password?" in line
        )
        query = parse_qs(urlparse(reset_url).query)
        response = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {
                "uid": query["uid"][0],
                "token": query["token"][0],
                "new_password": "N3w-Password-For-SmartHR!",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("N3w-Password-For-SmartHR!"))
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        old_access = self.client.get("/api/v1/dashboard/summary/")
        self.assertEqual(old_access.status_code, 401)

    def test_refresh_is_rejected_after_membership_is_suspended(self):
        login = self.login()
        self.client.cookies["smarthr_refresh"] = login.cookies["smarthr_refresh"].value
        membership = self.user.memberships.get(organization=self.organization)
        membership.status = "suspended"
        membership.save(update_fields=["status", "updated_at"])

        response = self.client.post("/api/v1/auth/refresh/", {}, format="json")

        self.assertEqual(response.status_code, 401)

    def test_password_reset_rejects_weak_password_and_invalid_token(self):
        response = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {"uid": "invalid", "token": "invalid", "new_password": "short"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("token", response.data)
