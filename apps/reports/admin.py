from django.contrib import admin

from .models import Finding, PatternRun, Report


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = (
        "code",
        "user",
        "marker_title",
        "baseline_days",
        "sufficient_data",
        "created_at",
    )
    list_filter = ("sufficient_data",)
    search_fields = ("code", "marker_title", "user__username")


@admin.register(Finding)
class FindingAdmin(admin.ModelAdmin):
    list_display = ("report", "channel_name", "verdict", "score", "baseline_n")
    list_filter = ("verdict",)


@admin.register(PatternRun)
class PatternRunAdmin(admin.ModelAdmin):
    list_display = ("user", "unlocked", "incidents_count", "baseline_days", "created_at")
