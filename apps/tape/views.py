from datetime import UTC, date, datetime, timedelta

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views import View

from analysis import InsufficientHistoryError
from apps.recorder.models import Event
from apps.reports.services import create_report

from .models import Marker

GAP_THRESHOLD_SECONDS = 6 * 3600


def _format_value(event: Event) -> str:
    if event.channel.kind == "note":
        return event.note
    if event.value is None:
        return "—"
    num = format(event.value.normalize(), "f")
    if "." in num:
        num = num.rstrip("0").rstrip(".")
    if event.channel.unit:
        return f"{num} {event.channel.unit}"
    return num


def build_live_tape_groups(events: list[Event]) -> list[dict]:
    """Group descending events by local day and mark signal gaps > 6 hours."""
    groups: list[dict] = []
    current_day: date | None = None
    current_group: dict | None = None
    prev_event: Event | None = None

    for event in events:
        local_dt = timezone.localtime(event.occurred_at)
        ev_day = local_dt.date()

        gap_label: str | None = None
        if prev_event is not None:
            gap_seconds = (prev_event.occurred_at - event.occurred_at).total_seconds()
            if gap_seconds > GAP_THRESHOLD_SECONDS:
                hours = int(round(gap_seconds / 3600))
                gap_label = f"No signal for {hours} h"

        if ev_day != current_day:
            current_day = ev_day
            current_group = {"day": ev_day, "items": []}
            groups.append(current_group)

        if gap_label and current_group is not None:
            current_group["items"].append({"type": "gap", "label": gap_label})

        assert current_group is not None
        current_group["items"].append(
            {
                "type": "event",
                "event": event,
                "local_dt": local_dt,
                "value_display": _format_value(event),
            }
        )
        prev_event = event

    return groups


class TapeView(LoginRequiredMixin, View):
    """Main multi-channel tape scrubber page (with static 72h noscript fallback)."""

    template_name = "tape/tape.html"

    def get(self, request):
        now = timezone.now().astimezone(UTC)
        cutoff = now - timedelta(hours=72)
        recent_72h = list(
            Event.objects.select_related("channel")
            .filter(user=request.user, voided_at__isnull=True, occurred_at__gte=cutoff)
            .order_by("-occurred_at", "-id")[:200]
        )
        has_any_events = Event.objects.filter(user=request.user, voided_at__isnull=True).exists()
        return render(
            request,
            self.template_name,
            {
                "active_nav": "tape",
                "has_any_events": has_any_events,
                "fallback_groups": build_live_tape_groups(recent_72h),
                "is_demo": getattr(request.user, "is_demo", False),
                "user_timezone": request.user.timezone,
            },
        )


class LiveTapeView(LoginRequiredMixin, View):
    """Dense recent-50 events list grouped by day with >6h gap dividers."""

    template_name = "tape/live_list.html"

    def get(self, request):
        events = list(
            Event.objects.select_related("channel")
            .filter(user=request.user, voided_at__isnull=True)
            .order_by("-occurred_at", "-id")[:50]
        )
        groups = build_live_tape_groups(events)
        return render(
            request,
            self.template_name,
            {
                "groups": groups,
                "has_events": bool(events),
                "active_nav": "tape",
            },
        )


class MarkersPageView(LoginRequiredMixin, View):
    """Dedicated Markers list, creation, and Investigate launch page."""

    template_name = "tape/markers.html"

    def get(self, request):
        markers = list(Marker.objects.filter(user=request.user).order_by("-at", "-id"))
        return render(
            request,
            self.template_name,
            {
                "markers": markers,
                "active_nav": "markers",
                "default_at": timezone.localtime(timezone.now()).strftime("%Y-%m-%dT%H:%M"),
            },
        )

    def post(self, request):
        action = request.POST.get("action", "")

        if action == "investigate":
            marker = get_object_or_404(
                Marker, pk=request.POST.get("marker_id"), user=request.user
            )
            try:
                report = create_report(marker)
            except InsufficientHistoryError as exc:
                messages.error(request, str(exc))
                return redirect("tape:markers")
            return redirect("reports:detail", code=report.code)

        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account is read-only.")
            return redirect("tape:markers")

        if action == "create":
            title = (request.POST.get("title") or "").strip()
            raw_at = (request.POST.get("at") or "").strip()
            try:
                severity = int(request.POST.get("severity", "2"))
            except ValueError:
                severity = 2
            if not title or len(title) > 140:
                messages.error(request, "Marker title must be 1 to 140 characters.")
                return redirect("tape:markers")
            if severity not in (1, 2, 3):
                severity = 2
            dt = parse_datetime(raw_at) if raw_at else timezone.now()
            if dt is None:
                try:
                    dt = datetime.strptime(raw_at, "%Y-%m-%dT%H:%M")
                except ValueError:
                    messages.error(request, "Invalid marker date/time.")
                    return redirect("tape:markers")
            if timezone.is_naive(dt):
                dt = timezone.make_aware(dt, timezone.get_current_timezone())
            Marker.objects.create(
                user=request.user,
                title=title,
                at=dt.astimezone(UTC),
                severity=severity,
            )
            messages.success(request, f"Marker '{title}' added.")
            return redirect("tape:markers")

        if action == "delete":
            marker = get_object_or_404(
                Marker, pk=request.POST.get("marker_id"), user=request.user
            )
            marker.delete()
            messages.success(request, "Marker deleted.")
            return redirect("tape:markers")

        return redirect("tape:markers")
