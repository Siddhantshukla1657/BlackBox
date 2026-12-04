from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.views import View

from apps.accounts.models import ApiToken
from apps.importers.crypto import encrypt_secret
from apps.importers.models import ImportRun, ImportSource
from apps.importers.parsers import (
    import_apple_health_xml,
    import_csv_rows,
    parse_csv_preview,
)
from apps.importers.tasks import enqueue_github_import
from apps.recorder.models import Channel, Event

from .services import delete_account_data, export_user_zip


class SettingsView(LoginRequiredMixin, View):
    """Account settings: timezone, channels, API tokens, importers, export, delete."""

    template_name = "settings/index.html"

    def get(self, request):
        channels = Channel.objects.filter(user=request.user).order_by("sort_order", "id")
        tokens = ApiToken.objects.filter(user=request.user).order_by("-created_at")
        sources = {
            s.source_type: s
            for s in ImportSource.objects.filter(user=request.user).select_related("channel")
        }
        recent_runs = ImportRun.objects.filter(user=request.user).order_by("-started_at")[:10]
        created_token = request.session.pop("bb_new_token_once", None)

        return render(
            request,
            self.template_name,
            {
                "channels": channels,
                "tokens": tokens,
                "created_token": created_token,
                "github_source": sources.get(ImportSource.SourceType.GITHUB),
                "recent_runs": recent_runs,
                "active_nav": "settings",
            },
        )


class TimezoneUpdateView(LoginRequiredMixin, View):
    def post(self, request):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account is read-only.")
            return redirect("settings:index")
        tz = (request.POST.get("timezone") or "").strip()
        try:
            ZoneInfo(tz)
        except ZoneInfoNotFoundError:
            messages.error(request, f"Unknown IANA timezone: {tz!r}.")
            return redirect("settings:index")
        request.user.timezone = tz
        request.user.save(update_fields=["timezone"])
        messages.success(request, f"Timezone updated to {tz}.")
        return redirect("settings:index")


class ChannelManageView(LoginRequiredMixin, View):
    def post(self, request):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account is read-only.")
            return redirect("settings:index")
        action = request.POST.get("action")

        if action == "create":
            name = (request.POST.get("name") or "").strip()
            kind = request.POST.get("kind") or Channel.Kind.TAP
            unit = (request.POST.get("unit") or "").strip()
            line_style = request.POST.get("line_style") or Channel.LineStyle.STYLUS
            slug = slugify(name)[:60]
            if not name or not slug:
                messages.error(request, "Channel name is required.")
                return redirect("settings:index")
            if Channel.objects.filter(user=request.user, name=name).exists():
                messages.error(request, f"A channel named '{name}' already exists.")
                return redirect("settings:index")
            ch = Channel(
                user=request.user,
                name=name,
                slug=slug,
                kind=kind,
                unit=unit,
                line_style=line_style,
                sort_order=Channel.objects.filter(user=request.user).count() + 1,
            )
            try:
                ch.full_clean()
                ch.save()
                messages.success(request, f"Channel '{name}' added.")
            except ValidationError as exc:
                messages.error(request, exc.messages[0])
            return redirect("settings:index")

        ch = get_object_or_404(Channel, pk=request.POST.get("channel_id"), user=request.user)
        if action == "archive":
            ch.archived_at = None if ch.archived_at else timezone.now()
            ch.save(update_fields=["archived_at"])
            messages.success(
                request, f"{'Restored' if not ch.archived_at else 'Archived'} {ch.name}."
            )
        elif action == "move_up":
            ch.sort_order = max(0, ch.sort_order - 1)
            ch.save(update_fields=["sort_order"])
        elif action == "move_down":
            ch.sort_order = ch.sort_order + 1
            ch.save(update_fields=["sort_order"])
        elif action == "void_imports":
            voided = Event.objects.filter(
                user=request.user,
                channel=ch,
                voided_at__isnull=True,
                source__in=[
                    Event.Source.GITHUB,
                    Event.Source.CSV,
                    Event.Source.APPLE_HEALTH,
                ],
            ).update(voided_at=timezone.now())
            messages.success(request, f"Voided {voided} imported event(s) in {ch.name}.")

        return redirect("settings:index")


class TokenCreateView(LoginRequiredMixin, View):
    def post(self, request):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account cannot create API tokens.")
            return redirect("settings:index")
        name = (request.POST.get("name") or "").strip() or "Phone shortcut"
        _, raw = ApiToken.create_token(request.user, name[:80])
        request.session["bb_new_token_once"] = raw
        messages.success(request, "API token created. Copy it now; it is only shown once.")
        return redirect("settings:index")


class TokenRevokeView(LoginRequiredMixin, View):
    def post(self, request, token_id: int):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account is read-only.")
            return redirect("settings:index")
        token = get_object_or_404(ApiToken, pk=token_id, user=request.user)
        if token.revoked_at is None:
            token.revoked_at = timezone.now()
            token.save(update_fields=["revoked_at"])
            messages.success(request, f"Revoked token '{token.name}'.")
        return redirect("settings:index")


