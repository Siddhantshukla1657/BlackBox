from django.urls import path

from .api_views import (
    ChannelListAPIView,
    EventBatchAPIView,
    EventCaptureAPIView,
    EventDetailAPIView,
    EventVoidAPIView,
)

urlpatterns = [
    path("channels/", ChannelListAPIView.as_view(), name="api-channels"),
    path("events/", EventCaptureAPIView.as_view(), name="api-events"),
    path("events/batch/", EventBatchAPIView.as_view(), name="api-events-batch"),
    path("events/<int:event_id>/", EventDetailAPIView.as_view(), name="api-event-detail"),
    path("events/<int:event_id>/void/", EventVoidAPIView.as_view(), name="api-event-void"),
]
