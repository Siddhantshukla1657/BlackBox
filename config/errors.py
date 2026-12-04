import uuid

from django.http import JsonResponse
from django.shortcuts import render


def _wants_json(request) -> bool:
    if request.path.startswith("/api/"):
        return True
    accept = request.headers.get("Accept", "")
    return "application/json" in accept and "text/html" not in accept


def error_403(request, exception=None):
    if _wants_json(request):
        return JsonResponse({"detail": "Forbidden."}, status=403)
    return render(request, "errors/403.html", status=403)


def error_404(request, exception=None):
    if _wants_json(request):
        return JsonResponse({"detail": "Not found."}, status=404)
    return render(request, "errors/404.html", status=404)


def error_500(request):
    incident_code = uuid.uuid4().hex[:8].upper()
    if _wants_json(request):
        return JsonResponse(
            {"detail": "Internal server error.", "incident_code": incident_code},
            status=500,
        )
    # Zero database calls; render static context only
    return render(request, "errors/500.html", {"incident_code": incident_code}, status=500)
