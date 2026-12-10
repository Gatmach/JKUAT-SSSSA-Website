
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from memberships.models import Membership

from events.models import (
    Event,
    EventCategory,
    EventOrganizerAssignment,
    EventPostponement,
)

from events.services.approval import open_approval_round


APPROVAL_REVIEW_PERIOD = timedelta(hours=48)


# ---------------------------------------------------------------------
# Shared authorization and validation helpers
# ---------------------------------------------------------------------

def _require_active_coordinator(coordinator):
    """Require an authenticated, active Event Coordinator."""

    if (
        not coordinator
        or not getattr(coordinator, "is_authenticated", False)
        or not coordinator.pk
        or not coordinator.is_active
    ):
        raise ValidationError(
            "An active authenticated user is required."
        )

    if not coordinator.groups.filter(
        name="Event Coordinator"
    ).exists():
        raise ValidationError(
            "Only authorized Event Coordinators may perform this action."
        )


def _require_active_membership(user):
    """Lock and validate a user's association membership."""

    try:
        membership = (
            Membership.objects
            .select_for_update()
            .select_related("user")
            .get(user=user)
        )
    except Membership.DoesNotExist:
        raise ValidationError(
            "The user must have an association membership."
        )

    if membership.status != Membership.Status.ACTIVE:
        raise ValidationError(
            "The user's association membership must be active."
        )

    if not membership.user.is_active:
        raise ValidationError(
            "The user's account must be active."
        )

    return membership


def _get_locked_event(event_id):
    """Retrieve and lock an event."""

    try:
        event = (
            Event.objects
            .select_for_update()
            .get(pk=event_id)
        )
    except Event.DoesNotExist:
        raise ValidationError("The event does not exist.")

    if event.is_deleted:
        raise ValidationError(
            "This event has been deleted and cannot be modified."
        )

    return event


def _require_primary_coordinator(event, coordinator):
    """Ensure the Coordinator owns the event."""

    if event.primary_coordinator_id != coordinator.pk:
        raise ValidationError(
            "Only the event's primary Coordinator may perform this action."
        )


def _validate_event_data(event_data, allowed_fields, action):
    """Reject unexpected event fields."""

    if not isinstance(event_data, dict):
        raise ValidationError(
            "Event details must be provided as a dictionary."
        )

    unexpected_fields = set(event_data) - allowed_fields

    if unexpected_fields:
        raise ValidationError({
            "event_data": (
                f"These fields cannot be supplied during {action}: "
                + ", ".join(sorted(unexpected_fields))
            )
        })


EVENT_EDITABLE_FIELDS = {
    "title",
    "description",
    "event_format",
    "visibility",
    "eligibility",
    "start_at",
    "end_at",
    "event_timezone",
    "venue",
    "online_meeting_url",
    "registration_opens_at",
    "registration_closes_at",
    "capacity",
    "contact_email",
    "contact_phone",
    "is_featured",
}


# ---------------------------------------------------------------------
# Event creation
# ---------------------------------------------------------------------

@transaction.atomic
def create_event(
    *,
    coordinator,
    category_id,
    event_data,
):
    """Create a draft event owned by an eligible Event Coordinator."""

    _require_active_coordinator(coordinator)
    _require_active_membership(coordinator)

    _validate_event_data(
        event_data,
        EVENT_EDITABLE_FIELDS,
        "event creation",
    )

    try:
        category = (
            EventCategory.objects
            .select_for_update()
            .get(
                pk=category_id,
                is_active=True,
            )
        )
    except EventCategory.DoesNotExist:
        raise ValidationError(
            "The selected event category does not exist or is inactive."
        )

    event = Event(
        **event_data,
        category=category,
        primary_coordinator=coordinator,
        status=Event.Status.DRAFT,
        created_by=coordinator,
        updated_by=coordinator,
    )

    event.full_clean()
    event.save()

    return event


# ---------------------------------------------------------------------
# Event updates
# ---------------------------------------------------------------------

@transaction.atomic
def update_event(
    *,
    event_id,
    coordinator,
    event_data,
    category_id=None,
):
    """Update a draft event owned by the requesting Coordinator."""

    _require_active_coordinator(coordinator)

    event = _get_locked_event(event_id)

    _require_primary_coordinator(event, coordinator)

    if event.status != Event.Status.DRAFT:
        raise ValidationError(
            "Only draft events can be edited."
        )

    _require_active_membership(coordinator)

    _validate_event_data(
        event_data,
        EVENT_EDITABLE_FIELDS,
        "event updates",
    )

    for field, value in event_data.items():
        setattr(event, field, value)

    if category_id is not None:
        try:
            category = (
                EventCategory.objects
                .select_for_update()
                .get(
                    pk=category_id,
                    is_active=True,
                )
            )
        except EventCategory.DoesNotExist:
            raise ValidationError(
                "The selected event category does not exist or is inactive."
            )

        event.category = category

    event.updated_by = coordinator

    event.full_clean()
    event.save()

    return event


