import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .models import Channel, Event, EventRevision

MAX_FUTURE_SKEW = timedelta(minutes=5)


class FutureTimestampError(ValidationError):
    """Raised when occurred_at is more than 5 minutes in the future."""


STARTER_CHANNELS: list[dict] = [
    {
        "name": "Mood",
        "slug": "mood",
        "kind": Channel.Kind.SCALE,
        "unit": "",
        "min_val": Decimal("1"),
        "max_val": Decimal("5"),
        "line_style": Channel.LineStyle.STYLUS,
        "sort_order": 1,
    },
    {
        "name": "Caffeine",
        "slug": "caffeine",
        "kind": Channel.Kind.TAP,
        "unit": "cup",
        "min_val": None,
        "max_val": None,
        "line_style": Channel.LineStyle.PULSE,
        "sort_order": 2,
    },
    {
        "name": "Spend",
        "slug": "spend",
        "kind": Channel.Kind.AMOUNT,
        "unit": "INR",
        "min_val": Decimal("0"),
        "max_val": None,
        "line_style": Channel.LineStyle.DOT,
        "sort_order": 3,
    },
    {
        "name": "Sleep",
        "slug": "sleep",
        "kind": Channel.Kind.DURATION,
        "unit": "h",
        "min_val": Decimal("0"),
        "max_val": Decimal("24"),
        "line_style": Channel.LineStyle.STEPPED,
        "sort_order": 4,
    },
    {
        "name": "Commits",
        "slug": "commits",
        "kind": Channel.Kind.TAP,
        "unit": "commit",
        "min_val": None,
        "max_val": None,
        "line_style": Channel.LineStyle.PULSE,
        "sort_order": 5,
    },
    {
        "name": "Note",
        "slug": "note",
        "kind": Channel.Kind.NOTE,
        "unit": "",
        "min_val": None,
        "max_val": None,
        "line_style": Channel.LineStyle.DOT,
        "sort_order": 6,
    },
]


@transaction.atomic
def ensure_starter_channels(user) -> list[Channel]:
    """Create starter channels on first login if the user has none yet."""
    if user.starter_pack_created or Channel.objects.filter(user=user).exists():
        if not user.starter_pack_created:
            user.starter_pack_created = True
            user.save(update_fields=["starter_pack_created"])
        return []

    created: list[Channel] = []
    for spec in STARTER_CHANNELS:
        created.append(Channel.objects.create(user=user, **spec))
    user.starter_pack_created = True
    user.save(update_fields=["starter_pack_created"])
    return created


@dataclass
class IngestResult:
    event: Event
    created: bool


def _parse_occurred_at(raw_value, now: datetime) -> datetime:
    if raw_value is None or raw_value == "":
        return now
    if isinstance(raw_value, datetime):
        dt = raw_value
    elif isinstance(raw_value, str):
        dt = parse_datetime(raw_value)
        if dt is None:
            raise ValidationError("occurred_at must be a valid ISO 8601 datetime.")
    else:
        raise ValidationError("occurred_at must be a valid ISO 8601 datetime.")

    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    dt_utc = dt.astimezone(UTC)

    if dt_utc > now + MAX_FUTURE_SKEW:
        raise FutureTimestampError("occurred_at cannot be more than 5 minutes in the future.")
    return dt_utc


