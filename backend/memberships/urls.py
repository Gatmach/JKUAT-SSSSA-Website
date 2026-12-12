from django.urls import path

from .views import (
    MembershipApplicationSubmissionView,
    MembershipApplicationListView,
    MembershipApplicationDetailView,
    MembershipApplicationReviewView,
    MembershipCreationView,
    MembershipListView,
    MembershipDetailView,
    MembershipStatusTransitionView,
    MembershipReinstatementView,
)


urlpatterns = [
    # Membership applications
    path(
        "applications/submit/",
        MembershipApplicationSubmissionView.as_view(),
        name="membership-application-submit",
    ),
    path(
        "applications/",
        MembershipApplicationListView.as_view(),
        name="membership-application-list",
    ),
    path(
        "applications/<uuid:application_id>/",
        MembershipApplicationDetailView.as_view(),
        name="membership-application-detail",
    ),
    path(
        "applications/<uuid:application_id>/review/",
        MembershipApplicationReviewView.as_view(),
        name="membership-application-review",
    ),
    path(
        "applications/<uuid:application_id>/create-membership/",
        MembershipCreationView.as_view(),
        name="membership-create",
    ),

    # Membership management
    path(
        "",
        MembershipListView.as_view(),
        name="membership-list",
    ),
    path(
        "<uuid:membership_id>/",
        MembershipDetailView.as_view(),
        name="membership-detail",
    ),
    path(
        "<uuid:membership_id>/transition/",
        MembershipStatusTransitionView.as_view(),
        name="membership-status-transition",
    ),
    path(
        "<uuid:membership_id>/reinstate/",
        MembershipReinstatementView.as_view(),
        name="membership-reinstatement",
    ),
]