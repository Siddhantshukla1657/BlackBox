import csv
import io
import json
import zipfile
from decimal import Decimal

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import ApiToken
from apps.importers.models import ImportRun, ImportSource
from apps.recorder.models import Channel, Event, EventRevision
from apps.reports.models import PatternRun, Report
from apps.tape.models import Marker


def export_user_zip(user) -> bytes:
    """Export all channels, events, revisions, markers, and reports as a Zip archive."""
    buf = io.BytesIO()
    with transaction.atomic():
        channels = list(Channel.objects.filter(user=user).order_by("sort_order", "id"))
        events = list(
            Event.objects.filter(user=user)
            .select_related("channel")
            .order_by("occurred_at", "id")
        )
        revisions = list(
            EventRevision.objects.filter(event__user=user)
            .select_related("event")
            .order_by("edited_at", "id")
        )
        markers = list(Marker.objects.filter(user=user).order_by("at", "id"))
        reports = list(
            Report.objects.filter(user=user)
            .prefetch_related("findings")
            .order_by("created_at", "id")
        )

        channels_data = [
            {
                "slug": ch.slug,
                "name": ch.name,
                "kind": ch.kind,
                "unit": ch.unit,
                "min_val": str(ch.min_val) if ch.min_val is not None else None,
                "max_val": str(ch.max_val) if ch.max_val is not None else None,
                "line_style": ch.line_style,
                "sort_order": ch.sort_order,
                "archived_at": ch.archived_at.isoformat() if ch.archived_at else None,
            }
            for ch in channels
        ]

        events_data = [
            {
                "client_uuid": str(ev.client_uuid),
                "channel": ev.channel.slug,
                "occurred_at": ev.occurred_at.isoformat(),
                "received_at": ev.received_at.isoformat(),
                "value": str(ev.value) if ev.value is not None else None,
                "note": ev.note,
                "source": ev.source,
                "external_id": ev.external_id,
                "voided_at": ev.voided_at.isoformat() if ev.voided_at else None,
            }
            for ev in events
        ]

        revisions_data = [
            {
                "event_client_uuid": str(rev.event.client_uuid),
                "edited_at": rev.edited_at.isoformat(),
                "prev_value": str(rev.prev_value) if rev.prev_value is not None else None,
                "new_value": str(rev.new_value) if rev.new_value is not None else None,
                "prev_occurred_at": rev.prev_occurred_at.isoformat(),
                "new_occurred_at": rev.new_occurred_at.isoformat(),
                "prev_note": rev.prev_note,
                "new_note": rev.new_note,
                "reason": rev.reason,
            }
            for rev in revisions
        ]

        markers_data = [
            {
                "at": m.at.isoformat(),
                "title": m.title,
                "severity": m.severity,
                "created_at": m.created_at.isoformat(),
            }
            for m in markers
        ]

        reports_data = [
            {
                "code": r.code,
                "marker_title": r.marker_title,
                "marker_at": r.marker_at.isoformat(),
                "window_start": r.window_start.isoformat(),
                "window_end": r.window_end.isoformat(),
                "baseline_days": r.baseline_days,
                "sufficient_data": r.sufficient_data,
                "summary_text": r.summary_text,
                "config_snapshot": r.config_snapshot,
                "created_at": r.created_at.isoformat(),
                "findings": [
                    {
                        "channel_slug": f.channel_slug,
                        "channel_name": f.channel_name,
                        "verdict": f.verdict,
                        "direction": f.direction,
                        "window_value": f.window_value,
                        "baseline_value": f.baseline_value,
                        "score": f.score,
                        "baseline_n": f.baseline_n,
                        "text": f.text,
                    }
                    for f in r.findings.all()
                ],
            }
            for r in reports
        ]

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "manifest.json",
            json.dumps(
                {
                    "format_version": 1,
                    "exported_at": timezone.now().isoformat(),
                    "username": user.username,
                    "timezone": user.timezone,
                    "counts": {
                        "channels": len(channels_data),
                        "events": len(events_data),
                        "revisions": len(revisions_data),
                        "markers": len(markers_data),
                        "reports": len(reports_data),
                    },
                },
                indent=2,
            ),
        )
        zf.writestr("channels.json", json.dumps(channels_data, indent=2))
        zf.writestr("events.json", json.dumps(events_data, indent=2))
        zf.writestr("revisions.json", json.dumps(revisions_data, indent=2))
        zf.writestr("markers.json", json.dumps(markers_data, indent=2))
        zf.writestr("reports.json", json.dumps(reports_data, indent=2))

        # CSV companions
        ch_csv = io.StringIO()
        ch_writer = csv.DictWriter(
            ch_csv,
            fieldnames=[
                "slug",
                "name",
                "kind",
                "unit",
                "min_val",
                "max_val",
                "line_style",
                "sort_order",
                "archived_at",
            ],
        )
        ch_writer.writeheader()
        ch_writer.writerows(channels_data)
        zf.writestr("channels.csv", ch_csv.getvalue())

        ev_csv = io.StringIO()
        ev_writer = csv.DictWriter(
            ev_csv,
            fieldnames=[
                "client_uuid",
                "channel",
                "occurred_at",
                "received_at",
                "value",
                "note",
                "source",
                "external_id",
                "voided_at",
            ],
        )
        ev_writer.writeheader()
        ev_writer.writerows(events_data)
        zf.writestr("events.csv", ev_csv.getvalue())

    return buf.getvalue()


