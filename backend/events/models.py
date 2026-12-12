
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone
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
    postponement_reason = models.TextField(blank=True)

    cancelled_at = models.DateTimeField(
        null=True,
        blank=True,
    )
    cancellation_reason = models.TextField(blank=True)

    completed_at = models.DateTimeField(
        null=True,
        blank=True,
    )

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

        # Event schedule must have a positive duration.
        if self.start_at and self.end_at and self.end_at <= self.start_at:
            errors["end_at"] = "The event end must be after its start."

        # Registration dates must form a valid window and finish by event start.
        if (
            self.registration_opens_at
            and self.registration_closes_at
            and self.registration_closes_at <= self.registration_opens_at
        ):
            errors["registration_closes_at"] = (
                "Registration must close after it opens."
            )

        if self.registration_opens_at and self.start_at:
            if self.registration_opens_at > self.start_at:
                errors["registration_opens_at"] = (
                    "Registration cannot open after the event starts."
                )

        if self.registration_closes_at and self.start_at:
            if self.registration_closes_at > self.start_at:
                errors["registration_closes_at"] = (
                    "Registration cannot close after the event starts."
                )

        # Physical and hybrid events require a venue.
        if self.event_format in (self.Format.PHYSICAL, self.Format.HYBRID):
            if not self.venue or not self.venue.strip():
                errors["venue"] = (
                    "A venue is required for physical and hybrid events."
                )

        # Online and hybrid events require a meeting URL.
        if self.event_format in (self.Format.ONLINE, self.Format.HYBRID):
            if not self.online_meeting_url or not self.online_meeting_url.strip():
                errors["online_meeting_url"] = (
                    "An online meeting URL is required for online and hybrid events."
                )

        # Timezone must be a valid IANA timezone identifier.
        try:
            if not self.event_timezone:
                raise ValueError
            ZoneInfo(self.event_timezone)
        except (ZoneInfoNotFoundError, TypeError, ValueError):
            errors["event_timezone"] = "Enter a valid IANA timezone."

        # Cancellation metadata belongs only to cancelled events.
        if self.status == self.Status.CANCELLED:
            if not self.cancelled_at:
                errors["cancelled_at"] = (
                    "A cancellation timestamp is required."
                )

            if not self.cancellation_reason or not self.cancellation_reason.strip():
                errors["cancellation_reason"] = (
                    "A cancellation reason is required."
                )
        elif self.cancelled_at or (
            self.cancellation_reason and self.cancellation_reason.strip()
        ):
            errors["status"] = (
                "Cancellation details are only permitted for cancelled events."
            )

        # Completion metadata belongs only to completed events.
        if self.status == self.Status.COMPLETED:
            if not self.completed_at:
                errors["completed_at"] = (
                    "A completion timestamp is required."
                )
        elif self.completed_at:
            errors["status"] = (
                "A completion timestamp is only permitted for completed events."
            )

        # A postponed event must retain a reason for its current postponement.
        if self.status == self.Status.POSTPONED:
            if not self.postponement_reason or not self.postponement_reason.strip():
                errors["postponement_reason"] = (
                    "A postponement reason is required."
                )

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
            models.CheckConstraint(
                condition=(
                    Q(
                        is_active=True,
                        revoked_at__isnull=True,
                        revoked_by__isnull=True,
                    )
                    | Q(
                        is_active=False,
                        revoked_at__isnull=False,
                        revoked_by__isnull=False,
                    )
                ),
                name="event_organizer_revocation_consistency",
            ),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if not self.duties or not self.duties.strip():
            errors["duties"] = (
                "Organizer responsibilities must be specified."
            )

        if self.event_id and self.organizer_id:
            if self.event.primary_coordinator_id == self.organizer_id:
                errors["organizer"] = (
                    "The primary Coordinator cannot also be "
                    "assigned as an Organizer."
                )

        if self.is_active and (
            self.revoked_at is not None or self.revoked_by_id is not None
        ):
            errors["is_active"] = (
                "An active assignment cannot contain revocation details."
            )

        if not self.is_active and (
            self.revoked_at is None or self.revoked_by_id is None
        ):
            errors["is_active"] = (
                "A revoked assignment must record who revoked it and when."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            previous = type(self).objects.get(pk=self.pk)

            immutable_fields = (
                "event_id",
                "organizer_id",
                "assigned_by_id",
                "duties",
            )

            for field in immutable_fields:
                if getattr(previous, field) != getattr(self, field):
                    raise ValidationError(
                        f"The assignment's {field} cannot be changed."
                    )

            if not previous.is_active:
                raise ValidationError(
                    "A revoked assignment cannot be modified or reactivated."
                )

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Organizer assignment records cannot be deleted."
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

        submission_time = self.submitted_at or timezone.now()

        if self.review_deadline and self.review_deadline <= submission_time:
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
        if not self._state.adding:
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

        self.full_clean()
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

            if not self.membership.user.is_active:
                raise ValidationError({
                    "membership": "The member account must be active."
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
        if not self._state.adding:
            raise ValidationError(
                "An approval eligibility snapshot cannot be changed."
            )

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Approval eligibility records cannot be deleted."
        )

    def __str__(self):
        return f"{self.membership} - {self.approval_round}"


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
        if not self._state.adding:
            raise ValidationError(
                "A recorded conflict-of-interest declaration cannot be changed."
            )

        self.full_clean()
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

        if self._state.adding and self.eligible_member_id:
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

            if not membership.user.is_active:
                errors["eligible_member"] = (
                    "The member account is not active."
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
        if not self._state.adding:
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

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "EC votes cannot be deleted. Vote history must be preserved."
        )

    def __str__(self):
        return f"{self.eligible_member} - {self.decision}"


class EventCoordinatorReassignment(BaseModel):
    """Permanent record of an EC-authorized event Coordinator reassignment."""

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="coordinator_reassignments",
    )

    previous_coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="outgoing_event_coordinator_reassignments",
    )

    new_coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="incoming_event_coordinator_reassignments",
    )

    authorized_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="authorized_event_coordinator_reassignments",
    )

    reason = models.TextField()

    authorized_at = models.DateTimeField()

    class Meta:
        ordering = ["-authorized_at"]
        indexes = [
            models.Index(fields=["event", "authorized_at"]),
            models.Index(fields=["new_coordinator", "authorized_at"]),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if self.previous_coordinator_id == self.new_coordinator_id:
            errors["new_coordinator"] = (
                "The incoming Coordinator must differ from the outgoing Coordinator."
            )

        if not self.reason or not self.reason.strip():
            errors["reason"] = "A reassignment reason is required."

        if not self.authorized_at:
            errors["authorized_at"] = (
                "The authorization date is required."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Coordinator reassignment records cannot be modified."
            )

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Coordinator reassignment records cannot be deleted."
        )

    def __str__(self):
        return (
            f"{self.event} - {self.previous_coordinator} "
            f"to {self.new_coordinator}"
        )


