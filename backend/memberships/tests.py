from django.test import TestCase
from django.utils import timezone
from datetime import date, datetime, timedelta
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.contrib.auth import get_user_model

from django.contrib.auth.models import Group

from .services import (
    review_application,
    create_membership,
    transition_membership,
    record_membership_reinstatement,
    expire_membership_suspensions,
)
from django.core import mail

from accounts.models import User
from .models import (
    MembershipApplication,
    ApplicationReview,
    Membership,
    MembershipStatusHistory,
    MembershipReinstatement,
)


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

        with self.assertRaises(ValidationError):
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

        self.assertEqual(reinstatement.decision, MembershipReinstatement.Decision.APPROVED)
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
        User = get_user_model()

        self.reviewer = User.objects.create_user(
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

        User = get_user_model()

        self.assertEqual(
            User.objects.filter(email="john@example.com").count(),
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

        User = get_user_model()

        self.assertFalse(
            User.objects.filter(email="john@example.com").exists()
        )

    def test_existing_email_prevents_approval(self):
        User = get_user_model()

        User.objects.create_user(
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
        with self.assertRaises(ValidationError):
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
        with self.assertRaises(ValidationError):
            review_application(
                application_id=self.application.pk,
                reviewer=self.committee_member,
                decision=ApplicationReview.Decision.REJECTED,
                reason="Test rejection.",
            )

        self.assertFalse(self.application.reviews.exists())

    def test_ordinary_user_cannot_create_membership(self):
        with self.assertRaises(ValidationError):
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
        with self.assertRaises(ValidationError):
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
        with self.assertRaises(ValidationError):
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
        with self.assertRaises(ValidationError):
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

        with self.assertRaises(ValidationError):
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
