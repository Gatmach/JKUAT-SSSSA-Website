
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from memberships.models import Membership

from events.models import (
    Event,
    EventCoordinatorReassignment,
    EventOrganizerAssignment,
)


@transaction.atomic
def reassign_event_coordinator(
    *,
    event_id,
    new_coordinator_id,
    authorized_by,
    reason,
):
    """
    Reassign an event's primary Coordinator with authorization
    from an active Executive Committee member.
    """

    if (
        not authorized_by
        or not authorized_by.is_authenticated
        or not authorized_by.pk
    ):
        raise PermissionDenied(
            "An authenticated Executive Committee member is required."
        )

    if not reason or not reason.strip():
        raise ValidationError("A reassignment reason is required.")

    if not new_coordinator_id:
        raise ValidationError("A new Coordinator must be specified.")

    # Lock the event before changing its Coordinator.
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
            "A deleted event cannot have its Coordinator reassigned."
        )

    if event.primary_coordinator_id == new_coordinator_id:
        raise ValidationError(
            "The incoming Coordinator is already assigned to this event."
        )

    User = get_user_model()

    # Lock both user accounts in a consistent order.
    user_ids = sorted({
        authorized_by.pk,
        new_coordinator_id,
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

    authorizer = users.get(authorized_by.pk)
    new_coordinator = users.get(new_coordinator_id)

    if not authorizer or not authorizer.is_active:
        raise PermissionDenied(
            "The authorizing EC member must have an active account."
        )

    if not new_coordinator or not new_coordinator.is_active:
        raise PermissionDenied(
            "The incoming Coordinator must have an active account."
        )

    # Lock the relevant association memberships.
    memberships = {
        membership.user_id: membership
        for membership in (
            Membership.objects
            .select_for_update()
            .filter(user_id__in=user_ids)
            .order_by("pk")
        )
    }

    authorizer_membership = memberships.get(authorizer.pk)
    coordinator_membership = memberships.get(new_coordinator.pk)

    if (
        not authorizer_membership
        or authorizer_membership.status != Membership.Status.ACTIVE
    ):
        raise PermissionDenied(
            "The authorizing user must have active association membership."
        )

    if (
        not coordinator_membership
        or coordinator_membership.status != Membership.Status.ACTIVE
    ):
        raise PermissionDenied(
            "The incoming Coordinator must have active association membership."
        )

    # Superusers cannot bypass these governance requirements.
    if not authorizer.groups.filter(
        name="Executive Committee"
    ).exists():
        raise PermissionDenied(
            "Only an active Executive Committee member may authorize reassignment."
        )

    if not new_coordinator.groups.filter(
        name="Event Coordinator"
    ).exists():
        raise PermissionDenied(
            "The incoming user must belong to the Event Coordinator group."
        )

    # An active Organizer must first have that assignment revoked.
    if EventOrganizerAssignment.objects.filter(
        event=event,
        organizer=new_coordinator,
        is_active=True,
    ).exists():
        raise PermissionDenied(
            "Revoke the user's active Organizer assignment before "
            "appointing them as the primary Coordinator."
        )

    previous_coordinator_id = event.primary_coordinator_id

    # Preserve the authorization decision in permanent history.
    reassignment = EventCoordinatorReassignment.objects.create(
        event=event,
        previous_coordinator_id=previous_coordinator_id,
        new_coordinator=new_coordinator,
        authorized_by=authorizer,
        reason=reason.strip(),
        authorized_at=timezone.now(),
    )

    # Update the event within the same database transaction.
    event.primary_coordinator = new_coordinator
    event.updated_by = authorizer

    event.save(
        update_fields=[
            "primary_coordinator",
            "updated_by",
            "updated_at",
        ]
    )

    return reassignment
