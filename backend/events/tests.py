
from datetime import timedelta
from itertools import count
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from memberships.models import Membership, MembershipApplication

from events.models import (
    Event,
    EventCategory,
    EventOrganizerAssignment,
    EventApprovalRound,
    EventApprovalVote,
    EventApprovalRecusal,
    EventCoordinatorReassignment,
    EventPostponement,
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
    cast_approval_vote,
    declare_recusal,
    finalize_approval_round,
    invalidate_ineligible_votes,
)
from events.services.coordinator import reassign_event_coordinator
from memberships.services import transition_membership

class EventTestDataMixin:
    """Reusable fixtures for Events tests."""

    email_sequence = count(1)

    def create_user(self, *, groups=(), is_active=True):
        number = next(self.email_sequence)

        user = User.objects.create_user(
            email=f"event-user-{number}@example.com",
            password="StrongPassword123!",
            is_active=is_active,
        )

        for group_name in groups:
            group, _ = Group.objects.get_or_create(name=group_name)
            user.groups.add(group)

        return user

    def create_membership(self, user=None, *, status=None):
        if user is None:
            user = self.create_user()

        number = next(self.email_sequence)

        application = MembershipApplication.objects.create(
            first_name="Test",
            last_name=f"Member{number}",
            email=user.email,
            nationality=(
                MembershipApplication.Nationality.SOUTH_SUDANESE
            ),
            institution=MembershipApplication.Institution.JKUAT,
            applicant_category=(
                MembershipApplication.ApplicantCategory.CONTINUING_STUDENT
            ),
            registration_number=f"JKUAT/2022/{number:04d}",
            course="Computer Science",
            expected_graduation_year=2027,
        )

        membership = Membership.objects.create(
            user=user,
            source_application=application,
            nationality=application.nationality,
            institution=application.institution,
            applicant_category=application.applicant_category,
            first_name=application.first_name,
            last_name=application.last_name,
            email=application.email,
            registration_number=application.registration_number,
            course=application.course,
            expected_graduation_year=application.expected_graduation_year,
            status=status or Membership.Status.ACTIVE,
        )

        return membership

    def create_coordinator(self, *, active=True, membership_status=None):
        user = self.create_user(
            groups=["Event Coordinator"],
            is_active=active,
        )
        membership = self.create_membership(
            user,
            status=membership_status,
        )
        return user, membership

    def create_ec_member(self, *, active=True, membership_status=None):
        user = self.create_user(
            groups=["Executive Committee"],
            is_active=active,
        )
        membership = self.create_membership(
            user,
            status=membership_status,
        )
        return user, membership

    def create_organizer(self):
        user = self.create_user(groups=["Event Organizer"])
        membership = self.create_membership(user)
        return user, membership

    def create_category(self, **overrides):
        number = next(self.email_sequence)

        data = {
            "name": f"Test Category {number}",
            "slug": f"test-category-{number}",
            "description": "Category for Events tests.",
            "is_active": True,
            "sort_order": 0,
        }
        data.update(overrides)

        return EventCategory.objects.create(**data)

    def valid_event_data(self, **overrides):
        now = timezone.now()

        data = {
            "title": "Association Annual General Meeting",
            "description": "An association-wide event.",
            "event_format": Event.Format.PHYSICAL,
            "visibility": Event.Visibility.MEMBERS_ONLY,
            "eligibility": Event.Eligibility.ALL_ACTIVE_MEMBERS,
            "start_at": now + timedelta(days=10),
            "end_at": now + timedelta(days=10, hours=2),
            "event_timezone": "Africa/Nairobi",
            "venue": "JKUAT Main Campus",
            "online_meeting_url": "",
            "capacity": 100,
            "is_featured": False,
        }
        data.update(overrides)

        return data

    def create_event(self, coordinator=None, **overrides):
        if coordinator is None:
            coordinator, _ = self.create_coordinator()

        category = self.create_category()

        return create_event(
            coordinator=coordinator,
            category_id=category.pk,
            event_data=self.valid_event_data(**overrides),
        )

    def submit_event(self, event, coordinator, *, deadline=None):
        return submit_event_for_approval(
            event_id=event.pk,
            coordinator=coordinator,
            review_deadline=deadline,
        )

    def finalize_after_deadline(self, approval_round, *, finalized_by):
        """Simulate finalization after the original review deadline."""

        future_time = (
            approval_round.review_deadline + timedelta(seconds=1)
        )

        with patch(
            "events.services.approval.timezone.now",
            return_value=future_time,
        ):
            return finalize_approval_round(
                approval_round_id=approval_round.pk,
                finalized_by=finalized_by,
            )


