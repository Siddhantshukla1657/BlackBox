from __future__ import annotations

import hashlib
import secrets

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    """Custom Black Box user with IANA timezone and read-only demo flag."""

    timezone = models.CharField(max_length=64, default="UTC")
    is_demo = models.BooleanField(default=False)
    starter_pack_created = models.BooleanField(default=False)

    def __str__(self) -> str:
        return self.username


class ApiToken(models.Model):
    """Personal bearer token stored only as a SHA-256 hash."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="api_tokens",
    )
    name = models.CharField(max_length=80)
    prefix = models.CharField(max_length=16, editable=False)
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        status = "revoked" if self.revoked_at else "active"
        return f"{self.name} ({self.prefix}... [{status}])"

    @staticmethod
    def hash_raw(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    @classmethod
    def generate_raw(cls) -> str:
        return f"bb_{secrets.token_urlsafe(32)}"

    @classmethod
    def create_token(cls, user: User, name: str) -> tuple[ApiToken, str]:
        raw = cls.generate_raw()
        token = cls.objects.create(
            user=user,
            name=name,
            prefix=raw[:11],
            token_hash=cls.hash_raw(raw),
        )
        return token, raw

    @classmethod
    def authenticate(cls, raw_token: str) -> tuple[User, ApiToken] | None:
        if not raw_token or not raw_token.startswith("bb_"):
            return None
        digest = cls.hash_raw(raw_token)
        token = (
            cls.objects.select_related("user")
            .filter(token_hash=digest, revoked_at__isnull=True, user__is_active=True)
            .first()
        )
        if token is None:
            return None
        cls.objects.filter(pk=token.pk).update(last_used_at=timezone.now())
        return token.user, token
