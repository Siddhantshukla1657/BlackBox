from django.contrib import admin

from .models import ImportRun, ImportSource


@admin.register(ImportSource)
class ImportSourceAdmin(admin.ModelAdmin):
    list_display = ("user", "source_type", "channel", "last_run_at", "last_status")
    exclude = ("encrypted_credentials",)


@admin.register(ImportRun)
class ImportRunAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "source_type",
        "status",
        "events_created",
        "events_skipped",
        "started_at",
    )
    list_filter = ("source_type", "status")