@transaction.atomic
def import_user_zip(user, zip_bytes: bytes) -> dict[str, int]:
    """Restore channels, events, and markers from an exported Black Box Zip archive."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        channels_data = json.loads(zf.read("channels.json").decode("utf-8"))
        events_data = json.loads(zf.read("events.json").decode("utf-8"))
        markers_data = json.loads(zf.read("markers.json").decode("utf-8"))

    ch_map: dict[str, Channel] = {}
    for c in channels_data:
        ch, _ = Channel.objects.get_or_create(
            user=user,
            slug=c["slug"],
            defaults={
                "name": c["name"],
                "kind": c["kind"],
                "unit": c.get("unit", ""),
                "min_val": Decimal(c["min_val"]) if c.get("min_val") is not None else None,
                "max_val": Decimal(c["max_val"]) if c.get("max_val") is not None else None,
                "line_style": c.get("line_style", Channel.LineStyle.STYLUS),
                "sort_order": c.get("sort_order", 0),
                "archived_at": parse_datetime(c["archived_at"]) if c.get("archived_at") else None,
            },
        )
        ch_map[ch.slug] = ch

    restored_events = 0
    for e in events_data:
        ch = ch_map[e["channel"]]
        _, created = Event.objects.get_or_create(
            user=user,
            client_uuid=e["client_uuid"],
            defaults={
                "channel": ch,
                "occurred_at": parse_datetime(e["occurred_at"]),
                "received_at": parse_datetime(e["received_at"]),
                "value": Decimal(e["value"]) if e.get("value") is not None else None,
                "note": e.get("note", ""),
                "source": e.get("source", Event.Source.WEB),
                "external_id": e.get("external_id"),
                "voided_at": parse_datetime(e["voided_at"]) if e.get("voided_at") else None,
            },
        )
        if created:
            restored_events += 1

    restored_markers = 0
    for m in markers_data:
        Marker.objects.create(
            user=user,
            at=parse_datetime(m["at"]),
            title=m["title"],
            severity=m.get("severity", 1),
        )
        restored_markers += 1

    return {
        "channels": len(ch_map),
        "events": restored_events,
        "markers": restored_markers,
    }


@transaction.atomic
def delete_account_data(user, *, confirm_username: str) -> None:
    """Delete all domain records owned by user in one transaction."""
    if getattr(user, "is_demo", False):
        raise PermissionDenied("Demo account data cannot be manually deleted.")
    if confirm_username.strip() != user.username:
        raise ValidationError("Confirmation username does not match.")

    PatternRun.objects.filter(user=user).delete()
    Report.objects.filter(user=user).delete()
    Marker.objects.filter(user=user).delete()
    EventRevision.objects.filter(event__user=user).delete()
    Event.objects.filter(user=user).delete()
    ImportRun.objects.filter(user=user).delete()
    ImportSource.objects.filter(user=user).delete()
    Channel.objects.filter(user=user).delete()
    ApiToken.objects.filter(user=user).delete()
    user.starter_pack_created = False
    user.save(update_fields=["starter_pack_created"])