class EventPostponement(BaseModel):
    """Permanent audit history for event postponements."""

    event = models.ForeignKey(
        Event,
        on_delete=models.PROTECT,
        related_name="postponements",
    )

    previous_start_at = models.DateTimeField()
    previous_end_at = models.DateTimeField()

    new_start_at = models.DateTimeField()
    new_end_at = models.DateTimeField()

    reason = models.TextField()

    postponed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="event_postponements",
    )

    postponed_at = models.DateTimeField()

    class Meta:
        ordering = ["-postponed_at"]
        indexes = [
            models.Index(fields=["event", "postponed_at"]),
        ]

    def clean(self):
        super().clean()

        errors = {}

        if not self.reason or not self.reason.strip():
            errors["reason"] = "A postponement reason is required."

        if self.previous_start_at and self.previous_end_at:
            if self.previous_end_at <= self.previous_start_at:
                errors["previous_end_at"] = (
                    "The previous event end must be after its start."
                )

        if self.new_start_at and self.new_end_at:
            if self.new_end_at <= self.new_start_at:
                errors["new_end_at"] = (
                    "The new event end must be after its start."
                )

        # A postponement must move the event start date forward.
        if (
            self.previous_start_at
            and self.new_start_at
            and self.new_start_at <= self.previous_start_at
        ):
            errors["new_start_at"] = (
                "A postponed event must have a later start date "
                "than its previous schedule."
            )

        if (
            self.previous_start_at == self.new_start_at
            and self.previous_end_at == self.new_end_at
        ):
            errors["new_start_at"] = (
                "A postponement must change the event schedule."
            )

        if not self.postponed_at:
            errors["postponed_at"] = (
                "A postponement timestamp is required."
            )

        if errors:
            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValidationError(
                "Postponement history records cannot be modified."
            )

        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError(
            "Postponement history records cannot be deleted."
        )

    def __str__(self):
        return f"{self.event} - postponed at {self.postponed_at}"
