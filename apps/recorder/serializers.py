from datetime import timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers

from .models import Channel, Event


class ChannelSerializer(serializers.ModelSerializer):
    today_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Channel
        fields = [
            "id",
            "name",
            "slug",
            "kind",
            "unit",
            "min_val",
            "max_val",
            "line_style",
            "sort_order",
            "today_count",
        ]


def get_channels_with_today_counts(user) -> list[Channel]:
    """Return active channels annotated with today's non-voided event count in user TZ."""
    local_now = timezone.localtime(timezone.now())
    local_start = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
    local_end = local_start + timedelta(days=1)

    return list(
        Channel.objects.filter(user=user, archived_at__isnull=True)
        .annotate(
            today_count=Count(
                "events",
                filter=Q(
                    events__voided_at__isnull=True,
                    events__occurred_at__gte=local_start,
                    events__occurred_at__lt=local_end,
                ),
            )
        )
        .order_by("sort_order", "id")
    )


def serialize_event(event: Event, *, created: bool | None = None) -> dict:
    data = {
        "id": event.pk,
        "client_uuid": str(event.client_uuid),
        "channel": event.channel.slug,
        "occurred_at": event.occurred_at.isoformat(),
        "received_at": event.received_at.isoformat(),
        "value": str(event.value.normalize()) if event.value is not None else None,
        "note": event.note,
        "source": event.source,
        "has_clock_skew": event.has_clock_skew,
    }
    if created is not None:
        data["created"] = created
    return data
