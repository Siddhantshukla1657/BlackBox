from datetime import UTC, timedelta

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.recorder.models import Channel, Event, EventRevision
from apps.recorder.services import ensure_starter_channels, ingest
from apps.tape.models import Marker


@pytest.mark.django_db
def test_tape_window_downsampling_gaps_and_archived_channels(client):
    user = User.objects.create_user(username="alice", password="pw")
    ensure_starter_channels(user)
    client.force_login(user)

    now = timezone.now().astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    # Create dense events across 90 days on mood and caffeine
    for day in range(0, 90, 2):
        ts = now - timedelta(days=day, hours=3)
        ingest(user, {"channel": "mood", "value": "3.5", "occurred_at": ts.isoformat()})
        ingest(user, {"channel": "caffeine", "occurred_at": ts.isoformat()})

    # Archive a custom channel that has an event in range -> must still appear on tape
    Channel.objects.create(
        user=user,
        name="Old Habit",
        slug="old-habit",
        kind=Channel.Kind.TAP,
        archived_at=now,
    )
    ingest(
        user,
        {"channel": "old-habit", "occurred_at": (now - timedelta(days=5)).isoformat()},
        allow_archived=True,
    )

    resp = client.get(
        reverse("api-tape"),
        {
            "from": (now - timedelta(days=90)).isoformat(),
            "to": now.isoformat(),
            "px": 120,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["has_any_events"] is True
    by_slug = {c["slug"]: c for c in data["channels"]}
    assert "old-habit" in by_slug
    assert by_slug["old-habit"]["archived"] is True
    assert len(by_slug["mood"]["buckets"]) <= 120
    # Sleep has zero events -> full-window gap
    assert len(by_slug["sleep"]["gaps"]) == 1
    assert by_slug["sleep"]["gaps"][0]["hours"] > 2000


@pytest.mark.django_db
def test_marker_crud_and_tape_window_inclusion(client):
    user = User.objects.create_user(username="alice", password="pw")
    other = User.objects.create_user(username="bob", password="pw")
    client.force_login(user)

    now = timezone.now().astimezone(UTC)
    create_resp = client.post(
        reverse("api-markers"),
        data={"title": "Missed submission", "at": now.isoformat(), "severity": 3},
        content_type="application/json",
    )
    assert create_resp.status_code == 201
    marker_id = create_resp.json()["id"]

    # Bad severity rejected
    bad_resp = client.post(
        reverse("api-markers"),
        data={"title": "Bad", "at": now.isoformat(), "severity": 5},
        content_type="application/json",
    )
    assert bad_resp.status_code == 400

    # Tape window returns marker inside range
    tape_resp = client.get(
        reverse("api-tape"),
        {
            "from": (now - timedelta(hours=12)).isoformat(),
            "to": (now + timedelta(hours=1)).isoformat(),
        },
    )
    assert len(tape_resp.json()["markers"]) == 1
    assert tape_resp.json()["markers"][0]["title"] == "Missed submission"

    # Patch title
    patch_resp = client.patch(
        reverse("api-marker-detail", args=[marker_id]),
        data={"title": "Late submission", "severity": 2},
        content_type="application/json",
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["title"] == "Late submission"

    # Other user cannot delete
    client.force_login(other)
    other_del = client.delete(reverse("api-marker-detail", args=[marker_id]))
    assert other_del.status_code == 404

    client.force_login(user)
    del_resp = client.delete(reverse("api-marker-detail", args=[marker_id]))
    assert del_resp.status_code == 204
    assert Marker.objects.filter(pk=marker_id).count() == 0


@pytest.mark.django_db
def test_event_edit_revision_and_void_flow(client):
    user = User.objects.create_user(username="alice", password="pw")
    ensure_starter_channels(user)
    client.force_login(user)

    now = timezone.now().astimezone(UTC)
    res = ingest(user, {"channel": "mood", "value": "2", "occurred_at": now.isoformat()})
    ev_id = res.event.pk

    # No-op edit writes zero revisions
    noop = client.patch(
        reverse("api-event-detail", args=[ev_id]),
        data={"value": "2"},
        content_type="application/json",
    )
    assert noop.status_code == 200
    assert EventRevision.objects.filter(event_id=ev_id).count() == 0

    # Real edit writes revision and updates value
    edit_resp = client.patch(
        reverse("api-event-detail", args=[ev_id]),
        data={"value": "4", "reason": "Entered wrong score"},
        content_type="application/json",
    )
    assert edit_resp.status_code == 200
    assert edit_resp.json()["value"] == "4"
    rev = EventRevision.objects.get(event_id=ev_id)
    assert str(rev.prev_value.normalize()) == "2"
    assert str(rev.new_value.normalize()) == "4"
    assert rev.reason == "Entered wrong score"

    # Void hides from tape window and blocks further edits
    void_resp = client.post(reverse("api-event-void", args=[ev_id]))
    assert void_resp.status_code == 200

    tape_resp = client.get(
        reverse("api-tape"),
        {
            "from": (now - timedelta(hours=6)).isoformat(),
            "to": (now + timedelta(hours=1)).isoformat(),
        },
    )
    mood_ch = next(c for c in tape_resp.json()["channels"] if c["slug"] == "mood")
    assert mood_ch["total_events"] == 0

    blocked_edit = client.patch(
        reverse("api-event-detail", args=[ev_id]),
        data={"value": "3"},
        content_type="application/json",
    )
    assert blocked_edit.status_code == 400


@pytest.mark.django_db
def test_demo_user_cannot_mutate_markers_or_events(client):
    demo = User.objects.create_user(username="demo", password="pw", is_demo=True)
    ensure_starter_channels(demo)
    res = ingest(demo, {"channel": "caffeine"}, allow_demo=True)
    client.force_login(demo)

    m_resp = client.post(
        reverse("api-markers"),
        data={"title": "Demo marker", "at": timezone.now().isoformat()},
        content_type="application/json",
    )
    assert m_resp.status_code == 403

    v_resp = client.post(reverse("api-event-void", args=[res.event.pk]))
    assert v_resp.status_code == 403


@pytest.mark.django_db
def test_tape_page_and_seeded_markers(client, tmp_path):
    truth = tmp_path / "truth.json"
    call_command(
        "seed_demo",
        mode="planted",
        days=45,
        seed=11,
        username="demo_p2",
        truth_out=str(truth),
    )
    user = User.objects.get(username="demo_p2")
    assert Marker.objects.filter(user=user).count() == 3

    client.force_login(user)
    resp = client.get(reverse("tape:index"))
    assert resp.status_code == 200
    assert b"bb-tape-canvas" in resp.content
    assert b"bb-markers-drawer" in resp.content
    assert Event.objects.filter(user=user).count() > 100


@pytest.mark.django_db
def test_markers_page_create_investigate_and_delete(client):
    user = User.objects.create_user(username="marker_pg_u", password="pw")
    ensure_starter_channels(user)
    now = timezone.now().astimezone(UTC)
    for d in range(10):
        ingest(
            user,
            {
                "channel": "sleep",
                "value": "7.0",
                "occurred_at": (now - timedelta(days=d)).isoformat(),
            },
        )

    client.force_login(user)

    # /markers/ redirects cleanly to /tape/markers/
    redir = client.get("/markers/")
    assert redir.status_code == 302
    assert redir.url == reverse("tape:markers")

    # Create marker via Markers page
    create_resp = client.post(
        reverse("tape:markers"),
        data={
            "action": "create",
            "title": "Late night crunch",
            "at": now.strftime("%Y-%m-%dT%H:%M"),
            "severity": "3",
        },
        follow=True,
    )
    assert create_resp.status_code == 200
    assert b"Late night crunch" in create_resp.content
    marker = Marker.objects.get(user=user, title="Late night crunch")

    # Investigate directly from Markers page -> redirects to report
    inv_resp = client.post(
        reverse("tape:markers"),
        data={"action": "investigate", "marker_id": marker.pk},
    )
    assert inv_resp.status_code == 302
    assert inv_resp.url.startswith("/reports/BB-")

    # Delete marker
    del_resp = client.post(
        reverse("tape:markers"),
        data={"action": "delete", "marker_id": marker.pk},
        follow=True,
    )
    assert del_resp.status_code == 200
    assert not Marker.objects.filter(pk=marker.pk).exists()
