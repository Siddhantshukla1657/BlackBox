import json
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.recorder.models import Event
from apps.recorder.services import ensure_starter_channels, ingest


@pytest.mark.django_db
def test_live_tape_empty_grouping_gaps_and_void(client):
    user = User.objects.create_user(username="alice", password="pw", timezone="UTC")
    ensure_starter_channels(user)
    client.force_login(user)

    empty_resp = client.get(reverse("tape:live_list"))
    assert empty_resp.status_code == 200
    assert b"Tape is blank." in empty_resp.content

    now = timezone.now()
    r1 = ingest(user, {"channel": "caffeine", "occurred_at": now.isoformat()})
    ingest(
        user,
        {"channel": "mood", "value": "3.5", "occurred_at": (now - timedelta(hours=8)).isoformat()},
    )
    r_void = ingest(
        user,
        {
            "channel": "note",
            "note": "secret mistake",
            "occurred_at": (now - timedelta(hours=1)).isoformat(),
        },
    )
    Event.objects.filter(pk=r_void.event.pk).update(voided_at=now)
    # Mark clock skew on r1 by moving occurred_at 20 minutes earlier than received_at
    Event.objects.filter(pk=r1.event.pk).update(occurred_at=now - timedelta(minutes=20))

    resp = client.get(reverse("tape:live_list"))
    assert resp.status_code == 200
    assert b"No signal for 8 h" in resp.content
    assert b"clock skew" in resp.content
    assert b"secret mistake" not in resp.content


@pytest.mark.django_db
def test_seed_demo_planted_and_null_and_wipe(tmp_path):
    truth_file = tmp_path / "truth.json"
    call_command(
        "seed_demo",
        mode="planted",
        days=45,
        seed=7,
        username="demo_planted",
        truth_out=str(truth_file),
    )
    assert truth_file.exists()
    truth = json.loads(truth_file.read_text(encoding="utf-8"))
    assert truth["mode"] == "planted"
    assert len(truth["incidents"]) == 3
    assert len(truth["planted_drivers"]) == 3

    user = User.objects.get(username="demo_planted")
    first_count = Event.objects.filter(user=user).count()
    assert first_count > 100

    # Refuses second run without --wipe
    with pytest.raises(CommandError):
        call_command("seed_demo", mode="null", days=45, seed=7, username="demo_planted")

    # --wipe replaces data cleanly
    call_command("seed_demo", mode="null", days=45, seed=9, username="demo_planted", wipe=True)
    second_count = Event.objects.filter(user=user).count()
    assert second_count > 100