# ---------------------------------------------------------------------
# Event submission and approval
# ---------------------------------------------------------------------

@transaction.atomic
def submit_event_for_approval(
    *,
    event_id,
    coordinator,
    review_deadline=None,
    is_expedited=False,
    expedited_reason="",
):
    """Submit a draft event for Executive Committee approval."""

    _require_active_coordinator(coordinator)

    event = _get_locked_event(event_id)

    _require_primary_coordinator(event, coordinator)
    _require_active_membership(coordinator)

    if event.status != Event.Status.DRAFT:
        raise ValidationError(
            "Only draft events can be submitted for approval."
        )

    # Validate the complete event before submission.
    event.full_clean()

    if review_deadline is None:
        review_deadline = (
            timezone.now() + APPROVAL_REVIEW_PERIOD
        )

    if review_deadline <= timezone.now():
        raise ValidationError(
            "The approval deadline must be in the future."
        )

    expedited_reason = (expedited_reason or "").strip()

    if is_expedited and not expedited_reason:
        raise ValidationError(
            "A reason is required for expedited approval."
        )

    if not is_expedited:
        expedited_reason = ""

    event.status = Event.Status.PENDING_APPROVAL
    event.updated_by = coordinator

    event.save(
        update_fields=[
            "status",
            "updated_by",
            "updated_at",
        ]
    )

    # The approval round and eligibility snapshot are created
    # in the same transaction as the event status change.
    approval_round = open_approval_round(
        event=event,
        submitted_by=coordinator,
        review_deadline=review_deadline,
        is_expedited=is_expedited,
        expedited_reason=expedited_reason,
    )

    return approval_round


# ---------------------------------------------------------------------
# Organizer assignment
# ---------------------------------------------------------------------

@transaction.atomic
def assign_event_organizer(
    *,
    event_id,
    coordinator,
    organizer_id,
    duties,
):
    """Assign an eligible Event Organizer to an event."""

    _require_active_coordinator(coordinator)

    event = _get_locked_event(event_id)

    _require_primary_coordinator(event, coordinator)

    allowed_statuses = (
        Event.Status.DRAFT,
        Event.Status.PENDING_APPROVAL,
        Event.Status.PUBLISHED,
        Event.Status.POSTPONED,
    )

    if event.status not in allowed_statuses:
        raise ValidationError(
            "Organizers cannot be assigned to an event in its current status."
        )

    duties = (duties or "").strip()

    if not duties:
        raise ValidationError(
            "Organizer duties must be specified."
        )

    if not organizer_id:
        raise ValidationError(
            "An Organizer must be specified."
        )

    User = get_user_model()

    # Lock both user accounts in a consistent order.
    user_ids = sorted({
        coordinator.pk,
        organizer_id,
    })

    users = {
        user.pk: user
        for user in (
            User.objects
            .select_for_update()
            .filter(pk__in=user_ids)
            .order_by("pk")
        )
    }

    coordinator_account = users.get(coordinator.pk)
    organizer = users.get(organizer_id)

    if (
        not coordinator_account
        or not coordinator_account.is_active
    ):
        raise ValidationError(
            "The Coordinator must have an active account."
        )

    if not organizer or not organizer.is_active:
        raise ValidationError(
            "The Organizer must have an active account."
        )

    if organizer.pk == event.primary_coordinator_id:
        raise ValidationError(
            "The primary Coordinator cannot also be an Organizer."
        )

    # Lock and validate both association memberships.
    memberships = {
        membership.user_id: membership
        for membership in (
            Membership.objects
            .select_for_update()
            .select_related("user")
            .filter(user_id__in=user_ids)
            .order_by("pk")
        )
    }

    coordinator_membership = memberships.get(coordinator.pk)
    organizer_membership = memberships.get(organizer.pk)

    if (
        not coordinator_membership
        or coordinator_membership.status != Membership.Status.ACTIVE
        or not coordinator_membership.user.is_active
    ):
        raise ValidationError(
            "The Coordinator must have active association membership."
        )

    if (
        not organizer_membership
        or organizer_membership.status != Membership.Status.ACTIVE
        or not organizer_membership.user.is_active
    ):
        raise ValidationError(
            "The Organizer must have active association membership."
        )

    if not organizer.groups.filter(
        name="Event Organizer"
    ).exists():
        raise ValidationError(
            "The assigned user must belong to the Event Organizer group."
        )

    if EventOrganizerAssignment.objects.filter(
        event=event,
        organizer=organizer,
        is_active=True,
    ).exists():
        raise ValidationError(
            "This user is already an active Organizer for the event."
        )

    assignment = EventOrganizerAssignment(
        event=event,
        organizer=organizer,
        assigned_by=coordinator,
        duties=duties,
        is_active=True,
    )

    assignment.full_clean()
    assignment.save()

    return assignment


# ---------------------------------------------------------------------
# Organizer revocation
# ---------------------------------------------------------------------

