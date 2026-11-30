
import hashlib
from rest_framework.throttling import SimpleRateThrottle

class ActivationResendIPThrottle(SimpleRateThrottle):
    scope = "activation_resend_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {
            "scope": self.scope,
            "ident": self.get_ident(request),
        }

class ActivationResendEmailThrottle(SimpleRateThrottle):
    scope = "activation_resend_email"

    def get_cache_key(self, request, view):
        email = request.data.get("email", "")

        if not email:
            return None

        email_hash = hashlib.sha256(
            email.strip().lower().encode("utf-8")
        ).hexdigest()

        return self.cache_format % {
            "scope": self.scope,
            "ident": email_hash,
        }

