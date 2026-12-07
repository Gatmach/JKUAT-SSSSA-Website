
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from core.models import BaseModel, AuditModel, SoftDeleteModel
from memberships.models import Membership

class EventCategory(BaseModel):
    """Configurable categories used to classify association events."""

    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(max_length=120, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True, db_index=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "Event categories"

    def __str__(self):
        return self.name


class Event(BaseModel, AuditModel, SoftDeleteModel):
    """Core association event record."""

    class Status(models.TextChoices):
        DRAFT = "DRAFT", "Draft"
        PENDING_APPROVAL = "PENDING_APPROVAL", "Pending Approval"
        PUBLISHED = "PUBLISHED", "Published"
        POSTPONED = "POSTPONED", "Postponed"
        CANCELLED = "CANCELLED", "Cancelled"
        COMPLETED = "COMPLETED", "Completed"

    class Format(models.TextChoices):
        PHYSICAL = "PHYSICAL", "Physical"
        ONLINE = "ONLINE", "Online"
        HYBRID = "HYBRID", "Hybrid"

    class Visibility(models.TextChoices):
        PUBLIC = "PUBLIC", "Public"
        MEMBERS_ONLY = "MEMBERS_ONLY", "Members Only"
        RESTRICTED = "RESTRICTED", "Restricted"

    class Eligibility(models.TextChoices):
        ALL_ACTIVE_MEMBERS = (
            "ALL_ACTIVE_MEMBERS",
            "All Active Association Members",
        )
        RESTRICTED = "RESTRICTED", "Restricted Eligibility"

    title = models.CharField(max_length=200)
    description = models.TextField()

    category = models.ForeignKey(
        EventCategory,
        on_delete=models.PROTECT,
        related_name="events",
    )

    primary_coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="coordinated_events",
    )

    status = models.CharField(
        max_length=25,
        choices=Status.choices,
        default=Status.DRAFT,
        db_index=True,
    )

    event_format = models.CharField(
        max_length=10,
        choices=Format.choices,
    )

    visibility = models.CharField(
        max_length=15,
        choices=Visibility.choices,
        default=Visibility.MEMBERS_ONLY,
    )

    eligibility = models.CharField(
        max_length=25,
        choices=Eligibility.choices,
        default=Eligibility.ALL_ACTIVE_MEMBERS,
    )

    start_at = models.DateTimeField()
    end_at = models.DateTimeField()

    event_timezone = models.CharField(
        max_length=64,
        default="Africa/Nairobi",
    )

    venue = models.CharField(max_length=255, blank=True)
    online_meeting_url = models.URLField(blank=True)

    registration_opens_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    registration_closes_at = models.DateTimeField(
        null=True,
        blank=True,
    )

    capacity = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Leave blank for unlimited capacity.",
    )

    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)

    is_featured = models.BooleanField(default=False, db_index=True)

    archived_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["start_at"]
        indexes = [
            models.Index(fields=["status", "start_at"]),
            models.Index(fields=["category", "status"]),
            models.Index(fields=["visibility", "status"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(capacity__isnull=True) | Q(capacity__gt=0),
                name="event_capacity_positive_or_unlimited",
            ),
        ]


    def clean(self):
        super().clean()

        errors = {}

        if self.event_format in (self.Format.PHYSICAL, self.Format.HYBRID):
            if not self.venue.strip():
                errors["venue"] = (
                    "A venue is required for physical and hybrid events."
                )

        if self.event_format in (self.Format.ONLINE, self.Format.HYBRID):
            if not self.online_meeting_url.strip():
                errors["online_meeting_url"] = (
                    "An online meeting URL is required for online and hybrid events."
                )

        try:
            ZoneInfo(self.event_timezone)
        except (ZoneInfoNotFoundError, TypeError):
            errors["event_timezone"] = "Enter a valid IANA timezone."

        if errors:
            raise ValidationError(errors)


    def __str__(self):
        return self.title


class EventOrganizerAssignment(BaseModel):
    """Records organizer responsibilities assigned by an event Coordinator."""

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="organizer_assignments",
    )

    organizer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="event_organizer_assignments",
    )

    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="assigned_event_organizers",
    )

    duties = models.TextField()

    is_active = models.BooleanField(default=True, db_index=True)

    revoked_at = models.DateTimeField(null=True, blank=True)

    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="revoked_event_organizer_assignments",
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "organizer"],
                condition=Q(is_active=True),
                name="unique_active_event_organizer",
            ),
        ]

    def clean(self):
        super().clean()

        if self.event_id and self.organizer_id:
            if self.event.primary_coordinator_id == self.organizer_id:
                raise ValidationError({
                    "organizer": (
                        "The primary Coordinator cannot also be "
                        "assigned as an Organizer."
                    )
                })

        if self.is_active and (
            self.revoked_at is not None or self.revoked_by_id is not None
        ):
            raise ValidationError(
                "An active assignment cannot contain revocation details."
            )

        if not self.is_active and (
            self.revoked_at is None or self.revoked_by_id is None
        ):
            raise ValidationError(
                "A revoked assignment must record who revoked it and when."
            )

    def __str__(self):
        return f"{self.organizer} - {self.event}"



