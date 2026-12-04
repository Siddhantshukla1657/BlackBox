from rest_framework.authentication import BaseAuthentication
from rest_framework.exceptions import AuthenticationFailed

from .models import ApiToken


class ApiTokenAuthentication(BaseAuthentication):
    """Bearer token authentication backed by SHA-256 hashed ApiToken rows."""

    keyword = "Bearer"

    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        if not header:
            return None
        parts = header.split()
        if len(parts) != 2 or parts[0].lower() != self.keyword.lower():
            return None
        result = ApiToken.authenticate(parts[1])
        if result is None:
            raise AuthenticationFailed("Invalid or revoked API token.")
        return result

    def authenticate_header(self, request) -> str:
        return self.keyword
