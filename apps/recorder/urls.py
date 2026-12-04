from django.urls import path

from .views import CaptureView

app_name = "recorder"

urlpatterns = [
    path("", CaptureView.as_view(), name="capture"),
]
