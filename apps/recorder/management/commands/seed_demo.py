import json
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.recorder.models import Channel, Event
from apps.recorder.services import ensure_starter_channels, ingest
from apps.tape.models import Marker


class Command(BaseCommand):
    help = "Seed 90 days of planted or null synthetic events for development and analysis testing."

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--mode",
            choices=["planted", "null"],
            required=True,
            help="planted (known lead-up drivers) or null (realistic noise, no planted drivers).",
        )
        parser.add_argument("--days", type=int, default=90, help="Number of days of history.")
        parser.add_argument("--seed", type=int, default=42, help="PRNG seed.")
        parser.add_argument(
            "--username",
            default="demo",
            help="Username to seed (created as demo user if missing).",
        )
        parser.add_argument(
            "--wipe",
            action="store_true",
            help="Delete existing events for this user before seeding.",
        )
        parser.add_argument(
            "--truth-out",
            default="seed_demo_truth.json",
            help="Output path for planted ground-truth sidecar JSON.",
        )

    def handle(self, *args, **options) -> None:
        mode: str = options["mode"]
        days: int = options["days"]
        seed: int = options["seed"]
        username: str = options["username"]
        wipe: bool = options["wipe"]
        truth_out = Path(options["truth_out"])

        if days < 7:
            raise CommandError("--days must be at least 7.")

        User = get_user_model()
        user, _ = User.objects.get_or_create(
            username=username,
            defaults={"is_demo": username == "demo", "timezone": "UTC"},
        )
        ensure_starter_channels(user)

        existing_count = Event.objects.filter(user=user).count()
        if existing_count > 0 and not wipe:
            raise CommandError(
                f"User '{username}' already has {existing_count} events. Pass --wipe to replace."
            )

        rng = random.Random(seed)
        now = timezone.now().astimezone(UTC).replace(minute=0, second=0, microsecond=0)
        start = now - timedelta(days=days)

        # Place 3 incident anchors in the second half of the window (after baseline warmup)
        incident_days = [
            max(30, int(days * 0.45)),
            max(35, int(days * 0.68)),
            max(40, int(days * 0.90)),
        ]
        incidents = [
            (start + timedelta(days=d)).replace(hour=14, minute=0, second=0, microsecond=0)
            for d in incident_days
            if d < days
        ]

        def in_planted_leadup(dt: datetime) -> bool:
            if mode != "planted":
                return False
            return any(timedelta(0) < (inc - dt) <= timedelta(hours=72) for inc in incidents)

        channels = {ch.slug: ch for ch in Channel.objects.filter(user=user)}
        events_to_create: list[dict] = []

        for day_offset in range(days):
            day_dt = start + timedelta(days=day_offset)
            is_weekend = day_dt.weekday() >= 5

            # Sleep (logged at 07:30)
            sleep_dt = day_dt.replace(hour=7, minute=30)
            if sleep_dt < now:
                leadup = in_planted_leadup(sleep_dt)
                sleep_hours = rng.gauss(5.1 if leadup else 7.2, 0.55)
                sleep_hours = max(3.0, min(11.0, round(sleep_hours, 2)))
                events_to_create.append(
                    {
                        "channel": "sleep",
                        "occurred_at": sleep_dt,
                        "value": Decimal(str(sleep_hours)),
                        "ext": f"{mode}:{seed}:sleep:{day_offset}",
                    }
                )

            # Caffeine (morning & afternoon taps)
            base_cups = 4.6 if in_planted_leadup(day_dt.replace(hour=10)) else 2.0
            cups = max(0, min(7, int(round(rng.gauss(base_cups, 0.65)))))
            for c_idx in range(cups):
                cup_dt = day_dt.replace(hour=min(20, 8 + c_idx * 3), minute=rng.randint(0, 45))
                if cup_dt < now:
                    events_to_create.append(
                        {
                            "channel": "caffeine",
                            "occurred_at": cup_dt,
                            "value": Decimal("1"),
                            "ext": f"{mode}:{seed}:caffeine:{day_offset}:{c_idx}",
                        }
                    )

            # Mood (morning & evening)
            for m_idx, hour in enumerate((9, 21)):
                mood_dt = day_dt.replace(hour=hour, minute=rng.randint(0, 30))
                if mood_dt < now:
                    leadup = in_planted_leadup(mood_dt)
                    mood_val = rng.gauss(2.2 if leadup else 3.6, 0.55)
                    mood_val = max(1.0, min(5.0, round(mood_val * 2) / 2))
                    events_to_create.append(
                        {
                            "channel": "mood",
                            "occurred_at": mood_dt,
                            "value": Decimal(str(mood_val)),
                            "ext": f"{mode}:{seed}:mood:{day_offset}:{m_idx}",
                        }
                    )

            # Spend (higher on weekends)
            if rng.random() < (0.85 if is_weekend else 0.55):
                spend_dt = day_dt.replace(hour=rng.randint(12, 20), minute=rng.randint(0, 59))
                if spend_dt < now:
                    mean_spend = 950 if is_weekend else 320
                    amt = max(20, int(round(rng.gauss(mean_spend, mean_spend * 0.35))))
                    events_to_create.append(
                        {
                            "channel": "spend",
                            "occurred_at": spend_dt,
                            "value": Decimal(str(amt)),
                            "ext": f"{mode}:{seed}:spend:{day_offset}",
                        }
                    )

            # Commits (weekdays mostly)
            if rng.random() < (0.25 if is_weekend else 0.75):
                commit_count = rng.randint(1, 4)
                for k in range(commit_count):
                    c_dt = day_dt.replace(hour=rng.randint(10, 22), minute=rng.randint(0, 59))
                    if c_dt < now:
                        events_to_create.append(
                            {
                                "channel": "commits",
                                "occurred_at": c_dt,
                                "value": Decimal("1"),
                                "ext": f"{mode}:{seed}:commits:{day_offset}:{k}",
                            }
                        )

        with transaction.atomic():
            if wipe:
                Event.objects.filter(user=user).delete()
                Marker.objects.filter(user=user).delete()

            created_count = 0
            for item in events_to_create:
                if item["channel"] not in channels:
                    continue
                res = ingest(
                    user,
                    {
                        "channel": item["channel"],
                        "occurred_at": item["occurred_at"].isoformat(),
                        "value": str(item["value"]),
                        "source": Event.Source.DEMO,
                        "external_id": item["ext"],
                    },
                    allow_demo=True,
                )
                if res.created:
                    created_count += 1

            for idx, inc in enumerate(incidents, start=1):
                title = (
                    f"Planted stretch #{idx}" if mode == "planted" else f"Control marker #{idx}"
                )
                Marker.objects.create(
                    user=user,
                    at=inc,
                    title=title,
                    severity=2 if mode == "planted" else 1,
                )

        if mode == "planted":
            truth = {
                "mode": mode,
                "seed": seed,
                "days": days,
                "username": username,
                "incidents": [inc.isoformat() for inc in incidents],
                "planted_drivers": [
                    {"channel": "sleep", "direction": "lower"},
                    {"channel": "caffeine", "direction": "higher"},
                    {"channel": "mood", "direction": "lower"},
                ],
            }
            truth_out.write_text(json.dumps(truth, indent=2), encoding="utf-8")

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {created_count} '{mode}' events over {days} days for '{username}'."
            )
        )
