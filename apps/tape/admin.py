from django.contrib import admin

from .models import Marker


@admin.register(Marker)
class MarkerAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "at", "severity", "created_at")
    list_filter = ("severity",)
    search_fields = ("title", "user__username")
