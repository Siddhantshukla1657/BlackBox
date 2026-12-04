from django.shortcuts import get_object_or_404
from django.urls import reverse
from rest_framework import status
from rest_framework.authentication import SessionAuthentication
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle
from rest_framework.views import APIView

from analysis import InsufficientHistoryError
from apps.tape.models import Marker

from .services import create_report


class DemoInvestigateThrottle(SimpleRateThrottle):
    """Per-IP rate limit when visitors run Investigate on the public demo account."""

    scope = "demo_investigate"

    def get_cache_key(self, request, view):
        if not getattr(request.user, "is_demo", False):
            return None
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class InvestigateMarkerAPIView(APIView):
    """Create an immutable Report snapshot comparing the 72h window before a marker."""

    authentication_classes = [SessionAuthentication]
    throttle_classes = [DemoInvestigateThrottle]

    def post(self, request, marker_id: int):
        marker = get_object_or_404(Marker, pk=marker_id, user=request.user)
        try:
            report = create_report(marker)
        except InsufficientHistoryError as exc:
            return Response({"detail": str(exc)}, status=status.HTTP_422_UNPROCESSABLE_ENTITY)

        return Response(
            {
                "code": report.code,
                "url": reverse("reports:detail", args=[report.code]),
                "sufficient_data": report.sufficient_data,
            },
            status=status.HTTP_201_CREATED,
        )
