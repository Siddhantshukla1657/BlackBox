import csv
import hashlib
import io
import json
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from defusedxml.ElementTree import iterparse
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime

from apps.recorder.models import Channel, Event
from apps.recorder.services import ingest

MAX_HEALTH_XML_BYTES = 750 * 1024 * 1024  # 750 MB safety limit

SLEEP_ASLEEP_VALUES = {
    "HKCategoryValueSleepAnalysisAsleep",
    "HKCategoryValueSleepAnalysisAsleepCore",
    "HKCategoryValueSleepAnalysisAsleepDeep",
    "HKCategoryValueSleepAnalysisAsleepREM",
    "HKCategoryValueSleepAnalysisAsleepUnspecified",
}


def _default_github_fetcher(url: str, token: str) -> list[dict]:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "BlackBox-Recorder/1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def import_github_commits(
    user,
    channel: Channel,
    *,
    repo: str,
    token: str = "",
    author: str = "",
    max_pages: int = 2,
    fetcher=None,
) -> tuple[int, int]:
    """Fetch commits for owner/repo and ingest idempotently by commit SHA."""
    if "/" not in repo:
        raise ValidationError("Repository must be in 'owner/repo' format.")
    fetch_fn = fetcher or _default_github_fetcher
    created = 0
    skipped = 0

    for page in range(1, max_pages + 1):
        url = f"https://api.github.com/repos/{repo}/commits?per_page=100&page={page}"
        if author:
            url += f"&author={author}"
        rows = fetch_fn(url, token)
        if not rows:
            break
        for row in rows:
            sha = row.get("sha")
            commit_info = row.get("commit") or {}
            author_info = commit_info.get("author") or {}
            dt_str = author_info.get("date")
            if not sha or not dt_str:
                skipped += 1
                continue
            msg = (commit_info.get("message") or "").splitlines()[0][:120]
            res = ingest(
                user,
                {
                    "channel": channel.slug,
                    "occurred_at": dt_str,
                    "value": "1",
                    "note": msg,
                    "source": Event.Source.GITHUB,
                    "external_id": f"{repo}:{sha}",
                },
            )
            if res.created:
                created += 1
            else:
                skipped += 1
    return created, skipped


def parse_csv_preview(text: str, max_rows: int = 5) -> tuple[list[str], list[list[str]]]:
    """Read CSV header and sample rows without guessing column meanings."""
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        raise ValidationError("CSV file is empty.")
    headers = [h.strip() for h in rows[0]]
    sample = rows[1 : 1 + max_rows]
    return headers, sample


def _parse_csv_datetime(raw: str, date_format: str = "") -> datetime:
    cleaned = raw.strip()
    if date_format:
        dt = datetime.strptime(cleaned, date_format)
        return timezone.make_aware(dt, timezone.get_current_timezone()).astimezone(UTC)

    dt = parse_datetime(cleaned)
    if dt is not None:
        if timezone.is_naive(dt):
            dt = timezone.make_aware(dt, timezone.get_current_timezone())
        return dt.astimezone(UTC)

    d = parse_date(cleaned)
    if d is not None:
        dt = datetime(d.year, d.month, d.day, 12, 0, tzinfo=UTC)
        return dt

    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(cleaned, fmt)
            return timezone.make_aware(dt, timezone.get_current_timezone()).astimezone(UTC)
        except ValueError:
            continue
    raise ValidationError(f"Unrecognized date value: {raw!r}")


