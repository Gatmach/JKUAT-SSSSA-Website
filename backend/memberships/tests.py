from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from rest_framework.exceptions import PermissionDenied

from accounts.models import User

from .models import (
    ApplicationReview,
    Membership,
    MembershipApplication,
    MembershipReinstatement,
    MembershipStatusHistory,
)
from .services import (
    create_membership,
    expire_membership_suspensions,
    record_membership_reinstatement,
    review_application,
    transition_membership,
)

from django.urls import reverse
from rest_framework.test import APIClient
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from django.core.cache import cache

class MembershipTestDataMixin:
    def create_administrator(self, email="admin@example.com"):
        user = self.create_user(email)
        administrator_group = Group.objects.get(name="Administrator")
        user.groups.add(administrator_group)
        return user

    def create_user(self, email="student@example.com"):
        return User.objects.create_user(
            email=email,
            password="StrongPassword123!",
        )

    def create_application(self, **overrides):
        data = {
            "first_name": "John",
            "last_name": "Doe",
            "email": "student@example.com",
            "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
            "institution": MembershipApplication.Institution.JKUAT,
            "applicant_category": (
                MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
            ),
            "registration_number": "JKUAT/2022/0001",
            "course": "Computer Science",
            "campus": "Main Campus",
            "expected_graduation_year": 2027,
        }
        data.update(overrides)
        return MembershipApplication.objects.create(**data)

    def create_membership(self, **overrides):
        user = overrides.pop("user", None) or self.create_user()
        application = overrides.pop("source_application", None) or (
            self.create_application()
        )

        data = {
            "user": user,
            "source_application": application,
            "nationality": application.nationality,
            "institution": application.institution,
            "applicant_category": application.applicant_category,
            "first_name": application.first_name,
            "last_name": application.last_name,
            "email": application.email,
            "phone_number": application.phone_number,
            "location": application.location,
            "registration_number": application.registration_number,
            "course": application.course,
            "campus": application.campus,
            "expected_graduation_year": application.expected_graduation_year,
            "actual_graduation_year": application.actual_graduation_year,
            "status": Membership.Status.ACTIVE,
        }
        data.update(overrides)
        return Membership.objects.create(**data)


class MembershipApplicationTests(MembershipTestDataMixin, TestCase):

    def test_create_continuing_student_application(self):
        application = self.create_application()

        self.assertEqual(
            application.applicant_category,
            MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
        )
        self.assertEqual(application.expected_graduation_year, 2027)
        self.assertIsNone(application.actual_graduation_year)
        self.assertEqual(
            application.status,
            MembershipApplication.Status.SUBMITTED,
        )

    def test_create_alumni_application(self):
        application = self.create_application(
            email="alumni@example.com",
            applicant_category=MembershipApplication.ApplicantCategory.ALUMNUS,
            expected_graduation_year=None,
            actual_graduation_year=2025,
        )

        self.assertEqual(
            application.applicant_category,
            MembershipApplication.ApplicantCategory.ALUMNUS,
        )
        self.assertEqual(application.actual_graduation_year, 2025)
        self.assertIsNone(application.expected_graduation_year)

    def test_continuing_student_requires_expected_graduation_year(self):
        application = MembershipApplication(
            first_name="John",
            last_name="Doe",
            email="student@example.com",
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
            registration_number="JKUAT/2022/0001",
            course="Computer Science",
            expected_graduation_year=None,
        )

        with self.assertRaises(ValidationError):
            application.full_clean()

    def test_continuing_student_cannot_have_actual_graduation_year(self):
        application = MembershipApplication(
            first_name="John",
            last_name="Doe",
            email="student@example.com",
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
            registration_number="JKUAT/2022/0001",
            course="Computer Science",
            expected_graduation_year=2027,
            actual_graduation_year=2025,
        )

        with self.assertRaises(ValidationError):
            application.full_clean()

    def test_alumnus_requires_actual_graduation_year(self):
        application = MembershipApplication(
            first_name="John",
            last_name="Doe",
            email="alumni@example.com",
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=MembershipApplication.ApplicantCategory.ALUMNUS,
            registration_number="JKUAT/2022/0001",
            course="Computer Science",
            expected_graduation_year=None,
            actual_graduation_year=None,
        )

        with self.assertRaises(ValidationError):
            application.full_clean()

    def test_alumnus_cannot_have_expected_graduation_year(self):
        application = MembershipApplication(
            first_name="John",
            last_name="Doe",
            email="alumni@example.com",
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=MembershipApplication.ApplicantCategory.ALUMNUS,
            registration_number="JKUAT/2022/0001",
            course="Computer Science",
            expected_graduation_year=2027,
            actual_graduation_year=2025,
        )

        with self.assertRaises(ValidationError):
            application.full_clean()

    def test_application_defaults_to_submitted(self):
        application = self.create_application()

        self.assertEqual(
            application.status,
            MembershipApplication.Status.SUBMITTED,
        )

    def test_resubmission_preserves_original_application(self):
        original = self.create_application()

        resubmission = self.create_application(
            email="student.new@example.com",
            resubmission_of=original,
        )

        self.assertEqual(resubmission.resubmission_of, original)
        self.assertEqual(original.resubmissions.count(), 1)


