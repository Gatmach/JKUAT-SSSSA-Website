
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.shortcuts import get_object_or_404

from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from events.models import (
    Event,
    EventCategory,
    EventOrganizerAssignment,
    EventApprovalRound,
    EventApprovalEligibleMember,
    EventPostponement,
    EventCoordinatorReassignment,
)

from events.permissions import (
    has_active_membership,
    has_group,
    EVENT_COORDINATOR,
    EVENT_ORGANIZER,
    EXECUTIVE_COMMITTEE,
)

from events.serializers import (
    EventCategorySerializer,
    EventWriteSerializer,
    EventReadSerializer,
    EventApprovalSubmissionSerializer,
    EventOrganizerAssignmentCreateSerializer,
    EventOrganizerAssignmentReadSerializer,
    EventApprovalRoundSerializer,
    EventApprovalEligibleMemberSerializer,
    EventApprovalRecusalCreateSerializer,
    EventApprovalVoteCreateSerializer,
    EventCoordinatorReassignmentCreateSerializer,
    EventCoordinatorReassignmentSerializer,
    EventPostponementCreateSerializer,
    EventPostponementSerializer,
    EventCancellationSerializer,
)

from events.services.event import (
    create_event,
    update_event,
    submit_event_for_approval,
    assign_event_organizer,
    revoke_event_organizer,
    postpone_event,
    cancel_event,
    complete_event,
)

from events.services.approval import (
    declare_recusal,
    cast_approval_vote,
    finalize_approval_round,
)

from events.services.coordinator import (
    reassign_event_coordinator,
)


# ---------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------

def _raise_api_validation_error(exc):
    """Convert Django validation errors into DRF validation errors."""

    if hasattr(exc, "message_dict"):
        raise ValidationError(exc.message_dict)

    raise ValidationError({"detail": exc.messages})


def _call_service(service, **kwargs):
    """
    Execute a business service.

    Translate Django validation errors into HTTP 400 responses.
    Allow PermissionDenied and unexpected exceptions to propagate.
    """

    try:
        return service(**kwargs)
    except DjangoValidationError as exc:
        _raise_api_validation_error(exc)


def _base_event_queryset():
    """Return events that have not been soft-deleted."""

    return (
        Event.objects
        .filter(is_deleted=False)
        .select_related(
            "category",
            "primary_coordinator",
        )
    )


def _accessible_events(user):
    """
    Return events visible to the requesting user.

    Public users:
        Published public events.

    Active association members:
        Published public and members-only events.

    Active Coordinators:
        Their own events.

    Active Organizers:
        Events with their active assignments.

    Active EC members:
        Events pending approval.

    Restricted events remain hidden from ordinary users.
    """

    queryset = _base_event_queryset()

    public_events = Q(
        status=Event.Status.PUBLISHED,
        visibility=Event.Visibility.PUBLIC,
    )

    if not user or not user.is_authenticated:
        return queryset.filter(public_events).distinct()

    if not has_active_membership(user):
        return queryset.filter(public_events).distinct()

    access_conditions = public_events

    access_conditions |= Q(
        status=Event.Status.PUBLISHED,
        visibility=Event.Visibility.MEMBERS_ONLY,
    )

    if has_group(user, EVENT_COORDINATOR):
        access_conditions |= Q(
            primary_coordinator=user,
        )

    if has_group(user, EVENT_ORGANIZER):
        access_conditions |= Q(
            organizer_assignments__organizer=user,
            organizer_assignments__is_active=True,
        )

    if has_group(user, EXECUTIVE_COMMITTEE):
        access_conditions |= Q(
            status=Event.Status.PENDING_APPROVAL,
        )

    return queryset.filter(access_conditions).distinct()


def _get_accessible_event(request, event_id):
    """Retrieve an event visible to the requesting user."""

    return get_object_or_404(
        _accessible_events(request.user),
        pk=event_id,
    )


def _get_existing_event(event_id):
    """Retrieve a non-deleted event regardless of visibility or status."""

    return get_object_or_404(
        _base_event_queryset(),
        pk=event_id,
    )


