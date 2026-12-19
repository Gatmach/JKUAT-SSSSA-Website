
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from rest_framework.exceptions import PermissionDenied

from accounts.services import send_account_activation_email

from .models import (
    ApplicationReview,
    Membership,
    MembershipApplication,
    MembershipStatusHistory,
    MembershipReinstatement,
)

def _schedule_event_approval_vote_invalidation(*, membership_id):
    """Invalidate affected event approval votes after membership changes."""

    def invalidate_votes():
        from events.models import (
            EventApprovalEligibleMember,
            EventApprovalRound,
        )
        from events.services.approval import (
            invalidate_ineligible_votes,
        )

        approval_round_ids = (
            EventApprovalEligibleMember.objects
            .filter(
                membership_id=membership_id,
                approval_round__status=EventApprovalRound.Status.OPEN,
            )
            .values_list("approval_round_id", flat=True)
            .distinct()
        )

        for approval_round_id in approval_round_ids:
            invalidate_ineligible_votes(
                approval_round_id=approval_round_id,
            )
    transaction.on_commit(invalidate_votes, robust=True)

# ---------------------------------------------------------------------
# Authorization helpers
# ---------------------------------------------------------------------

def _require_active_user(user):
    """Require an active authenticated user."""
    if (
        not user
        or not user.is_authenticated
        or not user.is_active
    ):
        raise PermissionDenied(
            "An active authenticated user is required."
        )


def _require_group_member(user, group_name, action):
    """
    Require an active authenticated user who explicitly belongs
    to the specified authorization group.

    Superuser status does not bypass group membership.
    """
    _require_active_user(user)

    if not user.groups.filter(name=group_name).exists():
        raise PermissionDenied(
            f"Only authorized {group_name} members may {action}."
        )


# ---------------------------------------------------------------------
# Membership application review
# ---------------------------------------------------------------------

@transaction.atomic
def review_application(
    *,
    application_id,
    reviewer,
    decision,
    reason="",
):
    """Review an application and create an inactive account on approval."""

    _require_group_member(
        reviewer,
        "Administrator",
        "review membership applications",
    )

    try:
        application = (
            MembershipApplication.objects
            .select_for_update()
            .get(pk=application_id)
        )
    except MembershipApplication.DoesNotExist:
        raise ValidationError(
            "The membership application does not exist."
        )

    reviewable_statuses = {
        MembershipApplication.Status.SUBMITTED,
        MembershipApplication.Status.UNDER_REVIEW,
    }

    if application.status not in reviewable_statuses:
        raise ValidationError(
            "Only submitted or under-review applications can be reviewed."
        )

    if decision not in ApplicationReview.Decision.values:
        raise ValidationError(
            "Invalid application review decision."
        )

    reason = (reason or "").strip()

    if (
        decision == ApplicationReview.Decision.REJECTED
        and not reason
    ):
        raise ValidationError(
            "A reason is required when rejecting an application."
        )

    application.full_clean()

    review = ApplicationReview(
        application=application,
        reviewer=reviewer,
        decision=decision,
        reason=reason,
    )
    review.full_clean()

    user = None

    if decision == ApplicationReview.Decision.APPROVED:
        if application.user_id:
            raise ValidationError(
                "This application already has an associated user account."
            )

        User = get_user_model()

        email = application.email.strip()

        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError(
                "An account already exists for this email address. "
                "The existing account must be resolved before approval."
            )

        user = User.objects.create_user(
            email=email,
            password=None,
            first_name=application.first_name,
            last_name=application.last_name,
            is_active=False,
        )

        application.user = user
        application.status = MembershipApplication.Status.APPROVED

    else:
        application.status = MembershipApplication.Status.REJECTED

    review.save()

    application.updated_by = reviewer
    application.save(
        update_fields=[
            "user",
            "status",
            "updated_by",
            "updated_at",
        ]
    )

    if user is not None:
        transaction.on_commit(
            lambda user_id=user.pk: send_account_activation_email(
                get_user_model().objects.get(pk=user_id)
            )
        )

    return review


# ---------------------------------------------------------------------
# Membership creation
# ---------------------------------------------------------------------

