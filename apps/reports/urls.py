from django.urls import path

from .views import PatternSheetView, ReportDetailView, ReportListView, ReportPDFView

app_name = "reports"

urlpatterns = [
    path("", ReportListView.as_view(), name="list"),
    path("patterns/", PatternSheetView.as_view(), name="patterns"),
    path("<str:code>.pdf", ReportPDFView.as_view(), name="pdf"),
    path("<str:code>/", ReportDetailView.as_view(), name="detail"),
]
