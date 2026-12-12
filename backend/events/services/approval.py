from datetime import timedelta
from rest_framework.exceptions import PermissionDenied
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from memberships.models import Membership

from events.models import (
    Event,
    EventApprovalRound,
    EventApprovalEligibleMember,
)


APPROVAL_REVIEW_PERIOD = timedelta(hours=48)
MINIMUM_APPROVAL_QUORUM = 2


@transaction.atomic
def open_approval_round(
    *,
    event,
    submitted_by,
    review_deadline=None,
    is_expedited=False,
    expedited_reason="",
):
    """
    Open an EC approval round and freeze the eligible-member snapshot.

    Every approval round requires at least two eligible EC reviewers.
    Expedited reviews use the same quorum as ordinary reviews.
    """

    now = timezone.now()

    if review_deadline is None:
        review_deadline = now + APPROVAL_REVIEW_PERIOD

    if review_deadline <= now:
        raise ValidationError(
            "The review deadline must be in the future."
        )

    expedited_reason = (expedited_reason or "").strip()

    if is_expedited and not expedited_reason:
        raise ValidationError(
            "A reason is required for expedited approval."
        )

    if not is_expedited:
        expedited_reason = ""

    # Lock the event to prevent concurrent approval-round creation.
    event = Event.objects.select_for_update().get(pk=event.pk)

    if event.status != Event.Status.PENDING_APPROVAL:
        raise ValidationError(
            "The event must be pending approval before opening a round."
        )

    if EventApprovalRound.objects.filter(
        event=event,
        status=EventApprovalRound.Status.OPEN,
    ).exists():
        raise ValidationError(
            "This event already has an open approval round."
        )

    # Capture active association members with active accounts
    # who currently belong to the Executive Committee.
    eligible_memberships = list(
        Membership.objects
        .select_for_update(of=("self",))
        .filter(
            status=Membership.Status.ACTIVE,
            user__is_active=True,
            user__groups__name="Executive Committee",
        )
        .distinct()
        .order_by("pk")
    )

    eligible_count = len(eligible_memberships)

    if eligible_count < MINIMUM_APPROVAL_QUORUM:
        raise ValidationError(
            "An approval round requires at least two active "
            "Executive Committee members."
        )

    # The quorum is always two, including expedited reviews.
    quorum_required = MINIMUM_APPROVAL_QUORUM

    previous_rounds = EventApprovalRound.objects.filter(event=event)

    round_number = (
        max(
            previous_rounds.values_list(
                "round_number",
                flat=True,
            ),
            default=0,
        )
        + 1
    )

    approval_round = EventApprovalRound.objects.create(
        event=event,
        round_number=round_number,
        submitted_by=submitted_by,
        review_deadline=review_deadline,
        eligible_member_count=eligible_count,
        quorum_required=quorum_required,
        is_expedited=is_expedited,
        expedited_reason=expedited_reason,
    )

    # Preserve the membership snapshot for this approval round.
    EventApprovalEligibleMember.objects.bulk_create(
        [
            EventApprovalEligibleMember(
                approval_round=approval_round,
                membership=membership,
            )
            for membership in eligible_memberships
        ]
    )

    return approval_round


@transaction.atomic
def declare_recusal(
    *,
    eligible_member_id,
    declared_by,
    reason,
):
    """
    Record an EC member's conflict-of-interest declaration.

    A member can only declare their own recusal.

    If the member has already voted, the vote is invalidated while
    preserving the original decision and its audit history.
    """

    from events.models import (
        EventApprovalRecusal,
        EventApprovalVote,
    )

    reason = (reason or "").strip()

    if not reason:
        raise ValidationError(
            "A conflict-of-interest reason is required."
        )

    # Obtain references before acquiring locks.
    eligible_reference = (
        EventApprovalEligibleMember.objects
        .only("approval_round_id", "membership_id")
        .get(pk=eligible_member_id)
    )

    round_reference = (
        EventApprovalRound.objects
        .only("event_id")
        .get(pk=eligible_reference.approval_round_id)
    )

    # Consistent lock order: event -> round -> membership -> eligible.
    Event.objects.select_for_update().get(
        pk=round_reference.event_id
    )

    approval_round = EventApprovalRound.objects.select_for_update().get(
        pk=eligible_reference.approval_round_id
    )

    if approval_round.status != EventApprovalRound.Status.OPEN:
        raise ValidationError(
            "Recusals can only be declared during an open approval round."
        )

    if timezone.now() >= approval_round.review_deadline:
        raise ValidationError(
            "The recusal deadline has passed."
        )

    membership = (
        Membership.objects
        .select_for_update(of=("self",))
        .select_related("user")
        .get(pk=eligible_reference.membership_id)
    )

    eligible_member = (
        EventApprovalEligibleMember.objects
        .select_for_update(of=("self",))
        .get(pk=eligible_member_id)
    )

    if membership.user_id != declared_by.pk:
        raise PermissionDenied(
            "You can only declare your own conflict of interest."
        )
    if (
        not declared_by.is_active
        or not membership.user.is_active
        or membership.status != Membership.Status.ACTIVE
        or not declared_by.groups.filter(
            name="Executive Committee"
        ).exists()
    ):
        raise PermissionDenied(
            "Only an active Executive Committee member with active "
            "association membership can declare a recusal."
        )
    if EventApprovalRecusal.objects.filter(
        eligible_member=eligible_member
    ).exists():
        raise ValidationError(
            "A recusal has already been recorded for this member."
        )

    recusal = EventApprovalRecusal.objects.create(
        eligible_member=eligible_member,
        reason=reason,
    )

    # A recusal after voting invalidates the earlier vote.
    vote = (
        EventApprovalVote.objects
        .select_for_update(of=("self",))
        .filter(eligible_member=eligible_member)
        .first()
    )

    if vote and not vote.invalidated_at:
        vote.invalidated_at = timezone.now()
        vote.invalidation_reason = (
            "Vote invalidated because the member declared a "
            f"conflict of interest: {reason}"
        )

        vote.save(
            update_fields=[
                "invalidated_at",
                "invalidation_reason",
                "updated_at",
            ]
        )

    return recusal


