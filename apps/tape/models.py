from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Marker(models.Model):
    """An incident anchor placed on the timeline by the user."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="markers",
    )
    at = models.DateTimeField()
    title = models.CharField(max_length=140)
    severity = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(3)],
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at", "-id"]
        indexes = [
            models.Index(fields=["user", "at"], name="idx_marker_user_at"),
        ]

    def __str__(self) -> str:
        return f"{self.title} @ {self.at.isoformat()}"
