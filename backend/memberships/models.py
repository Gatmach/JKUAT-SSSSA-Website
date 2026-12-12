
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.models import BaseModel, AuditModel


class MembershipApplication(BaseModel, AuditModel):
    """Application submitted by a prospective association member."""

    class Nationality(models.TextChoices):
        SOUTH_SUDANESE = "SOUTH_SUDANESE", "South Sudanese"
        SUDANESE = "SUDANESE", "Sudanese"

    class Institution(models.TextChoices):
        JKUAT = "JKUAT", "Jomo Kenyatta University of Agriculture and Technology"
        PAUSTI = "PAUSTI", "Pan African University Institute for Basic Sciences, Technology and Innovation"

    class ApplicantCategory(models.TextChoices):
        CONTINUING_STUDENT = "CONTINUING_STUDENT", "Continuing Student"
        ALUMNUS = "ALUMNUS", "Alumnus/Alumna"

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        UNDER_REVIEW = "UNDER_REVIEW", "Under Review"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    # Applicant identity
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField(max_length=255)
    nationality = models.CharField(
        max_length=20,
        choices=Nationality.choices,
    )

    # Contact information
    phone_number = models.CharField(max_length=30, blank=True)
    location = models.CharField(max_length=255, blank=True)

    # Academic information
    institution = models.CharField(
        max_length=10,
        choices=Institution.choices,
    )
    applicant_category = models.CharField(
        max_length=25,
        choices=ApplicantCategory.choices,
    )
    registration_number = models.CharField(max_length=100)
    course = models.CharField(max_length=255)
    campus = models.CharField(max_length=150, blank=True)

    expected_graduation_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )
    actual_graduation_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )

    # Application workflow
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.SUBMITTED,
        db_index=True,
    )
    submitted_at = models.DateTimeField(auto_now_add=True)

    resubmission_of = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resubmissions",
    )

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="membership_application",
    )

    class Meta:
        ordering = ["-submitted_at"]
        indexes = [
            models.Index(fields=["status", "submitted_at"]),
            models.Index(fields=["institution", "applicant_category"]),
            models.Index(fields=["email"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        applicant_category="CONTINUING_STUDENT",
                        expected_graduation_year__isnull=False,
                        actual_graduation_year__isnull=True,
                    )
                    | Q(
                        applicant_category="ALUMNUS",
                        expected_graduation_year__isnull=True,
                        actual_graduation_year__isnull=False,
                    )
                ),
                name="valid_application_graduation_years",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.resubmission_of_id and self.pk:
            if self.resubmission_of_id == self.pk:
                errors["resubmission_of"] = (
                    "An application cannot be a resubmission of itself."
                )

        if (
            self.applicant_category == self.ApplicantCategory.CONTINUING_STUDENT
        ):
            if not self.expected_graduation_year:
                errors["expected_graduation_year"] = (
                    "Expected graduation year is required for continuing students."
                )

            if self.actual_graduation_year is not None:
                errors["actual_graduation_year"] = (
                    "Actual graduation year must not be provided for continuing students."
                )

        elif self.applicant_category == self.ApplicantCategory.ALUMNUS:
            if not self.actual_graduation_year:
                errors["actual_graduation_year"] = (
                    "Actual graduation year is required for alumni."
                )

            if self.expected_graduation_year is not None:
                errors["expected_graduation_year"] = (
                    "Expected graduation year must not be provided for alumni."
                )

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.first_name} {self.last_name} - {self.email}"


class ApplicationDocument(BaseModel):
    """Supporting document attached to a membership application."""

    application = models.ForeignKey(
        MembershipApplication,
        on_delete=models.PROTECT,
        related_name="documents",
    )

    document_type = models.CharField(max_length=100)

    file = models.FileField(
        upload_to="membership_applications/documents/%Y/%m/",
    )

    original_filename = models.CharField(max_length=255)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["application", "document_type"]),
        ]

    def clean(self):
        super().clean()

        if self.original_filename:
            self.original_filename = self.original_filename.strip()

        if self.document_type:
            self.document_type = self.document_type.strip()

        errors = {}

        if not self.document_type:
            errors["document_type"] = "Document type is required."

        if not self.original_filename:
            errors["original_filename"] = "Original filename is required."

        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return f"{self.document_type} - {self.application}"


