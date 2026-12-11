
from django.urls import path

from events.views import (
    EventCategoryListView,
    EventListCreateView,
    EventDetailView,
    EventApprovalSubmissionView,
    EventOrganizerAssignmentListCreateView,
    EventOrganizerAssignmentRevokeView,
    EventApprovalRoundListView,
    MyEventApprovalEligibilityView,
    EventApprovalRecusalView,
    EventApprovalVoteView,
    EventApprovalFinalizeView,
    EventCoordinatorReassignmentView,
    EventCoordinatorReassignmentHistoryView,
    EventPostponementListCreateView,
    EventCancellationView,
    EventCompletionView,
)


app_name = "events"


urlpatterns = [
    # Categories
    path(
        "categories/",
        EventCategoryListView.as_view(),
        name="category-list",
    ),

    # Events
    path(
        "",
        EventListCreateView.as_view(),
        name="event-list-create",
    ),
    path(
        "<int:event_id>/",
        EventDetailView.as_view(),
        name="event-detail",
    ),

    # Approval submission
    path(
        "<int:event_id>/submit-for-approval/",
        EventApprovalSubmissionView.as_view(),
        name="event-submit-approval",
    ),

    # Organizers
    path(
        "<int:event_id>/organizers/",
        EventOrganizerAssignmentListCreateView.as_view(),
        name="organizer-list-create",
    ),
    path(
        "<int:event_id>/organizers/<int:assignment_id>/revoke/",
        EventOrganizerAssignmentRevokeView.as_view(),
        name="organizer-revoke",
    ),

    # Executive Committee approval
    path(
        "<int:event_id>/approval-rounds/",
        EventApprovalRoundListView.as_view(),
        name="approval-round-list",
    ),
    path(
        "<int:event_id>/approval-rounds/<int:round_id>/my-eligibility/",
        MyEventApprovalEligibilityView.as_view(),
        name="approval-my-eligibility",
    ),
    path(
        "<int:event_id>/approval-rounds/<int:round_id>/eligible-members/"
        "<int:eligible_member_id>/recuse/",
        EventApprovalRecusalView.as_view(),
        name="approval-recusal",
    ),
    path(
        "<int:event_id>/approval-rounds/<int:round_id>/eligible-members/"
        "<int:eligible_member_id>/vote/",
        EventApprovalVoteView.as_view(),
        name="approval-vote",
    ),
    path(
        "<int:event_id>/approval-rounds/<int:round_id>/finalize/",
        EventApprovalFinalizeView.as_view(),
        name="approval-finalize",
    ),

    # Coordinator reassignment
    path(
        "<int:event_id>/coordinator/reassign/",
        EventCoordinatorReassignmentView.as_view(),
        name="coordinator-reassign",
    ),
    path(
        "<int:event_id>/coordinator/reassignment-history/",
        EventCoordinatorReassignmentHistoryView.as_view(),
        name="coordinator-reassignment-history",
    ),

    # Postponement
    path(
        "<int:event_id>/postponements/",
        EventPostponementListCreateView.as_view(),
        name="postponement-list-create",
    ),

    # Cancellation and completion
    path(
        "<int:event_id>/cancel/",
        EventCancellationView.as_view(),
        name="event-cancel",
    ),
    path(
        "<int:event_id>/complete/",
        EventCompletionView.as_view(),
        name="event-complete",
    ),
]