class EventApprovalRound(BaseModel):
    """One formal Executive Committee approval round for an event."""

    class Status(models.TextChoices):
        OPEN = "OPEN", "Open"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"
        NO_QUORUM = "NO_QUORUM", "No Quorum"
        WITHDRAWN = "WITHDRAWN", "Withdrawn"

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="approval_rounds",
    )

    round_number = models.PositiveSmallIntegerField()

    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="submitted_event_approval_rounds",
    )

    submitted_at = models.DateTimeField(auto_now_add=True)
    review_deadline = models.DateTimeField()

    # Frozen when the approval round opens.
    eligible_member_count = models.PositiveIntegerField()
    quorum_required = models.PositiveIntegerField()

    status = models.CharField(
        max_length=15,
        choices=Status.choices,
        default=Status.OPEN,
        db_index=True,
    )

    is_expedited = models.BooleanField(default=False)
    expedited_reason = models.TextField(blank=True)

    finalized_at = models.DateTimeField(null=True, blank=True)

    finalized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="finalized_event_approval_rounds",
    )

    decision_summary = models.TextField(blank=True)

    class Meta:
        ordering = ["event", "round_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "round_number"],
                name="unique_event_approval_round",
            ),
            models.CheckConstraint(
                condition=Q(round_number__gt=0),
                name="approval_round_number_positive",
            ),
            models.CheckConstraint(
                condition=Q(
                    quorum_required__lte=models.F("eligible_member_count")
                ),
                name="approval_quorum_not_above_eligible_count",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.review_deadline and self.submitted_at:
            if self.review_deadline <= self.submitted_at:
                errors["review_deadline"] = (
                    "The review deadline must be after submission."
                )

        if self.is_expedited and not self.expedited_reason.strip():
            errors["expedited_reason"] = (
                "A reason is required for expedited approval."
            )

        if self.status == self.Status.OPEN and self.finalized_at:
            errors["finalized_at"] = (
                "An open approval round cannot have a finalization time."
            )

        if self.status != self.Status.OPEN and not self.finalized_at:
            errors["finalized_at"] = (
                "A closed approval round must have a finalization time."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if self.pk:
            previous = (
                EventApprovalRound.objects
                .filter(pk=self.pk)
                .values(
                    "event_id",
                    "round_number",
                    "submitted_by_id",
                    "submitted_at",
                    "review_deadline",
                    "eligible_member_count",
                    "quorum_required",
                    "is_expedited",
                    "expedited_reason",
                    "status",
                )
                .first()
            )

            if previous:
                immutable_fields = (
                    "event_id",
                    "round_number",
                    "submitted_by_id",
                    "submitted_at",
                    "review_deadline",
                    "eligible_member_count",
                    "quorum_required",
                    "is_expedited",
                    "expedited_reason",
                )

                for field in immutable_fields:
                    if getattr(self, field) != previous[field]:
                        raise ValidationError(
                            f"An approval round's {field} cannot be changed."
                        )

                if previous["status"] != self.Status.OPEN:
                    raise ValidationError(
                        "A finalized approval round is immutable."
                    )

        super().save(*args, **kwargs)


    def __str__(self):
        return f"{self.event} - Approval Round {self.round_number}"


class EventApprovalEligibleMember(BaseModel):
    """Snapshot of EC members eligible when an approval round opens."""

    approval_round = models.ForeignKey(
        EventApprovalRound,
        on_delete=models.PROTECT,
        related_name="eligible_members",
    )

    membership = models.ForeignKey(
        Membership,
        on_delete=models.PROTECT,
        related_name="event_approval_eligibility_records",
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["approval_round", "membership"],
                name="unique_round_eligible_member",
            ),
        ]

    def clean(self):
        super().clean()

        if self.membership_id:
            if self.membership.status != Membership.Status.ACTIVE:
                raise ValidationError({
                    "membership": "Only active members can be included."
                })

            if not self.membership.user.groups.filter(
                name="Executive Committee"
            ).exists():
                raise ValidationError({
                    "membership": (
                        "The member must belong to the Executive Committee."
                    )
                })

    def save(self, *args, **kwargs):
        if self.pk and EventApprovalEligibleMember.objects.filter(pk=self.pk).exists():
            raise ValidationError(
                "An approval eligibility snapshot cannot be changed."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Approval eligibility records cannot be deleted."
        )


    def __str__(self):
        return (
            f"{self.membership} - "
            f"{self.approval_round}"
        )


class EventApprovalRecusal(BaseModel):
    """Conflict-of-interest declaration by an eligible EC member."""

    eligible_member = models.OneToOneField(
        EventApprovalEligibleMember,
        on_delete=models.PROTECT,
        related_name="recusal",
    )

    reason = models.TextField()

    declared_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["declared_at"]

    def clean(self):
        super().clean()

        if not self.reason.strip():
            raise ValidationError({
                "reason": "A conflict-of-interest reason is required."
            })


    def save(self, *args, **kwargs):
        if self.pk and EventApprovalRecusal.objects.filter(pk=self.pk).exists():
            raise ValidationError(
                "A recorded conflict-of-interest declaration cannot be changed."
            )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Conflict-of-interest declarations cannot be deleted."
        )


    def __str__(self):
        return f"Recusal - {self.eligible_member}"