class ApplicationReview(BaseModel):
    """Records an administrative review decision."""

    class Decision(models.TextChoices):
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    application = models.ForeignKey(
        MembershipApplication,
        on_delete=models.PROTECT,
        related_name="reviews",
    )

    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="membership_application_reviews",
    )

    decision = models.CharField(
        max_length=10,
        choices=Decision.choices,
    )

    reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["application", "created_at"]),
            models.Index(fields=["reviewer", "created_at"]),
        ]

    def clean(self):
        super().clean()

        self.reason = self.reason.strip()

        if self.decision == self.Decision.REJECTED and not self.reason:
            raise ValidationError({
                "reason": "A reason is required when rejecting an application."
            })

    def __str__(self):
        return f"{self.application} - {self.decision}"


class Membership(BaseModel, AuditModel):
    """Approved membership belonging to an association user."""

    class Status(models.TextChoices):
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        REVOKED = "REVOKED", "Revoked"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="membership",
    )

    source_application = models.OneToOneField(
        MembershipApplication,
        on_delete=models.PROTECT,
        related_name="approved_membership",
    )

    nationality = models.CharField(
        max_length=20,
        choices=MembershipApplication.Nationality.choices,
    )

    institution = models.CharField(
        max_length=10,
        choices=MembershipApplication.Institution.choices,
    )

    applicant_category = models.CharField(
        max_length=25,
        choices=MembershipApplication.ApplicantCategory.choices,
    )

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField(max_length=255)

    phone_number = models.CharField(max_length=30, blank=True)
    location = models.CharField(max_length=255, blank=True)

    registration_number = models.CharField(max_length=100)
    course = models.CharField(max_length=255)
    campus = models.CharField(max_length=150, blank=True)

    expected_graduation_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )
    actual_graduation_year = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        db_index=True,
    )

    suspension_ends_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Optional scheduled end of a membership suspension.",
    )

    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-joined_at"]
        indexes = [
            models.Index(fields=["status", "institution"]),
            models.Index(fields=["institution", "applicant_category"]),
            models.Index(fields=["registration_number"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        applicant_category="CONTINUING_STUDENT",
                        expected_graduation_year__isnull=False,
                        actual_graduation_year__isnull=True,
                    )
                    | Q(
                        applicant_category="ALUMNUS",
                        expected_graduation_year__isnull=True,
                        actual_graduation_year__isnull=False,
                    )
                ),
                name="valid_membership_graduation_years",
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="SUSPENDED")
                    | Q(suspension_ends_at__isnull=True)
                ),
                name="suspension_end_only_when_suspended",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.applicant_category == MembershipApplication.ApplicantCategory.CONTINUING_STUDENT:
            if not self.expected_graduation_year:
                errors["expected_graduation_year"] = (
                    "Expected graduation year is required for continuing students."
                )

            if self.actual_graduation_year is not None:
                errors["actual_graduation_year"] = (
                    "Actual graduation year must be empty for continuing students."
                )

        elif self.applicant_category == MembershipApplication.ApplicantCategory.ALUMNUS:
            if not self.actual_graduation_year:
                errors["actual_graduation_year"] = (
                    "Actual graduation year is required for alumni."
                )

            if self.expected_graduation_year is not None:
                errors["expected_graduation_year"] = (
                    "Expected graduation year must be empty for alumni."
                )

        if self.status != self.Status.SUSPENDED and self.suspension_ends_at:
            errors["suspension_ends_at"] = (
                "A suspension end date can only be set for suspended memberships."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk:
            original = Membership.objects.filter(pk=self.pk).first()

            if original:
                if original.registration_number != self.registration_number:
                    raise ValidationError({
                        "registration_number": (
                            "Registration number cannot be changed."
                        )
                    })

                if original.course != self.course:
                    raise ValidationError({
                        "course": "Course cannot be changed."
                    })

        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.first_name} {self.last_name} - {self.registration_number}"