@transaction.atomic
def create_membership(
    *,
    application_id,
    user,
    initial_status,
    created_by,
    reason,
):
    """Create a membership from an approved application."""

    _require_group_member(
        created_by,
        "Administrator",
        "create memberships",
    )

    try:
        application = (
            MembershipApplication.objects
            .select_for_update()
            .get(pk=application_id)
        )
    except MembershipApplication.DoesNotExist:
        raise ValidationError(
            "The membership application does not exist."
        )

    if application.status != MembershipApplication.Status.APPROVED:
        raise ValidationError(
            "Only approved applications can create memberships."
        )

    if not application.user_id:
        raise ValidationError(
            "The approved application has no associated user account."
        )

    if not user or not user.is_authenticated:
        raise ValidationError(
            "A valid authenticated user is required."
        )

    if application.user_id != user.pk:
        raise ValidationError(
            "The user must be the account associated with this application."
        )

    if initial_status not in Membership.Status.values:
        raise ValidationError(
            "Invalid initial membership status."
        )

    reason = (reason or "").strip()

    if not reason:
        raise ValidationError(
            "A reason is required when creating a membership."
        )

    if Membership.objects.filter(
        source_application=application
    ).exists():
        raise ValidationError(
            "A membership already exists for this application."
        )

    if Membership.objects.filter(user=user).exists():
        raise ValidationError(
            "This user already has a membership."
        )

    membership = Membership(
        user=user,
        source_application=application,
        nationality=application.nationality,
        institution=application.institution,
        applicant_category=application.applicant_category,
        first_name=application.first_name,
        last_name=application.last_name,
        email=application.email,
        phone_number=application.phone_number,
        location=application.location,
        registration_number=application.registration_number,
        course=application.course,
        campus=application.campus,
        expected_graduation_year=application.expected_graduation_year,
        actual_graduation_year=application.actual_graduation_year,
        status=initial_status,
        created_by=created_by,
        updated_by=created_by,
    )

    membership.full_clean()
    membership.save()

    history = MembershipStatusHistory(
        membership=membership,
        previous_status=None,
        new_status=initial_status,
        reason=reason,
        change_source=MembershipStatusHistory.ChangeSource.USER,
        changed_by=created_by,
        effective_at=timezone.now(),
    )

    history.full_clean()
    history.save()

    return membership


# ---------------------------------------------------------------------
# Ordinary membership status transitions
# ---------------------------------------------------------------------

@transaction.atomic
def transition_membership(
    *,
    membership_id,
    new_status,
    changed_by,
    reason,
    suspension_ends_at=None,
):
    """Perform an authorized membership status transition with audit history."""

    _require_group_member(
        changed_by,
        "Administrator",
        "change membership statuses",
    )

    try:
        membership = (
            Membership.objects
            .select_for_update()
            .get(pk=membership_id)
        )
    except Membership.DoesNotExist:
        raise ValidationError(
            "The membership does not exist."
        )

    reason = (reason or "").strip()

    if not reason:
        raise ValidationError(
            "A reason is required for every status change."
        )

    allowed_transitions = {
        Membership.Status.ACTIVE: {
            Membership.Status.SUSPENDED,
            Membership.Status.REVOKED,
        },
        Membership.Status.SUSPENDED: {
            Membership.Status.ACTIVE,
            Membership.Status.REVOKED,
        },
        Membership.Status.REVOKED: set(),
    }

    if new_status not in Membership.Status.values:
        raise ValidationError(
            "Invalid membership status."
        )

    if new_status not in allowed_transitions[membership.status]:
        raise ValidationError(
            f"Transition from {membership.status} to {new_status} "
            "is not allowed."
        )

    if new_status == Membership.Status.SUSPENDED:
        if suspension_ends_at is not None:
            if timezone.is_naive(suspension_ends_at):
                raise ValidationError(
                    "The suspension end date must include a timezone."
                )

            if suspension_ends_at <= timezone.now():
                raise ValidationError(
                    "The suspension end date must be in the future."
                )

    elif suspension_ends_at is not None:
        raise ValidationError(
            "A suspension end date can only be set for "
            "a suspended membership."
        )

    previous_status = membership.status
    effective_at = timezone.now()

    membership.status = new_status
    membership.suspension_ends_at = (
        suspension_ends_at
        if new_status == Membership.Status.SUSPENDED
        else None
    )
    membership.updated_by = changed_by

    membership.full_clean()
    membership.save(
        update_fields=[
            "status",
            "suspension_ends_at",
            "updated_by",
            "updated_at",
        ]
    )

    history = MembershipStatusHistory(
        membership=membership,
        previous_status=previous_status,
        new_status=new_status,
        reason=reason,
        change_source=MembershipStatusHistory.ChangeSource.USER,
        changed_by=changed_by,
        effective_at=effective_at,
    )
    history.full_clean()
    history.save()

    if new_status != Membership.Status.ACTIVE:
        _schedule_event_approval_vote_invalidation(
            membership_id=membership.pk,
        )

    return membership


