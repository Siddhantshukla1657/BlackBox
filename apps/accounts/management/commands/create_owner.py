import getpass
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from apps.recorder.services import ensure_starter_channels


class Command(BaseCommand):
    help = "Create the Black Box owner account (superuser) and starter channels."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--username", required=True, help="Owner username.")
        parser.add_argument("--email", default="", help="Optional email address.")
        parser.add_argument("--timezone", default="UTC", help="IANA timezone, e.g. Asia/Kolkata.")
        parser.add_argument("--password", default=None, help="Password (prompted if omitted).")

    def handle(self, *args, **options) -> None:
        tz = options["timezone"]
        try:
            ZoneInfo(tz)
        except ZoneInfoNotFoundError as exc:
            raise CommandError(f"Unknown IANA timezone: {tz}") from exc

        User = get_user_model()
        username = options["username"]
        if User.objects.filter(username=username).exists():
            raise CommandError(f"User '{username}' already exists.")

        password = options["password"]
        if not password:
            password = getpass.getpass("Password: ")
            confirm = getpass.getpass("Password (again): ")
            if password != confirm:
                raise CommandError("Passwords do not match.")
        if not password:
            raise CommandError("Password cannot be blank.")

        user = User.objects.create_superuser(
            username=username,
            email=options["email"],
            password=password,
            timezone=tz,
        )
        created = ensure_starter_channels(user)
        self.stdout.write(
            self.style.SUCCESS(
                f"Created owner '{user.username}' ({user.timezone}) with {len(created)} channels."
            )
        )
