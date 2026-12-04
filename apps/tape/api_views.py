from datetime import UTC, datetime, timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Marker
from .services import build_tape_window


def _parse_dt(raw: str | None, default: datetime) -> datetime | None:
    if not raw:
        return default
    dt = parse_datetime(raw)
    if dt is None:
        return None
    if timezone.is_naive(dt):
        dt = timezone.make_aware(dt, timezone.get_current_timezone())
    return dt.astimezone(UTC)


def _serialize_marker(marker: Marker) -> dict:
    return {
        "id": marker.pk,
        "at": marker.at.isoformat(),
        "title": marker.title,
        "severity": marker.severity,
        "created_at": marker.created_at.isoformat(),
    }


class TapeWindowAPIView(APIView):
    """Return windowed, pixel-bucketed channel series and markers."""

    authentication_classes = [SessionAuthentication]

    def get(self, request):
        now = timezone.now().astimezone(UTC)
        default_start = now - timedelta(hours=72)
        start = _parse_dt(request.query_params.get("from"), default_start)
        end = _parse_dt(request.query_params.get("to"), now)

        if start is None or end is None:
            return Response(
                {"detail": "Invalid 'from' or 'to' ISO 8601 timestamp."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if end <= start:
            return Response(
                {"detail": "'to' must be after 'from'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            px = int(request.query_params.get("px", "800"))
        except ValueError:
            return Response(
                {"detail": "'px' must be an integer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        payload = build_tape_window(request.user, start=start, end=end, px=px)
        return Response(payload)


class MarkerListCreateAPIView(APIView):
    """List all markers for the user or create a new marker."""

    authentication_classes = [SessionAuthentication]

    def get(self, request):
        markers = Marker.objects.filter(user=request.user).order_by("-at", "-id")
        return Response({"markers": [_serialize_marker(m) for m in markers]})

    def post(self, request):
        if getattr(request.user, "is_demo", False):
            return Response(
                {"detail": "Demo account is read-only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data if isinstance(request.data, dict) else {}
        title = (data.get("title") or "").strip()
        if not title:
            return Response(
                {"detail": "Marker title is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(title) > 140:
            return Response(
                {"detail": "Marker title must be 140 characters or fewer."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        at = _parse_dt(data.get("at"), timezone.now().astimezone(UTC))
        if at is None:
            return Response(
                {"detail": "'at' must be a valid ISO 8601 datetime."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            severity = int(data.get("severity", 1))
        except (TypeError, ValueError):
            return Response(
                {"detail": "severity must be 1, 2, or 3."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if severity not in (1, 2, 3):
            return Response(
                {"detail": "severity must be 1, 2, or 3."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        marker = Marker.objects.create(
            user=request.user,
            at=at,
            title=title,
            severity=severity,
        )
        return Response(_serialize_marker(marker), status=status.HTTP_201_CREATED)


class MarkerDetailAPIView(APIView):
    """Update or delete an existing marker owned by the user."""

    authentication_classes = [SessionAuthentication]

    def patch(self, request, marker_id: int):
        if getattr(request.user, "is_demo", False):
            return Response(
                {"detail": "Demo account is read-only."},
                status=status.HTTP_403_FORBIDDEN,
            )
        marker = get_object_or_404(Marker, pk=marker_id, user=request.user)
        data = request.data if isinstance(request.data, dict) else {}

        if "title" in data:
            title = (data.get("title") or "").strip()
            if not title or len(title) > 140:
                return Response(
                    {"detail": "Marker title must be 1 to 140 characters."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            marker.title = title

        if "at" in data and data["at"]:
            at = _parse_dt(data["at"], marker.at)
            if at is None:
                return Response(
                    {"detail": "'at' must be a valid ISO 8601 datetime."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            marker.at = at

        if "severity" in data:
            try:
                sev = int(data["severity"])
            except (TypeError, ValueError):
                return Response(
                    {"detail": "severity must be 1, 2, or 3."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if sev not in (1, 2, 3):
                return Response(
                    {"detail": "severity must be 1, 2, or 3."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            marker.severity = sev

        marker.save()
        return Response(_serialize_marker(marker))

    def delete(self, request, marker_id: int):
        if getattr(request.user, "is_demo", False):
            return Response(
                {"detail": "Demo account is read-only."},
                status=status.HTTP_403_FORBIDDEN,
            )
        marker = get_object_or_404(Marker, pk=marker_id, user=request.user)
        marker.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
