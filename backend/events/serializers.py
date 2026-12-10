
from rest_framework import serializers

from events.models import (
    Event,
    EventCategory,
    EventOrganizerAssignment,
    EventApprovalRound,
    EventApprovalEligibleMember,
    EventApprovalRecusal,
    EventApprovalVote,
    EventCoordinatorReassignment,
    EventPostponement,
)


# ---------------------------------------------------------------------
# Event categories
# ---------------------------------------------------------------------

class EventCategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = EventCategory
        fields = (
            "id",
            "name",
            "slug",
            "description",
            "is_active",
            "sort_order",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Event creation and updates
# ---------------------------------------------------------------------

class EventWriteSerializer(serializers.ModelSerializer):
    category_id = serializers.IntegerField()

    class Meta:
        model = Event
        fields = (
            "title",
            "description",
            "category_id",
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
        )

    def validate_category_id(self, value):
        if not EventCategory.objects.filter(
            pk=value,
            is_active=True,
        ).exists():
            raise serializers.ValidationError(
                "The selected category does not exist or is inactive."
            )

        return value


class EventReadSerializer(serializers.ModelSerializer):
    category = EventCategorySerializer(read_only=True)
    primary_coordinator_email = serializers.EmailField(
        source="primary_coordinator.email",
        read_only=True,
    )

    class Meta:
        model = Event
        fields = (
            "id",
            "title",
            "description",
            "category",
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
            "status",
            "primary_coordinator",
            "primary_coordinator_email",
            "is_featured",
            "postponement_reason",
            "cancelled_at",
            "cancellation_reason",
            "completed_at",
            "created_at",
            "updated_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Event approval submission
# ---------------------------------------------------------------------

class EventApprovalSubmissionSerializer(serializers.Serializer):
    review_deadline = serializers.DateTimeField(
        required=False,
    )
    is_expedited = serializers.BooleanField(
        required=False,
        default=False,
    )
    expedited_reason = serializers.CharField(
        required=False,
        allow_blank=True,
        default="",
    )

    def validate(self, attrs):
        if (
            attrs.get("is_expedited")
            and not attrs.get("expedited_reason", "").strip()
        ):
            raise serializers.ValidationError({
                "expedited_reason": (
                    "A reason is required for expedited approval."
                )
            })

        return attrs


# ---------------------------------------------------------------------
# Organizer assignments
# ---------------------------------------------------------------------

class EventOrganizerAssignmentCreateSerializer(serializers.Serializer):
    organizer_id = serializers.IntegerField()
    duties = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )


class EventOrganizerAssignmentReadSerializer(
    serializers.ModelSerializer
):
    organizer_email = serializers.EmailField(
        source="organizer.email",
        read_only=True,
    )

    class Meta:
        model = EventOrganizerAssignment
        fields = (
            "id",
            "event",
            "organizer",
            "organizer_email",
            "assigned_by",
            "duties",
            "is_active",
            "revoked_at",
            "revoked_by",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Approval rounds and eligible members
# ---------------------------------------------------------------------

class EventApprovalRoundSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventApprovalRound
        fields = (
            "id",
            "event",
            "round_number",
            "submitted_by",
            "submitted_at",
            "review_deadline",
            "eligible_member_count",
            "quorum_required",
            "status",
            "is_expedited",
            "expedited_reason",
            "finalized_at",
            "finalized_by",
            "decision_summary",
        )
        read_only_fields = fields


class EventApprovalEligibleMemberSerializer(
    serializers.ModelSerializer
):
    member_email = serializers.EmailField(
        source="membership.user.email",
        read_only=True,
    )

    class Meta:
        model = EventApprovalEligibleMember
        fields = (
            "id",
            "approval_round",
            "membership",
            "member_email",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Approval recusals and votes
# ---------------------------------------------------------------------

class EventApprovalRecusalSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventApprovalRecusal
        fields = (
            "id",
            "eligible_member",
            "reason",
            "declared_at",
        )
        read_only_fields = fields


class EventApprovalRecusalCreateSerializer(serializers.Serializer):
    reason = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )


class EventApprovalVoteSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventApprovalVote
        fields = (
            "id",
            "eligible_member",
            "decision",
            "cast_at",
            "invalidated_at",
            "invalidation_reason",
        )
        read_only_fields = fields


class EventApprovalVoteCreateSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=EventApprovalVote.Decision.choices,
    )


# ---------------------------------------------------------------------
# Primary Coordinator reassignment
# ---------------------------------------------------------------------

class EventCoordinatorReassignmentCreateSerializer(
    serializers.Serializer
):
    new_coordinator_id = serializers.IntegerField()
    reason = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )


class EventCoordinatorReassignmentSerializer(
    serializers.ModelSerializer
):
    class Meta:
        model = EventCoordinatorReassignment
        fields = (
            "id",
            "event",
            "previous_coordinator",
            "new_coordinator",
            "authorized_by",
            "reason",
            "authorized_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Event postponement
# ---------------------------------------------------------------------

class EventPostponementCreateSerializer(serializers.Serializer):
    new_start_at = serializers.DateTimeField()
    new_end_at = serializers.DateTimeField()
    reason = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )

    def validate(self, attrs):
        if attrs["new_end_at"] <= attrs["new_start_at"]:
            raise serializers.ValidationError({
                "new_end_at": (
                    "The new event end time must be after its start time."
                )
            })

        return attrs


class EventPostponementSerializer(serializers.ModelSerializer):
    class Meta:
        model = EventPostponement
        fields = (
            "id",
            "event",
            "previous_start_at",
            "previous_end_at",
            "new_start_at",
            "new_end_at",
            "reason",
            "postponed_by",
            "postponed_at",
        )
        read_only_fields = fields


# ---------------------------------------------------------------------
# Event cancellation
# ---------------------------------------------------------------------

class EventCancellationSerializer(serializers.Serializer):
    reason = serializers.CharField(
        allow_blank=False,
        trim_whitespace=True,
    )