class EventApprovalVote(BaseModel):
    """Individual EC vote within a formal approval round."""

    class Decision(models.TextChoices):
        APPROVE = "APPROVE", "Approve"
        REJECT = "REJECT", "Reject"

    eligible_member = models.OneToOneField(
        EventApprovalEligibleMember,
        on_delete=models.PROTECT,
        related_name="vote",
    )

    decision = models.CharField(
        max_length=10,
        choices=Decision.choices,
    )

    cast_at = models.DateTimeField(auto_now_add=True)

    invalidated_at = models.DateTimeField(null=True, blank=True)
    invalidation_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["cast_at"]

    def clean(self):
        super().clean()

        errors = {}

        if not self.pk and self.eligible_member_id:
            eligible = self.eligible_member

            if eligible.approval_round.status != (
                EventApprovalRound.Status.OPEN
            ):
                errors["eligible_member"] = (
                    "Votes can only be cast in an open approval round."
                )

            if EventApprovalRecusal.objects.filter(
                eligible_member=eligible
            ).exists():
                errors["eligible_member"] = (
                    "A recused member cannot cast a vote."
                )

            membership = eligible.membership

            if membership.status != Membership.Status.ACTIVE:
                errors["eligible_member"] = (
                    "The member's association membership is not active."
                )

            if not membership.user.groups.filter(
                name="Executive Committee"
            ).exists():
                errors["eligible_member"] = (
                    "The member is no longer in the Executive Committee."
                )

        if bool(self.invalidated_at) != bool(self.invalidation_reason.strip()):
            errors["invalidation_reason"] = (
                "Invalidation time and reason must be recorded together."
            )

        if errors:
            raise ValidationError(errors)


    def save(self, *args, **kwargs):
        if self.pk:
            previous = (
                EventApprovalVote.objects
                .filter(pk=self.pk)
                .values(
                    "eligible_member_id",
                    "decision",
                    "cast_at",
                    "invalidated_at",
                    "invalidation_reason",
                )
                .first()
            )

            if previous:
                immutable_fields = (
                    "eligible_member_id",
                    "decision",
                    "cast_at",
                )

                for field in immutable_fields:
                    if getattr(self, field) != previous[field]:
                        raise ValidationError(
                            f"The vote's {field} cannot be changed."
                        )

                was_invalidated = previous["invalidated_at"] is not None
                is_invalidated = self.invalidated_at is not None

                if was_invalidated and (
                    not is_invalidated
                    or self.invalidated_at != previous["invalidated_at"]
                    or self.invalidation_reason != previous["invalidation_reason"]
                ):
                    raise ValidationError(
                        "Vote invalidation records cannot be reversed or edited."
                    )

                if not was_invalidated and is_invalidated:
                    if not self.invalidation_reason.strip():
                        raise ValidationError(
                            "A reason is required to invalidate a vote."
                        )

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "EC votes cannot be deleted. Vote history must be preserved."
        )


    def __str__(self):
        return f"{self.eligible_member} - {self.decision}"
