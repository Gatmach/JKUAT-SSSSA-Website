import re
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

from django.contrib import admin
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.contrib.auth.tokens import default_token_generator
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from rest_framework.test import APIClient

from .admin import CustomGroupAdmin, CustomUserAdmin
from .models import User

from memberships.models import (
    ApplicationReview,
    Membership,
    MembershipApplication,
)

from memberships.services import review_application


class UserManagerTests(TestCase):

    def test_create_user(self):
        user = User.objects.create_user(
            email="student@example.com",
            password="StrongPassword123!",
        )

        self.assertEqual(user.email, "student@example.com")
        self.assertTrue(user.check_password("StrongPassword123!"))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_create_superuser(self):
        superuser = User.objects.create_superuser(
            email="admin@example.com",
            password="StrongPassword123!",
        )

        self.assertTrue(superuser.is_staff)
        self.assertTrue(superuser.is_superuser)
        self.assertTrue(superuser.is_active)

    def test_email_is_required(self):
        with self.assertRaises(ValueError):
            User.objects.create_user(
                email="",
                password="StrongPassword123!",
        )

    def test_create_user_strips_email_whitespace(self):
        user = User.objects.create_user(
            email="  student@example.com  ",
            password="StrongPassword123!",
        )

        self.assertEqual(user.email, "student@example.com")
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)

    def test_email_uniqueness_is_case_insensitive(self):
        User.objects.create_user(
            email="student@example.com",
            password="StrongPassword123!",
        )

        with self.assertRaises(ValidationError):
            User.objects.create_user(
                email="STUDENT@EXAMPLE.COM",
                password="AnotherPassword123!",
            )

    def test_create_user_rejects_invalid_email(self):
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            User.objects.create_user(
                email="invalid-email",
                password="StrongPassword123!",
            )

    def test_create_superuser_must_be_active(self):
        with self.assertRaises(ValueError):
            User.objects.create_superuser(
                email="admin@example.com",
                password="StrongPassword123!",
                is_active=False,
            )

class CustomUserAdminPermissionTests(TestCase):

    def setUp(self):
        self.user_admin = CustomUserAdmin(User, admin.site)

    def test_ordinary_admin_cannot_manage_users(self):
        request = SimpleNamespace(
            user=SimpleNamespace(is_superuser=False)
        )

        self.assertFalse(
            self.user_admin.has_module_permission(request)
        )
        self.assertFalse(
            self.user_admin.has_view_permission(request)
        )
        self.assertFalse(
            self.user_admin.has_add_permission(request)
        )
        self.assertFalse(
            self.user_admin.has_change_permission(request)
        )
        self.assertFalse(
            self.user_admin.has_delete_permission(request)
        )

    def test_super_admin_can_manage_users(self):
        request = SimpleNamespace(
            user=SimpleNamespace(is_superuser=True)
        )

        self.assertTrue(
            self.user_admin.has_module_permission(request)
        )
        self.assertTrue(
            self.user_admin.has_view_permission(request)
        )
        self.assertTrue(
            self.user_admin.has_add_permission(request)
        )
        self.assertTrue(
            self.user_admin.has_change_permission(request)
        )
        self.assertTrue(
            self.user_admin.has_delete_permission(request)
        )


class CustomGroupAdminPermissionTests(TestCase):

    def setUp(self):
        self.group_admin = CustomGroupAdmin(Group, admin.site)

    def test_ordinary_admin_cannot_manage_groups(self):
        request = SimpleNamespace(
            user=SimpleNamespace(is_superuser=False)
        )

        self.assertFalse(
            self.group_admin.has_module_permission(request)
        )
        self.assertFalse(
            self.group_admin.has_view_permission(request)
        )
        self.assertFalse(
            self.group_admin.has_add_permission(request)
        )
        self.assertFalse(
            self.group_admin.has_change_permission(request)
        )
        self.assertFalse(
            self.group_admin.has_delete_permission(request)
        )

    def test_super_admin_can_manage_groups(self):
        request = SimpleNamespace(
            user=SimpleNamespace(is_superuser=True)
        )

        self.assertTrue(
            self.group_admin.has_module_permission(request)
        )
        self.assertTrue(
            self.group_admin.has_view_permission(request)
        )
        self.assertTrue(
            self.group_admin.has_add_permission(request)
        )
        self.assertTrue(
            self.group_admin.has_change_permission(request)
        )
        self.assertTrue(
            self.group_admin.has_delete_permission(request)
        )

