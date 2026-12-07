
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from memberships.models import Membership

from events.models import (
    Event,
    EventApprovalRound,
    EventApprovalEligibleMember,
)


@transaction.atomic
def open_approval_round(
    *,
    event,
    submitted_by,
    review_deadline,
    is_expedited=False,
    expedited_reason="",
):
    """
    Open an EC approval round and freeze the eligible-member snapshot.
    """

    if not review_deadline or review_deadline <= timezone.now():
        raise ValidationError(
            "The review deadline must be in the future."
        )

    if is_expedited and not expedited_reason.strip():
        raise ValidationError(
            "A reason is required for expedited approval."
        )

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

    # Capture active members who belong to the Executive Committee.
    eligible_memberships = list(
        Membership.objects
        .select_for_update()
        .filter(
            status=Membership.Status.ACTIVE,
            user__groups__name="Executive Committee",
        )
        .order_by("pk")
    )

    eligible_count = len(eligible_memberships)

    if eligible_count == 0:
        raise ValidationError(
            "An approval round cannot open without eligible EC members."
        )

    # At least 50% of the eligible EC membership, rounded up.
    quorum_required = (eligible_count + 1) // 2

    previous_rounds = EventApprovalRound.objects.filter(event=event)
    round_number = (
        max(previous_rounds.values_list("round_number", flat=True), default=0)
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
        expedited_reason=expedited_reason.strip(),
    )

    EventApprovalEligibleMember.objects.bulk_create([
        EventApprovalEligibleMember(
            approval_round=approval_round,
            membership=membership,
        )
        for membership in eligible_memberships
    ])

    return approval_round


@transaction.atomic
def declare_recusal(*, eligible_member_id, declared_by, reason):
    """
    Record an EC member's conflict-of-interest declaration.

    If the member has already voted, invalidate that vote while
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

    # Find the round before acquiring locks.
    eligible = EventApprovalEligibleMember.objects.only(
        "approval_round_id"
    ).get(pk=eligible_member_id)

    round_reference = EventApprovalRound.objects.only("event_id").get(
        pk=eligible.approval_round_id
    )

    Event.objects.select_for_update().get(
        pk=round_reference.event_id
    )

    # Serialize recusal and voting operations for this round.
    approval_round = EventApprovalRound.objects.select_for_update().get(
        pk=eligible.approval_round_id
    )

    if approval_round.status != EventApprovalRound.Status.OPEN:
        raise ValidationError(
            "Recusals can only be declared during an open approval round."
        )

    eligible_member = (
        EventApprovalEligibleMember.objects
        .select_for_update(of=("self",))
        .select_related("membership__user")
        .get(pk=eligible_member_id)
    )

    if eligible_member.membership.user_id != declared_by.pk:
        raise ValidationError(
            "You can only declare your own conflict of interest."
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
        EventApprovalVote.objects.select_for_update()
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
def cast_approval_vote(*, eligible_member_id, voter, decision):
    """
    Cast an immutable EC approval vote after rechecking eligibility.
    """

    from events.models import (
        EventApprovalRecusal,
        EventApprovalVote,
    )

    if decision not in EventApprovalVote.Decision.values:
        raise ValidationError("Invalid voting decision.")

    # Identify the round, then lock it to serialize voting and recusals.

    eligible = EventApprovalEligibleMember.objects.only(
        "approval_round_id"
    ).get(pk=eligible_member_id)

    round_reference = EventApprovalRound.objects.only("event_id").get(
        pk=eligible.approval_round_id
    )

    Event.objects.select_for_update().get(
        pk=round_reference.event_id
    )

    approval_round = EventApprovalRound.objects.select_for_update().get(
        pk=eligible.approval_round_id
    )


    if approval_round.status != EventApprovalRound.Status.OPEN:
        raise ValidationError(
            "Voting is only permitted during an open approval round."
        )

    eligible_member = (
        EventApprovalEligibleMember.objects
        .select_for_update(of=("self",))
        .select_related("membership__user")
        .get(pk=eligible_member_id)
    )

    membership = (
        Membership.objects
        .select_for_update()
        .select_related("user")
        .get(pk=eligible_member.membership_id)
    )
    if timezone.now() >= approval_round.review_deadline:
        raise ValidationError(
            "The voting deadline has passed. Votes are no longer accepted."
        )

    if membership.user_id != voter.pk:
        raise ValidationError(
            "You can only cast your own vote."
        )

    if membership.status != Membership.Status.ACTIVE:
        raise ValidationError(
            "Your association membership is not active."
        )

    if not voter.groups.filter(name="Executive Committee").exists():
        raise ValidationError(
            "You are no longer a member of the Executive Committee."
        )

    if EventApprovalRecusal.objects.filter(
        eligible_member=eligible_member
    ).exists():
        raise ValidationError(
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
        EventApprovalRecusal
    )

    round_reference = EventApprovalRound.objects.only("event_id").get(
        pk=approval_round_id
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

    votes = (
        EventApprovalVote.objects
        .select_for_update(of=("self",))
        .filter(
            eligible_member__approval_round=approval_round,
            invalidated_at__isnull=True,
        )
        .select_related("eligible_member__membership__user")
    )

    invalidated_count = 0

    for vote in votes:
        membership = (
            Membership.objects
            .select_for_update()
            .select_related("user")
            .get(pk=vote.eligible_member.membership_id)
        )
        user = membership.user

        reasons = []

        if membership.status != Membership.Status.ACTIVE:
            reasons.append("association membership is no longer active")

        if not user.groups.filter(name="Executive Committee").exists():
            reasons.append("user is no longer in the Executive Committee")

        if EventApprovalRecusal.objects.filter(
            eligible_member=vote.eligible_member
        ).exists():
            reasons.append("member declared a conflict of interest")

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
def finalize_approval_round(*, approval_round_id, finalized_by=None):
    """
    Finalize an EC approval round after its review deadline.

    A human finalizer must be an active EC member.
    None is reserved for system-triggered finalization.
    """

    from django.db.models import Count
    from events.models import EventApprovalRecusal, EventApprovalVote

    # Lock the event first to maintain consistent lock ordering.
    initial_round = EventApprovalRound.objects.only("event_id").get(
        pk=approval_round_id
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
            Membership.objects.filter(
                user=finalized_by,
                status=Membership.Status.ACTIVE,
            ).exists()
            and finalized_by.groups.filter(
                name="Executive Committee"
            ).exists()
        )

        if not is_active_ec_member:
            raise ValidationError(
                "Only an active Executive Committee member can finalize "
                "an approval decision."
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

    approvals = vote_counts.get(EventApprovalVote.Decision.APPROVE, 0)
    rejections = vote_counts.get(EventApprovalVote.Decision.REJECT, 0)
    total_valid_votes = approvals + rejections

    if total_valid_votes < approval_round.quorum_required:
        outcome = EventApprovalRound.Status.NO_QUORUM

    elif approvals > rejections:
        outcome = EventApprovalRound.Status.APPROVED

    else:
        # A tie or rejection majority cannot approve an event.
        outcome = EventApprovalRound.Status.REJECTED

    approval_round.status = outcome
    approval_round.finalized_at = now
    approval_round.finalized_by = finalized_by
    approval_round.decision_summary = (
        f"Final decision: {outcome}. "
        f"Approvals: {approvals}. "
        f"Rejections: {rejections}. "
        f"Valid votes: {total_valid_votes}. "
        f"Required quorum: {approval_round.quorum_required}."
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
    event.save(update_fields=["status", "updated_at"])

    return approval_round
