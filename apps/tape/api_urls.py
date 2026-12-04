from django.urls import path

from .api_views import MarkerDetailAPIView, MarkerListCreateAPIView, TapeWindowAPIView

urlpatterns = [
    path("tape/", TapeWindowAPIView.as_view(), name="api-tape"),
    path("markers/", MarkerListCreateAPIView.as_view(), name="api-markers"),
    path("markers/<int:marker_id>/", MarkerDetailAPIView.as_view(), name="api-marker-detail"),
]