@transaction.atomic
def revoke_event_organizer(
    *,
    event_id,
    assignment_id,
    coordinator,
):
    """Revoke an active Organizer assignment while preserving its history."""

    _require_active_coordinator(coordinator)

    event = _get_locked_event(event_id)

    _require_primary_coordinator(event, coordinator)
    _require_active_membership(coordinator)

    try:
        assignment = (
            EventOrganizerAssignment.objects
            .select_for_update()
            .get(
                pk=assignment_id,
                event=event,
                is_active=True,
            )
        )
    except EventOrganizerAssignment.DoesNotExist:
        raise ValidationError(
            "The active Organizer assignment does not exist."
        )

    assignment.is_active = False
    assignment.revoked_at = timezone.now()
    assignment.revoked_by = coordinator

    assignment.full_clean()

    assignment.save(
        update_fields=[
            "is_active",
            "revoked_at",
            "revoked_by",
            "updated_at",
        ]
    )

    return assignment


# ---------------------------------------------------------------------
# Event postponement
# ---------------------------------------------------------------------

@transaction.atomic
def postpone_event(
    *,
    event_id,
    coordinator,
    new_start_at,
    new_end_at,
    reason,
):
    """Postpone an event and preserve its previous schedule."""

    _require_active_coordinator(coordinator)

    event = _get_locked_event(event_id)

    _require_primary_coordinator(event, coordinator)
    _require_active_membership(coordinator)

    if event.status not in (
        Event.Status.PUBLISHED,
        Event.Status.POSTPONED,
    ):
        raise ValidationError(
            "Only published or postponed events can be postponed."
        )

    reason = (reason or "").strip()

    if not reason:
        raise ValidationError(
            "A postponement reason is required."
        )

    if not new_start_at or not new_end_at:
        raise ValidationError(
            "Both revised event dates are required."
        )

    if new_end_at <= new_start_at:
        raise ValidationError(
            "The revised event end must be after its start."
        )

    if (
        event.start_at == new_start_at
        and event.end_at == new_end_at
    ):
        raise ValidationError(
            "The revised schedule must differ from the current schedule."
        )

    if (
        event.registration_closes_at
        and event.registration_closes_at > new_start_at
    ):
        raise ValidationError({
            "registration_closes_at": (
                "Registration must close no later than the revised event start."
            )
        })

    previous_start_at = event.start_at
    previous_end_at = event.end_at

    # Save the historical record before changing the event schedule.
    postponement = EventPostponement.objects.create(
        event=event,
        previous_start_at=previous_start_at,
        previous_end_at=previous_end_at,
        new_start_at=new_start_at,
        new_end_at=new_end_at,
        reason=reason,
        postponed_by=coordinator,
        postponed_at=timezone.now(),
    )

    event.start_at = new_start_at
    event.end_at = new_end_at
    event.status = Event.Status.POSTPONED
    event.postponement_reason = reason
    event.updated_by = coordinator

    event.full_clean()

    event.save(
        update_fields=[
            "start_at",
            "end_at",
            "status",
            "postponement_reason",
            "updated_by",
            "updated_at",
        ]
    )

    return postponement


# ---------------------------------------------------------------------
# Event cancellation
# ---------------------------------------------------------------------

@transaction.atomic
def cancel_event(
    *,
    event_id,
    coordinator,
    reason,
):
    """Cancel a published or postponed event with an audit record."""

    _require_active_coordinator(coordinator)

    event = _get_locked_event(event_id)

    _require_primary_coordinator(event, coordinator)
    _require_active_membership(coordinator)

    if event.status not in (
        Event.Status.PUBLISHED,
        Event.Status.POSTPONED,
    ):
        raise ValidationError(
            "Only published or postponed events can be cancelled."
        )

    reason = (reason or "").strip()

    if not reason:
        raise ValidationError(
            "A cancellation reason is required."
        )

    event.status = Event.Status.CANCELLED
    event.cancelled_at = timezone.now()
    event.cancellation_reason = reason
    event.updated_by = coordinator

    event.full_clean()

    event.save(
        update_fields=[
            "status",
            "cancelled_at",
            "cancellation_reason",
            "updated_by",
            "updated_at",
        ]
    )

    return event


# ---------------------------------------------------------------------
# Event completion
# ---------------------------------------------------------------------

@transaction.atomic
def complete_event(
    *,
    event_id,
    coordinator,
):
    """Complete a published or postponed event after its scheduled end."""

    _require_active_coordinator(coordinator)

    event = _get_locked_event(event_id)

    _require_primary_coordinator(event, coordinator)
    _require_active_membership(coordinator)

    if event.status not in (
        Event.Status.PUBLISHED,
        Event.Status.POSTPONED,
    ):
        raise ValidationError(
            "Only published or postponed events can be completed."
        )

    now = timezone.now()

    if event.end_at > now:
        raise ValidationError(
            "An event cannot be completed before its scheduled end time."
        )

    event.status = Event.Status.COMPLETED
    event.completed_at = now
    event.updated_by = coordinator

    event.full_clean()

    event.save(
        update_fields=[
            "status",
            "completed_at",
            "updated_by",
            "updated_at",
        ]
    )

    return event
