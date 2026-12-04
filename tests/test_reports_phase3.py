from datetime import UTC, timedelta

import pytest
from django.core.management import call_command
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.recorder.services import edit_event, ensure_starter_channels, ingest
from apps.reports.models import Report
from apps.reports.services import create_report
from apps.tape.models import Marker


@pytest.mark.django_db
def test_investigate_creates_immutable_report_and_detects_later_edits(client, tmp_path):
    truth = tmp_path / "truth.json"
    call_command(
        "seed_demo",
        mode="planted",
        days=90,
        seed=42,
        username="alice_p3",
        truth_out=str(truth),
    )
    user = User.objects.get(username="alice_p3")
    marker = Marker.objects.filter(user=user).order_by("at").first()
    assert marker is not None

    client.force_login(user)
    resp = client.post(reverse("api-marker-investigate", args=[marker.pk]))
    assert resp.status_code == 201
    payload = resp.json()
    code = payload["code"]
    assert code.startswith("BB-")

    report = Report.objects.get(code=code)
    assert report.sufficient_data is True
    assert "<svg" in report.svg_strip
    assert "z_threshold" in report.config_snapshot

    # Planted drivers must show outside_usual
    by_slug = {f.channel_slug: f for f in report.findings.all()}
    assert by_slug["sleep"].verdict == "outside_usual"
    assert by_slug["sleep"].direction == "lower"
    assert by_slug["caffeine"].verdict == "outside_usual"
    assert by_slug["caffeine"].direction == "higher"

    # Detail page renders docket, SVG, and limits section without staleness notice
    detail_resp = client.get(reverse("reports:detail", args=[code]))
    assert detail_resp.status_code == 200
    assert b"What this does not show" in detail_resp.content
    assert (
        b"Events in this window were edited after this report was made."
        not in detail_resp.content
    )

    # Edit an event inside the 72h window -> notice appears, frozen finding unchanged
    ev_in_win = user.events.filter(
        channel__slug="sleep",
        occurred_at__gte=report.window_start,
        occurred_at__lte=report.window_end,
    ).first()
    assert ev_in_win is not None
    orig_val = by_slug["sleep"].window_value
    edit_event(user, ev_in_win, {"value": "9.0", "reason": "Test edit"})

    detail_after = client.get(reverse("reports:detail", args=[code]))
    assert b"Events in this window were edited after this report was made." in detail_after.content
    report.refresh_from_db()
    assert report.findings.get(channel_slug="sleep").window_value == orig_val

    # PDF route returns PDF or falls back cleanly to print dialog
    pdf_resp = client.get(reverse("reports:pdf", args=[code]))
    assert pdf_resp.status_code in (200, 302)


@pytest.mark.django_db
def test_report_under_28_days_and_first_72h_refusal(client):
    user = User.objects.create_user(username="short_user", password="pw")
    ensure_starter_channels(user)
    now = timezone.now().astimezone(UTC)

    # Only 10 days of data
    for d in range(10):
        ingest(
            user,
            {
                "channel": "sleep",
                "value": "7.0",
                "occurred_at": (now - timedelta(days=d)).isoformat(),
            },
        )
    m_early = Marker.objects.create(user=user, at=now - timedelta(days=8), title="Too early")
    m_10d = Marker.objects.create(user=user, at=now, title="Ten days in")

    client.force_login(user)
    early_resp = client.post(reverse("api-marker-investigate", args=[m_early.pk]))
    assert early_resp.status_code == 422

    short_resp = client.post(reverse("api-marker-investigate", args=[m_10d.pk]))
    assert short_resp.status_code == 201
    rep = Report.objects.get(code=short_resp.json()["code"])
    assert rep.sufficient_data is False
    assert all(f.verdict == "insufficient_data" for f in rep.findings.all())


@pytest.mark.django_db
def test_null_seed_end_to_end_false_positive_limit(tmp_path):
    call_command(
        "seed_demo",
        mode="null",
        days=90,
        seed=123,
        username="null_e2e",
        truth_out=str(tmp_path / "unused.json"),
    )
    user = User.objects.get(username="null_e2e")
    total = 0
    flagged = 0
    for marker in Marker.objects.filter(user=user):
        rep = create_report(marker)
        for f in rep.findings.all():
            total += 1
            if f.verdict == "outside_usual":
                flagged += 1
    assert total > 0
    assert (flagged / total) <= 0.05
