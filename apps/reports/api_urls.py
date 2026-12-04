from django.urls import path

from .api_views import InvestigateMarkerAPIView

urlpatterns = [
    path(
        "markers/<int:marker_id>/investigate/",
        InvestigateMarkerAPIView.as_view(),
        name="api-marker-investigate",
    ),
]
