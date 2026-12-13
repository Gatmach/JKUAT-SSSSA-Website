
import hashlib

from rest_framework.throttling import SimpleRateThrottle


class MembershipApplicationSubmissionIPThrottle(SimpleRateThrottle):
    """Limit membership application submissions per IP address."""

    scope = "membership_application_submission_ip"
    rate = "10/hour"

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }


class MembershipApplicationSubmissionEmailThrottle(SimpleRateThrottle):
    """Limit membership application submissions per email address."""

    scope = "membership_application_submission_email"
    rate = "3/hour"

    def get_cache_key(self, request, view):
        email = request.data.get("email")

        if not isinstance(email, str) or not email.strip():
            return None

        normalized_email = email.strip().lower()
        email_hash = hashlib.sha256(
            normalized_email.encode("utf-8")
        ).hexdigest()

        return self.cache_format % {
            "scope": self.scope,
            "ident": email_hash,
        }
