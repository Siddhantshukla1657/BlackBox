from django.db import connection
from django.utils import timezone

from apps.accounts.models import User
from apps.recorder.models import Channel

from .crypto import decrypt_secret
from .models import ImportRun, ImportSource
from .parsers import import_github_commits


def run_github_import_job(source_id: int) -> ImportRun:
    """Execute a configured GitHub ImportSource and record an ImportRun."""
    src = ImportSource.objects.select_related("user", "channel").get(pk=source_id)
    run = ImportRun.objects.create(
        user=src.user,
        import_source=src,
        source_type=src.source_type,
        status=ImportRun.Status.RUNNING,
    )
    try:
        token = decrypt_secret(src.encrypted_credentials)
        repo = (src.config or {}).get("repo", "")
        author = (src.config or {}).get("author", "")
        created, skipped = import_github_commits(
            src.user,
            src.channel,
            repo=repo,
            token=token,
            author=author,
        )
        run.status = ImportRun.Status.SUCCEEDED
        run.events_created = created
        run.events_skipped = skipped
        src.last_status = "succeeded"
    except Exception as exc:
        run.status = ImportRun.Status.FAILED
        run.error_message = str(exc)[:500]
        src.last_status = "failed"
    finally:
        now = timezone.now()
        run.finished_at = now
        run.save()
        src.last_run_at = now
        src.save(update_fields=["last_run_at", "last_status"])
    return run


def enqueue_github_import(source_id: int) -> str:
    """Enqueue via procrastinate on Postgres, or execute synchronously in SQLite/dev."""
    if connection.vendor == "postgresql":
        try:
            from procrastinate.contrib.django import app as proc_app

            @proc_app.task(name="blackbox.run_github_import")
            def _proc_github_task(src_id: int) -> None:
                run_github_import_job(src_id)

            _proc_github_task.defer(src_id=source_id)
            return "queued"
        except Exception:
            pass
    run_github_import_job(source_id)
    return "completed"


def register_procrastinate_tasks() -> None:
    """Ensure procrastinate discovers Black Box tasks when running worker on Postgres."""
    if connection.vendor != "postgresql":
        return
    from procrastinate.contrib.django import app as proc_app

    @proc_app.task(name="blackbox.run_github_import")
    def _proc_github_task(src_id: int) -> None:
        run_github_import_job(src_id)

    @proc_app.task(name="blackbox.run_pattern_check")
    def _proc_pattern_task(user_id: int) -> None:
        from apps.reports.services import run_pattern_analysis

        user = User.objects.get(pk=user_id)
        run_pattern_analysis(user)

    # Keep Channel imported cleanly for worker scope checks
    _ = Channel
