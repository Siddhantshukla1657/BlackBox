from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import ApiToken

from .models import Event
from .serializers import ChannelSerializer, get_channels_with_today_counts, serialize_event
from .services import FutureTimestampError, edit_event, ingest, void_event


def _default_source(request) -> str:
    return "api" if isinstance(request.auth, ApiToken) else "web"


class ChannelListAPIView(APIView):
    """List active channels for the authenticated user."""

    def get(self, request):
        channels = get_channels_with_today_counts(request.user)
        return Response({"channels": ChannelSerializer(channels, many=True).data})


class EventCaptureAPIView(APIView):
    """Record a single event idempotently by client_uuid."""

    def post(self, request):
        payload = dict(request.data) if isinstance(request.data, dict) else {}
        payload.setdefault("source", _default_source(request))
        try:
            result = ingest(request.user, payload)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except FutureTimestampError as exc:
            return Response(
                {"detail": exc.messages[0] if hasattr(exc, "messages") else str(exc)},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except ValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if hasattr(exc, "messages") else str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        code = status.HTTP_201_CREATED if result.created else status.HTTP_200_OK
        return Response(serialize_event(result.event, created=result.created), status=code)


class EventBatchAPIView(APIView):
    """Replay a batch of queued offline events idempotently."""

    MAX_BATCH_SIZE = 200

    def post(self, request):
        if getattr(request.user, "is_demo", False):
            return Response(
                {"detail": "Demo account is read-only."},
                status=status.HTTP_403_FORBIDDEN,
            )

        items = request.data.get("events") if isinstance(request.data, dict) else None
        if not isinstance(items, list):
            return Response(
                {"detail": "'events' must be a list."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if len(items) > self.MAX_BATCH_SIZE:
            return Response(
                {"detail": f"Batch cannot exceed {self.MAX_BATCH_SIZE} events."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        default_src = _default_source(request)
        results: list[dict] = []
        any_error = False

        for raw in items:
            if not isinstance(raw, dict):
                any_error = True
                results.append({"status": 400, "detail": "Event item must be an object."})
                continue
            payload = dict(raw)
            payload.setdefault("source", default_src)
            try:
                res = ingest(request.user, payload)
                code = 201 if res.created else 200
                entry = serialize_event(res.event, created=res.created)
                entry["status"] = code
                results.append(entry)
            except FutureTimestampError as exc:
                any_error = True
                results.append(
                    {
                        "status": 422,
                        "client_uuid": payload.get("client_uuid"),
                        "detail": exc.messages[0] if hasattr(exc, "messages") else str(exc),
                    }
                )
            except ValidationError as exc:
                any_error = True
                results.append(
                    {
                        "status": 400,
                        "client_uuid": payload.get("client_uuid"),
                        "detail": exc.messages[0] if hasattr(exc, "messages") else str(exc),
                    }
                )

        overall = status.HTTP_207_MULTI_STATUS if any_error else status.HTTP_200_OK
        return Response({"results": results}, status=overall)


class EventDetailAPIView(APIView):
    """Edit an event's value, time, or note (creates an EventRevision)."""

    authentication_classes = [SessionAuthentication]

    def patch(self, request, event_id: int):
        event = get_object_or_404(Event.objects.select_related("channel"), pk=event_id)
        payload = dict(request.data) if isinstance(request.data, dict) else {}
        try:
            updated = edit_event(request.user, event, payload)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        except FutureTimestampError as exc:
            return Response(
                {"detail": exc.messages[0] if hasattr(exc, "messages") else str(exc)},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        except ValidationError as exc:
            return Response(
                {"detail": exc.messages[0] if hasattr(exc, "messages") else str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(serialize_event(updated))


class EventVoidAPIView(APIView):
    """Soft-void an event while preserving its row."""

    authentication_classes = [SessionAuthentication]

    def post(self, request, event_id: int):
        event = get_object_or_404(Event.objects.select_related("channel"), pk=event_id)
        try:
            voided = void_event(request.user, event)
        except PermissionDenied as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_403_FORBIDDEN)
        return Response({"id": voided.pk, "voided_at": voided.voided_at.isoformat()})