def _get_event_approval_round(event, round_id):
    """Retrieve an approval round belonging to the specified event."""

    return get_object_or_404(
        EventApprovalRound.objects.select_related("event"),
        pk=round_id,
        event=event,
    )


def _get_eligible_member_for_round(approval_round, eligible_member_id):
    """
    Retrieve an eligible EC member belonging to the specified round.
    """

    return get_object_or_404(
        EventApprovalEligibleMember.objects.select_related(
            "approval_round",
            "membership",
            "membership__user",
        ),
        pk=eligible_member_id,
        approval_round=approval_round,
    )


def _require_ec_member(request):
    """Require active association membership and explicit EC membership."""

    if not has_active_membership(request.user):
        raise PermissionDenied(
            "Active association membership is required."
        )

    if not has_group(request.user, EXECUTIVE_COMMITTEE):
        raise PermissionDenied(
            "Executive Committee membership is required."
        )


# ---------------------------------------------------------------------
# Event categories
# ---------------------------------------------------------------------

class EventCategoryListView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        categories = EventCategory.objects.filter(
            is_active=True,
        )

        serializer = EventCategorySerializer(
            categories,
            many=True,
        )

        return Response(serializer.data)


# ---------------------------------------------------------------------
# Event listing and creation
# ---------------------------------------------------------------------

class EventListCreateView(APIView):

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated()]

        return [AllowAny()]

    def get(self, request):
        events = _accessible_events(request.user)

        serializer = EventReadSerializer(
            events,
            many=True,
            context={"request": request},
        )

        return Response(serializer.data)

    def post(self, request):
        if not (
            has_active_membership(request.user)
            and has_group(request.user, EVENT_COORDINATOR)
        ):
            raise PermissionDenied(
                "An active Event Coordinator with active association membership is required."
            )

        serializer = EventWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        event_data = dict(serializer.validated_data)
        category_id = event_data.pop("category_id")

        event = _call_service(
            create_event,
            coordinator=request.user,
            category_id=category_id,
            event_data=event_data,
        )

        return Response(
            EventReadSerializer(
                event,
                context={"request": request},
            ).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------
# Event details and updates
# ---------------------------------------------------------------------

class EventDetailView(APIView):

    def get_permissions(self):
        if self.request.method in ("PATCH", "PUT"):
            return [IsAuthenticated()]

        return [AllowAny()]

    def get(self, request, event_id):
        event = _get_accessible_event(request, event_id)

        serializer = EventReadSerializer(
            event,
            context={"request": request},
        )

        return Response(serializer.data)

    def patch(self, request, event_id):
        event = _get_accessible_event(request, event_id)

        serializer = EventWriteSerializer(
            data=request.data,
            partial=True,
        )
        serializer.is_valid(raise_exception=True)

        event_data = dict(serializer.validated_data)
        category_id = event_data.pop("category_id", None)

        updated_event = _call_service(
            update_event,
            event_id=event.pk,
            coordinator=request.user,
            event_data=event_data,
            category_id=category_id,
        )

        return Response(
            EventReadSerializer(
                updated_event,
                context={"request": request},
            ).data
        )

    def put(self, request, event_id):
        event = _get_accessible_event(request, event_id)

        serializer = EventWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        event_data = dict(serializer.validated_data)
        category_id = event_data.pop("category_id")

        updated_event = _call_service(
            update_event,
            event_id=event.pk,
            coordinator=request.user,
            event_data=event_data,
            category_id=category_id,
        )

        return Response(
            EventReadSerializer(
                updated_event,
                context={"request": request},
            ).data
        )


# ---------------------------------------------------------------------
# Event approval submission
# ---------------------------------------------------------------------

class EventApprovalSubmissionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id):
        event = _get_accessible_event(request, event_id)

        serializer = EventApprovalSubmissionSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        approval_round = _call_service(
            submit_event_for_approval,
            event_id=event.pk,
            coordinator=request.user,
            **serializer.validated_data,
        )

        return Response(
            EventApprovalRoundSerializer(approval_round).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------
# Event organizer assignments
# ---------------------------------------------------------------------

class EventOrganizerAssignmentListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id):
        event = _get_existing_event(event_id)

        is_coordinator = (
            has_active_membership(request.user)
            and has_group(request.user, EVENT_COORDINATOR)
            and event.primary_coordinator_id == request.user.pk
        )

        is_ec_member = (
            has_active_membership(request.user)
            and has_group(request.user, EXECUTIVE_COMMITTEE)
        )

        if not (is_coordinator or is_ec_member):
            raise PermissionDenied(
                "You are not authorized to view organizer assignments."
            )

        assignments = (
            EventOrganizerAssignment.objects
            .filter(event=event)
            .select_related(
                "event",
                "organizer",
                "assigned_by",
                "revoked_by",
            )
        )

        serializer = EventOrganizerAssignmentReadSerializer(
            assignments,
            many=True,
        )

        return Response(serializer.data)

    def post(self, request, event_id):
        event = _get_accessible_event(request, event_id)

        serializer = EventOrganizerAssignmentCreateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        assignment = _call_service(
            assign_event_organizer,
            event_id=event.pk,
            coordinator=request.user,
            **serializer.validated_data,
        )

        return Response(
            EventOrganizerAssignmentReadSerializer(assignment).data,
            status=status.HTTP_201_CREATED,
        )


class EventOrganizerAssignmentRevokeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id, assignment_id):
        event = _get_existing_event(event_id)

        assignment = _call_service(
            revoke_event_organizer,
            event_id=event.pk,
            assignment_id=assignment_id,
            coordinator=request.user,
        )

        return Response(
            EventOrganizerAssignmentReadSerializer(assignment).data
        )


# ---------------------------------------------------------------------
# Executive Committee approval rounds
# ---------------------------------------------------------------------

class EventApprovalRoundListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id):
        _require_ec_member(request)

        event = _get_existing_event(event_id)

        approval_rounds = (
            EventApprovalRound.objects
            .filter(event=event)
            .select_related(
                "event",
                "submitted_by",
                "finalized_by",
            )
        )

        serializer = EventApprovalRoundSerializer(
            approval_rounds,
            many=True,
        )

        return Response(serializer.data)


# ---------------------------------------------------------------------
# Individual EC approval eligibility
# ---------------------------------------------------------------------

class MyEventApprovalEligibilityView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id, round_id):
        _require_ec_member(request)

        event = _get_existing_event(event_id)

        approval_round = _get_event_approval_round(
            event,
            round_id,
        )

        eligible_member = get_object_or_404(
            EventApprovalEligibleMember.objects.select_related(
                "approval_round",
                "membership",
                "membership__user",
            ),
            approval_round=approval_round,
            membership__user=request.user,
        )

        serializer = EventApprovalEligibleMemberSerializer(
            eligible_member,
        )

        return Response(serializer.data)


# ---------------------------------------------------------------------
# EC conflict-of-interest declaration
# ---------------------------------------------------------------------

