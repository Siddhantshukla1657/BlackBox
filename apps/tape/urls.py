from django.urls import path

from .views import LiveTapeView, MarkersPageView, TapeView

app_name = "tape"

urlpatterns = [
    path("", TapeView.as_view(), name="index"),
    path("list/", LiveTapeView.as_view(), name="live_list"),
    path("markers/", MarkersPageView.as_view(), name="markers"),
]
