from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.views import View

from .models import Event
from .serializers import get_channels_with_today_counts
from .services import ensure_starter_channels, ingest


class CaptureView(LoginRequiredMixin, View):
    """Phone-first quick-capture page (with plain POST fallback when JS is disabled)."""

    template_name = "recorder/capture.html"

    def get(self, request):
        if not request.user.is_demo and not request.user.starter_pack_created:
            ensure_starter_channels(request.user)
        channels = get_channels_with_today_counts(request.user)
        has_any_events = Event.objects.filter(user=request.user, voided_at__isnull=True).exists()
        return render(
            request,
            self.template_name,
            {
                "channels": channels,
                "first_run": not has_any_events,
                "active_nav": "capture",
            },
        )

    def post(self, request):
        payload = {
            "channel": request.POST.get("channel", ""),
            "value": request.POST.get("value", ""),
            "note": request.POST.get("note", ""),
            "client_uuid": request.POST.get("client_uuid", ""),
            "source": Event.Source.WEB,
        }
        try:
            res = ingest(request.user, payload)
            messages.success(request, f"Logged {res.event.channel.name}.")
        except (PermissionDenied, ValidationError) as exc:
            msg = exc.messages[0] if hasattr(exc, "messages") else str(exc)
            messages.error(request, msg)
        return redirect("recorder:capture")


class ServiceWorkerView(View):
    """Serve the PWA service worker from root scope."""

    def get(self, request):
        sw_path = Path(settings.BASE_DIR) / "static" / "bb" / "js" / "sw.js"
        content = sw_path.read_text(encoding="utf-8")
        response = HttpResponse(content, content_type="application/javascript; charset=utf-8")
        response["Cache-Control"] = "no-cache, max-age=0"
        return response


class WebManifestView(View):
    """Serve the web app manifest."""

    def get(self, request):
        manifest_path = Path(settings.BASE_DIR) / "static" / "bb" / "manifest.webmanifest"
        content = manifest_path.read_text(encoding="utf-8")
        return HttpResponse(content, content_type="application/manifest+json; charset=utf-8")
