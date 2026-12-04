from django.contrib import admin

from .models import Channel, Event


@admin.register(Channel)
class ChannelAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "slug",
        "user",
        "kind",
        "unit",
        "line_style",
        "sort_order",
        "archived_at",
    )
    list_filter = ("kind", "archived_at")
    search_fields = ("name", "slug", "user__username")


@admin.register(Event)
class EventAdmin(admin.ModelAdmin):
    list_display = ("channel", "user", "occurred_at", "value", "source", "voided_at")
    list_filter = ("source", "channel", "voided_at")
    search_fields = ("note", "external_id", "client_uuid")
    readonly_fields = ("received_at",)
