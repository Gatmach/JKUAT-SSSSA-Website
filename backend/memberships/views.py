
from django.core.exceptions import ValidationError as DjangoValidationError
from django.shortcuts import get_object_or_404
from django.db.models import Prefetch
from rest_framework import status
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import (
    AllowAny,
    BasePermission,
    IsAuthenticated,
)
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    ApplicationDocument,
    ApplicationReview,
    Membership,
    MembershipApplication,
    MembershipReinstatement,
    MembershipStatusHistory,
)
from .serializers import (
    ApplicationReviewInputSerializer,
    MembershipApplicationReadSerializer,
    MembershipApplicationSubmissionSerializer,
    MembershipCreationInputSerializer,
    MembershipReadSerializer,
    MembershipReinstatementInputSerializer,
    MembershipReinstatementReadSerializer,
    MembershipStatusTransitionInputSerializer,
)
from .services import (
    create_membership,
    record_membership_reinstatement,
    review_application,
    transition_membership,
)
from .throttles import (
    MembershipApplicationSubmissionEmailThrottle,
    MembershipApplicationSubmissionIPThrottle,
)

# ---------------------------------------------------------------------
# Shared authorization and service helpers
# ---------------------------------------------------------------------

class IsAdministrator(BasePermission):
    """Require an active authenticated Administrator group member."""

    def has_permission(self, request, view):
        user = request.user

        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.groups.filter(name="Administrator").exists()
        )


class IsExecutiveCommitteeMember(BasePermission):
    """Require an active authenticated Executive Committee member."""

    def has_permission(self, request, view):
        user = request.user

        return bool(
            user
            and user.is_authenticated
            and user.is_active
            and user.groups.filter(
                name="Executive Committee"
            ).exists()
        )


def execute_service(service, **kwargs):
    """Translate Django validation errors into DRF validation responses."""

    try:
        return service(**kwargs)
    except DjangoValidationError as exc:
        if hasattr(exc, "message_dict"):
            detail = exc.message_dict
        else:
            detail = exc.messages

        raise ValidationError(detail) from exc

def membership_application_queryset():
    """Return applications with their documents and reviews prefetched."""

    return MembershipApplication.objects.prefetch_related(
        Prefetch(
            "documents",
            queryset=ApplicationDocument.objects.order_by("created_at"),
            to_attr="_prefetched_documents",
        ),
        Prefetch(
            "reviews",
            queryset=ApplicationReview.objects.select_related(
                "reviewer"
            ).order_by("created_at"),
            to_attr="_prefetched_reviews",
        ),
    )

def membership_queryset():
    """Return memberships with related records and users efficiently loaded."""

    return Membership.objects.select_related(
        "user",
        "source_application",
    ).prefetch_related(
        Prefetch(
            "status_history",
            queryset=MembershipStatusHistory.objects.select_related(
                "changed_by"
            ).order_by("effective_at", "created_at"),
            to_attr="_prefetched_status_history",
        ),
        Prefetch(
            "reinstatement_requests",
            queryset=MembershipReinstatement.objects.select_related(
                "recorded_by"
            ).order_by("created_at"),
            to_attr="_prefetched_reinstatements",
        ),
    )
# ---------------------------------------------------------------------
# Public membership application submission
# ---------------------------------------------------------------------

class MembershipApplicationSubmissionView(APIView):
    """Allow public submission of membership applications."""

    permission_classes = [AllowAny]

    throttle_classes = [
        MembershipApplicationSubmissionIPThrottle,
        MembershipApplicationSubmissionEmailThrottle,
    ]
    def post(self, request):
        serializer = MembershipApplicationSubmissionSerializer(
            data=request.data,
            context={"request": request},
        )
        serializer.is_valid(raise_exception=True)

        application = serializer.save()

        return Response(
            {
                "message": "Your membership application was submitted successfully.",
                "application_id": str(application.pk),
                "status": application.status,
                "submitted_at": application.submitted_at,
            },
            status=status.HTTP_201_CREATED,
        )
# ---------------------------------------------------------------------
# Administrator application management
# ---------------------------------------------------------------------

class MembershipApplicationListView(APIView):
    """List membership applications for administrators."""

    permission_classes = [
        IsAuthenticated,
        IsAdministrator,
    ]

    def get(self, request):
        applications = membership_application_queryset().order_by(
            "-submitted_at"
            )

        serializer = MembershipApplicationReadSerializer(
            applications,
            many=True,
            context={"request": request},
        )

        return Response(serializer.data)


