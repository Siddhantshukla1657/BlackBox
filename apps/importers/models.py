from django.conf import settings
from django.db import models


class ImportSource(models.Model):
    """Configured external data source (GitHub, CSV, Apple Health) with encrypted secrets."""

    class SourceType(models.TextChoices):
        GITHUB = "github", "GitHub commits"
        CSV = "csv", "CSV spend"
        APPLE_HEALTH = "apple_health", "Apple Health sleep"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="import_sources",
    )
    source_type = models.CharField(max_length=24, choices=SourceType.choices)
    channel = models.ForeignKey(
        "recorder.Channel",
        on_delete=models.CASCADE,
        related_name="import_sources",
    )
    config = models.JSONField(default=dict, blank=True)
    encrypted_credentials = models.TextField(blank=True, default="")
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_status = models.CharField(max_length=32, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "source_type")]

    def __str__(self) -> str:
        return f"{self.user} — {self.source_type}"


class ImportRun(models.Model):
    """Audit log of an import execution."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        RUNNING = "running", "Running"
        SUCCEEDED = "succeeded", "Succeeded"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="import_runs",
    )
    import_source = models.ForeignKey(
        ImportSource,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="runs",
    )
    source_type = models.CharField(max_length=24)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    events_created = models.PositiveIntegerField(default=0)
    events_skipped = models.PositiveIntegerField(default=0)
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at", "-id"]

    def __str__(self) -> str:
        return f"ImportRun #{self.pk} ({self.source_type}: {self.status})"