class AccountActivationTests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.user = User.objects.create_user(
            email="activation@example.com",
            password=None,
            first_name="Test",
            last_name="Student",
            is_active=False,
        )

        self.uid = urlsafe_base64_encode(
            force_bytes(self.user.pk)
        )
        self.token = default_token_generator.make_token(self.user)

        self.url = reverse("account-activate")

        self.valid_password = "Cedar!River#Moon2026"

    def activate(self, token=None, **extra_data):
        data = {
            "uid": self.uid,
            "token": token or self.token,
            "password": self.valid_password,
            "confirm_password": self.valid_password,
        }
        data.update(extra_data)

        return self.client.post(self.url, data, format="json")

    def test_account_can_be_activated(self):
        response = self.activate()

        self.assertEqual(response.status_code, 200)

        self.user.refresh_from_db()

        self.assertTrue(self.user.is_active)
        self.assertTrue(
            self.user.check_password(self.valid_password)
        )

    def test_invalid_token_is_rejected(self):
        response = self.activate(token="invalid-token")

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_malformed_uid_is_rejected(self):
        response = self.activate(uid="%%%invalid%%%")

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_expired_token_is_rejected(self):
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            response = self.activate()

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_password_mismatch_is_rejected(self):
        response = self.activate(
            confirm_password="DifferentPassword123!"
        )

        self.assertEqual(response.status_code, 400)

        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)

    def test_activation_token_cannot_be_reused(self):
        first_response = self.activate()
        second_response = self.activate()

        self.assertEqual(first_response.status_code, 200)
        self.assertEqual(second_response.status_code, 400)

    def test_already_active_account_cannot_be_activated_again(self):
        self.user.is_active = True
        self.user.save(update_fields=["is_active"])

        response = self.activate()

        self.assertEqual(response.status_code, 400)

import re
from urllib.parse import urlparse, parse_qs

class MembershipAccountActivationIntegrationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.reviewer = User.objects.create_user(
            email="integration-reviewer@example.com",
            password="StrongPassword123!",
        )
        self.reviewer.groups.add(Group.objects.get(name="Administrator"))

        self.application = MembershipApplication.objects.create(
            first_name="Integration",
            last_name="Student",
            email="integration-student@example.com",
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=(
                MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
            ),
            registration_number="SC/2026/001",
            course="Computer Science",
            expected_graduation_year=2030,
        )

        self.activation_url = reverse("account-activate")
        self.password = "Cedar!River#Moon2026"

    def test_approved_application_account_can_be_activated(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            review_application(
                application_id=self.application.pk,
                reviewer=self.reviewer,
                decision=ApplicationReview.Decision.APPROVED,
            )

        self.application.refresh_from_db()
        user = self.application.user

        self.assertIsNotNone(user)
        self.assertFalse(user.is_active)
        self.assertFalse(user.has_usable_password())
        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)

        email = mail.outbox[0]
        self.assertEqual(email.to, [self.application.email])

        match = re.search(r"https?://\S+", email.body)
        self.assertIsNotNone(match)

        query = parse_qs(urlparse(match.group(0)).query)
        self.assertIn("uid", query)
        self.assertIn("token", query)

        response = self.client.post(
            self.activation_url,
            {
                "uid": query["uid"][0],
                "token": query["token"][0],
                "password": self.password,
                "confirm_password": self.password,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        user.refresh_from_db()
        self.application.refresh_from_db()

        self.assertTrue(user.is_active)
        self.assertTrue(user.check_password(self.password))
        self.assertEqual(self.application.user_id, user.pk)

class ResendActivationEmailTests(TestCase):

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.url = reverse("account-resend-activation")
        self.email = "resend@example.com"

        self.user = User.objects.create_user(
            email=self.email,
            password=None,
            first_name="Test",
            last_name="Student",
            is_active=False,
        )

        self.application = MembershipApplication.objects.create(
            first_name="Test",
            last_name="Student",
            email=self.email,
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=(
                MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
            ),
            registration_number="SC/2024/100",
            course="Computer Science",
            expected_graduation_year=2028,
            status=MembershipApplication.Status.APPROVED,
            user=self.user,
        )

    def resend(self, email=None):
        return self.client.post(
            self.url,
            {"email": email or self.email},
            format="json",
        )

    def test_eligible_inactive_account_receives_activation_email(self):
        response = self.resend()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.email])
        self.assertEqual(
            mail.outbox[0].subject,
            "Activate your JKUAT-SSSSA account",
        )

    def test_unknown_email_receives_generic_response(self):
        response = self.resend("unknown@example.com")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["detail"],
            "If an eligible inactive account exists for that email, "
            "an activation link will be sent.",
        )
        self.assertEqual(len(mail.outbox), 0)

    def test_active_account_does_not_receive_email(self):
        self.user.is_active = True
        self.user.save(update_fields=["is_active"])

        response = self.resend()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_account_without_approved_application_receives_no_email(self):
        self.application.status = MembershipApplication.Status.REJECTED
        self.application.save(update_fields=["status"])

        response = self.resend()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_email_throttle_limits_repeated_requests(self):
        for _ in range(3):
            response = self.resend()
            self.assertEqual(response.status_code, 200)

        response = self.resend()

        self.assertEqual(response.status_code, 429)
        self.assertEqual(len(mail.outbox), 3)

