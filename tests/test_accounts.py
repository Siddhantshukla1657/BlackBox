import pytest
from django.core.management import call_command
from django.urls import reverse

from apps.accounts.models import ApiToken, User
from apps.recorder.models import Channel


@pytest.mark.django_db
def test_api_token_hashing_and_revocation(client):
    user = User.objects.create_user(username="alice", password="secret-password-123")
    token, raw = ApiToken.create_token(user, "Shortcut")

    assert token.token_hash != raw
    assert token.prefix == raw[:11]

    authed = ApiToken.authenticate(raw)
    assert authed is not None
    assert authed[0] == user

    # Revoke token -> API returns 401
    from django.utils import timezone

    token.revoked_at = timezone.now()
    token.save(update_fields=["revoked_at"])

    assert ApiToken.authenticate(raw) is None
    resp = client.get(
        reverse("api-channels"),
        HTTP_AUTHORIZATION=f"Bearer {raw}",
    )
    assert resp.status_code == 401


@pytest.mark.django_db
def test_starter_pack_created_on_first_login(client):
    User.objects.create_user(username="bob", password="secret-password-123")
    assert Channel.objects.filter(user__username="bob").count() == 0

    logged_in = client.login(username="bob", password="secret-password-123")
    assert logged_in is True
    assert Channel.objects.filter(user__username="bob").count() == 6


@pytest.mark.django_db
def test_create_owner_command():
    call_command(
        "create_owner",
        username="owner1",
        password="very-strong-password-123",
        timezone="Asia/Kolkata",
    )
    owner = User.objects.get(username="owner1")
    assert owner.is_superuser is True
    assert owner.timezone == "Asia/Kolkata"
    assert owner.channels.count() == 6


@pytest.mark.django_db
def test_strict_csp_header_present(client):
    resp = client.get(reverse("accounts:login"))
    assert resp.status_code == 200
    csp = resp.headers.get("Content-Security-Policy", "")
    assert "script-src 'self'" in csp
    assert "default-src 'self'" in csp
