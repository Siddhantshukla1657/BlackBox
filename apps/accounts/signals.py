from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver

from apps.recorder.services import ensure_starter_channels


@receiver(user_logged_in)
def create_starter_pack_on_login(sender, request, user, **kwargs) -> None:
    """Create starter channels on the user's first login."""
    if not user.is_demo and not user.starter_pack_created:
        ensure_starter_channels(user)