class EventCreationTests(EventTestDataMixin, TestCase):

    def test_coordinator_can_create_draft_event(self):
        coordinator, _ = self.create_coordinator()

        event = self.create_event(coordinator)

        self.assertEqual(event.status, Event.Status.DRAFT)
        self.assertEqual(event.primary_coordinator, coordinator)
        self.assertIsNotNone(event.pk)

    def test_non_coordinator_cannot_create_event(self):
        user = self.create_user()
        self.create_membership(user)

        category = self.create_category()

        with self.assertRaises(PermissionDenied):
            create_event(
                coordinator=user,
                category_id=category.pk,
                event_data=self.valid_event_data(),
            )

    def test_coordinator_without_membership_cannot_create_event(self):
        coordinator = self.create_user(groups=["Event Coordinator"])
        category = self.create_category()

        with self.assertRaises(PermissionDenied):
            create_event(
                coordinator=coordinator,
                category_id=category.pk,
                event_data=self.valid_event_data(),
            )

    def test_coordinator_with_suspended_membership_cannot_create_event(self):
        coordinator, _ = self.create_coordinator(
            membership_status=Membership.Status.SUSPENDED,
        )
        category = self.create_category()

        with self.assertRaises(PermissionDenied):
            create_event(
                coordinator=coordinator,
                category_id=category.pk,
                event_data=self.valid_event_data(),
            )

    def test_inactive_coordinator_cannot_create_event(self):
        coordinator, _ = self.create_coordinator(active=False)
        category = self.create_category()

        with self.assertRaises(PermissionDenied):
            create_event(
                coordinator=coordinator,
                category_id=category.pk,
                event_data=self.valid_event_data(),
            )

    def test_inactive_category_cannot_be_used(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category(is_active=False)

        with self.assertRaises(ValidationError):
            create_event(
                coordinator=coordinator,
                category_id=category.pk,
                event_data=self.valid_event_data(),
            )

    def test_creation_rejects_unapproved_fields(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()

        data = self.valid_event_data()
        data["status"] = Event.Status.PUBLISHED

        with self.assertRaises(ValidationError):
            create_event(
                coordinator=coordinator,
                category_id=category.pk,
                event_data=data,
            )

    def test_creation_rejects_invalid_event_schedule(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()

        now = timezone.now()
        data = self.valid_event_data(
            start_at=now + timedelta(days=2),
            end_at=now + timedelta(days=1),
        )

        with self.assertRaises(ValidationError):
            create_event(
                coordinator=coordinator,
                category_id=category.pk,
                event_data=data,
            )


class EventUpdateTests(EventTestDataMixin, TestCase):

    def test_primary_coordinator_can_update_draft(self):
        coordinator, _ = self.create_coordinator()
        event = self.create_event(coordinator)

        updated = update_event(
            event_id=event.pk,
            coordinator=coordinator,
            event_data={"title": "Updated Event Title"},
        )

        self.assertEqual(updated.title, "Updated Event Title")

    def test_another_coordinator_cannot_update_event(self):
        coordinator, _ = self.create_coordinator()
        another_coordinator, _ = self.create_coordinator()
        event = self.create_event(coordinator)

        with self.assertRaises(PermissionDenied):
            update_event(
                event_id=event.pk,
                coordinator=another_coordinator,
                event_data={"title": "Unauthorized Update"},
            )

    def test_non_draft_event_cannot_be_updated(self):
        coordinator, _ = self.create_coordinator()
        event = self.create_event(coordinator)

        Event.objects.filter(pk=event.pk).update(
            status=Event.Status.PUBLISHED
        )

        with self.assertRaises(ValidationError):
            update_event(
                event_id=event.pk,
                coordinator=coordinator,
                event_data={"title": "Updated Title"},
            )

    def test_update_rejects_status_field(self):
        coordinator, _ = self.create_coordinator()
        event = self.create_event(coordinator)

        with self.assertRaises(ValidationError):
            update_event(
                event_id=event.pk,
                coordinator=coordinator,
                event_data={"status": Event.Status.PUBLISHED},
            )

    def test_deleted_event_cannot_be_updated(self):
        coordinator, _ = self.create_coordinator()
        event = self.create_event(coordinator)
        event.soft_delete()

        with self.assertRaises(ValidationError):
            update_event(
                event_id=event.pk,
                coordinator=coordinator,
                event_data={"title": "Updated Title"},
            )


class EventOrganizerTests(EventTestDataMixin, TestCase):

    def test_primary_coordinator_can_assign_organizer(self):
        coordinator, _ = self.create_coordinator()
        organizer, _ = self.create_organizer()
        event = self.create_event(coordinator)

        assignment = assign_event_organizer(
            event_id=event.pk,
            coordinator=coordinator,
            organizer_id=organizer.pk,
            duties="Manage event registration.",
        )

        self.assertEqual(assignment.event, event)
        self.assertEqual(assignment.organizer, organizer)
        self.assertTrue(assignment.is_active)

    def test_non_organizer_cannot_be_assigned(self):
        coordinator, _ = self.create_coordinator()
        user = self.create_user()
        self.create_membership(user)
        event = self.create_event(coordinator)

        with self.assertRaises(ValidationError):
            assign_event_organizer(
                event_id=event.pk,
                coordinator=coordinator,
                organizer_id=user.pk,
                duties="Manage registration.",
            )

    def test_primary_coordinator_cannot_be_assigned_as_organizer(self):
        coordinator, _ = self.create_coordinator()
        event = self.create_event(coordinator)

        with self.assertRaises(ValidationError):
            assign_event_organizer(
                event_id=event.pk,
                coordinator=coordinator,
                organizer_id=coordinator.pk,
                duties="Manage registration.",
            )

    def test_organizer_assignment_requires_duties(self):
        coordinator, _ = self.create_coordinator()
        organizer, _ = self.create_organizer()
        event = self.create_event(coordinator)

        with self.assertRaises(ValidationError):
            assign_event_organizer(
                event_id=event.pk,
                coordinator=coordinator,
                organizer_id=organizer.pk,
                duties="   ",
            )

    def test_coordinator_can_revoke_organizer_assignment(self):
        coordinator, _ = self.create_coordinator()
        organizer, _ = self.create_organizer()
        event = self.create_event(coordinator)

        assignment = assign_event_organizer(
            event_id=event.pk,
            coordinator=coordinator,
            organizer_id=organizer.pk,
            duties="Manage registration.",
        )

        revoked = revoke_event_organizer(
            event_id=event.pk,
            assignment_id=assignment.pk,
            coordinator=coordinator,
        )

        self.assertFalse(revoked.is_active)
        self.assertIsNotNone(revoked.revoked_at)
        self.assertEqual(revoked.revoked_by, coordinator)

    def test_revoked_assignment_cannot_be_reactivated(self):
        coordinator, _ = self.create_coordinator()
        organizer, _ = self.create_organizer()
        event = self.create_event(coordinator)

        assignment = assign_event_organizer(
            event_id=event.pk,
            coordinator=coordinator,
            organizer_id=organizer.pk,
            duties="Manage registration.",
        )

        revoke_event_organizer(
            event_id=event.pk,
            assignment_id=assignment.pk,
            coordinator=coordinator,
        )

        assignment.refresh_from_db()
        assignment.is_active = True

        with self.assertRaises(ValidationError):
            assignment.save()


class EventApprovalTests(EventTestDataMixin, TestCase):

    def create_approval_setup(self):
        coordinator, _ = self.create_coordinator()
        ec_one, membership_one = self.create_ec_member()
        ec_two, membership_two = self.create_ec_member()
        event = self.create_event(coordinator)

        approval_round = self.submit_event(event, coordinator)

        eligible_members = list(
            approval_round.eligible_members.select_related(
                "membership",
                "membership__user",
            ).order_by("membership_id")
        )

        return (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        )
    def test_suspending_member_invalidates_their_open_round_vote(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            member
            for member in eligible_members
            if member.membership_id == membership_one.pk
        )

        vote = cast_approval_vote(
            eligible_member_id=eligible_one.pk,
            voter=ec_one,
            decision=EventApprovalVote.Decision.APPROVE,
        )
        
        with self.captureOnCommitCallbacks(execute=True):
            transition_membership(
                membership_id=membership_one.pk,
                new_status=Membership.Status.SUSPENDED,
                changed_by=self.create_user(groups=("Administrator",)),
                reason="Integration test suspension.",
            )

        vote.refresh_from_db()

        self.assertIsNotNone(vote.invalidated_at)
        self.assertIn(
            "association membership is no longer active",
            vote.invalidation_reason,
        )

        approval_round.refresh_from_db()
        self.assertEqual(
            approval_round.status,
            EventApprovalRound.Status.OPEN,
        )

    def test_submission_opens_approval_round(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        event.refresh_from_db()

        self.assertEqual(event.status, Event.Status.PENDING_APPROVAL)
        self.assertEqual(approval_round.status, EventApprovalRound.Status.OPEN)
        self.assertEqual(approval_round.quorum_required, 2)
        self.assertEqual(approval_round.eligible_member_count, 2)
        self.assertEqual(len(eligible_members), 2)

    def test_submission_requires_two_eligible_ec_members(self):
        coordinator, _ = self.create_coordinator()
        self.create_ec_member()
        event = self.create_event(coordinator)

        with self.assertRaises(ValidationError):
            self.submit_event(event, coordinator)

        event.refresh_from_db()
        self.assertEqual(event.status, Event.Status.DRAFT)

    def test_expedited_approval_requires_reason(self):
        coordinator, _ = self.create_coordinator()
        self.create_ec_member()
        self.create_ec_member()
        event = self.create_event(coordinator)

        with self.assertRaises(ValidationError):
            submit_event_for_approval(
                event_id=event.pk,
                coordinator=coordinator,
                is_expedited=True,
            )

        event.refresh_from_db()
        self.assertEqual(event.status, Event.Status.DRAFT)

    def test_expedited_approval_keeps_two_member_quorum(self):
        coordinator, _ = self.create_coordinator()
        self.create_ec_member()
        self.create_ec_member()
        event = self.create_event(coordinator)

        approval_round = submit_event_for_approval(
            event_id=event.pk,
            coordinator=coordinator,
            is_expedited=True,
            expedited_reason="Urgent association matter.",
        )

        self.assertTrue(approval_round.is_expedited)
        self.assertEqual(approval_round.quorum_required, 2)

    def test_ec_member_can_cast_own_approval_vote(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        vote = cast_approval_vote(
            eligible_member_id=eligible_one.pk,
            voter=ec_one,
            decision=EventApprovalVote.Decision.APPROVE,
        )

        self.assertEqual(
            vote.decision,
            EventApprovalVote.Decision.APPROVE,
        )

    def test_ec_member_cannot_vote_for_another_member(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        with self.assertRaises(PermissionDenied):
            cast_approval_vote(
                eligible_member_id=eligible_one.pk,
                voter=ec_two,
                decision=EventApprovalVote.Decision.APPROVE,
            )

    def test_member_cannot_vote_twice(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        cast_approval_vote(
            eligible_member_id=eligible_one.pk,
            voter=ec_one,
            decision=EventApprovalVote.Decision.APPROVE,
        )

        with self.assertRaises(ValidationError):
            cast_approval_vote(
                eligible_member_id=eligible_one.pk,
                voter=ec_one,
                decision=EventApprovalVote.Decision.APPROVE,
            )

    def test_member_can_declare_own_recusal(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        recusal = declare_recusal(
            eligible_member_id=eligible_one.pk,
            declared_by=ec_one,
            reason="Personal conflict of interest.",
        )

        self.assertIsInstance(recusal, EventApprovalRecusal)
        self.assertEqual(
            recusal.eligible_member_id,
            eligible_one.pk,
        )

    def test_member_cannot_declare_another_members_recusal(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        with self.assertRaises(PermissionDenied):
            declare_recusal(
                eligible_member_id=eligible_one.pk,
                declared_by=ec_two,
                reason="Conflict of interest.",
            )

    def test_recusal_after_voting_invalidates_vote(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        vote = cast_approval_vote(
            eligible_member_id=eligible_one.pk,
            voter=ec_one,
            decision=EventApprovalVote.Decision.APPROVE,
        )

        declare_recusal(
            eligible_member_id=eligible_one.pk,
            declared_by=ec_one,
            reason="Conflict discovered after voting.",
        )

        vote.refresh_from_db()

        self.assertIsNotNone(vote.invalidated_at)
        self.assertIn("conflict of interest", vote.invalidation_reason)

    def test_unanimous_two_member_approval_publishes_event(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        for eligible in eligible_members:
            cast_approval_vote(
                eligible_member_id=eligible.pk,
                voter=eligible.membership.user,
                decision=EventApprovalVote.Decision.APPROVE,
            )

        finalized = self.finalize_after_deadline(
            approval_round,
            finalized_by=ec_one,
        )

        event.refresh_from_db()

        self.assertEqual(
            finalized.status,
            EventApprovalRound.Status.APPROVED,
        )
        self.assertEqual(event.status, Event.Status.PUBLISHED)

    def test_rejection_returns_event_to_draft(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        decisions = [
            EventApprovalVote.Decision.APPROVE,
            EventApprovalVote.Decision.REJECT,
        ]

        for eligible, decision in zip(eligible_members, decisions):
            cast_approval_vote(
                eligible_member_id=eligible.pk,
                voter=eligible.membership.user,
                decision=decision,
            )

        finalized = self.finalize_after_deadline(
            approval_round,
            finalized_by=ec_one,
        )

        event.refresh_from_db()

        self.assertEqual(
            finalized.status,
            EventApprovalRound.Status.REJECTED,
        )
        self.assertEqual(event.status, Event.Status.DRAFT)

    def test_insufficient_valid_votes_produce_no_quorum(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        cast_approval_vote(
            eligible_member_id=eligible_members[0].pk,
            voter=eligible_members[0].membership.user,
            decision=EventApprovalVote.Decision.APPROVE,
        )

        finalized = self.finalize_after_deadline(
            approval_round,
            finalized_by=ec_one,
        )

        event.refresh_from_db()

        self.assertEqual(
            finalized.status,
            EventApprovalRound.Status.NO_QUORUM,
        )
        self.assertEqual(event.status, Event.Status.PENDING_APPROVAL)

    def test_cannot_finalize_before_deadline(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        with self.assertRaises(ValidationError):
            finalize_approval_round(
                approval_round_id=approval_round.pk,
                finalized_by=ec_one,
            )

    def test_non_ec_user_cannot_finalize_approval(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        non_ec = self.create_user()
        self.create_membership(non_ec)

        with self.assertRaises(PermissionDenied):
            self.finalize_after_deadline(
                approval_round,
                finalized_by=non_ec,
            )

    def test_ineligible_member_vote_is_invalidated(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        vote = cast_approval_vote(
            eligible_member_id=eligible_one.pk,
            voter=ec_one,
            decision=EventApprovalVote.Decision.APPROVE,
        )

        membership_one.status = Membership.Status.SUSPENDED
        membership_one.save()

        invalidated_count = invalidate_ineligible_votes(
            approval_round_id=approval_round.pk,
        )

        vote.refresh_from_db()

        self.assertEqual(invalidated_count, 1)
        self.assertIsNotNone(vote.invalidated_at)

    def test_vote_decision_cannot_be_changed(self):
        (
            coordinator,
            ec_one,
            ec_two,
            membership_one,
            membership_two,
            event,
            approval_round,
            eligible_members,
        ) = self.create_approval_setup()

        eligible_one = next(
            item for item in eligible_members
            if item.membership.user_id == ec_one.pk
        )

        vote = cast_approval_vote(
            eligible_member_id=eligible_one.pk,
            voter=ec_one,
            decision=EventApprovalVote.Decision.APPROVE,
        )

        vote.decision = EventApprovalVote.Decision.REJECT

        with self.assertRaises(ValidationError):
            vote.save()


class EventCoordinatorReassignmentTests(EventTestDataMixin, TestCase):

    def test_active_ec_member_can_reassign_coordinator(self):
        old_coordinator, _ = self.create_coordinator()
        new_coordinator, _ = self.create_coordinator()
        authorizer, _ = self.create_ec_member()

        event = self.create_event(old_coordinator)

        reassignment = reassign_event_coordinator(
            event_id=event.pk,
            new_coordinator_id=new_coordinator.pk,
            authorized_by=authorizer,
            reason="The previous Coordinator is unavailable.",
        )

        event.refresh_from_db()

        self.assertIsInstance(
            reassignment,
            EventCoordinatorReassignment,
        )
        self.assertEqual(
            event.primary_coordinator,
            new_coordinator,
        )
        self.assertEqual(
            reassignment.previous_coordinator,
            old_coordinator,
        )
        self.assertEqual(
            reassignment.authorized_by,
            authorizer,
        )

    def test_non_ec_user_cannot_authorize_reassignment(self):
        old_coordinator, _ = self.create_coordinator()
        new_coordinator, _ = self.create_coordinator()
        authorizer = self.create_user()
        self.create_membership(authorizer)

        event = self.create_event(old_coordinator)

        with self.assertRaises(PermissionDenied):
            reassign_event_coordinator(
                event_id=event.pk,
                new_coordinator_id=new_coordinator.pk,
                authorized_by=authorizer,
                reason="Reassignment reason.",
            )

    def test_incoming_user_must_be_event_coordinator(self):
        old_coordinator, _ = self.create_coordinator()
        authorizer, _ = self.create_ec_member()
        incoming = self.create_user()
        self.create_membership(incoming)

        event = self.create_event(old_coordinator)

        with self.assertRaises(PermissionDenied):
            reassign_event_coordinator(
                event_id=event.pk,
                new_coordinator_id=incoming.pk,
                authorized_by=authorizer,
                reason="Reassignment reason.",
            )

    def test_reassignment_requires_reason(self):
        old_coordinator, _ = self.create_coordinator()
        new_coordinator, _ = self.create_coordinator()
        authorizer, _ = self.create_ec_member()

        event = self.create_event(old_coordinator)

        with self.assertRaises(ValidationError):
            reassign_event_coordinator(
                event_id=event.pk,
                new_coordinator_id=new_coordinator.pk,
                authorized_by=authorizer,
                reason=" ",
            )

    def test_incoming_coordinator_cannot_be_current_coordinator(self):
        coordinator, _ = self.create_coordinator()
        authorizer, _ = self.create_ec_member()
        event = self.create_event(coordinator)

        with self.assertRaises(ValidationError):
            reassign_event_coordinator(
                event_id=event.pk,
                new_coordinator_id=coordinator.pk,
                authorized_by=authorizer,
                reason="Reassignment reason.",
            )

    def test_cancelled_event_can_have_coordinator_reassigned(self):
        old_coordinator, _ = self.create_coordinator()
        new_coordinator, _ = self.create_coordinator()
        authorizer, _ = self.create_ec_member()
        event = self.create_event(old_coordinator)

        Event.objects.filter(pk=event.pk).update(
            status=Event.Status.CANCELLED,
            cancelled_at=timezone.now(),
            cancellation_reason="Event no longer feasible.",
        )

        event.refresh_from_db()

        reassignment = reassign_event_coordinator(
            event_id=event.pk,
            new_coordinator_id=new_coordinator.pk,
            authorized_by=authorizer,
            reason="Administrative continuity.",
        )

        event.refresh_from_db()

        self.assertEqual(event.primary_coordinator, new_coordinator)
        self.assertEqual(event.status, Event.Status.CANCELLED)
        self.assertEqual(reassignment.event, event)

    def test_completed_event_can_have_coordinator_reassigned(self):
        old_coordinator, _ = self.create_coordinator()
        new_coordinator, _ = self.create_coordinator()
        authorizer, _ = self.create_ec_member()
        event = self.create_event(old_coordinator)

        Event.objects.filter(pk=event.pk).update(
            status=Event.Status.COMPLETED,
            completed_at=timezone.now(),
        )

        event.refresh_from_db()

        reassignment = reassign_event_coordinator(
            event_id=event.pk,
            new_coordinator_id=new_coordinator.pk,
            authorized_by=authorizer,
            reason="Administrative continuity.",
        )

        event.refresh_from_db()

        self.assertEqual(event.primary_coordinator, new_coordinator)
        self.assertEqual(event.status, Event.Status.COMPLETED)
        self.assertEqual(reassignment.event, event)

    def test_deleted_event_cannot_have_coordinator_reassigned(self):
        old_coordinator, _ = self.create_coordinator()
        new_coordinator, _ = self.create_coordinator()
        authorizer, _ = self.create_ec_member()
        event = self.create_event(old_coordinator)

        event.soft_delete()

        with self.assertRaises(ValidationError):
            reassign_event_coordinator(
                event_id=event.pk,
                new_coordinator_id=new_coordinator.pk,
                authorized_by=authorizer,
                reason="Administrative continuity.",
            )

        event.refresh_from_db()

        self.assertEqual(event.primary_coordinator, old_coordinator)
        self.assertTrue(event.is_deleted)
        self.assertEqual(
            EventCoordinatorReassignment.objects.filter(
                event=event
            ).count(),
            0,
        )


class EventLifecycleTests(EventTestDataMixin, TestCase):

    def make_published_event(self, coordinator):
        event = self.create_event(coordinator)

        Event.objects.filter(pk=event.pk).update(
            status=Event.Status.PUBLISHED
        )

        event.refresh_from_db()
        return event

    def test_published_event_can_be_postponed(self):
        coordinator, _ = self.create_coordinator()
        event = self.make_published_event(coordinator)

        new_start = event.start_at + timedelta(days=5)
        new_end = event.end_at + timedelta(days=5)

        postponement = postpone_event(
            event_id=event.pk,
            coordinator=coordinator,
            new_start_at=new_start,
            new_end_at=new_end,
            reason="Venue unavailable.",
        )

        event.refresh_from_db()

        self.assertIsInstance(postponement, EventPostponement)
        self.assertEqual(event.status, Event.Status.POSTPONED)
        self.assertEqual(event.start_at, new_start)
        self.assertEqual(event.end_at, new_end)
        self.assertEqual(event.postponement_reason, "Venue unavailable.")

    def test_postponement_requires_reason(self):
        coordinator, _ = self.create_coordinator()
        event = self.make_published_event(coordinator)

        with self.assertRaises(ValidationError):
            postpone_event(
                event_id=event.pk,
                coordinator=coordinator,
                new_start_at=event.start_at + timedelta(days=5),
                new_end_at=event.end_at + timedelta(days=5),
                reason=" ",
            )

    def test_postponement_requires_changed_schedule(self):
        coordinator, _ = self.create_coordinator()
        event = self.make_published_event(coordinator)

        with self.assertRaises(ValidationError):
            postpone_event(
                event_id=event.pk,
                coordinator=coordinator,
                new_start_at=event.start_at,
                new_end_at=event.end_at,
                reason="Venue unavailable.",
            )

    def test_published_event_can_be_cancelled(self):
        coordinator, _ = self.create_coordinator()
        event = self.make_published_event(coordinator)

        cancelled = cancel_event(
            event_id=event.pk,
            coordinator=coordinator,
            reason="Event no longer feasible.",
        )

        self.assertEqual(cancelled.status, Event.Status.CANCELLED)
        self.assertIsNotNone(cancelled.cancelled_at)
        self.assertEqual(
            cancelled.cancellation_reason,
            "Event no longer feasible.",
        )

    def test_cancellation_requires_reason(self):
        coordinator, _ = self.create_coordinator()
        event = self.make_published_event(coordinator)

        with self.assertRaises(ValidationError):
            cancel_event(
                event_id=event.pk,
                coordinator=coordinator,
                reason=" ",
            )

    def test_event_cannot_be_completed_before_end_time(self):
        coordinator, _ = self.create_coordinator()
        event = self.make_published_event(coordinator)

        with self.assertRaises(ValidationError):
            complete_event(
                event_id=event.pk,
                coordinator=coordinator,
            )

    def test_past_published_event_can_be_completed(self):
        coordinator, _ = self.create_coordinator()

        now = timezone.now()
        event = self.create_event(
            coordinator,
            start_at=now - timedelta(days=2),
            end_at=now - timedelta(days=2) + timedelta(hours=2),
        )

        Event.objects.filter(pk=event.pk).update(
            status=Event.Status.PUBLISHED
        )

        completed = complete_event(
            event_id=event.pk,
            coordinator=coordinator,
        )

        self.assertEqual(completed.status, Event.Status.COMPLETED)
        self.assertIsNotNone(completed.completed_at)


class EventModelValidationTests(EventTestDataMixin, TestCase):

    def test_physical_event_requires_venue(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()

        event = Event(
            **self.valid_event_data(venue=""),
            category=category,
            primary_coordinator=coordinator,
        )

        with self.assertRaises(ValidationError):
            event.full_clean()

    def test_online_event_requires_meeting_url(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()

        event = Event(
            **self.valid_event_data(
                event_format=Event.Format.ONLINE,
                venue="",
                online_meeting_url="",
            ),
            category=category,
            primary_coordinator=coordinator,
        )

        with self.assertRaises(ValidationError):
            event.full_clean()

    def test_invalid_event_timezone_is_rejected(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()

        event = Event(
            **self.valid_event_data(event_timezone="Invalid/Timezone"),
            category=category,
            primary_coordinator=coordinator,
        )

        with self.assertRaises(ValidationError):
            event.full_clean()

    def test_end_time_must_follow_start_time(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()
        now = timezone.now()

        event = Event(
            **self.valid_event_data(
                start_at=now + timedelta(days=2),
                end_at=now + timedelta(days=1),
            ),
            category=category,
            primary_coordinator=coordinator,
        )

        with self.assertRaises(ValidationError):
            event.full_clean()

    def test_cancelled_event_requires_cancellation_metadata(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()

        event = Event(
            **self.valid_event_data(),
            category=category,
            primary_coordinator=coordinator,
            status=Event.Status.CANCELLED,
        )

        with self.assertRaises(ValidationError):
            event.full_clean()

    def test_completed_event_requires_completion_timestamp(self):
        coordinator, _ = self.create_coordinator()
        category = self.create_category()

        event = Event(
            **self.valid_event_data(),
            category=category,
            primary_coordinator=coordinator,
            status=Event.Status.COMPLETED,
        )

        with self.assertRaises(ValidationError):
            event.full_clean()
