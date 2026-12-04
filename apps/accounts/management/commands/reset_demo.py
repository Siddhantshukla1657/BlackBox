from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.reports.services import purge_old_demo_reports


class Command(BaseCommand):
    help = "Nightly reset of the read-only demo account (planted 90d dataset) and old reports."

    def handle(self, *args, **options) -> None:
        User = get_user_model()
        demo, _ = User.objects.get_or_create(
            username="demo",
            defaults={"is_demo": True, "timezone": "UTC"},
        )
        if not demo.is_demo:
            demo.is_demo = True
            demo.save(update_fields=["is_demo"])

        call_command(
            "seed_demo",
            mode="planted",
            days=90,
            seed=42,
            username="demo",
            wipe=True,
        )
        purged = purge_old_demo_reports(demo)
        self.stdout.write(
            self.style.SUCCESS(f"Reset demo user and purged {purged} old demo report(s).")
        )