@transaction.atomic
def cast_approval_vote(
    *,
    eligible_member_id,
    voter,
    decision,
):
    """
    Cast an immutable EC approval vote after rechecking eligibility.
    """

    from events.models import (
        EventApprovalRecusal,
        EventApprovalVote,
    )

    if decision not in EventApprovalVote.Decision.values:
        raise ValidationError("Invalid voting decision.")

    eligible_reference = (
        EventApprovalEligibleMember.objects
        .only("approval_round_id", "membership_id")
        .get(pk=eligible_member_id)
    )

    round_reference = (
        EventApprovalRound.objects
        .only("event_id")
        .get(pk=eligible_reference.approval_round_id)
    )

    # Consistent lock order: event -> round -> membership -> eligible.
    Event.objects.select_for_update().get(
        pk=round_reference.event_id
    )

    approval_round = EventApprovalRound.objects.select_for_update().get(
        pk=eligible_reference.approval_round_id
    )

    if approval_round.status != EventApprovalRound.Status.OPEN:
        raise ValidationError(
            "Voting is only permitted during an open approval round."
        )

    now = timezone.now()

    if now >= approval_round.review_deadline:
        raise ValidationError(
            "The voting deadline has passed. Votes are no longer accepted."
        )

    membership = (
        Membership.objects
        .select_for_update(of=("self",))
        .select_related("user")
        .get(pk=eligible_reference.membership_id)
    )

    eligible_member = (
        EventApprovalEligibleMember.objects
        .select_for_update(of=("self",))
        .get(pk=eligible_member_id)
    )

    if membership.user_id != voter.pk:
        raise PermissionDenied(
            "You can only cast your own vote."
        )

    if (
        not voter.is_active
        or not membership.user.is_active
        or membership.status != Membership.Status.ACTIVE
        or not voter.groups.filter(
            name="Executive Committee"
        ).exists()
    ):
        raise PermissionDenied(
            "Only an active Executive Committee member with active "
            "association membership can cast a vote."
        )

    if EventApprovalRecusal.objects.filter(
        eligible_member=eligible_member
    ).exists():
        raise PermissionDenied(
            "A recused member cannot vote."
        )

    if EventApprovalVote.objects.filter(
        eligible_member=eligible_member
    ).exists():
        raise ValidationError(
            "A vote has already been recorded for this member."
        )

    vote = EventApprovalVote(
        eligible_member=eligible_member,
        decision=decision,
    )

    vote.full_clean()
    vote.save()

    return vote


@transaction.atomic
def invalidate_ineligible_votes(*, approval_round_id):
    """
    Invalidate votes cast by members who are no longer eligible.

    Original vote decisions are preserved for audit purposes.
    """

    from events.models import (
        EventApprovalVote,
        EventApprovalRecusal,
    )

    round_reference = (
        EventApprovalRound.objects
        .only("event_id")
        .get(pk=approval_round_id)
    )

    Event.objects.select_for_update().get(
        pk=round_reference.event_id
    )

    approval_round = EventApprovalRound.objects.select_for_update().get(
        pk=approval_round_id
    )

    if approval_round.status != EventApprovalRound.Status.OPEN:
        raise ValidationError(
            "Only an open approval round can have its votes invalidated."
        )

    # Lock memberships before eligible-member and vote records.
    membership_ids = list(
        EventApprovalEligibleMember.objects
        .filter(approval_round=approval_round)
        .order_by("membership_id")
        .values_list("membership_id", flat=True)
    )

    locked_memberships = {
        membership.pk: membership
        for membership in (
            Membership.objects
            .select_for_update(of=("self",))
            .select_related("user")
            .filter(pk__in=membership_ids)
            .order_by("pk")
        )
    }

    eligible_members = list(
        EventApprovalEligibleMember.objects
        .select_for_update(of=("self",))
        .filter(approval_round=approval_round)
        .order_by("pk")
    )

    eligible_by_id = {
        eligible.pk: eligible
        for eligible in eligible_members
    }

    votes = list(
        EventApprovalVote.objects
        .select_for_update(of=("self",))
        .filter(
            eligible_member__approval_round=approval_round,
            invalidated_at__isnull=True,
        )
        .order_by("pk")
    )

    invalidated_count = 0

    for vote in votes:
        eligible_member = eligible_by_id.get(
            vote.eligible_member_id
        )

        if eligible_member is None:
            continue

        membership = locked_memberships.get(
            eligible_member.membership_id
        )

        if membership is None:
            continue

        user = membership.user
        reasons = []

        if membership.status != Membership.Status.ACTIVE:
            reasons.append(
                "association membership is no longer active"
            )

        if not user.is_active:
            reasons.append(
                "user account is no longer active"
            )

        if not user.groups.filter(
            name="Executive Committee"
        ).exists():
            reasons.append(
                "user is no longer in the Executive Committee"
            )

        if EventApprovalRecusal.objects.filter(
            eligible_member=eligible_member
        ).exists():
            reasons.append(
                "member declared a conflict of interest"
            )

        if reasons:
            vote.invalidated_at = timezone.now()
            vote.invalidation_reason = (
                "Vote invalidated: " + "; ".join(reasons) + "."
            )

            vote.save(
                update_fields=[
                    "invalidated_at",
                    "invalidation_reason",
                    "updated_at",
                ]
            )

            invalidated_count += 1

    return invalidated_count