class MembershipStatusHistory(BaseModel):
    """Permanent, append-only record of membership status transitions."""

    class ChangeSource(models.TextChoices):
        USER = "USER", "User"
        EXECUTIVE_COMMITTEE = "EXECUTIVE_COMMITTEE", "Executive Committee"
        SYSTEM = "SYSTEM", "System"

    membership = models.ForeignKey(
        Membership,
        on_delete=models.PROTECT,
        related_name="status_history",
    )

    previous_status = models.CharField(
        max_length=10,
        choices=Membership.Status.choices,
        null=True,
        blank=True,
    )

    new_status = models.CharField(
        max_length=10,
        choices=Membership.Status.choices,
    )

    reason = models.TextField()

    change_source = models.CharField(
        max_length=25,
        choices=ChangeSource.choices,
        default=ChangeSource.USER,
    )

    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="membership_status_changes",
    )

    effective_at = models.DateTimeField()

    class Meta:
        ordering = ["-effective_at"]
        indexes = [
            models.Index(fields=["membership", "effective_at"]),
            models.Index(fields=["new_status", "effective_at"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(
                        change_source="SYSTEM",
                        changed_by__isnull=True,
                    )
                    | (
                        ~Q(change_source="SYSTEM")
                        & Q(changed_by__isnull=False)
                    )
                ),
                name="valid_membership_history_actor",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if not self.reason or not self.reason.strip():
            errors["reason"] = "A reason is required for every status change."

        if self.change_source == self.ChangeSource.SYSTEM:
            if self.changed_by_id is not None:
                errors["changed_by"] = (
                    "System changes must not have a human actor."
                )

        elif self.changed_by_id is None:
            errors["changed_by"] = (
                "A human actor is required for this change source."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk and MembershipStatusHistory.objects.filter(pk=self.pk).exists():
            raise ValidationError(
                "Membership status history records cannot be modified."
            )

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Membership status history records cannot be deleted."
        )

    def __str__(self):
        return f"{self.membership} - {self.new_status}"


class MembershipReinstatement(BaseModel):
    """Permanent record of an exceptional Executive Committee reinstatement decision."""

    class Decision(models.TextChoices):
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    membership = models.ForeignKey(
        Membership,
        on_delete=models.PROTECT,
        related_name="reinstatement_requests",
    )

    justification = models.TextField()

    decision = models.CharField(
        max_length=10,
        choices=Decision.choices,
    )

    executive_committee_reference = models.CharField(
        max_length=150,
    )

    decision_date = models.DateField()

    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recorded_membership_reinstatements",
    )

    class Meta:
        ordering = ["-decision_date"]

    def clean(self):
        super().clean()

        errors = {}

        if not self.justification or not self.justification.strip():
            errors["justification"] = (
                "A justification is required for a reinstatement decision."
            )

        if (
            not self.executive_committee_reference
            or not self.executive_committee_reference.strip()
        ):
            errors["executive_committee_reference"] = (
                "An Executive Committee reference is required."
            )

        if self.membership_id:
            if self.membership.status != Membership.Status.REVOKED:
                errors["membership"] = (
                    "A reinstatement decision can only be recorded "
                    "for a revoked membership."
                )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk and MembershipReinstatement.objects.filter(pk=self.pk).exists():
            raise ValidationError(
                "Membership reinstatement records cannot be modified."
            )

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Membership reinstatement records cannot be deleted."
        )

    def __str__(self):
        return f"{self.membership} - {self.decision}"