class GitHubImportView(LoginRequiredMixin, View):
    def post(self, request):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account is read-only.")
            return redirect("settings:index")
        repo = (request.POST.get("repo") or "").strip()
        author = (request.POST.get("author") or "").strip()
        raw_token = (request.POST.get("token") or "").strip()
        channel = get_object_or_404(
            Channel, pk=request.POST.get("channel_id"), user=request.user
        )

        src, _ = ImportSource.objects.get_or_create(
            user=request.user,
            source_type=ImportSource.SourceType.GITHUB,
            defaults={"channel": channel},
        )
        src.channel = channel
        src.config = {"repo": repo, "author": author}
        if raw_token:
            src.encrypted_credentials = encrypt_secret(raw_token)
        src.save()

        mode = enqueue_github_import(src.pk)
        messages.success(request, f"GitHub import {mode} for {repo}.")
        return redirect("settings:index")


class CsvImportView(LoginRequiredMixin, View):
    template_name = "settings/csv_map.html"

    def post(self, request):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account is read-only.")
            return redirect("settings:index")

        step = request.POST.get("step", "preview")
        if step == "preview":
            upload = request.FILES.get("csv_file")
            channel = get_object_or_404(
                Channel, pk=request.POST.get("channel_id"), user=request.user
            )
            if not upload:
                messages.error(request, "Choose a CSV file first.")
                return redirect("settings:index")
            text = upload.read().decode("utf-8-sig", errors="replace")
            try:
                headers, sample = parse_csv_preview(text)
            except ValidationError as exc:
                messages.error(request, exc.messages[0])
                return redirect("settings:index")
            request.session["bb_csv_payload"] = text
            request.session["bb_csv_channel_id"] = channel.pk
            return render(
                request,
                self.template_name,
                {
                    "headers": headers,
                    "sample": sample,
                    "channel": channel,
                    "active_nav": "settings",
                },
            )

        # step == "commit"
        text = request.session.pop("bb_csv_payload", None)
        ch_id = request.session.pop("bb_csv_channel_id", None)
        if not text or not ch_id:
            messages.error(request, "CSV session expired; upload the file again.")
            return redirect("settings:index")
        channel = get_object_or_404(Channel, pk=ch_id, user=request.user)
        date_col = request.POST.get("date_col", "")
        amount_col = request.POST.get("amount_col", "")
        note_col = request.POST.get("note_col", "")
        run = ImportRun.objects.create(
            user=request.user,
            source_type=ImportSource.SourceType.CSV,
            status=ImportRun.Status.RUNNING,
        )
        try:
            created, skipped = import_csv_rows(
                request.user,
                channel,
                text,
                date_col=date_col,
                amount_col=amount_col,
                note_col=note_col,
            )
            run.status = ImportRun.Status.SUCCEEDED
            run.events_created = created
            run.events_skipped = skipped
            messages.success(
                request, f"CSV import finished: {created} created, {skipped} skipped."
            )
        except ValidationError as exc:
            run.status = ImportRun.Status.FAILED
            run.error_message = exc.messages[0]
            messages.error(request, exc.messages[0])
        finally:
            run.finished_at = timezone.now()
            run.save()
        return redirect("settings:index")


class AppleHealthImportView(LoginRequiredMixin, View):
    def post(self, request):
        if getattr(request.user, "is_demo", False):
            messages.error(request, "Demo account is read-only.")
            return redirect("settings:index")
        upload = request.FILES.get("health_xml")
        channel = get_object_or_404(
            Channel, pk=request.POST.get("channel_id"), user=request.user
        )
        if not upload:
            messages.error(request, "Choose an Apple Health export.xml file.")
            return redirect("settings:index")
        run = ImportRun.objects.create(
            user=request.user,
            source_type=ImportSource.SourceType.APPLE_HEALTH,
            status=ImportRun.Status.RUNNING,
        )
        try:
            created, skipped = import_apple_health_xml(
                request.user, channel, upload, byte_size=upload.size
            )
            run.status = ImportRun.Status.SUCCEEDED
            run.events_created = created
            run.events_skipped = skipped
            messages.success(
                request, f"Apple Health import: {created} nights added, {skipped} skipped."
            )
        except Exception as exc:
            run.status = ImportRun.Status.FAILED
            run.error_message = str(exc)[:500]
            messages.error(request, f"Import failed: {exc}")
        finally:
            run.finished_at = timezone.now()
            run.save()
        return redirect("settings:index")


class ExportZipView(LoginRequiredMixin, View):
    def get(self, request):
        zip_bytes = export_user_zip(request.user)
        resp = HttpResponse(zip_bytes, content_type="application/zip")
        resp["Content-Disposition"] = (
            f'attachment; filename="blackbox-{request.user.username}.zip"'
        )
        return resp


class DeleteAccountDataView(LoginRequiredMixin, View):
    def post(self, request):
        confirm = request.POST.get("confirm_username", "")
        try:
            delete_account_data(request.user, confirm_username=confirm)
            messages.success(request, "All recorded data has been deleted.")
        except (PermissionDenied, ValidationError) as exc:
            msg = exc.messages[0] if hasattr(exc, "messages") else str(exc)
            messages.error(request, msg)
        return redirect("settings:index")
