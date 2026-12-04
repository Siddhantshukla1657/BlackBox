import io
from datetime import UTC, timedelta

import pytest
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import ApiToken, User
from apps.importers.crypto import decrypt_secret, encrypt_secret
from apps.importers.parsers import (
    import_apple_health_xml,
    import_csv_rows,
    import_github_commits,
)
from apps.portability.services import (
    delete_account_data,
    export_user_zip,
    import_user_zip,
)
from apps.recorder.models import Channel, Event
from apps.recorder.services import ensure_starter_channels, ingest


def test_fernet_secret_encryption_roundtrip():
    secret = "ghp_super_secret_read_only_token_123"
    cipher = encrypt_secret(secret)
    assert cipher != secret
    assert secret not in cipher
    assert decrypt_secret(cipher) == secret


@pytest.mark.django_db
def test_importers_idempotency_github_csv_and_apple_health():
    user = User.objects.create_user(username="importer_u", password="pw")
    ensure_starter_channels(user)
    commits_ch = Channel.objects.get(user=user, slug="commits")
    spend_ch = Channel.objects.get(user=user, slug="spend")
    sleep_ch = Channel.objects.get(user=user, slug="sleep")

    # 1. GitHub importer (mock fetcher)
    fake_commits = [
        {
            "sha": "abc111",
            "commit": {"message": "Initial scaffold", "author": {"date": "2026-11-10T10:00:00Z"}},
        },
        {
            "sha": "def222",
            "commit": {"message": "Add tape", "author": {"date": "2026-11-11T11:30:00Z"}},
        },
    ]

    def fake_fetcher(url, token):
        return fake_commits if url.endswith("page=1") else []

    c1, s1 = import_github_commits(
        user, commits_ch, repo="siddhant/blackbox", fetcher=fake_fetcher
    )
    assert (c1, s1) == (2, 0)
    c2, s2 = import_github_commits(
        user, commits_ch, repo="siddhant/blackbox", fetcher=fake_fetcher
    )
    assert (c2, s2) == (0, 2)

    # 2. CSV spend importer
    csv_text = "Date,Amount,Merchant\n2026-11-12,245.50,Coffee\n2026-11-13,1200,Groceries\n"
    cc1, cs1 = import_csv_rows(
        user, spend_ch, csv_text, date_col="Date", amount_col="Amount", note_col="Merchant"
    )
    assert (cc1, cs1) == (2, 0)
    cc2, cs2 = import_csv_rows(
        user, spend_ch, csv_text, date_col="Date", amount_col="Amount", note_col="Merchant"
    )
    assert (cc2, cs2) == (0, 2)

    # 3. Apple Health XML importer
    xml_bytes = b"""<?xml version="1.0" encoding="UTF-8"?>
    <HealthData>
      <Record type="HKCategoryTypeIdentifierSleepAnalysis"
              value="HKCategoryValueSleepAnalysisAsleepCore"
              startDate="2026-11-14 23:30:00 +0000"
              endDate="2026-11-15 06:30:00 +0000" />
      <Record type="HKCategoryTypeIdentifierSleepAnalysis"
              value="HKCategoryValueSleepAnalysisAsleepREM"
              startDate="2026-11-15 06:30:00 +0000"
              endDate="2026-11-15 07:15:00 +0000" />
    </HealthData>"""
    hc1, hs1 = import_apple_health_xml(user, sleep_ch, io.BytesIO(xml_bytes))
    assert (hc1, hs1) == (1, 0)
    hc2, hs2 = import_apple_health_xml(user, sleep_ch, io.BytesIO(xml_bytes))
    assert (hc2, hs2) == (0, 1)
    sleep_ev = Event.objects.get(user=user, channel=sleep_ch)
    assert float(sleep_ev.value) == pytest.approx(7.75, abs=0.01)


@pytest.mark.django_db
def test_settings_tokens_csv_mapping_and_roundtrip_export_delete(client):
    user = User.objects.create_user(username="port_user", password="pw")
    ensure_starter_channels(user)
    now = timezone.now().astimezone(UTC)
    ingest(
        user,
        {"channel": "mood", "value": "4", "occurred_at": (now - timedelta(hours=4)).isoformat()},
    )
    ingest(user, {"channel": "caffeine", "occurred_at": (now - timedelta(hours=2)).isoformat()})

    client.force_login(user)

    # Create token via settings UI (shown once)
    tok_resp = client.post(reverse("settings:token-create"), data={"name": "Laptop"}, follow=True)
    assert tok_resp.status_code == 200
    assert b"bb_" in tok_resp.content
    assert ApiToken.objects.filter(user=user).count() == 1

    # CSV two-step column mapping UI
    spend_ch = Channel.objects.get(user=user, slug="spend")
    csv_file = SimpleUploadedFile(
        "spend.csv",
        b"Day,Cost,Desc\n2026-11-01,150,Tea\n",
        content_type="text/csv",
    )
    map_resp = client.post(
        reverse("settings:import-csv"),
        data={"step": "preview", "channel_id": spend_ch.pk, "csv_file": csv_file},
    )
    assert map_resp.status_code == 200
    assert b"Map CSV columns" in map_resp.content

    commit_resp = client.post(
        reverse("settings:import-csv"),
        data={"step": "commit", "date_col": "Day", "amount_col": "Cost", "note_col": "Desc"},
        follow=True,
    )
    assert commit_resp.status_code == 200
    assert Event.objects.filter(user=user, channel=spend_ch).count() == 1

    # Export -> Wipe -> Import round-trip
    zip_resp = client.get(reverse("settings:export"))
    assert zip_resp.status_code == 200
    assert zip_resp.headers["Content-Type"] == "application/zip"
    zip_bytes = export_user_zip(user)

    orig_rows = [
        (
            str(e.client_uuid),
            e.channel.slug,
            e.occurred_at.isoformat(),
            str(e.value) if e.value is not None else None,
            e.note,
            e.source,
            e.external_id,
            e.voided_at.isoformat() if e.voided_at else None,
        )
        for e in Event.objects.filter(user=user).select_related("channel").order_by("client_uuid")
    ]

    # Wrong username rejected
    with pytest.raises(ValidationError):
        delete_account_data(user, confirm_username="wrong")

    delete_account_data(user, confirm_username="port_user")
    assert Event.objects.filter(user=user).count() == 0
    assert Channel.objects.filter(user=user).count() == 0

    import_user_zip(user, zip_bytes)
    restored_rows = [
        (
            str(e.client_uuid),
            e.channel.slug,
            e.occurred_at.isoformat(),
            str(e.value) if e.value is not None else None,
            e.note,
            e.source,
            e.external_id,
            e.voided_at.isoformat() if e.voided_at else None,
        )
        for e in Event.objects.filter(user=user).select_related("channel").order_by("client_uuid")
    ]
    assert restored_rows == orig_rows


@pytest.mark.django_db
def test_pattern_sheet_page_locked_state(client):
    user = User.objects.create_user(username="pat_user", password="pw")
    ensure_starter_channels(user)
    client.force_login(user)

    resp = client.get(reverse("reports:patterns"))
    assert resp.status_code == 200
    assert b"Needs 5 more incidents" in resp.content
