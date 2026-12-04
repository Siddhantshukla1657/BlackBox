from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone


class Channel(models.Model):
    """A named stream of timestamped events (e.g. Mood, Sleep, Caffeine)."""

    MAX_ACTIVE_CHANNELS = 12

    class Kind(models.TextChoices):
        TAP = "tap", "Tap"
        SCALE = "scale", "Scale"
        AMOUNT = "amount", "Amount"
        DURATION = "duration", "Duration"
        NOTE = "note", "Note"

    class LineStyle(models.TextChoices):
        STYLUS = "stylus", "Stylus"
        STEPPED = "stepped", "Stepped"
        PULSE = "pulse", "Pulse"
        DOT = "dot", "Dot"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="channels",
    )
    name = models.CharField(max_length=60)
    slug = models.SlugField(max_length=60)
    kind = models.CharField(max_length=16, choices=Kind.choices)
    unit = models.CharField(max_length=24, blank=True, default="")
    min_val = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    max_val = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    line_style = models.CharField(
        max_length=16,
        choices=LineStyle.choices,
        default=LineStyle.STYLUS,
    )
    sort_order = models.PositiveIntegerField(default=0)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["sort_order", "id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "slug"], name="uniq_channel_user_slug"),
            models.UniqueConstraint(fields=["user", "name"], name="uniq_channel_user_name"),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.kind})"

    @property
    def is_archived(self) -> bool:
        return self.archived_at is not None

    @property
    def needs_value_input(self) -> bool:
        return self.kind in {self.Kind.SCALE, self.Kind.AMOUNT, self.Kind.DURATION}

    def clean(self) -> None:
        super().clean()
        if self.min_val is not None and self.max_val is not None and self.min_val > self.max_val:
            raise ValidationError("Minimum value cannot exceed maximum value.")

        if self.archived_at is None and self.user_id:
            active_qs = Channel.objects.filter(user_id=self.user_id, archived_at__isnull=True)
            if self.pk:
                active_qs = active_qs.exclude(pk=self.pk)
            if active_qs.count() >= self.MAX_ACTIVE_CHANNELS:
                raise ValidationError(
                    f"Cannot have more than {self.MAX_ACTIVE_CHANNELS} active channels."
                )

        if self.pk:
            original = Channel.objects.filter(pk=self.pk).values("kind").first()
            if original and original["kind"] != self.kind and self.events.exists():
                raise ValidationError("Cannot change a channel's kind once it has events.")


class Event(models.Model):
    """An immutable-by-default timestamped observation recorded on a channel."""

    class Source(models.TextChoices):
        WEB = "web", "Web"
        API = "api", "API"
        GITHUB = "github", "GitHub"
        CSV = "csv", "CSV"
        APPLE_HEALTH = "apple_health", "Apple Health"
        DEMO = "demo", "Demo"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="events",
    )
    channel = models.ForeignKey(
        Channel,
        on_delete=models.PROTECT,
        related_name="events",
    )
    client_uuid = models.UUIDField()
    occurred_at = models.DateTimeField()
    received_at = models.DateTimeField(default=timezone.now)
    value = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    note = models.TextField(blank=True, default="")
    source = models.CharField(max_length=24, choices=Source.choices, default=Source.WEB)
    # NULL represents "no external_id" for the partial unique index (external_id IS NOT NULL).
    external_id = models.CharField(max_length=255, null=True, blank=True)  # noqa: DJ001
    voided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-occurred_at", "-id"]
        indexes = [
            models.Index(fields=["user", "occurred_at"], name="idx_event_user_occurred"),
            models.Index(
                fields=["user", "channel", "occurred_at"],
                name="idx_event_user_chan_occurred",
            ),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "client_uuid"],
                name="uniq_event_user_client_uuid",
            ),
            models.UniqueConstraint(
                fields=["user", "source", "external_id"],
                condition=Q(external_id__isnull=False),
                name="uniq_event_user_source_ext",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.channel.slug} @ {self.occurred_at.isoformat()}"

    @property
    def is_voided(self) -> bool:
        return self.voided_at is not None

    @property
    def has_clock_skew(self) -> bool:
        if self.source not in {self.Source.WEB, self.Source.API}:
            return False
        return abs((self.received_at - self.occurred_at).total_seconds()) > 600


class EventRevision(models.Model):
    """Immutable audit record of edits made to an Event."""

    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name="revisions",
    )
    edited_at = models.DateTimeField(auto_now_add=True)
    prev_value = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    new_value = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    prev_occurred_at = models.DateTimeField()
    new_occurred_at = models.DateTimeField()
    prev_note = models.TextField(blank=True, default="")
    new_note = models.TextField(blank=True, default="")
    reason = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        ordering = ["-edited_at", "-id"]

    def __str__(self) -> str:
        return f"Revision #{self.pk} on Event #{self.event_id}"
