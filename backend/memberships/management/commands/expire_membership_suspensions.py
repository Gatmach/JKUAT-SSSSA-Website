

from django.core.management.base import BaseCommand

from .services import (
    review_application,
    transition_membership,
    record_membership_reinstatement,
    expire_membership_suspensions,
)

class Command(BaseCommand):
    help = "Automatically restore memberships with expired suspensions."

    def handle(self, *args, **options):
        restored_count = expire_membership_suspensions()

        self.stdout.write(
            self.style.SUCCESS(
                f"Successfully restored {restored_count} expired suspension(s)."
            )
        )
