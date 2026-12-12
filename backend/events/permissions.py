
from rest_framework.permissions import BasePermission

from memberships.models import Membership


EXECUTIVE_COMMITTEE = "Executive Committee"
EVENT_COORDINATOR = "Event Coordinator"
EVENT_ORGANIZER = "Event Organizer"
ADMINISTRATOR = "Administrator"


def has_active_membership(user):
    """Check whether the authenticated user has active membership."""

    if not user or not user.is_authenticated or not user.is_active:
        return False

    return Membership.objects.filter(
        user=user,
        status=Membership.Status.ACTIVE,
    ).exists()

def has_group(user, group_name):
    """Check explicit group membership for an active authenticated user."""

    if not user or not user.is_authenticated or not user.is_active:
        return False

    return user.groups.filter(name=group_name).exists()


class IsActiveAssociationMember(BasePermission):
    message = "An active association membership is required."

    def has_permission(self, request, view):
        return has_active_membership(request.user)


class IsEventCoordinator(BasePermission):
    message = "An active Event Coordinator account is required."

    def has_permission(self, request, view):
        return (
            has_active_membership(request.user)
            and has_group(request.user, EVENT_COORDINATOR)
        )


class IsEventOrganizer(BasePermission):
    message = "An active Event Organizer account is required."

    def has_permission(self, request, view):
        return (
            has_active_membership(request.user)
            and has_group(request.user, EVENT_ORGANIZER)
        )


class IsExecutiveCommitteeMember(BasePermission):
    message = "An active Executive Committee membership is required."

    def has_permission(self, request, view):
        return (
            has_active_membership(request.user)
            and has_group(request.user, EXECUTIVE_COMMITTEE)
        )


class IsAdministrator(BasePermission):
    message = "Administrator access is required."

    def has_permission(self, request, view):
        return (
            has_active_membership(request.user)
            and has_group(request.user, ADMINISTRATOR)
        )


class IsEventCoordinatorOrAdministrator(BasePermission):
    message = "Event Coordinator or Administrator access is required."

    def has_permission(self, request, view):
        return (
            has_active_membership(request.user)
            and (
                has_group(request.user, EVENT_COORDINATOR)
                or has_group(request.user, ADMINISTRATOR)
            )
        )


class IsExecutiveCommitteeOrAdministrator(BasePermission):
    message = (
        "Executive Committee or Administrator access is required."
    )

    def has_permission(self, request, view):
        return (
            has_active_membership(request.user)
            and (
                has_group(request.user, EXECUTIVE_COMMITTEE)
                or has_group(request.user, ADMINISTRATOR)
            )
        )