# ---------------------------------------------------------------------
# Exceptional Executive Committee reinstatement
# ---------------------------------------------------------------------

@transaction.atomic
def record_membership_reinstatement(
    *,
    membership_id,
    recorded_by,
    decision,
    justification,
    executive_committee_reference,
    decision_date,
):
    """
    Record a formal Executive Committee reinstatement resolution.

    The resolution must already have been made through the applicable
    committee decision process. This service records the resolution
    and does not independently verify individual committee votes.
    """

    _require_group_member(
        recorded_by,
        "Executive Committee",
        "record membership reinstatement decisions",
    )

    try:
        membership = (
            Membership.objects
            .select_for_update()
            .get(pk=membership_id)
        )
    except Membership.DoesNotExist:
        raise ValidationError(
            "The membership does not exist."
        )

    if membership.status != Membership.Status.REVOKED:
        raise ValidationError(
            "Exceptional reinstatement is only applicable "
            "to revoked memberships."
        )

    if decision not in MembershipReinstatement.Decision.values:
        raise ValidationError(
            "Invalid reinstatement decision."
        )

    justification = (justification or "").strip()

    executive_committee_reference = (
        executive_committee_reference or ""
    ).strip()

    if not justification:
        raise ValidationError(
            "A justification is required."
        )

    if not executive_committee_reference:
        raise ValidationError(
            "The formal Executive Committee resolution reference is required."
        )

    reinstatement = MembershipReinstatement(
        membership=membership,
        justification=justification,
        decision=decision,
        executive_committee_reference=executive_committee_reference,
        decision_date=decision_date,
        recorded_by=recorded_by,
    )

    reinstatement.full_clean()
    reinstatement.save()

    if decision == MembershipReinstatement.Decision.APPROVED:
        effective_at = timezone.now()
        previous_status = membership.status

        membership.status = Membership.Status.ACTIVE
        membership.suspension_ends_at = None
        membership.updated_by = recorded_by

        membership.full_clean()
        membership.save(
            update_fields=[
                "status",
                "suspension_ends_at",
                "updated_by",
                "updated_at",
            ]
        )

        history = MembershipStatusHistory(
            membership=membership,
            previous_status=previous_status,
            new_status=Membership.Status.ACTIVE,
            reason=(
                "Exceptional reinstatement approved by the "
                "Executive Committee. "
                f"Resolution: {executive_committee_reference}. "
                f"Justification: {justification}"
            ),
            change_source=(
                MembershipStatusHistory.ChangeSource.EXECUTIVE_COMMITTEE
            ),
            changed_by=recorded_by,
            effective_at=effective_at,
        )

        history.full_clean()
        history.save()

    return reinstatement


# ---------------------------------------------------------------------
# Automatic expiration of timed suspensions
# ---------------------------------------------------------------------

def expire_membership_suspensions(*, now=None):
    """Automatically restore memberships whose timed suspensions have expired."""

    now = now or timezone.now()

    expired_ids = (
        Membership.objects
        .filter(
            status=Membership.Status.SUSPENDED,
            suspension_ends_at__lte=now,
        )
        .values_list("pk", flat=True)
    )

    restored_count = 0

    for membership_id in expired_ids.iterator():
        with transaction.atomic():
            try:
                membership = (
                    Membership.objects
                    .select_for_update()
                    .get(
                        pk=membership_id,
                        status=Membership.Status.SUSPENDED,
                        suspension_ends_at__lte=now,
                    )
                )
            except Membership.DoesNotExist:
                continue

            previous_status = membership.status
            effective_at = now

            membership.status = Membership.Status.ACTIVE
            membership.suspension_ends_at = None
            membership.updated_by = None

            membership.full_clean()
            membership.save(
                update_fields=[
                    "status",
                    "suspension_ends_at",
                    "updated_by",
                    "updated_at",
                ]
            )

            history = MembershipStatusHistory(
                membership=membership,
                previous_status=previous_status,
                new_status=Membership.Status.ACTIVE,
                reason=(
                    "Time-limited suspension expired automatically."
                ),
                change_source=(
                    MembershipStatusHistory.ChangeSource.SYSTEM
                ),
                changed_by=None,
                effective_at=effective_at,
            )

            history.full_clean()
            history.save()

            restored_count += 1

    return restored_count
