from rest_framework.throttling import SimpleRateThrottle

from .models import ApiToken


class TokenCaptureThrottle(SimpleRateThrottle):
    """Rate limit API token requests to 60/min per token."""

    scope = "token_capture"

    def get_cache_key(self, request, view):
        if isinstance(request.auth, ApiToken):
            return self.cache_format % {"scope": self.scope, "ident": f"tok:{request.auth.pk}"}
        return None