class MembershipApplicationDetailView(APIView):
    """Retrieve an individual membership application."""

    permission_classes = [
        IsAuthenticated,
        IsAdministrator,
    ]

    def get(self, request, application_id):
        application = get_object_or_404(
            membership_application_queryset(),
            pk=application_id,
        )

        serializer = MembershipApplicationReadSerializer(
            application,
            context={"request": request},
        )

        return Response(serializer.data)


class MembershipApplicationReviewView(APIView):
    """Allow administrators to approve or reject applications."""

    permission_classes = [
        IsAuthenticated,
        IsAdministrator,
    ]

    def post(self, request, application_id):
        serializer = ApplicationReviewInputSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        execute_service(
            review_application,
            application_id=application_id,
            reviewer=request.user,
            **serializer.validated_data,
        )

        application = get_object_or_404(
            membership_application_queryset(),
            pk=application_id,
        )

        response_serializer = MembershipApplicationReadSerializer(
            application,
            context={"request": request},
        )

        return Response(response_serializer.data)


# ---------------------------------------------------------------------
# Membership creation
# ---------------------------------------------------------------------

class MembershipCreationView(APIView):
    """Create a membership from an approved application."""

    permission_classes = [
        IsAuthenticated,
        IsAdministrator,
    ]

    def post(self, request, application_id):
        serializer = MembershipCreationInputSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        application = get_object_or_404(
            MembershipApplication,
            pk=application_id,
        )

        execute_service(
            create_membership,
            application_id=application.id,
            user=application.user,
            initial_status=serializer.validated_data["initial_status"],
            created_by=request.user,
            reason=serializer.validated_data["reason"],
        )

        membership = get_object_or_404(
            membership_queryset(),
            source_application=application,
        )

        response_serializer = MembershipReadSerializer(
            membership,
            context={"request": request},
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED,
        )


# ---------------------------------------------------------------------
# Administrator membership management
# ---------------------------------------------------------------------

class MembershipListView(APIView):
    """List association memberships for administrators."""

    permission_classes = [
        IsAuthenticated,
        IsAdministrator,
    ]

    def get(self, request):
        memberships = membership_queryset().order_by(
            "-joined_at"
            )

        serializer = MembershipReadSerializer(
            memberships,
            many=True,
            context={"request": request},
        )

        return Response(serializer.data)


class MembershipDetailView(APIView):
    """Retrieve an individual membership."""

    permission_classes = [
        IsAuthenticated,
        IsAdministrator,
    ]

    def get(self, request, membership_id):
        membership = get_object_or_404(
            membership_queryset(),
            pk=membership_id,
        )

        serializer = MembershipReadSerializer(
            membership,
            context={"request": request},
        )

        return Response(serializer.data)


class MembershipStatusTransitionView(APIView):
    """Perform an authorized membership status transition."""

    permission_classes = [
        IsAuthenticated,
        IsAdministrator,
    ]

    def post(self, request, membership_id):
        serializer = MembershipStatusTransitionInputSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        execute_service(
            transition_membership,
            membership_id=membership_id,
            new_status=serializer.validated_data["new_status"],
            changed_by=request.user,
            reason=serializer.validated_data["reason"],
            suspension_ends_at=serializer.validated_data.get(
                "suspension_ends_at"
            ),
        )

        membership = get_object_or_404(
            membership_queryset(),
            pk=membership_id,
        )

        response_serializer = MembershipReadSerializer(
            membership,
            context={"request": request},
        )

        return Response(response_serializer.data)


# ---------------------------------------------------------------------
# Exceptional Executive Committee reinstatement
# ---------------------------------------------------------------------

class MembershipReinstatementView(APIView):
    """Record an Executive Committee reinstatement decision."""

    permission_classes = [
        IsAuthenticated,
        IsExecutiveCommitteeMember,
    ]

    def post(self, request, membership_id):
        serializer = MembershipReinstatementInputSerializer(
            data=request.data,
        )
        serializer.is_valid(raise_exception=True)

        reinstatement = execute_service(
            record_membership_reinstatement,
            membership_id=membership_id,
            recorded_by=request.user,
            **serializer.validated_data,
        )

        response_serializer = MembershipReinstatementReadSerializer(
            reinstatement,
            context={"request": request},
        )

        return Response(
            response_serializer.data,
            status=status.HTTP_201_CREATED,
        )
