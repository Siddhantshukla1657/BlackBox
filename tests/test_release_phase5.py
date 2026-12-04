import pytest
from django.core.management import call_command
from django.test import RequestFactory
from django.urls import reverse

from apps.accounts.models import User
from apps.recorder.models import Event
from apps.tape.models import Marker
from config.errors import error_403, error_404, error_500


def _relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast_ratio(c1: str, c2: str) -> float:
    l1 = _relative_luminance(c1)
    l2 = _relative_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_wcag_contrast_ratios_for_palette():
    foil = "#E3E5E3"
    casing = "#C4C8C8"
    docket = "#F5F6F6"
    graphite = "#26292C"
    pencil = "#4D5258"
    orange = "#E8480C"

    # Text pairs must meet WCAG AA 4.5:1
    for bg in (foil, casing, docket):
        assert _contrast_ratio(graphite, bg) >= 4.5
        assert _contrast_ratio(pencil, bg) >= 4.5
    # Orange graphical marks on Foil must meet 3.0:1
    assert _contrast_ratio(orange, foil) >= 3.0


@pytest.mark.django_db
def test_demo_login_allows_investigate_and_blocks_writes(client):
    resp = client.post(reverse("accounts:demo-login"))
    assert resp.status_code == 302
    assert resp.url == reverse("tape:index")

    demo = User.objects.get(username="demo")
    assert demo.is_demo is True
    assert Event.objects.filter(user=demo).count() > 100
    marker = Marker.objects.filter(user=demo).first()
    assert marker is not None

    # Visitor can run Investigate on demo marker
    inv = client.post(reverse("api-marker-investigate", args=[marker.pk]))
    assert inv.status_code == 201

    # Visitor cannot mutate events, markers, or delete demo account data
    assert (
        client.post(
            reverse("api-events"),
            data={"channel": "caffeine"},
            content_type="application/json",
        ).status_code
        == 403
    )
    assert (
        client.post(
            reverse("api-markers"),
            data={"title": "Fake"},
            content_type="application/json",
        ).status_code
        == 403
    )


@pytest.mark.django_db
def test_reset_demo_and_log_system_event_commands():
    call_command("reset_demo")
    demo = User.objects.get(username="demo")
    assert demo.is_demo is True
    assert Event.objects.filter(user=demo).count() > 100

    User.objects.create_superuser(username="owner_ops", password="pw")
    call_command("log_system_event", "Backup drill check")
    assert Event.objects.filter(
        user__username="owner_ops",
        channel__slug="system",
        note="Backup drill check",
    ).exists()


@pytest.mark.django_db
def test_in_voice_error_handlers_and_zero_db_500(django_assert_num_queries):
    rf = RequestFactory()

    r404 = error_404(rf.get("/missing/"))
    assert r404.status_code == 404
    assert b"That page isn't on the tape." in r404.content

    r403 = error_403(rf.get("/forbidden/"))
    assert r403.status_code == 403
    assert b"Access restricted" in r403.content

    r_api_404 = error_404(rf.get("/api/v1/nope/"))
    assert r_api_404.status_code == 404
    assert r_api_404.headers["Content-Type"] == "application/json"

    with django_assert_num_queries(0):
        r500 = error_500(rf.get("/boom/"))
    assert r500.status_code == 500
    assert b"Events waiting on your phone are still safe." in r500.content
