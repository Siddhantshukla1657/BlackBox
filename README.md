# Black Box

**Personal flight recorder for timestamped life events, multi-channel timeline playback, and statistically gated retrospective reports.**

Black Box records brief timestamped observations (mood, sleep, spending, caffeine, commits, notes) in seconds—even offline—places every channel on one scrubbable foil tape, and compares the 72 hours preceding an incident against your own baseline without claiming causation or surfacing noise.

---

## Table of Contents

- [Core Capabilities](#core-capabilities)
- [Screenshots](#screenshots)
- [System Architecture](#system-architecture)
- [Statistical Engine and Evidence Gate](#statistical-engine-and-evidence-gate)
- [Visual and Interaction Design](#visual-and-interaction-design)
- [Quickstart](#quickstart)
- [Production Deployment and Backups](#production-deployment-and-backups)
- [API and Management Reference](#api-and-management-reference)
- [Project Structure](#project-structure)
- [Verification](#verification)

---

## Core Capabilities

| Capability | Summary |
|---|---|
| <img src=".github/assets/icons/capture.svg" width="16" height="16" alt="" /> **Sub-3-Second Offline Capture** | Installable PWA with tactile channel keys, 800 ms double-tap guard, IndexedDB offline queue, Service Worker shell caching, and idempotent replay (`POST /api/v1/events/batch/`). |
| <img src=".github/assets/icons/tape.svg" width="16" height="16" alt="" /> **Multi-Channel Foil Tape** | Canvas 2D timeline scrubbing across `6h` to `90d` windows, pixel-bucketed downsampling, timestamp-seeded stylus stroke variation, playhead burnish trail, and hatched missing-data gaps. |
| <img src=".github/assets/icons/gate.svg" width="16" height="16" alt="" /> **Evidence-Gated Investigation** | Isolated pure-Python statistical engine using median/MAD robust z-scores, Benjamini-Hochberg FDR control, minimum sample gates, and strict non-causal phrasing. |
| <img src=".github/assets/icons/report.svg" width="16" height="16" alt="" /> **Immutable Docket Reports** | Frozen report snapshots (`BB-YYYY-NNNN`) with inline 72-hour SVG strips, monochrome print verdicts, A4 `@media print` CSS, WeasyPrint PDF export, and post-edit staleness detection. |
| <img src=".github/assets/icons/schema.svg" width="16" height="16" alt="" /> **Idempotent Inputs and Portability** | GitHub commits, column-mapped CSV spend, and streaming `defusedxml` Apple Health sleep importers, paired with encrypted credentials, full JSON/CSV Zip export, and transactional data wipe. |

---

## Screenshots

### Multi-Channel Tape & Markers Drawer
Scrubbable Canvas 2D strips on `#E3E5E3` Foil with `#C4C8C8` hatched signal gaps, `#E8480C` playhead and marker ticks, live per-channel readout, and slide-out Markers drawer.

![Black Box Tape Scrubber](.github/assets/screenshots/tape.png)

### Docket Investigation Report
Paper-mode report (`#F5F6F6`) with ruled metadata block, inline 72-hour SVG trace, sample counts (`n`), monochrome verdict glyphs (`Outside usual`, `Within usual`, `Insufficient data`), and mandatory limitations block.

![Black Box Docket Report](.github/assets/screenshots/report.png)

### Quick Capture & Incident Markers
Left: phone-friendly capture keypad with tactile 3 px key depth and live daily counters. Right: dedicated `/tape/markers/` management and investigation launcher.

| Quick Capture | Incident Markers |
|---|---|
| ![Quick Capture](.github/assets/screenshots/capture.png) | ![Incident Markers](.github/assets/screenshots/markers.png) |

---

## System Architecture

Black Box runs as a single Django + PostgreSQL application with server-rendered templates, vanilla ES modules (zero JavaScript build step), and a decoupled `analysis/` package containing zero Django imports.

```mermaid
graph TD
    Phone["Phone PWA (capture.js + sw.js + IndexedDB)"] -->|POST events / batch| API["Django REST Framework API"]
    Shortcut["iOS Shortcut / CLI Script"] -->|Bearer Token SHA-256| API
    Browser["Desktop & Mobile Browser (tape.js)"] -->|GET /api/v1/tape/| API
    Browser -->|HTML Pages| Views["Django Views & Templates"]
    API --> Domain["Domain Services (ingest, edit, void, markers)"]
    Views --> Domain
    Domain --> PG[("PostgreSQL")]
    Views -->|enqueue| Queue["Procrastinate Queue (in Postgres)"]
    Worker["Procrastinate Worker"] --> Queue
    Worker --> Analysis["analysis Package (Pure Python + NumPy/SciPy)"]
    Worker --> Importers["Importers (GitHub, CSV, Apple Health)"]
    Importers -->|read-only PAT| GH["GitHub REST API"]
    Analysis --> PG
    Views --> PDF["WeasyPrint PDF / Print Stylesheet"]
```

### Capture-to-Report Pipeline

```mermaid
flowchart LR
    A["Tap / Shortcut / Importer"] --> B["ingest() Funnel"]
    B --> C{"Duplicate client_uuid or external_id?"}
    C -->|Yes| D["Return Existing Event (200)"]
    C -->|No| E["Persist UTC Event (201)"]
    E --> F["Scrub Foil Tape & Flag Marker"]
    F --> G["Press Investigate"]
    G --> H["700 ms Playhead Run-Back (72 h)"]
    H --> I["Pure-Python Evidence Gate"]
    I --> J["Freeze Immutable Report BB-YYYY-NNNN"]
```

### Core Data Model

```mermaid
erDiagram
    USER ||--o{ CHANNEL : defines
    USER ||--o{ EVENT : records
    USER ||--o{ MARKER : flags
    USER ||--o{ API_TOKEN : holds
    USER ||--o{ IMPORT_SOURCE : configures
    USER ||--o{ PATTERN_RUN : caches
    CHANNEL ||--o{ EVENT : carries
    EVENT ||--o{ EVENT_REVISION : audited_by
    MARKER ||--o{ REPORT : investigated_as
    REPORT ||--o{ FINDING : contains
    IMPORT_SOURCE ||--o{ IMPORT_RUN : logs

    EVENT {
        bigint id
        uuid client_uuid
        timestamptz occurred_at
        timestamptz received_at
        decimal value
        string note
        string source
        string external_id
        timestamptz voided_at
    }
    CHANNEL {
        int id
        string slug
        string kind
        string unit
        string line_style
        timestamptz archived_at
    }
    MARKER {
        int id
        timestamptz at
        string title
        int severity
    }
    REPORT {
        int id
        string code
        timestamptz window_start
        timestamptz window_end
        int baseline_days
        jsonb config_snapshot
    }
```

---

## Statistical Engine and Evidence Gate

The `analysis/` package runs independently of Django ORM models and enforces strict uncertainty controls:

1. **Window & Baseline Extraction:** Compares the 72-hour window immediately preceding a marker against rolling 72-hour windows drawn from the prior 28 to 90 days, excluding any baseline window overlapping another incident marker.
2. **Robust Scoring:** Computes deviation scores using the baseline median and normalized Median Absolute Deviation (`1.4826 * MAD`) rather than mean and standard deviation so isolated extreme days do not distort normal ranges.
3. **Hard Evidence Gate:**
   - History shorter than **28 baseline days** yields `insufficient_data` across all channels.
   - Markers placed inside the first **72 hours** of recorded data are rejected (`422`).
   - Channels with fewer than **10 prior entries** or fewer than **20 baseline windows** are never promoted to findings.
   - Surviving checks must pass both `|z| >= 2.5` and **Benjamini-Hochberg FDR** (`alpha = 0.05`) across all channels tested in that report.
4. **Cross-Incident Pattern Sheet:** Permutation testing (`1,000` shuffles) with Benjamini-Hochberg correction remains locked until at least **5 incident markers** and **28 days** of history exist.
5. **Non-Causal Guardrail:** Report prose is rendered from deterministic templates and verified by regex assertions prohibiting causal language (`caused`, `because of`, `led to`, `triggered`, `due to`).

---

## Visual and Interaction Design

Black Box separates data playback from formal documentation using two distinct visual modes built on self-hosted `Archivo` (variable width/weight with tabular figures) and `Literata` typography:

| Token | Hex | Role |
|---|---|---|
| `Foil` | `#E3E5E3` | Capture surface and tape strip background |
| `Casing` | `#C4C8C8` | Chrome, tactile key faces, gap hatching, panel edges |
| `Graphite` | `#26292C` | Primary ink, stylus traces, focus rings, ruled borders |
| `Pencil` | `#4D5258` | Axis labels, timestamps, secondary prose |
| `Recorder Orange` | `#E8480C` | Playhead, incident ticks, offline queued count only |
| `Docket` | `#F5F6F6` | Printable report paper and A4 export surface |

- **Missing Data:** Signal gaps exceeding 6 hours render as diagonal Casing hatching on the tape and `"No data for X h"` in the readout—never flat zero lines.
- **Accessibility:** Double-ring high-contrast focus outlines, `>= 4.5:1` text contrast, monochrome verdict shapes (`■` / `□` / dashed square), parallel `.sr-only` data tables for the canvas, and full `prefers-reduced-motion` support.
- **Keyboard Controls (Tape):** `1`–`6` zoom presets (`6h`–`90d`), `Left`/`Right` scrub playhead, `Shift+Left`/`Shift+Right` jump 24 h, `M` add marker, `I` investigate nearest marker, `?` shortcut sheet.

---

## Quickstart

### One-Command Local Startup

Runs virtual environment setup, database migrations, 90-day planted demo seeding, and the application server:

```powershell
# Windows (PowerShell)
.\run.ps1 -Open
```

```sh
# macOS / Linux / Git Bash
./run.sh
```

Useful flags:
- `-Postgres` / `--postgres`: Start local PostgreSQL via [docker/compose.yml](docker/compose.yml) instead of SQLite.
- `-Reseed` / `--reseed`: Reset and regenerate the 90-day planted demo dataset.
- `-Port 8080` / `--port 8080`: Bind a custom port.

Click **Try the demo** on `/accounts/login/` to inspect 90 days of planted data, scrub the tape, and generate live reports immediately—or create a personal owner account:

```sh
python manage.py create_owner --username siddhant --timezone Asia/Kolkata
```

### Manual Local Setup

```sh
uv venv .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev]"
python manage.py migrate
python manage.py seed_demo --mode planted --days 90 --seed 42
python manage.py runserver
```

---

## Production Deployment and Backups

Production uses four containers defined in [docker/compose.prod.yml](docker/compose.prod.yml): `web` (`gunicorn`), `worker` (`procrastinate`), `db` (`postgres:17-alpine`), and `caddy` (automatic HTTPS + strict headers via [docker/Caddyfile](docker/Caddyfile)). The image in [docker/Dockerfile](docker/Dockerfile) includes native Pango/Cairo libraries for server-side WeasyPrint PDF generation.

- **Security:** Strict Content Security Policy (`script-src 'self'`, zero third-party browser requests), SHA-256 hashed bearer tokens (`ApiToken`), Fernet-encrypted importer secrets, `defusedxml` streaming parsing, and permission-layer read-only enforcement for `is_demo` accounts.
- **Encrypted Backups:** [docker/backup.sh](docker/backup.sh) performs compressed, AES-256 encrypted `pg_dump` snapshots with optional off-host `rclone` sync and logs failures directly onto the owner's `system` channel (`manage.py log_system_event`).

---

## API and Management Reference

| Endpoint / Command | Purpose |
|---|---|
| `POST /api/v1/events/` | Idempotent event capture by `client_uuid` (Bearer token or session; `422` if >5 min future) |
| `POST /api/v1/events/batch/` | Idempotent offline queue replay (up to 200 events per request) |
| `GET /api/v1/channels/` | Active channels with today's local-timezone counts |
| `GET /api/v1/tape/?from=&to=&px=` | Windowed pixel-bucketed channel series, baselines, gaps, and markers |
| `PATCH /api/v1/events/{id}/` & `POST .../void/` | Audited event edit (`EventRevision`) and soft-void |
| `GET, POST /api/v1/markers/` & `POST .../investigate/` | Incident marker CRUD and immutable report generation |
| `GET /reports/{code}/` & `/reports/{code}.pdf` | Docket HTML report and A4 WeasyPrint PDF export |
| `GET /settings/export/` & `POST /settings/delete/` | Full JSON/CSV Zip export and typed-confirmation wipe |
| `manage.py seed_demo --mode planted\|null --days 90` | Generate synthetic planted-driver or pure-noise datasets with truth JSON |
| `manage.py reset_demo` | Reset the demo account and purge stale visitor reports |

---

## Project Structure

```text
Blackbox/
├── analysis/                  # Pure-Python statistical engine (zero Django imports)
│   ├── engine.py              # 72h investigation orchestrator
│   ├── gate.py                # Median/MAD scoring & Benjamini-Hochberg FDR gate
│   ├── narrative.py           # Non-causal sentence templates & regex guard
│   ├── patterns.py            # Cross-incident permutation test runner
│   └── windows.py             # Rolling baseline & bin aggregation
├── apps/
│   ├── accounts/              # Custom User, SHA-256 ApiToken, CSP & TZ middleware, demo login
│   ├── recorder/              # Channel, Event, EventRevision, ingest() funnel, capture API
│   ├── tape/                  # Windowed tape downsampler, Marker CRUD, Markers page
│   ├── reports/               # Report, Finding, PatternRun, inline SVG strip, PDF view
│   ├── importers/             # Fernet crypto, GitHub/CSV/Apple Health parsers, Procrastinate tasks
│   └── portability/           # Settings views, Zip export/import, transactional account wipe
├── config/                    # Split settings (base/local/production), URLs, zero-DB error handlers
├── docker/                    # Dockerfile, Compose definitions, Caddyfile, encrypted backup script
├── static/                    # Self-hosted fonts, CSS tokens/styles, vanilla JS modules, PWA manifest
├── templates/                 # Server-rendered Django templates & static error pages
├── tests/                     # Integration, API, statistical, importer, and portability test suite
├── run.ps1 / run.sh           # One-command full-stack local launchers
└── pyproject.toml
```

---

## Verification

<img src=".github/assets/icons/cli.svg" width="16" height="16" alt="" /> Automated checks verify linting, schema consistency, statistical accuracy (`<= 5%` false positives on null data, `>= 80%` planted driver recall, zero causal wording), importer idempotency, export/wipe/import round-trip parity, and WCAG contrast ratios:

```sh
ruff check .
python manage.py makemigrations --check --dry-run
pytest analysis/tests/ -v
pytest -v
```