def _parse_decimal(raw_value) -> Decimal:
    try:
        dec = Decimal(str(raw_value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError("value must be a valid number.") from exc
    if not dec.is_finite():
        raise ValidationError("value must be a finite number.")
    return dec


def _validate_channel_payload(channel: Channel, raw_value, note: str) -> tuple[Decimal | None, str]:
    clean_note = (note or "").strip()

    if channel.kind == Channel.Kind.TAP:
        if raw_value is None or raw_value == "":
            return Decimal("1"), clean_note
        dec = _parse_decimal(raw_value)
        if dec <= 0:
            raise ValidationError("Tap value must be positive.")
        return dec, clean_note

    if channel.kind == Channel.Kind.NOTE:
        if not clean_note:
            raise ValidationError("Note channel requires a non-empty note.")
        return None, clean_note

    # scale, amount, duration
    if raw_value is None or raw_value == "":
        raise ValidationError(f"{channel.name} requires a numeric value.")
    dec = _parse_decimal(raw_value)
    if channel.min_val is not None and dec < channel.min_val:
        raise ValidationError(
            f"{channel.name} must be at least {channel.min_val.normalize()}."
        )
    if channel.max_val is not None and dec > channel.max_val:
        raise ValidationError(
            f"{channel.name} must be at most {channel.max_val.normalize()}."
        )
    return dec, clean_note


def ingest(
    user,
    payload: dict,
    *,
    allow_demo: bool = False,
    allow_archived: bool = False,
) -> IngestResult:
    """Record a single event idempotently by client_uuid or (source, external_id)."""
    if getattr(user, "is_demo", False) and not allow_demo:
        raise PermissionDenied("Demo account is read-only.")

    channel_slug = payload.get("channel") or payload.get("channel_slug")
    if not channel_slug:
        raise ValidationError("channel is required.")

    channel_qs = Channel.objects.filter(user=user, slug=channel_slug)
    if not allow_archived:
        channel_qs = channel_qs.filter(archived_at__isnull=True)
    channel = channel_qs.first()
    if channel is None:
        raise ValidationError(f"Unknown or archived channel '{channel_slug}'.")

    source = payload.get("source") or Event.Source.WEB
    if source not in Event.Source.values:
        raise ValidationError(f"Unsupported event source '{source}'.")

    external_id = payload.get("external_id") or None

    raw_uuid = payload.get("client_uuid")
    if raw_uuid:
        try:
            client_uuid = uuid.UUID(str(raw_uuid))
        except ValueError as exc:
            raise ValidationError("client_uuid must be a valid UUID.") from exc
    elif external_id:
        client_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"blackbox:{user.pk}:{source}:{external_id}")
    else:
        client_uuid = uuid.uuid4()

    now = timezone.now()
    occurred_at = _parse_occurred_at(payload.get("occurred_at"), now)
    value, note = _validate_channel_payload(
        channel,
        payload.get("value"),
        payload.get("note", ""),
    )

    with transaction.atomic():
        existing = Event.objects.filter(user=user, client_uuid=client_uuid).first()
        if existing is not None:
            return IngestResult(event=existing, created=False)

        if external_id is not None:
            existing_ext = Event.objects.filter(
                user=user, source=source, external_id=external_id
            ).first()
            if existing_ext is not None:
                return IngestResult(event=existing_ext, created=False)

        try:
            event = Event.objects.create(
                user=user,
                channel=channel,
                client_uuid=client_uuid,
                occurred_at=occurred_at,
                received_at=now,
                value=value,
                note=note,
                source=source,
                external_id=external_id,
            )
            return IngestResult(event=event, created=True)
        except IntegrityError:
            # Handle concurrent duplicate delivery cleanly
            existing = Event.objects.filter(user=user, client_uuid=client_uuid).first()
            if existing is not None:
                return IngestResult(event=existing, created=False)
            if external_id is not None:
                existing_ext = Event.objects.filter(
                    user=user, source=source, external_id=external_id
                ).first()
                if existing_ext is not None:
                    return IngestResult(event=existing_ext, created=False)
            raise


def edit_event(user, event: Event, payload: dict) -> Event:
    """Edit an event's value, occurred_at, or note while writing an EventRevision."""
    if getattr(user, "is_demo", False):
        raise PermissionDenied("Demo account is read-only.")
    if event.user_id != user.pk:
        raise PermissionDenied("You do not own this event.")
    if event.is_voided:
        raise ValidationError("Cannot edit a voided event.")

    now = timezone.now()
    new_occurred_at = (
        _parse_occurred_at(payload["occurred_at"], now)
        if "occurred_at" in payload and payload["occurred_at"] not in (None, "")
        else event.occurred_at
    )
    raw_value = payload.get("value", event.value)
    raw_note = payload.get("note", event.note)
    new_value, new_note = _validate_channel_payload(event.channel, raw_value, raw_note)
    reason = (payload.get("reason") or "").strip()[:200]

    changed = (
        new_value != event.value
        or new_occurred_at != event.occurred_at
        or new_note != event.note
    )
    if not changed:
        return event

    with transaction.atomic():
        EventRevision.objects.create(
            event=event,
            prev_value=event.value,
            new_value=new_value,
            prev_occurred_at=event.occurred_at,
            new_occurred_at=new_occurred_at,
            prev_note=event.note,
            new_note=new_note,
            reason=reason,
        )
        event.value = new_value
        event.occurred_at = new_occurred_at
        event.note = new_note
        event.save(update_fields=["value", "occurred_at", "note"])
    return event


def void_event(user, event: Event) -> Event:
    """Soft-void an event without deleting its audit row."""
    if getattr(user, "is_demo", False):
        raise PermissionDenied("Demo account is read-only.")
    if event.user_id != user.pk:
        raise PermissionDenied("You do not own this event.")
    if event.voided_at is None:
        event.voided_at = timezone.now()
        event.save(update_fields=["voided_at"])
    return event