@transaction.atomic
def finalize_approval_round(
    *,
    approval_round_id,
    finalized_by=None,
):
    """
    Finalize an EC approval round after its review deadline.

    Approval requires:
    - At least two valid, non-recused votes.
    - Unanimous approval among the valid votes.

    A human finalizer must be an active EC member.
    None is reserved for system-triggered finalization.
    """

    from events.models import EventApprovalVote

    # Lock the event first to maintain consistent lock ordering.
    initial_round = (
        EventApprovalRound.objects
        .only("event_id")
        .get(pk=approval_round_id)
    )

    event = Event.objects.select_for_update().get(
        pk=initial_round.event_id
    )

    approval_round = EventApprovalRound.objects.select_for_update().get(
        pk=approval_round_id,
        event=event,
    )

    if approval_round.status != EventApprovalRound.Status.OPEN:
        raise ValidationError(
            "This approval round has already been finalized."
        )

    now = timezone.now()

    if now < approval_round.review_deadline:
        raise ValidationError(
            "The approval round cannot be finalized before its deadline."
        )

    if finalized_by is not None:
        is_active_ec_member = (
            finalized_by.is_active
            and Membership.objects.filter(
                user=finalized_by,
                status=Membership.Status.ACTIVE,
                user__is_active=True,
            ).exists()
            and finalized_by.groups.filter(
                name="Executive Committee"
            ).exists()
        )

        if not is_active_ec_member:
            raise PermissionDenied(
                "Only an active Executive Committee member with active "
                "association membership can finalize an approval decision."
            )

    # Revalidate votes before calculating the outcome.
    invalidate_ineligible_votes(
        approval_round_id=approval_round.pk
    )

    valid_votes = EventApprovalVote.objects.filter(
        eligible_member__approval_round=approval_round,
        invalidated_at__isnull=True,
    )

    vote_counts = {
        item["decision"]: item["total"]
        for item in valid_votes.values("decision").annotate(
            total=Count("pk")
        )
    }

    approvals = vote_counts.get(
        EventApprovalVote.Decision.APPROVE,
        0,
    )

    rejections = vote_counts.get(
        EventApprovalVote.Decision.REJECT,
        0,
    )

    total_valid_votes = approvals + rejections

    # A rejection makes unanimous approval impossible.
    if rejections > 0:
        outcome = EventApprovalRound.Status.REJECTED

    # At least two valid votes are required.
    elif total_valid_votes < MINIMUM_APPROVAL_QUORUM:
        outcome = EventApprovalRound.Status.NO_QUORUM

    # Every valid vote must approve.
    elif approvals == total_valid_votes:
        outcome = EventApprovalRound.Status.APPROVED

    else:
        outcome = EventApprovalRound.Status.REJECTED

    approval_round.status = outcome
    approval_round.finalized_at = now
    approval_round.finalized_by = finalized_by

    approval_round.decision_summary = (
        f"Final decision: {outcome}. "
        f"Approvals: {approvals}. "
        f"Rejections: {rejections}. "
        f"Valid votes: {total_valid_votes}. "
        f"Required quorum: {MINIMUM_APPROVAL_QUORUM}. "
        "Approval rule: unanimous."
    )

    approval_round.save(
        update_fields=[
            "status",
            "finalized_at",
            "finalized_by",
            "decision_summary",
            "updated_at",
        ]
    )

    # Update the event's workflow status.
    if outcome == EventApprovalRound.Status.APPROVED:
        event.status = Event.Status.PUBLISHED

    elif outcome == EventApprovalRound.Status.REJECTED:
        event.status = Event.Status.DRAFT

    # NO_QUORUM leaves the event pending approval.
    event.save(
        update_fields=[
            "status",
            "updated_at",
        ]
    )

    return approval_round