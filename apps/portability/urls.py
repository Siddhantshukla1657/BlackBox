from django.urls import path

from .views import (
    AppleHealthImportView,
    ChannelManageView,
    CsvImportView,
    DeleteAccountDataView,
    ExportZipView,
    GitHubImportView,
    SettingsView,
    TimezoneUpdateView,
    TokenCreateView,
    TokenRevokeView,
)

app_name = "settings"

urlpatterns = [
    path("", SettingsView.as_view(), name="index"),
    path("timezone/", TimezoneUpdateView.as_view(), name="timezone"),
    path("channels/", ChannelManageView.as_view(), name="channels"),
    path("tokens/", TokenCreateView.as_view(), name="token-create"),
    path("tokens/<int:token_id>/revoke/", TokenRevokeView.as_view(), name="token-revoke"),
    path("import/github/", GitHubImportView.as_view(), name="import-github"),
    path("import/csv/", CsvImportView.as_view(), name="import-csv"),
    path("import/apple-health/", AppleHealthImportView.as_view(), name="import-health"),
    path("export/", ExportZipView.as_view(), name="export"),
    path("delete/", DeleteAccountDataView.as_view(), name="delete"),
]
