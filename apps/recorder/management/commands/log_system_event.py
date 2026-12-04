from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.recorder.models import Channel, Event
from apps.recorder.services import ingest


class Command(BaseCommand):
    help = "Record a system event (e.g., backup failure) on the owner's system channel."

    def add_arguments(self, parser) -> None:
        parser.add_argument("note", help="Short event message.")
        parser.add_argument(
            "--username",
            default="",
            help="Target owner username (defaults to first superuser).",
        )

    def handle(self, *args, **options) -> None:
        User = get_user_model()
        qs = User.objects.filter(is_superuser=True)
        if options["username"]:
            qs = qs.filter(username=options["username"])
        owner = qs.order_by("id").first()
        if owner is None:
            raise CommandError("No owner superuser account found.")

        Channel.objects.get_or_create(
            user=owner,
            slug="system",
            defaults={
                "name": "System",
                "kind": Channel.Kind.NOTE,
                "line_style": Channel.LineStyle.DOT,
                "sort_order": 99,
            },
        )
        ingest(
            owner,
            {
                "channel": "system",
                "note": options["note"],
                "source": Event.Source.API,
            },
            allow_archived=True,
        )
        self.stdout.write(self.style.SUCCESS(f"Logged system event for '{owner.username}'."))