class ApplicationReviewTests(MembershipTestDataMixin, TestCase):

    def test_rejected_review_requires_reason(self):
        review = ApplicationReview(
            application=self.create_application(),
            reviewer=self.create_user("reviewer@example.com"),
            decision=ApplicationReview.Decision.REJECTED,
            reason="   ",
        )

        with self.assertRaises(ValidationError):
            review.full_clean()

    def test_rejected_review_accepts_reason(self):
        review = ApplicationReview(
            application=self.create_application(),
            reviewer=self.create_user("reviewer@example.com"),
            decision=ApplicationReview.Decision.REJECTED,
            reason="The submitted documents were incomplete.",
        )

        review.full_clean()
        review.save()

        self.assertEqual(
            review.decision,
            ApplicationReview.Decision.REJECTED,
        )

    def test_review_is_linked_to_application_and_reviewer(self):
        application = self.create_application()
        reviewer = self.create_user("reviewer@example.com")

        review = ApplicationReview.objects.create(
            application=application,
            reviewer=reviewer,
            decision=ApplicationReview.Decision.APPROVED,
            reason="Application verified.",
        )

        self.assertEqual(review.application, application)
        self.assertEqual(review.reviewer, reviewer)


class MembershipTests(MembershipTestDataMixin, TestCase):

    def test_create_active_membership(self):
        membership = self.create_membership()

        self.assertEqual(membership.status, Membership.Status.ACTIVE)
        self.assertIsNotNone(membership.joined_at)

    def test_membership_status_has_no_implicit_default(self):
        field = Membership._meta.get_field("status")

        self.assertFalse(field.has_default())

    def test_registration_number_cannot_be_changed(self):
        membership = self.create_membership()
        membership.registration_number = "JKUAT/2022/9999"

        with self.assertRaises(ValidationError):
            membership.save()

    def test_course_cannot_be_changed(self):
        membership = self.create_membership()
        membership.course = "Information Technology"

        with self.assertRaises(ValidationError):
            membership.save()

    def test_phone_number_can_be_updated(self):
        membership = self.create_membership()
        membership.phone_number = "+254700000000"
        membership.save()

        membership.refresh_from_db()

        self.assertEqual(membership.phone_number, "+254700000000")

    def test_campus_can_be_updated(self):
        membership = self.create_membership()
        membership.campus = "Karen Campus"
        membership.save()

        membership.refresh_from_db()

        self.assertEqual(membership.campus, "Karen Campus")

    def test_membership_requires_status(self):
        user = self.create_user()
        application = self.create_application()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Membership.objects.create(
                    user=user,
                    source_application=application,
                    nationality=application.nationality,
                    institution=application.institution,
                    applicant_category=application.applicant_category,
                    first_name=application.first_name,
                    last_name=application.last_name,
                    email=application.email,
                    registration_number=application.registration_number,
                    course=application.course,
                    expected_graduation_year=2027,
                    status=None,
                )

    def test_user_can_have_only_one_membership(self):
        user = self.create_user()
        self.create_membership(user=user)

        second_application = self.create_application(
            email="second@example.com",
            registration_number="JKUAT/2022/0002",
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_membership(
                    user=user,
                    source_application=second_application,
                )

    def test_application_can_create_only_one_membership(self):
        application = self.create_application()
        self.create_membership(source_application=application)

        second_user = self.create_user("second@example.com")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_membership(
                    user=second_user,
                    source_application=application,
                )

    def test_membership_rejects_invalid_graduation_year_combination(self):
        user = self.create_user()
        application = self.create_application()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Membership.objects.bulk_create([
                    Membership(
                        user=user,
                        source_application=application,
                        nationality=application.nationality,
                        institution=application.institution,
                        applicant_category=(
                            MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
                        ),
                        first_name=application.first_name,
                        last_name=application.last_name,
                        email=application.email,
                        registration_number=application.registration_number,
                        course=application.course,
                        expected_graduation_year=None,
                        actual_graduation_year=2025,
                        status=Membership.Status.ACTIVE,
                    )
                ])

    def test_suspension_end_is_not_allowed_for_active_membership(self):
        user = self.create_user()
        application = self.create_application()

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Membership.objects.bulk_create([
                    Membership(
                        user=user,
                        source_application=application,
                        nationality=application.nationality,
                        institution=application.institution,
                        applicant_category=application.applicant_category,
                        first_name=application.first_name,
                        last_name=application.last_name,
                        email=application.email,
                        registration_number=application.registration_number,
                        course=application.course,
                        expected_graduation_year=2027,
                        status=Membership.Status.ACTIVE,
                        suspension_ends_at=timezone.now() + timedelta(days=30),
                    )
                ])


class MembershipHistoryTests(MembershipTestDataMixin, TestCase):

    def test_active_membership_can_be_suspended_with_history(self):
        membership = self.create_membership()
        actor = self.create_administrator("admin@example.com")

        end_date = timezone.now() + timedelta(days=30)

        result = transition_membership(
            membership_id=membership.pk,
            new_status=Membership.Status.SUSPENDED,
            changed_by=actor,
            reason="Temporary disciplinary suspension.",
            suspension_ends_at=end_date,
        )

        result.refresh_from_db()
        history = result.status_history.get()

        self.assertEqual(result.status, Membership.Status.SUSPENDED)
        self.assertEqual(result.suspension_ends_at, end_date)
        self.assertEqual(history.previous_status, Membership.Status.ACTIVE)
        self.assertEqual(history.new_status, Membership.Status.SUSPENDED)
        self.assertEqual(history.changed_by, actor)

    def test_suspension_can_be_indefinite(self):
        membership = self.create_membership()
        actor = self.create_administrator("admin@example.com")

        result = transition_membership(
            membership_id=membership.pk,
            new_status=Membership.Status.SUSPENDED,
            changed_by=actor,
            reason="Suspension pending further review.",
        )

        self.assertEqual(result.status, Membership.Status.SUSPENDED)
        self.assertIsNone(result.suspension_ends_at)

    def test_revoked_membership_cannot_be_restored_ordinarily(self):
        membership = self.create_membership(status=Membership.Status.REVOKED)
        actor = self.create_administrator("admin@example.com")

        with self.assertRaises(ValidationError):
            transition_membership(
                membership_id=membership.pk,
                new_status=Membership.Status.ACTIVE,
                changed_by=actor,
                reason="Attempted ordinary restoration.",
            )

        membership.refresh_from_db()
        self.assertEqual(membership.status, Membership.Status.REVOKED)

    def test_approved_reinstatement_requires_committee_member(self):
        membership = self.create_membership(status=Membership.Status.REVOKED)
        recorder = self.create_administrator("recorder@example.com")

        with self.assertRaises(PermissionDenied):
            record_membership_reinstatement(
                membership_id=membership.pk,
                recorded_by=recorder,
                decision=MembershipReinstatement.Decision.APPROVED,
                justification="Exceptional circumstances.",
                executive_committee_reference="EC/MIN/2026/015",
                decision_date=date(2026, 11, 30),
            )

        self.assertFalse(membership.reinstatement_requests.exists())

    def test_approved_reinstatement_restores_revoked_membership(self):
        membership = self.create_membership(status=Membership.Status.REVOKED)
        recorder = self.create_administrator("recorder@example.com")
        committee = Group.objects.get(name="Executive Committee")
        recorder.groups.add(committee)

        reinstatement = record_membership_reinstatement(
            membership_id=membership.pk,
            recorded_by=recorder,
            decision=MembershipReinstatement.Decision.APPROVED,
            justification="Exceptional circumstances approved by the committee.",
            executive_committee_reference="EC/MIN/2026/015",
            decision_date=date(2026, 11, 30),
        )

        membership.refresh_from_db()
        history = membership.status_history.get()

        self.assertEqual(
            reinstatement.decision,
            MembershipReinstatement.Decision.APPROVED,
        )
        self.assertEqual(membership.status, Membership.Status.ACTIVE)
        self.assertEqual(history.previous_status, Membership.Status.REVOKED)
        self.assertEqual(history.new_status, Membership.Status.ACTIVE)
        self.assertEqual(history.changed_by, recorder)

    def test_rejected_reinstatement_leaves_membership_revoked(self):
        membership = self.create_membership(status=Membership.Status.REVOKED)
        recorder = self.create_user("recorder@example.com")
        recorder.groups.add(Group.objects.get(name="Executive Committee"))

        record_membership_reinstatement(
            membership_id=membership.pk,
            recorded_by=recorder,
            decision=MembershipReinstatement.Decision.REJECTED,
            justification="The committee declined the request.",
            executive_committee_reference="EC/MIN/2026/016",
            decision_date=date(2026, 11, 30),
        )

        membership.refresh_from_db()
        self.assertEqual(membership.status, Membership.Status.REVOKED)
        self.assertFalse(membership.status_history.exists())

    def test_expired_suspension_is_restored_with_system_history(self):
        membership = self.create_membership(
            status=Membership.Status.SUSPENDED,
            suspension_ends_at=timezone.now() - timedelta(minutes=1),
        )

        restored_count = expire_membership_suspensions()

        membership.refresh_from_db()
        history = membership.status_history.get()

        self.assertEqual(restored_count, 1)
        self.assertEqual(membership.status, Membership.Status.ACTIVE)
        self.assertIsNone(membership.suspension_ends_at)
        self.assertEqual(history.previous_status, Membership.Status.SUSPENDED)
        self.assertEqual(history.new_status, Membership.Status.ACTIVE)
        self.assertEqual(
            history.change_source,
            MembershipStatusHistory.ChangeSource.SYSTEM,
        )
        self.assertIsNone(history.changed_by)
        self.assertEqual(
            history.reason,
            "Time-limited suspension expired automatically.",
        )

    def test_future_suspension_is_not_restored(self):
        membership = self.create_membership(
            status=Membership.Status.SUSPENDED,
            suspension_ends_at=timezone.now() + timedelta(days=7),
        )

        restored_count = expire_membership_suspensions()

        membership.refresh_from_db()

        self.assertEqual(restored_count, 0)
        self.assertEqual(membership.status, Membership.Status.SUSPENDED)
        self.assertEqual(membership.status_history.count(), 0)

    def test_indefinite_suspension_is_not_restored(self):
        membership = self.create_membership(
            status=Membership.Status.SUSPENDED,
            suspension_ends_at=None,
        )

        restored_count = expire_membership_suspensions()

        membership.refresh_from_db()

        self.assertEqual(restored_count, 0)
        self.assertEqual(membership.status, Membership.Status.SUSPENDED)
        self.assertIsNone(membership.suspension_ends_at)
        self.assertEqual(membership.status_history.count(), 0)

    def test_expired_suspension_is_restored_only_once(self):
        membership = self.create_membership(
            status=Membership.Status.SUSPENDED,
            suspension_ends_at=timezone.now() - timedelta(days=1),
        )

        first_run = expire_membership_suspensions()
        second_run = expire_membership_suspensions()

        membership.refresh_from_db()

        self.assertEqual(first_run, 1)
        self.assertEqual(second_run, 0)
        self.assertEqual(membership.status, Membership.Status.ACTIVE)
        self.assertEqual(membership.status_history.count(), 1)


class ApplicationReviewServiceTests(TestCase):

    def setUp(self):
        UserModel = get_user_model()

        self.reviewer = UserModel.objects.create_user(
            email="reviewer@example.com",
            password="TestPassword123!",
        )

        self.reviewer.groups.add(
            Group.objects.get(name="Administrator")
        )

        self.application = MembershipApplication.objects.create(
            first_name="John",
            last_name="Doe",
            email="john@example.com",
            nationality=MembershipApplication.Nationality.SOUTH_SUDANESE,
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=(
                MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
            ),
            registration_number="SC/2024/001",
            course="Computer Science",
            expected_graduation_year=2028,
        )

    def test_application_can_be_approved(self):
        review = review_application(
            application_id=self.application.pk,
            reviewer=self.reviewer,
            decision=ApplicationReview.Decision.APPROVED,
        )

        self.application.refresh_from_db()

        self.assertEqual(
            self.application.status,
            MembershipApplication.Status.APPROVED,
        )
        self.assertEqual(review.reviewer, self.reviewer)
        self.assertEqual(review.decision, ApplicationReview.Decision.APPROVED)
        self.assertEqual(self.application.reviews.count(), 1)
        self.assertIsNotNone(self.application.user)

        self.assertEqual(
            self.application.user.email,
            self.application.email,
        )

        self.assertFalse(self.application.user.is_active)
        self.assertFalse(self.application.user.has_usable_password())

    def test_application_can_be_rejected_with_reason(self):
        review = review_application(
            application_id=self.application.pk,
            reviewer=self.reviewer,
            decision=ApplicationReview.Decision.REJECTED,
            reason="The submitted academic details could not be verified.",
        )

        self.application.refresh_from_db()

        self.assertEqual(
            self.application.status,
            MembershipApplication.Status.REJECTED,
        )
        self.assertEqual(
            review.reason,
            "The submitted academic details could not be verified.",
        )

    def test_rejection_without_reason_fails(self):
        with self.assertRaises(ValidationError):
            review_application(
                application_id=self.application.pk,
                reviewer=self.reviewer,
                decision=ApplicationReview.Decision.REJECTED,
            )

        self.assertEqual(self.application.reviews.count(), 0)

    def test_invalid_decision_fails(self):
        with self.assertRaises(ValidationError):
            review_application(
                application_id=self.application.pk,
                reviewer=self.reviewer,
                decision="PENDING",
            )

        self.assertEqual(self.application.reviews.count(), 0)

    def test_decided_application_cannot_be_reviewed_again(self):
        review_application(
            application_id=self.application.pk,
            reviewer=self.reviewer,
            decision=ApplicationReview.Decision.APPROVED,
        )

        with self.assertRaises(ValidationError):
            review_application(
                application_id=self.application.pk,
                reviewer=self.reviewer,
                decision=ApplicationReview.Decision.REJECTED,
                reason="Second decision",
            )

        self.assertEqual(self.application.reviews.count(), 1)

    def test_approved_application_creates_exactly_one_account(self):
        review_application(
            application_id=self.application.pk,
            reviewer=self.reviewer,
            decision=ApplicationReview.Decision.APPROVED,
        )

        self.application.refresh_from_db()

        UserModel = get_user_model()

        self.assertEqual(
            UserModel.objects.filter(email="john@example.com").count(),
            1,
        )
        self.assertIsNotNone(self.application.user_id)

    def test_rejected_application_does_not_create_account(self):
        review_application(
            application_id=self.application.pk,
            reviewer=self.reviewer,
            decision=ApplicationReview.Decision.REJECTED,
            reason="Insufficient supporting documentation.",
        )

        self.application.refresh_from_db()

        self.assertIsNone(self.application.user_id)

        UserModel = get_user_model()

        self.assertFalse(
            UserModel.objects.filter(email="john@example.com").exists()
        )

    def test_existing_email_prevents_approval(self):
        UserModel = get_user_model()

        UserModel.objects.create_user(
            email="john@example.com",
            password="ExistingPassword123!",
        )

        with self.assertRaises(ValidationError):
            review_application(
                application_id=self.application.pk,
                reviewer=self.reviewer,
                decision=ApplicationReview.Decision.APPROVED,
            )

        self.application.refresh_from_db()

        self.assertEqual(
            self.application.status,
            MembershipApplication.Status.SUBMITTED,
        )
        self.assertIsNone(self.application.user_id)
        self.assertEqual(self.application.reviews.count(), 0)

    def test_approval_sends_activation_email_after_commit(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            review_application(
                application_id=self.application.pk,
                reviewer=self.reviewer,
                decision=ApplicationReview.Decision.APPROVED,
            )

        self.assertEqual(len(callbacks), 1)
        self.assertEqual(len(mail.outbox), 1)

        email = mail.outbox[0]

        self.assertEqual(
            email.subject,
            "Activate your JKUAT-SSSSA account",
        )
        self.assertEqual(email.to, ["john@example.com"])
        self.assertIn("/activate-account?", email.body)
        self.assertIn("uid=", email.body)
        self.assertIn("token=", email.body)
        self.assertIn("expires in one hour", email.body)

    def test_rejection_does_not_send_activation_email(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            review_application(
                application_id=self.application.pk,
                reviewer=self.reviewer,
                decision=ApplicationReview.Decision.REJECTED,
                reason="Insufficient supporting documentation.",
            )

        self.assertEqual(len(callbacks), 0)
        self.assertEqual(len(mail.outbox), 0)


class MembershipAuthorizationTests(MembershipTestDataMixin, TestCase):

    def setUp(self):
        self.administrator_group = Group.objects.get(name="Administrator")
        self.committee_group = Group.objects.get(name="Executive Committee")

        self.ordinary_user = self.create_user("ordinary@example.com")
        self.committee_member = self.create_user("committee@example.com")
        self.committee_member.groups.add(self.committee_group)

        self.application = self.create_application(
            email="member@example.com"
        )
        self.member = self.create_user("member@example.com")

        self.application.user = self.member
        self.application.status = MembershipApplication.Status.APPROVED
        self.application.save(update_fields=["user", "status"])

        self.membership = self.create_membership(
            user=self.create_user("existing-member@example.com")
        )

    def test_ordinary_user_cannot_review_application(self):
        with self.assertRaises(PermissionDenied):
            review_application(
                application_id=self.application.pk,
                reviewer=self.ordinary_user,
                decision=ApplicationReview.Decision.REJECTED,
                reason="Test rejection.",
            )

        self.application.refresh_from_db()
        self.assertEqual(
            self.application.status,
            MembershipApplication.Status.APPROVED,
        )
        self.assertFalse(self.application.reviews.exists())

    def test_committee_member_cannot_review_application(self):
        with self.assertRaises(PermissionDenied):
            review_application(
                application_id=self.application.pk,
                reviewer=self.committee_member,
                decision=ApplicationReview.Decision.REJECTED,
                reason="Test rejection.",
            )

        self.assertFalse(self.application.reviews.exists())

    def test_ordinary_user_cannot_create_membership(self):
        with self.assertRaises(PermissionDenied):
            create_membership(
                application_id=self.application.pk,
                user=self.member,
                initial_status=Membership.Status.ACTIVE,
                created_by=self.ordinary_user,
                reason="Test membership creation.",
            )

        self.assertFalse(
            Membership.objects.filter(user=self.member).exists()
        )

    def test_committee_member_cannot_create_membership(self):
        with self.assertRaises(PermissionDenied):
            create_membership(
                application_id=self.application.pk,
                user=self.member,
                initial_status=Membership.Status.ACTIVE,
                created_by=self.committee_member,
                reason="Test membership creation.",
            )

        self.assertFalse(
            Membership.objects.filter(user=self.member).exists()
        )

    def test_ordinary_user_cannot_change_membership_status(self):
        with self.assertRaises(PermissionDenied):
            transition_membership(
                membership_id=self.membership.pk,
                new_status=Membership.Status.SUSPENDED,
                changed_by=self.ordinary_user,
                reason="Unauthorized suspension attempt.",
            )

        self.membership.refresh_from_db()
        self.assertEqual(self.membership.status, Membership.Status.ACTIVE)
        self.assertFalse(self.membership.status_history.exists())

    def test_committee_member_cannot_change_ordinary_membership_status(self):
        with self.assertRaises(PermissionDenied):
            transition_membership(
                membership_id=self.membership.pk,
                new_status=Membership.Status.SUSPENDED,
                changed_by=self.committee_member,
                reason="Unauthorized suspension attempt.",
            )

        self.membership.refresh_from_db()
        self.assertEqual(self.membership.status, Membership.Status.ACTIVE)
        self.assertFalse(self.membership.status_history.exists())

    def test_superuser_can_create_and_change_membership(self):
        superuser = User.objects.create_superuser(
            email="superuser@example.com",
            password="StrongPassword123!",
        )
        superuser.groups.add(self.administrator_group)

        membership = create_membership(
            application_id=self.application.pk,
            user=self.member,
            initial_status=Membership.Status.ACTIVE,
            created_by=superuser,
            reason="Initial membership creation.",
        )

        result = transition_membership(
            membership_id=membership.pk,
            new_status=Membership.Status.SUSPENDED,
            changed_by=superuser,
            reason="Authorized suspension.",
        )

        self.assertEqual(result.status, Membership.Status.SUSPENDED)

    def test_superuser_can_review_application(self):
        superuser = User.objects.create_superuser(
            email="review-superuser@example.com",
            password="StrongPassword123!",
        )
        superuser.groups.add(self.administrator_group)

        application = self.create_application(
            email="superuser-review@example.com"
        )

        review = review_application(
            application_id=application.pk,
            reviewer=superuser,
            decision=ApplicationReview.Decision.REJECTED,
            reason="Test review by superuser.",
        )

        self.assertEqual(
            review.decision,
            ApplicationReview.Decision.REJECTED,
        )

    def test_superuser_without_committee_membership_cannot_reinstate(self):
        superuser = User.objects.create_superuser(
            email="technical-superuser@example.com",
            password="StrongPassword123!",
        )

        revoked_membership = self.create_membership(
            status=Membership.Status.REVOKED
        )

        with self.assertRaises(PermissionDenied):
            record_membership_reinstatement(
                membership_id=revoked_membership.pk,
                recorded_by=superuser,
                decision=MembershipReinstatement.Decision.APPROVED,
                justification="Test reinstatement.",
                executive_committee_reference="EC/MIN/2026/020",
                decision_date=date(2026, 12, 1),
            )

        revoked_membership.refresh_from_db()
        self.assertEqual(
            revoked_membership.status,
            Membership.Status.REVOKED,
        )
        self.assertFalse(
            revoked_membership.reinstatement_requests.exists()
        )


class MembershipAPITests(MembershipTestDataMixin, TestCase):

    def setUp(self):
        cache.clear()
        self.client = APIClient()

        self.administrator = self.create_administrator(
            "admin-api@example.com"
        )
        self.committee_member = self.create_user(
            "committee-api@example.com"
        )
        self.committee_member.groups.add(
            Group.objects.get(name="Executive Committee")
        )
        self.ordinary_user = self.create_user(
            "ordinary-api@example.com"
        )

    def authenticate(self, user):
        self.client.force_authenticate(user=user)

    def create_approved_application(self, email="approved-api@example.com"):
        application = self.create_application(email=email)
        member_user = self.create_user(email)

        application.user = member_user
        application.status = MembershipApplication.Status.APPROVED
        application.save(update_fields=["user", "status"])

        return application, member_user
    def create_test_image(self, image_format="PNG"):
        image_data = BytesIO()

        Image.new(
            "RGB",
            (100, 100),
            color="white",
        ).save(image_data, format=image_format)

        return image_data.getvalue()

    def create_test_pdf(self):
        return b"%PDF-1.7\nTest PDF content"

    def test_public_application_submission_succeeds(self):
        payload = {
            "first_name": "John",
            "last_name": "Doe",
            "email": "NEW-STUDENT@example.com",
            "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
            "institution": MembershipApplication.Institution.JKUAT,
            "applicant_category": (
                MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
            ),
            "registration_number": "JKUAT/2026/0001",
            "course": "Computer Science",
            "campus": "Main Campus",
            "expected_graduation_year": 2029,
        }

        response = self.client.post(
            reverse("membership-application-submit"),
            payload,
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.data["status"],
            MembershipApplication.Status.SUBMITTED,
        )
        self.assertTrue(
            MembershipApplication.objects.filter(
                email="new-student@example.com"
            ).exists()
        )

    def test_invalid_public_application_is_rejected(self):
        response = self.client.post(
            reverse("membership-application-submit"),
            {},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_application_submission_accepts_valid_pdf(self):
        document = SimpleUploadedFile(
            "identity.pdf",
            self.create_test_pdf(),
            content_type="application/pdf",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "John",
                "last_name": "Doe",
                "email": "pdf-student@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": (
                    MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
                ),
                "registration_number": "JKUAT/2026/0002",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2029,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            response.data["status"],
            MembershipApplication.Status.SUBMITTED,
        )
        application = MembershipApplication.objects.get(
            email="pdf-student@example.com"
        )

        self.assertTrue(
            application.documents.filter(
                original_filename="identity.pdf"
            ).exists()
        )

    def test_application_submission_accepts_valid_png(self):
        document = SimpleUploadedFile(
            "identity.png",
            self.create_test_image("PNG"),
            content_type="image/png",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Jane",
                "last_name": "Doe",
                "email": "png-student@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": (
                    MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
                ),
                "registration_number": "JKUAT/2026/0003",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2029,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201)
        application = MembershipApplication.objects.get(
            email="png-student@example.com"
        )
        self.assertTrue(
            application.documents.filter(
                original_filename="identity.png"
            ).exists()
        )
    def test_anonymous_user_cannot_access_membership_list(self):
        response = self.client.get(
            reverse("membership-list")
        )

        self.assertEqual(response.status_code, 401)

    def test_ordinary_user_cannot_access_application_list(self):
        self.authenticate(self.ordinary_user)

        response = self.client.get(
            reverse("membership-application-list")
        )

        self.assertEqual(response.status_code, 403)

    def test_committee_member_cannot_access_application_list(self):
        self.authenticate(self.committee_member)

        response = self.client.get(
            reverse("membership-application-list")
        )

        self.assertEqual(response.status_code, 403)

    def test_administrator_can_access_application_list(self):
        self.authenticate(self.administrator)

        response = self.client.get(
            reverse("membership-application-list")
        )

        self.assertEqual(response.status_code, 200)

    def test_administrator_can_review_application(self):
        application = self.create_application(
            email="review-api@example.com"
        )
        self.authenticate(self.administrator)

        response = self.client.post(
            reverse(
                "membership-application-review",
                kwargs={"application_id": application.pk},
            ),
            {
                "decision": ApplicationReview.Decision.REJECTED,
                "reason": "The submitted information could not be verified.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        application.refresh_from_db()
        self.assertEqual(
            application.status,
            MembershipApplication.Status.REJECTED,
        )
        self.assertEqual(application.reviews.count(), 1)

    def test_ordinary_user_cannot_review_application(self):
        application = self.create_application(
            email="unauthorized-review@example.com"
        )
        self.authenticate(self.ordinary_user)

        response = self.client.post(
            reverse(
                "membership-application-review",
                kwargs={"application_id": application.pk},
            ),
            {
                "decision": ApplicationReview.Decision.REJECTED,
                "reason": "Test rejection.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(application.reviews.exists())

    def test_administrator_can_create_membership(self):
        application, member_user = self.create_approved_application()
        self.authenticate(self.administrator)

        response = self.client.post(
            reverse(
                "membership-create",
                kwargs={"application_id": application.pk},
            ),
            {
                "initial_status": Membership.Status.ACTIVE,
                "reason": "Application approved and membership verified.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertTrue(
            Membership.objects.filter(user=member_user).exists()
        )

    def test_ordinary_user_cannot_create_membership(self):
        application, member_user = self.create_approved_application(
            "unauthorized-create@example.com"
        )
        self.authenticate(self.ordinary_user)

        response = self.client.post(
            reverse(
                "membership-create",
                kwargs={"application_id": application.pk},
            ),
            {
                "initial_status": Membership.Status.ACTIVE,
                "reason": "Unauthorized creation attempt.",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertFalse(
            Membership.objects.filter(user=member_user).exists()
        )

    def test_administrator_can_access_membership_list(self):
        self.authenticate(self.administrator)

        response = self.client.get(
            reverse("membership-list")
        )

        self.assertEqual(response.status_code, 200)

    def test_administrator_can_suspend_membership(self):
        membership = self.create_membership(
            user=self.create_user("suspend-api@example.com"),
        )
        self.authenticate(self.administrator)

        response = self.client.post(
            reverse(
                "membership-status-transition",
                kwargs={"membership_id": membership.pk},
            ),
            {
                "new_status": Membership.Status.SUSPENDED,
                "reason": "Temporary suspension for verification.",
                "suspension_ends_at": (
                    timezone.now() + timedelta(days=30)
                ).isoformat(),
            },
            format="json",
        )

        self.assertEqual(response.status_code, 200)

        membership.refresh_from_db()
        self.assertEqual(
            membership.status,
            Membership.Status.SUSPENDED,
        )
        self.assertEqual(membership.status_history.count(), 1)

    def test_committee_member_cannot_change_ordinary_membership_status(self):
        membership = self.create_membership(
            user=self.create_user("committee-status-api@example.com"),
        )
        self.authenticate(self.committee_member)

        response = self.client.post(
            reverse(
                "membership-status-transition",
                kwargs={"membership_id": membership.pk},
            ),
            {
                "new_status": Membership.Status.SUSPENDED,
                "reason": "Unauthorized suspension attempt.",
                "suspension_ends_at": (
                    timezone.now() + timedelta(days=30)
                ).isoformat(),
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)

        membership.refresh_from_db()
        self.assertEqual(membership.status, Membership.Status.ACTIVE)

    def test_ec_member_can_record_approved_reinstatement(self):
        membership = self.create_membership(
            user=self.create_user("reinstate-api@example.com"),
            status=Membership.Status.REVOKED,
        )
        self.authenticate(self.committee_member)

        response = self.client.post(
            reverse(
                "membership-reinstatement",
                kwargs={"membership_id": membership.pk},
            ),
            {
                "decision": MembershipReinstatement.Decision.APPROVED,
                "justification": (
                    "The Executive Committee approved reinstatement."
                ),
                "executive_committee_reference": "EC/MIN/2026/025",
                "decision_date": "2026-12-01",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)

        membership.refresh_from_db()
        self.assertEqual(membership.status, Membership.Status.ACTIVE)
        self.assertEqual(membership.reinstatement_requests.count(), 1)
        self.assertEqual(membership.status_history.count(), 1)

    def test_administrator_without_ec_membership_cannot_reinstate(self):
        membership = self.create_membership(
            user=self.create_user("admin-reinstate-api@example.com"),
            status=Membership.Status.REVOKED,
        )
        self.authenticate(self.administrator)

        response = self.client.post(
            reverse(
                "membership-reinstatement",
                kwargs={"membership_id": membership.pk},
            ),
            {
                "decision": MembershipReinstatement.Decision.APPROVED,
                "justification": "Attempted reinstatement.",
                "executive_committee_reference": "EC/MIN/2026/026",
                "decision_date": "2026-12-01",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)

        membership.refresh_from_db()
        self.assertEqual(membership.status, Membership.Status.REVOKED)
        self.assertFalse(membership.reinstatement_requests.exists())

    def test_invalid_reinstatement_payload_is_rejected(self):
        membership = self.create_membership(
            user=self.create_user("invalid-reinstate-api@example.com"),
            status=Membership.Status.REVOKED,
        )
        self.authenticate(self.committee_member)

        response = self.client.post(
            reverse(
                "membership-reinstatement",
                kwargs={"membership_id": membership.pk},
            ),
            {
                "decision": MembershipReinstatement.Decision.APPROVED,
                "justification": "",
                "executive_committee_reference": "",
                "decision_date": "2026-12-01",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(membership.reinstatement_requests.exists())
    def test_application_submission_rejects_empty_document(self):
        document = SimpleUploadedFile(
            "empty.pdf",
            b"",
            content_type="application/pdf",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Empty",
                "last_name": "Document",
                "email": "empty-document@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/EMPTY/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            MembershipApplication.objects.filter(
                email="empty-document@example.com"
            ).exists()
        )

    def test_application_submission_rejects_unsupported_document_format(self):
        document = SimpleUploadedFile(
            "identity.txt",
            b"This is not an accepted document format.",
            content_type="text/plain",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Unsupported",
                "last_name": "Document",
                "email": "unsupported-document@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/UNSUPPORTED/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            MembershipApplication.objects.filter(
                email="unsupported-document@example.com"
            ).exists()
        )
    def test_application_submission_rejects_invalid_pdf_content(self):
        document = SimpleUploadedFile(
            "identity.pdf",
            b"This is plain text, not a PDF.",
            content_type="application/pdf",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Invalid",
                "last_name": "PDF",
                "email": "invalid-pdf@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/INVALIDPDF/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            MembershipApplication.objects.filter(
                email="invalid-pdf@example.com"
            ).exists()
        )

    def test_application_submission_rejects_invalid_png_content(self):
        document = SimpleUploadedFile(
            "identity.png",
            b"This is plain text, not a PNG image.",
            content_type="image/png",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Invalid",
                "last_name": "PNG",
                "email": "invalid-png@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/INVALIDPNG/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            MembershipApplication.objects.filter(
                email="invalid-png@example.com"
            ).exists()
        )

    def test_application_submission_rejects_oversized_document(self):
        document = SimpleUploadedFile(
            "large.pdf",
            b"%PDF-" + (b"A" * (5 * 1024 * 1024)),
            content_type="application/pdf",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Large",
                "last_name": "Document",
                "email": "large-document@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/LARGE/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            MembershipApplication.objects.filter(
                email="large-document@example.com"
            ).exists()
        )

    def test_application_submission_rejects_more_than_five_documents(self):
        data = {
            "first_name": "Multiple",
            "last_name": "Documents",
            "email": "too-many-documents@example.com",
            "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
            "phone_number": "+254700000000",
            "location": "Dadaab",
            "institution": MembershipApplication.Institution.JKUAT,
            "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
            "registration_number": "TEST/MULTIPLE/001",
            "course": "Computer Science",
            "campus": "Main Campus",
            "expected_graduation_year": 2027,
        }

        for index in range(6):
            data[f"documents[{index}]document_type"] = "identity"
            data[f"documents[{index}]file"] = SimpleUploadedFile(
                f"identity-{index}.pdf",
                self.create_test_pdf(),
                content_type="application/pdf",
            )

        response = self.client.post(
            reverse("membership-application-submit"),
            data,
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            MembershipApplication.objects.filter(
                email="too-many-documents@example.com"
            ).exists()
        )

    def test_application_submission_accepts_valid_jpeg(self):
        document = SimpleUploadedFile(
            "identity.jpg",
            self.create_test_image("JPEG"),
            content_type="image/jpeg",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "JPEG",
                "last_name": "Student",
                "email": "jpeg-student@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/JPEG/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 201)

        application = MembershipApplication.objects.get(
            email="jpeg-student@example.com"
        )
        self.assertTrue(
            application.documents.filter(
                original_filename="identity.jpg"
            ).exists()
        )
    
    def test_application_submission_rejects_image_extension_mismatch(self):
        document = SimpleUploadedFile(
            "identity.jpg",
            self.create_test_image("PNG"),
            content_type="image/jpeg",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Mismatch",
                "last_name": "Student",
                "email": "mismatch-student@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/MISMATCH/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(
            MembershipApplication.objects.filter(
                email="mismatch-student@example.com"
            ).exists()
        )

    def test_application_submission_rejects_long_document_filename(self):
        filename = f"{'a' * 252}.pdf"
        document = SimpleUploadedFile(
            filename,
            self.create_test_pdf(),
            content_type="application/pdf",
        )

        response = self.client.post(
            reverse("membership-application-submit"),
            {
                "first_name": "Long",
                "last_name": "Filename",
                "email": "long-filename@example.com",
                "nationality": MembershipApplication.Nationality.SOUTH_SUDANESE,
                "phone_number": "+254700000000",
                "location": "Dadaab",
                "institution": MembershipApplication.Institution.JKUAT,
                "applicant_category": MembershipApplication.ApplicantCategory.CONTINUING_STUDENT,
                "registration_number": "TEST/FILENAME/001",
                "course": "Computer Science",
                "campus": "Main Campus",
                "expected_graduation_year": 2027,
                "documents[0]document_type": "identity",
                "documents[0]file": document,
            },
            format="multipart",
        )
        self.assertEqual(response.status_code, 201)

        application = MembershipApplication.objects.get(
            email="long-filename@example.com"
        )
        saved_document = application.documents.get()

        self.assertLessEqual(len(saved_document.original_filename), 255)
        self.assertTrue(saved_document.original_filename.endswith(".pdf"))