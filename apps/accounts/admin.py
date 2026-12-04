from django.contrib import admin, messages
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from django.utils import timezone

from .models import ApiToken, User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "email", "timezone", "is_demo", "is_staff", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Black Box", {"fields": ("timezone", "is_demo", "starter_pack_created")}),
    )


@admin.register(ApiToken)
class ApiTokenAdmin(admin.ModelAdmin):
    list_display = ("name", "user", "prefix", "created_at", "last_used_at", "revoked_at")
    list_filter = ("revoked_at",)
    readonly_fields = ("prefix", "token_hash", "created_at", "last_used_at")
    fields = ("user", "name", "prefix", "token_hash", "created_at", "last_used_at", "revoked_at")
    actions = ["revoke_tokens"]

    def save_model(self, request, obj, form, change) -> None:
        if not change:
            raw = ApiToken.generate_raw()
            obj.prefix = raw[:11]
            obj.token_hash = ApiToken.hash_raw(raw)
            super().save_model(request, obj, form, change)
            messages.warning(
                request,
                f"API token created (shown once — copy it now): {raw}",
            )
        else:
            super().save_model(request, obj, form, change)

    @admin.action(description="Revoke selected API tokens")
    def revoke_tokens(self, request, queryset) -> None:
        updated = queryset.filter(revoked_at__isnull=True).update(revoked_at=timezone.now())
        self.message_user(request, f"Revoked {updated} token(s).")