class JWTAuthenticationTests(TestCase):

    def setUp(self):
        self.client = APIClient()

        self.password = "StrongPassword123!"

        self.user = User.objects.create_user(
            email="jwt@example.com",
            password=self.password,
            is_active=True,
        )

        self.login_url = reverse("token-obtain-pair")
        self.refresh_url = reverse("token-refresh")
        self.logout_url = reverse("account-logout")

    def login(self, email=None, password=None):
        return self.client.post(
            self.login_url,
            {
                "email": email or self.user.email,
                "password": password or self.password,
            },
            format="json",
        )

    def test_user_can_login_with_email_and_password(self):
        response = self.login()

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

    def test_invalid_password_is_rejected(self):
        response = self.login(password="WrongPassword123!")

        self.assertEqual(response.status_code, 401)

    def test_unknown_email_is_rejected(self):
        response = self.login(email="unknown@example.com")

        self.assertEqual(response.status_code, 401)

    def test_inactive_user_cannot_login(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])

        response = self.login()

        self.assertEqual(response.status_code, 401)

    def test_refresh_token_returns_new_tokens(self):
        login_response = self.login()
        refresh = login_response.data["refresh"]

        response = self.client.post(
            self.refresh_url,
            {"refresh": refresh},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

    def test_rotated_refresh_token_cannot_be_reused(self):
        login_response = self.login()
        original_refresh = login_response.data["refresh"]

        first_response = self.client.post(
            self.refresh_url,
            {"refresh": original_refresh},
            format="json",
        )

        self.assertEqual(first_response.status_code, 200)

        second_response = self.client.post(
            self.refresh_url,
            {"refresh": original_refresh},
            format="json",
        )

        self.assertEqual(second_response.status_code, 401)

    def test_authenticated_user_can_logout(self):
        login_response = self.login()

        access = login_response.data["access"]
        refresh = login_response.data["refresh"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}"
        )

        response = self.client.post(
            self.logout_url,
            {"refresh": refresh},
            format="json",
        )

        self.assertEqual(response.status_code, 205)

    def test_logged_out_refresh_token_cannot_be_reused(self):
        login_response = self.login()

        access = login_response.data["access"]
        refresh = login_response.data["refresh"]

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {access}"
        )

        logout_response = self.client.post(
            self.logout_url,
            {"refresh": refresh},
            format="json",
        )

        self.assertEqual(logout_response.status_code, 205)

        refresh_response = self.client.post(
            self.refresh_url,
            {"refresh": refresh},
            format="json",
        )

        self.assertEqual(refresh_response.status_code, 401)

    def test_user_cannot_logout_another_users_refresh_token(self):
        another_user = User.objects.create_user(
            email="another@example.com",
            password="AnotherStrongPassword123!",
            is_active=True,
        )

        another_login = self.client.post(
            self.login_url,
            {
                "email": another_user.email,
                "password": "AnotherStrongPassword123!",
            },
            format="json",
        )

        own_login = self.login()

        self.client.credentials(
            HTTP_AUTHORIZATION=(
                f"Bearer {own_login.data['access']}"
            )
        )

        response = self.client.post(
            self.logout_url,
            {"refresh": another_login.data["refresh"]},
            format="json",
        )

        self.assertEqual(response.status_code, 403)

    def test_logout_requires_authentication(self):
        login_response = self.login()

        response = self.client.post(
            self.logout_url,
            {"refresh": login_response.data["refresh"]},
            format="json",
        )

        self.assertEqual(response.status_code, 401)

    def test_foreign_refresh_token_remains_valid_after_logout_rejection(self):
        another_user = User.objects.create_user(
            email="another@example.com",
            password="AnotherStrongPassword123!",
            is_active=True,
        )

        another_login = self.client.post(
            self.login_url,
            {
                "email": another_user.email,
                "password": "AnotherStrongPassword123!",
            },
            format="json",
        )

        own_login = self.login()

        self.client.credentials(
            HTTP_AUTHORIZATION=f"Bearer {own_login.data['access']}"
        )

        self.client.post(
            self.logout_url,
            {"refresh": another_login.data["refresh"]},
            format="json",
        )

        response = self.client.post(
            self.refresh_url,
            {"refresh": another_login.data["refresh"]},
            format="json",
        )

        self.assertEqual(response.status_code, 200)

    def test_logout_rejects_malformed_refresh_token(self):
        login_response = self.login()

        self.client.credentials(
            HTTP_AUTHORIZATION=(
                f"Bearer {login_response.data['access']}"
            )
        )

        response = self.client.post(
            self.logout_url,
            {"refresh": "not-a-valid-refresh-token"},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_login_accepts_uppercase_email(self):
        response = self.login(email="JWT@EXAMPLE.COM")
        self.assertEqual(response.status_code, 200)

    def test_login_accepts_mixed_case_email(self):
        response = self.login(email="Jwt@Example.Com")
        self.assertEqual(response.status_code, 200)

    def test_login_accepts_lowercase_email(self):
        response = self.login(email="jwt@example.com")
        self.assertEqual(response.status_code, 200)


class CurrentUserProfileTests(TestCase):

    def setUp(self):
        self.client = APIClient()
        self.url = reverse("account-me")

        self.user = User.objects.create_user(
            email="profile@example.com",
            password="StrongPassword123!",
            first_name="John",
            last_name="Doe",
        )

    def test_unauthenticated_user_cannot_access_profile(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_authenticated_user_without_membership_gets_null_membership(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["email"], self.user.email)
        self.assertIsNone(response.data["membership"])
        self.assertEqual(response.data["groups"], [])

    def test_profile_includes_user_groups(self):
        group = Group.objects.get(name="Event Coordinator")
        self.user.groups.add(group)
        self.client.force_authenticate(user=self.user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["groups"], ["Event Coordinator"])

    def test_profile_includes_membership_details(self):
        application = MembershipApplication.objects.create(
            first_name="John",
            last_name="Doe",
            email=self.user.email,
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=(
                MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
            ),
            registration_number="JKUAT/2022/0001",
            course="Computer Science",
            campus="Main Campus",
            expected_graduation_year=2027,
            status=MembershipApplication.Status.APPROVED,
            user=self.user,
        )

        Membership.objects.create(
            user=self.user,
            source_application=application,
            nationality=application.nationality,
            institution=application.institution,
            applicant_category=application.applicant_category,
            first_name=application.first_name,
            last_name=application.last_name,
            email=application.email,
            registration_number=application.registration_number,
            course=application.course,
            campus=application.campus,
            expected_graduation_year=application.expected_graduation_year,
            status=Membership.Status.ACTIVE,
        )

        self.client.force_authenticate(user=self.user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["membership"]["status"], "ACTIVE")
        self.assertEqual(
            response.data["membership"]["registration_number"],
            "JKUAT/2022/0001",
        )
        self.assertEqual(
            response.data["membership"]["course"],
            "Computer Science",
        )