class EventApprovalRecusalView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id, round_id, eligible_member_id):
        _require_ec_member(request)

        event = _get_existing_event(event_id)

        approval_round = _get_event_approval_round(
            event,
            round_id,
        )

        eligible_member = _get_eligible_member_for_round(
            approval_round,
            eligible_member_id,
        )

        serializer = EventApprovalRecusalCreateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        recusal = _call_service(
            declare_recusal,
            eligible_member_id=eligible_member.pk,
            declared_by=request.user,
            **serializer.validated_data,
        )

        return Response(
            {
                "id": recusal.pk,
                "eligible_member": recusal.eligible_member_id,
                "reason": recusal.reason,
                "declared_at": recusal.declared_at,
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------
# EC approval voting
# ---------------------------------------------------------------------

class EventApprovalVoteView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id, round_id, eligible_member_id):
        _require_ec_member(request)

        event = _get_existing_event(event_id)

        approval_round = _get_event_approval_round(
            event,
            round_id,
        )

        eligible_member = _get_eligible_member_for_round(
            approval_round,
            eligible_member_id,
        )

        serializer = EventApprovalVoteCreateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        vote = _call_service(
            cast_approval_vote,
            eligible_member_id=eligible_member.pk,
            voter=request.user,
            **serializer.validated_data,
        )

        return Response(
            {
                "id": vote.pk,
                "eligible_member": vote.eligible_member_id,
                "decision": vote.decision,
                "cast_at": vote.cast_at,
            },
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------
# EC approval finalization
# ---------------------------------------------------------------------

class EventApprovalFinalizeView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id, round_id):
        _require_ec_member(request)

        event = _get_existing_event(event_id)

        approval_round = _get_event_approval_round(
            event,
            round_id,
        )

        finalized_round = _call_service(
            finalize_approval_round,
            approval_round_id=approval_round.pk,
            finalized_by=request.user,
        )

        return Response(
            EventApprovalRoundSerializer(finalized_round).data
        )


# ---------------------------------------------------------------------
# Executive Committee Coordinator reassignment
# ---------------------------------------------------------------------

class EventCoordinatorReassignmentView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id):
        _require_ec_member(request)

        event = _get_existing_event(event_id)

        serializer = EventCoordinatorReassignmentCreateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        reassignment = _call_service(
            reassign_event_coordinator,
            event_id=event.pk,
            authorized_by=request.user,
            **serializer.validated_data,
        )

        return Response(
            EventCoordinatorReassignmentSerializer(
                reassignment,
            ).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------
# Coordinator reassignment history
# ---------------------------------------------------------------------

class EventCoordinatorReassignmentHistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id):
        _require_ec_member(request)

        event = _get_existing_event(event_id)

        reassignments = (
            EventCoordinatorReassignment.objects
            .filter(event=event)
            .select_related(
                "event",
                "previous_coordinator",
                "new_coordinator",
                "authorized_by",
            )
        )

        serializer = EventCoordinatorReassignmentSerializer(
            reassignments,
            many=True,
        )

        return Response(serializer.data)


# ---------------------------------------------------------------------
# Event postponement
# ---------------------------------------------------------------------

class EventPostponementListCreateView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, event_id):
        event = _get_existing_event(event_id)

        is_coordinator = (
            has_active_membership(request.user)
            and has_group(request.user, EVENT_COORDINATOR)
            and event.primary_coordinator_id == request.user.pk
        )

        is_ec_member = (
            has_active_membership(request.user)
            and has_group(request.user, EXECUTIVE_COMMITTEE)
        )

        if not (is_coordinator or is_ec_member):
            raise PermissionDenied(
                "You are not authorized to view postponement history."
            )

        postponements = (
            EventPostponement.objects
            .filter(event=event)
            .select_related(
                "event",
                "postponed_by",
            )
        )

        serializer = EventPostponementSerializer(
            postponements,
            many=True,
        )

        return Response(serializer.data)

    def post(self, request, event_id):
        event = _get_existing_event(event_id)

        serializer = EventPostponementCreateSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        postponement = _call_service(
            postpone_event,
            event_id=event.pk,
            coordinator=request.user,
            **serializer.validated_data,
        )

        return Response(
            EventPostponementSerializer(postponement).data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------
# Event cancellation
# ---------------------------------------------------------------------

class EventCancellationView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id):
        event = _get_existing_event(event_id)

        serializer = EventCancellationSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        cancelled_event = _call_service(
            cancel_event,
            event_id=event.pk,
            coordinator=request.user,
            **serializer.validated_data,
        )

        return Response(
            EventReadSerializer(
                cancelled_event,
                context={"request": request},
            ).data
        )


# ---------------------------------------------------------------------
# Event completion
# ---------------------------------------------------------------------

class EventCompletionView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, event_id):
        event = _get_existing_event(event_id)

        completed_event = _call_service(
            complete_event,
            event_id=event.pk,
            coordinator=request.user,
        )

        return Response(
            EventReadSerializer(
                completed_event,
                context={"request": request},
            ).data
        )
