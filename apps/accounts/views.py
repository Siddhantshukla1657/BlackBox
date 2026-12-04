from django.contrib.auth import login
from django.core.management import call_command
from django.shortcuts import redirect
from django.views import View

from apps.accounts.models import User
from apps.recorder.models import Event


class DemoLoginView(View):
    """Sign visitors into the read-only planted demo account."""

    def post(self, request):
        demo_user, created = User.objects.get_or_create(
            username="demo",
            defaults={"is_demo": True, "timezone": "UTC"},
        )
        if not demo_user.is_demo:
            demo_user.is_demo = True
            demo_user.save(update_fields=["is_demo"])

        if created or not Event.objects.filter(user=demo_user).exists():
            call_command(
                "seed_demo",
                mode="planted",
                days=90,
                seed=42,
                username="demo",
                wipe=True,
            )

        login(request, demo_user, backend="django.contrib.auth.backends.ModelBackend")
        return redirect("tape:index")
