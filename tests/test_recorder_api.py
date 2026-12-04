import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import ApiToken, User
from apps.recorder.models import Channel, Event
from apps.recorder.services import ensure_starter_channels, ingest


@pytest.mark.django_db
def test_channel_max_12_and_immutable_kind():
    user = User.objects.create_user(username="alice", password="pw")
    for i in range(12):
        ch = Channel(user=user, name=f"Ch {i}", slug=f"ch-{i}", kind=Channel.Kind.TAP)
        ch.full_clean()
        ch.save()

    extra = Channel(user=user, name="Ch 13", slug="ch-13", kind=Channel.Kind.TAP)
    with pytest.raises(ValidationError):
        extra.full_clean()

    first = Channel.objects.get(user=user, slug="ch-0")
    ingest(user, {"channel": "ch-0"})
    first.kind = Channel.Kind.SCALE
    with pytest.raises(ValidationError):
        first.full_clean()


@pytest.mark.django_db
def test_capture_api_idempotency_and_validation(client):
    user = User.objects.create_user(username="alice", password="pw")
    ensure_starter_channels(user)
    _, raw = ApiToken.create_token(user, "iPhone")
    auth_header = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}

    cid = str(uuid.uuid4())
    resp1 = client.post(
        reverse("api-events"),
        data={"channel": "caffeine", "client_uuid": cid},
        content_type="application/json",
        **auth_header,
    )
    assert resp1.status_code == 201
    assert resp1.json()["created"] is True

    # Replay same UUID -> 200 and no duplicate row
    resp2 = client.post(
        reverse("api-events"),
        data={"channel": "caffeine", "client_uuid": cid},
        content_type="application/json",
        **auth_header,
    )
    assert resp2.status_code == 200
    assert resp2.json()["created"] is False
    assert Event.objects.filter(user=user).count() == 1

    # Future timestamp > 5 min -> 422
    future = (timezone.now() + timedelta(minutes=10)).isoformat()
    resp_future = client.post(
        reverse("api-events"),
        data={"channel": "caffeine", "occurred_at": future},
        content_type="application/json",
        **auth_header,
    )
    assert resp_future.status_code == 422

    # Scale out of range -> 400
    resp_bad_mood = client.post(
        reverse("api-events"),
        data={"channel": "mood", "value": 9},
        content_type="application/json",
        **auth_header,
    )
    assert resp_bad_mood.status_code == 400


@pytest.mark.django_db
def test_batch_replay_and_external_id_idempotency(client):
    user = User.objects.create_user(username="alice", password="pw")
    ensure_starter_channels(user)
    client.force_login(user)

    u1, u2 = str(uuid.uuid4()), str(uuid.uuid4())
    resp = client.post(
        reverse("api-events-batch"),
        data={
            "events": [
                {"channel": "caffeine", "client_uuid": u1},
                {"channel": "mood", "value": 4, "client_uuid": u2},
                {"channel": "caffeine", "client_uuid": u1},  # duplicate in same batch
            ]
        },
        content_type="application/json",
    )
    assert resp.status_code == 200
    statuses = [r["status"] for r in resp.json()["results"]]
    assert statuses == [201, 201, 200]
    assert Event.objects.filter(user=user).count() == 2

    # External ID idempotency
    r1 = ingest(user, {"channel": "commits", "source": "github", "external_id": "sha-123"})
    r2 = ingest(user, {"channel": "commits", "source": "github", "external_id": "sha-123"})
    assert r1.created is True
    assert r2.created is False
    assert r1.event.pk == r2.event.pk


@pytest.mark.django_db
def test_demo_user_cannot_write_via_api(client):
    demo = User.objects.create_user(username="demo", password="pw", is_demo=True)
    ensure_starter_channels(demo)
    client.force_login(demo)

    resp = client.post(
        reverse("api-events"),
        data={"channel": "caffeine"},
        content_type="application/json",
    )
    assert resp.status_code == 403


@pytest.mark.django_db
def test_capture_page_and_nojs_fallback(client):
    user = User.objects.create_user(username="alice", password="pw")
    ensure_starter_channels(user)
    client.force_login(user)

    resp = client.get(reverse("recorder:capture"))
    assert resp.status_code == 200
    assert b"Press a key to log it." in resp.content

    post_resp = client.post(reverse("recorder:capture"), data={"channel": "caffeine"})
    assert post_resp.status_code == 302
    assert Event.objects.filter(user=user, channel__slug="caffeine").count() == 1


def test_capture_assets_within_60kb_budget():
    base = Path(__file__).resolve().parent.parent / "static" / "bb"
    total_bytes = sum(
        (base / rel).stat().st_size
        for rel in ("css/tokens.css", "css/base.css", "js/capture.js")
    )
    assert total_bytes < 60 * 1024


@pytest.mark.django_db
def test_pwa_manifest_and_service_worker_served(client):
    sw_resp = client.get(reverse("service-worker"))
    assert sw_resp.status_code == 200
    assert "javascript" in sw_resp.headers["Content-Type"]

    manifest_resp = client.get(reverse("web-manifest"))
    assert manifest_resp.status_code == 200
    assert "manifest+json" in manifest_resp.headers["Content-Type"]