def import_csv_rows(
    user,
    channel: Channel,
    text: str,
    *,
    date_col: str,
    amount_col: str,
    note_col: str = "",
    date_format: str = "",
) -> tuple[int, int]:
    """Import explicitly mapped CSV rows idempotently by row fingerprint."""
    reader = csv.DictReader(io.StringIO(text))
    if (
        not reader.fieldnames
        or date_col not in reader.fieldnames
        or amount_col not in reader.fieldnames
    ):
        raise ValidationError("Selected date or amount column does not exist in CSV.")

    created = 0
    skipped = 0
    for idx, row in enumerate(reader):
        raw_date = (row.get(date_col) or "").strip()
        raw_amt = (row.get(amount_col) or "").strip().replace(",", "")
        raw_note = (row.get(note_col) or "").strip() if note_col else ""
        if not raw_date or not raw_amt:
            skipped += 1
            continue

        dt_utc = _parse_csv_datetime(raw_date, date_format=date_format)
        try:
            amt = abs(Decimal(raw_amt))
        except InvalidOperation as exc:
            raise ValidationError(f"Row {idx + 2}: invalid amount {raw_amt!r}") from exc

        fingerprint = hashlib.sha256(
            f"{channel.slug}|{raw_date}|{amt}|{raw_note}|{idx}".encode()
        ).hexdigest()
        res = ingest(
            user,
            {
                "channel": channel.slug,
                "occurred_at": dt_utc.isoformat(),
                "value": str(amt),
                "note": raw_note[:200],
                "source": Event.Source.CSV,
                "external_id": f"csv:{fingerprint[:32]}",
            },
        )
        if res.created:
            created += 1
        else:
            skipped += 1
    return created, skipped


def _parse_apple_health_ts(raw: str) -> datetime:
    # Apple Health format: "2026-11-20 07:15:00 +0530"
    for fmt in ("%Y-%m-%d %H:%M:%S %z", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(raw.strip(), fmt)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            return dt.astimezone(UTC)
        except ValueError:
            continue
    dt = parse_datetime(raw.strip())
    if dt is None:
        raise ValidationError(f"Unrecognized Apple Health timestamp: {raw!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def import_apple_health_xml(
    user,
    channel: Channel,
    stream,
    *,
    byte_size: int | None = None,
) -> tuple[int, int]:
    """Stream-parse Apple Health export.xml using defusedxml and aggregate nightly sleep."""
    if byte_size is not None and byte_size > MAX_HEALTH_XML_BYTES:
        raise ValidationError("Apple Health export exceeds the 750 MB size limit.")

    nightly_seconds: dict[str, float] = defaultdict(float)
    nightly_wakeup: dict[str, datetime] = {}

    for _event, elem in iterparse(stream, events=("end",)):
        if elem.tag == "Record":
            rec_type = elem.attrib.get("type", "")
            val = elem.attrib.get("value", "")
            if rec_type == "HKCategoryTypeIdentifierSleepAnalysis" and val in SLEEP_ASLEEP_VALUES:
                s_raw = elem.attrib.get("startDate")
                e_raw = elem.attrib.get("endDate")
                if s_raw and e_raw:
                    s_dt = _parse_apple_health_ts(s_raw)
                    e_dt = _parse_apple_health_ts(e_raw)
                    dur = (e_dt - s_dt).total_seconds()
                    if 0 < dur <= 18 * 3600:
                        # Group sleep segments ending on the wake-up calendar day
                        # (shift 6h backward so late-night starts after midnight join same night)
                        night_key = (e_dt - timedelta(hours=4)).date().isoformat()
                        nightly_seconds[night_key] += dur
                        prev_end = nightly_wakeup.get(night_key)
                        if prev_end is None or e_dt > prev_end:
                            nightly_wakeup[night_key] = e_dt
            elem.clear()
        elif elem.tag != "HealthData":
            elem.clear()

    created = 0
    skipped = 0
    for night_key in sorted(nightly_seconds.keys()):
        hours = round(nightly_seconds[night_key] / 3600.0, 2)
        if hours <= 0 or hours > 24:
            skipped += 1
            continue
        wake_dt = nightly_wakeup[night_key]
        res = ingest(
            user,
            {
                "channel": channel.slug,
                "occurred_at": wake_dt.isoformat(),
                "value": str(hours),
                "source": Event.Source.APPLE_HEALTH,
                "external_id": f"ah_sleep:{night_key}",
            },
        )
        if res.created:
            created += 1
        else:
            skipped += 1
    return created, skipped
