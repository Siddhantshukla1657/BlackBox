from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path
from django.views.generic import RedirectView

from apps.recorder.views import ServiceWorkerView, WebManifestView


def healthz(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("admin/", admin.site.urls),
    path("healthz/", healthz, name="healthz"),
    path("sw.js", ServiceWorkerView.as_view(), name="service-worker"),
    path("manifest.webmanifest", WebManifestView.as_view(), name="web-manifest"),
    path("accounts/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.recorder.api_urls")),
    path("api/v1/", include("apps.tape.api_urls")),
    path("api/v1/", include("apps.reports.api_urls")),
    path("tape/", include("apps.tape.urls")),
    path("markers/", RedirectView.as_view(pattern_name="tape:markers", permanent=False)),
    path("reports/", include("apps.reports.urls")),
    path("settings/", include("apps.portability.urls")),
    path("", include("apps.recorder.urls")),
]

handler403 = "config.errors.error_403"
handler404 = "config.errors.error_404"
handler500 = "config.errors.error_500"
