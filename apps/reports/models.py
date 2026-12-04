from django.conf import settings
from django.db import models


class Report(models.Model):
    """Immutable snapshot of a 72h investigation anchored to a marker."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reports",
    )
    marker = models.ForeignKey(
        "tape.Marker",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports",
    )
    code = models.CharField(max_length=24, unique=True)
    marker_title = models.CharField(max_length=140)
    marker_at = models.DateTimeField()
    window_start = models.DateTimeField()
    window_end = models.DateTimeField()
    baseline_days = models.PositiveIntegerField()
    sufficient_data = models.BooleanField(default=False)
    summary_text = models.TextField()
    overlap_notes = models.JSONField(default=list, blank=True)
    svg_strip = models.TextField(blank=True, default="")
    config_snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.code} ({self.marker_title})"


class Finding(models.Model):
    """Frozen per-channel finding inside an immutable Report."""

    report = models.ForeignKey(
        Report,
        on_delete=models.CASCADE,
        related_name="findings",
    )
    channel_slug = models.SlugField(max_length=60)
    channel_name = models.CharField(max_length=60)
    channel_unit = models.CharField(max_length=24, blank=True, default="")
    channel_kind = models.CharField(max_length=16)
    verdict = models.CharField(max_length=24)
    direction = models.CharField(max_length=16, default="none")
    window_value = models.FloatField(null=True, blank=True)
    baseline_value = models.FloatField(null=True, blank=True)
    window_display = models.CharField(max_length=64, default="—")
    baseline_display = models.CharField(max_length=64, default="—")
    score = models.FloatField(null=True, blank=True)
    p_value = models.FloatField(null=True, blank=True)
    p_adjusted = models.FloatField(null=True, blank=True)
    baseline_n = models.PositiveIntegerField(default=0)
    text = models.TextField()
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self) -> str:
        return f"{self.report.code}: {self.channel_name} ({self.verdict})"


class PatternRun(models.Model):
    """Cached cross-incident permutation test result (Phase 4)."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="pattern_runs",
    )
    unlocked = models.BooleanField(default=False)
    incidents_count = models.PositiveIntegerField(default=0)
    baseline_days = models.PositiveIntegerField(default=0)
    incidents_needed = models.PositiveIntegerField(default=0)
    days_needed = models.PositiveIntegerField(default=0)
    patterns_json = models.JSONField(default=list, blank=True)
    message = models.TextField(blank=True, default="")
    config_snapshot = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"PatternRun #{self.pk} ({self.user})"
