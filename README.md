# Bills Online

[![Docker Build](https://github.com/phdwight/billsonline/actions/workflows/docker-build.yml/badge.svg)](https://github.com/phdwight/billsonline/actions/workflows/docker-build.yml)
[![Test Coverage](https://img.shields.io/badge/coverage-91%25-brightgreen)](tests/)
[![Tests](https://img.shields.io/badge/tests-424%20passing-brightgreen)](tests/)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/downloads/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)

**Bills Online** is a Flask web application for splitting monthly household utility bills among housemates or roommates. It handles the common scenario where multiple people share a living space and need to fairly divide costs for electricity, water, internet, and other recurring expenses.

## The Problem It Solves

Splitting bills in a shared household is often complicated:
- Some bills should be split equally (internet, rent)
- Other bills need to be split by usage (electricity based on meter readings)
- Sometimes a person should be excluded from certain bills (e.g., traveling that month)
- When someone is excluded, their share needs to be redistributed to others
- Tracking all this monthly becomes tedious and error-prone

**Bills Online** automates all of this with a simple web interface.

## Key Concepts

### Participants
The people sharing the bills (e.g., Alice, Bob, Charlie). Add them once — in **Settings → People Directory** or on the Manage page — and they're available for all months. When creating a new month you choose which participants to include; only those appear in that month's readings, adjustments, and contributions.

### Monthly Bills
Each month gets its own billing period containing components, meter readings, and per-participant results. The home page shows periods as cards with their grand total and status (Active/Archived), grouped by year.

### Bill Components
Individual line items within a monthly bill. Each component has:
- **Name**: e.g., "Electricity", "Water", "Internet", "Rent" (up to 64 characters, unique within the month)
- **Amount**: The total cost, stored to the centavo
- **Split Method**: How to divide the cost among participants
- **Bill photos** (optional): up to two snapshots of the physical bill, stored compressed

### Split Methods
- **Equal**: Everyone in the month pays the same amount (total ÷ number of participants)
- **Usage**: Split proportionally to each participant's metered kWh. Only people linked to the month count. Until readings are entered nobody is charged for the component.
- **Percentage**: Custom percentages per participant. The editor flags a total other than 100%; the calculation normalizes whatever was entered, so 50/30 is treated as 62.5%/37.5%. With no percentages entered the bill is split equally.
- **Fixed Amount**: Specific peso amounts per participant. They must add up to the bill total; the component editor refuses to save otherwise. If they stop adding up later (the bill total is edited, or someone with a fixed share is unlinked), the shares keep their proportions and are scaled to the bill total, so the component is still charged in full. A fixed-amount component with no shares entered yet is split equally.

### Meter Readings
For usage-based bills like electricity, enter each person's meter readings:
- **Previous Reading**: Where the meter was at the start of the period (pre-filled from last month)
- **Current Reading**: Where the meter is now. Leave it blank for someone you haven't read yet — blanks are skipped, not saved as 0.
- **Usage** = (Current − Previous) ÷ 10 — the meters register tenths of a kWh (calculated live as you type)
- **Base cost** = each person's usage share of the usage-split bill, shown alongside the effective ₱/kWh rate — the raw computation *before* any adjustments

### Adjustments & Redistribution
When someone shouldn't pay (part of) a component — e.g., they were away — a redistribution rule shifts their share to specific participants by percentage or fixed amounts, with optional notes. A percentage rule must total 100%; a fixed-amount rule must total the person's own share of that component. If any rule on the form is invalid, nothing is saved and the existing rules stay as they were. A rule always moves the person's whole share: if the share changes after the rule was saved, a fixed-amount rule keeps its proportions. A share that no rule places is split equally among the people still paying. Archived months show a read-only summary of every rule that was applied, including the derived peso amounts.

---

## Features

### Bill Management
- **Billing period cards**: Home lists months with grand total, participant count, and Active/Archived status, grouped under a heading per year with that year's month count and total. Creating, archiving or deleting a month, and **Back** on a month page, return to that month's year.
- **Year filter**: Pick a year or **All** above the cards. Home opens on the current year; if it has no months yet, on the most recent year that does. The choice is in the address (`/?year=2026`, `/?year=all`), so it can be bookmarked.
- **Archive / Unarchive**: Archived months become read-only but remain fully viewable and exportable
- **PDF Export**: A printable month summary — meter consumption with base costs and ₱/kWh rate, components with custom shares, redistribution rules with derived amounts, the final per-participant computation, and all attached photos in a captioned appendix

### Dynamic Bill Components
- **Custom Components**: Any number of components (Electricity, Water, Internet, Rent, Gas, …)
- **Four split methods** with live sum validation for custom amounts/percentages (✓ when balanced, red when not) and derived peso amounts beside percentage inputs (computed as bill total × percent, so they match what is charged once the percentages total 100)
- **Bill photos**: Attach up to two optional photos per component. Uploads up to 15 MB are accepted, including iPhone HEIC/HEIF. They are EXIF-rotated upright, stripped of metadata, downscaled to 1600 px, and re-encoded as JPEG (a typical phone photo stores at ~100–300 KB). Stored in the database, so backups include them.
- **Positioning**: Manual position control determines column order everywhere

### Meter Readings
- **Grid and Ledger layouts**: A table view or per-participant cards, switchable per preference (persisted locally)
- **Live recalculation**: Usage, base costs, and the ₱/kWh rate update as you type
- **Pre-fill Support**: Previous readings pre-filled from the prior month
- **Meter photo**: One optional photo of the meter per month (add/replace/remove)

### Adjustments & Redistribution
- **Custom Redistribution**: Shift a participant's component share to others by percentage or fixed amounts
- **Redistribution Notes**: Optional description per rule
- **Computed Amounts**: Derived peso values shown next to percentage inputs in real time
- **Archived summary**: Read-only table of applied rules (with derived amounts) on archived months

### Reports
- **Period highlights**: Total billed, total electricity, average ₱/kWh, and the top electricity user for a selectable month range
- **Household Contributions**: Pie chart of each participant's share of the total, with a summary table (total, share %, average, min, max)
- **Electricity Usage & Rate Trend**: Total monthly kWh and the effective cost per kWh on one chart (separate axes)
- **Per-Participant Electricity Consumption**: Monthly kWh per participant as lines or stacked bars, with a month-by-participant breakdown table (totals, shares, averages, cost per kWh)
- **Stable, colorblind-safe colors**: Each participant keeps the same color across charts and ranges
- Charts use Chart.js loaded from the jsDelivr CDN, so the Reports page needs internet access

### Participant Management
- **People Directory** in Settings: add and delete people
- **Manage page**: rename or delete participants
- **Per-Month Selection**: Choose who's included when creating a month; link/unlink participants on existing months
- **Unlinking** someone from a month removes their redistribution rules for that month; their meter reading is kept (and ignored) so re-linking restores it. The last participant of a month can't be unlinked.
- **Deleting** a person removes them from every month, archived ones included, and those months are recalculated without them. Someone who is the only participant of a month can't be deleted until that month has another participant or is deleted.

### Settings & Backup
- **Database Backup**: Download a timestamped, consistent snapshot of the SQLite database (photos included)
- **Database Restore**: Upload a backup. The file is checked first (it must be an intact SQLite database containing the Bills Online tables); a rejected file leaves the live database untouched. An accepted backup replaces the database, and missing tables and columns are added on the spot, so older backups work without a restart. The replaced database is kept next to the live one as `billsonline.db.backup_<timestamp>`; these copies are not removed automatically.
- **Version Display**: Application version shown in the footer

### Installable App (PWA)
- **Install** to a phone home screen or desktop from the browser
- **Offline**: the home page is available from your first visit, along with cached copies of the other pages you've already opened; anything else shows an offline page. Changes always need a connection
- **Update prompt** when a new version has been deployed

### User Interface
- **"Industry" design system**: a steel-blue aesthetic — soft-rounded hairline cards, condensed headings, Lucide icons
- **Responsive**: Works on desktop and mobile (photo upload opens the camera on phones)
- **CSRF Protection**: All forms protected via Flask-WTF
- **Security headers** on every response (no framing, no MIME sniffing, restricted referrer and permissions)

> **No login.** Bills Online has no user accounts. Anyone who can open the site can view and change everything, including downloading or replacing the database. Run it on a trusted network or put it behind something that authenticates (VPN, Cloudflare Access, a reverse proxy with auth).

---

## Quick Start

### Option 1: Run with Docker (Recommended)

```bash
# Pull the published image
docker run -d -p 8000:8000 \
  -e SECRET_KEY="change-me" \
  -e DATABASE_URL="sqlite:////app/instance/billsonline.db" \
  -v billsonline-data:/app/instance \
  --name billsonline \
  ghcr.io/phdwight/billsonline:latest

# Or build locally
git clone https://github.com/phdwight/billsonline.git
cd billsonline
docker build -t billsonline:local .
docker run -d -p 8000:8000 \
  -e SECRET_KEY="change-me" \
  -e DATABASE_URL="sqlite:////app/instance/billsonline.db" \
  -v billsonline-data:/app/instance \
  --name billsonline billsonline:local
```

Open **http://localhost:8000** in your browser. The schema is created automatically on first start; the named volume keeps your data across upgrades.

#### Docker Compose

```bash
docker compose up -d       # Start (pulls ghcr.io/phdwight/billsonline:latest)
docker compose logs -f     # View logs
docker compose pull && docker compose up -d   # Upgrade to the latest image
docker compose down        # Stop
```

Compose publishes the app on **http://localhost:1982**. Set `SECRET_KEY` in your environment (or a `.env` next to the compose file); without it the compose file falls back to a placeholder. Data lives in the `app-data` named volume, or in a directory of your choice if you set `APP_DATA_DIR` to an absolute path.

---

### Option 2: Run Directly with Python

**Prerequisites**: [pyenv](https://github.com/pyenv/pyenv) with the [pyenv-virtualenv](https://github.com/pyenv/pyenv-virtualenv) plugin

Always create the pyenv virtualenv **before** running anything, and always invoke pip
as `python -m pip` so packages install into that environment (never the system Python):

```bash
# Clone the repository
git clone https://github.com/phdwight/billsonline.git
cd billsonline

# Create the pyenv virtualenv (one-time). The committed .python-version file
# names it, so pyenv auto-activates it whenever you cd into the repo.
pyenv install 3.12 --skip-existing
pyenv virtualenv 3.12 billsonline-env

# Verify the right environment is active before installing anything
pyenv version          # should print: billsonline-env
python -m pip --version

# Install dependencies (add requirements-dev.txt to run the test suite)
python -m pip install -r requirements.txt

# Run with the Flask development server (schema auto-creates on first start)
flask --app wsgi run --debug --port 5000
```

Open **http://localhost:5000** in your browser.

> **Note**: `flask run` auto-loads any `.env` it finds in the directory tree. If a parent
> directory has a `.env` with a conflicting `DATABASE_URL`, either remove it or set
> `DATABASE_URL` explicitly.

#### Run with Uvicorn (ASGI — how the Docker image runs)

```bash
# Development with auto-reload
uvicorn asgi:app --host 127.0.0.1 --port 8000 --reload

# Production
uvicorn asgi:app --host 0.0.0.0 --port 8000 --workers 2
```

The ASGI wrapper ([asgi.py](asgi.py)) buffers request bodies and declares them terminated, so form posts work behind proxies that forward chunked bodies without a `Content-Length` (e.g. Cloudflare Tunnel).

---

## Usage Guide

### Getting Started

1. **Add People**: Go to **Settings → People Directory** and add participants
2. **Create a Month**: Click **New month** on the home page, pick the year/month, amounts, and which participants to include
3. **Enter Readings**: Open the month and fill in previous/current meter readings — usage and base costs compute live
4. **Adjust Splits**: In Per-Component Adjustments, set each component's bill total and split method; add custom shares or redistribution rules as needed
5. **Attach Photos** (optional): Add a photo of each physical bill to its component
6. **Review**: The Contributions section shows the final per-participant matrix; export it as a printable PDF

### Redistribution Example

To make Bob cover Alice's Internet share for January:
1. Open the January month
2. Expand **Advanced redistribution** in Per-Component Adjustments
3. Under Internet, set Alice's rule to **Percent** with `Bob: 100`
4. Save — Alice pays ₱0 for Internet, Bob pays her share; the note field records why

### Participant Selection Example

To create a month with only Alice and Bob (excluding Charlie): on the New month form, uncheck Charlie in **Select Participants for this Month** (or use Select All / Deselect All), then submit. Only Alice and Bob appear in that month's calculations. You can also link/unlink participants later from the month's **Month Participants** section.

### Reports

Open **Reports** to pick a From/To month range. The highlights row summarizes the period; the contribution pie shows each person's share of the total; the trend chart plots total kWh against cost per kWh; the per-participant chart (lines or stacked) and its breakdown table show who used what each month.

---

## Tests

The project includes **425 tests** (~91% code coverage of `app/`): 406 backend tests (BDD-style with Gherkin feature files, plus plain pytest) and 19 Playwright browser tests. A separate smoke suite (12 cases) runs against the Docker image.

### Run All Tests

```bash
# Test dependencies (inside the billsonline-env pyenv virtualenv — see Quick Start)
python -m pip install -r requirements-dev.txt

# Backend tests
pytest --ignore=tests/ui --ignore=tests/smoke

# Everything, with coverage
pytest --cov=app --cov-report=term-missing tests/

# UI tests need a Playwright browser once:
playwright install chromium
pytest tests/ui/ -v
```

The test suite never touches your local `billsonline.db`: `tests/conftest.py` points the default database at a temporary file before the app is imported.

```bash
# Docker smoke test (see below)
bash scripts/smoke.sh
```

### Test Layout

Backend BDD suites live in `tests/bdd/` with Gherkin feature files in `tests/features/`:

| Feature File | Scenarios | Description |
|--------------|-----------|-------------|
| `routes.feature` | 47 | Flask route handlers |
| `repositories.feature` | 31 | Data access layer (CRUD operations) |
| `routes_complex.feature` | 22 | Complex multi-step route scenarios |
| `extended_routes.feature` | 22 | Extended route coverage |
| `calculator.feature` | 23 | Bill calculation logic (splitting, redistribution) |
| `adjustment_service.feature` | 19 | Adjustment service business logic |
| `month_service.feature` | 11 | Month service operations |
| `models.feature` | 10 | SQLAlchemy models and relationships |
| `reports.feature` | 9 | Reports data aggregation |
| `forms.feature` | 7 | WTForms validation rules |
| `monthly_bills.feature` | 6 | Bill CRUD operations |
| `bill_components.feature` | 6 | Component splitting methods |
| `adjustments.feature` | 6 | Cost redistribution |
| `participants.feature` | 5 | Participant management |
| `meter_readings.feature` | 5 | Meter reading tracking |
| `version.feature` | 5 | Version utility tests |

Plain pytest suites cover the newer features: bill photo compression/upload/serving (`test_component_images.py`), PDF export content (`test_pdf_export.py`), the archived redistribution summary (`test_archived_redistribution.py`), base usage cost display (`test_usage_base_cost.py`), monthly consumption totals (`test_monthly_consumption.py`), backup-restore schema upgrades (`test_database_restore_schema.py`), security headers and markup guidance (`test_modern_web_guidance.py`), the PWA manifest and service worker (`test_pwa.py`), the home page year filter (`test_home_year_filter.py`), the release version rule (`test_release_version.py`), and data-integrity and input-handling regressions — split math, delete cleanup, restore validation, invalid input (`test_review_hardening.py`).

**Example BDD Scenario:**

```gherkin
Scenario: Add an equally split component
  Given participants "Alice, Bob, Charlie" exist
  And a bill for January 2025 exists
  When I add a component "Water" with amount 300.00 split "equal"
  Then each participant should pay 100.00 for "Water"
```

### Smoke Tests (local deploy + Playwright)

Before shipping runtime or UI changes, deploy locally and smoke-test the real
thing — the same Docker image production runs, driven by Playwright:

```bash
bash scripts/smoke.sh          # build billsonline:local, run it on :8100, smoke it
SMOKE_PORT=8200 bash scripts/smoke.sh   # alternate port
```

The suite visits every top-level page plus a real month-creation flow (CSRF
enabled), fails on any console error, uncaught page error, 5xx response, or
4xx page load, and saves full-page screenshots to `tests/smoke/screenshots/` so
you can visually inspect what actually rendered. The tests are skipped unless
`SMOKE_BASE_URL` is set, so plain `pytest` runs are unaffected; the temporary
container and its throwaway database are removed automatically.

### UI Tests (Playwright)

Located in `tests/ui/` with Gherkin feature files in `tests/ui/features/`:

| Feature File | Scenarios | Description |
|--------------|-----------|-------------|
| `ui_participants.feature` | 5 | Participant UI flows |
| `ui_navigation.feature` | 4 | Page navigation |
| `ui_months.feature` | 3 | Monthly bill creation/archiving |
| `ui_components.feature` | 3 | Adding/editing components |
| `ui_meter_readings.feature` | 2 | Meter reading entry |
| `ui_settings.feature` | 2 | Settings page flows |

```bash
pytest tests/ui/ -v                     # headless
pytest tests/ui/ -v --headed            # visible browser
pytest tests/ui/ -v --headed --slowmo=500
PWDEBUG=1 pytest tests/ui/ -v           # Playwright Inspector
pytest tests/ui/ -v --browser=firefox   # chromium (default) / firefox / webkit
```

---

## Environment Variables

Read by the app:

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_URL` | SQLAlchemy database URI | `sqlite:///<cwd>/billsonline.db` (Docker: set to `sqlite:////app/instance/billsonline.db`) |
| `SECRET_KEY` | Flask secret key (sessions + CSRF) | `dev-secret` — **always set your own in production** |
| `SESSION_COOKIE_SECURE` | `1`, `true` or `yes` marks the session cookie HTTPS-only. Turn it on when the site is only reached over HTTPS. | off |

Read by tooling:

| Variable | Used by | Description |
|----------|---------|-------------|
| `APP_DATA_DIR` | `compose.yaml` | Absolute host path to bind-mount as the data directory instead of the `app-data` named volume |
| `SMOKE_PORT` | `scripts/smoke.sh` | Host port for the temporary smoke container (default 8100) |
| `SMOKE_BASE_URL` | `tests/smoke/` | Base URL of the deployed app; the smoke tests are skipped when unset |

Generate a secure secret key:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

---

## Project Structure

```
billsonline/
├── app/
│   ├── __init__.py          # Package exports (create_app, get_version)
│   ├── factory.py           # Application factory, security headers, static URL versioning
│   ├── version.py           # Reads VERSION (CI writes the released version into the image)
│   ├── config.py            # Configuration from environment variables
│   ├── extensions.py        # Flask extensions (db, migrate, csrf)
│   ├── schema.py            # Creates/upgrades the database schema at startup and after restore
│   ├── models.py            # SQLAlchemy models (7)
│   ├── repositories.py      # Data access layer, delete cascades
│   ├── forms.py             # WTForms definitions
│   ├── routes/              # Blueprint routes
│   │   ├── registration.py  # Blueprint registration
│   │   ├── _parsing.py      # Shared number/page parsing helpers
│   │   ├── home.py          # Billing-period cards (home)
│   │   ├── admin.py         # Management page
│   │   ├── months.py        # Month CRUD, readings, membership, meter photo, PDF export
│   │   ├── participants.py  # Participant management
│   │   ├── components.py    # Components + bill photos
│   │   ├── adjustments.py   # Redistribution rules
│   │   ├── reports.py       # Reports page + data API
│   │   ├── settings.py      # People directory, backup/restore
│   │   └── pwa.py           # Web app manifest, service worker, offline page
│   ├── services/            # Business logic
│   │   ├── bill_calculator.py   # Core calculation engine
│   │   ├── month_service.py     # Month orchestration
│   │   ├── adjustment_service.py# Redistribution rule validation and saving
│   │   ├── image_service.py     # Bill photo compression (Pillow)
│   │   └── pdf_service.py       # Printable month summary (reportlab)
│   ├── templates/           # Jinja2 templates (and the service worker script)
│   └── static/              # style.css, js/, icons/, bundled fonts, favicons
├── tests/
│   ├── bdd/                 # Backend tests (406)
│   ├── features/            # Gherkin feature files (16)
│   ├── ui/                  # Playwright UI tests (19)
│   └── smoke/               # Playwright smoke tests against the Docker image (5 tests, 12 cases)
├── scripts/smoke.sh         # Build, deploy locally and smoke-test the image
├── scripts/next_version.sh  # Version CI gives the next release
├── migrations/              # Historical Alembic revisions (not run by the app)
├── docs/screenshots/        # Place for README screenshots
├── .harness/, CLAUDE.md, AGENTS.md  # Agent workflow (phased harness) and its state
├── handoff.md               # Maintainer guide: behavior and invariants
├── main.py / asgi.py        # ASGI entrypoints (uvicorn)
├── wsgi.py                  # WSGI entrypoint (development)
├── Dockerfile               # Container build
├── compose.yaml             # Docker Compose config
├── requirements.txt         # Runtime dependencies
├── requirements-dev.txt     # Runtime + test dependencies
├── pytest.ini               # Test configuration and markers
└── VERSION                  # Base version for local runs; releases take theirs from the git tag
```

For a maintainer-level description of behavior and invariants, see [handoff.md](handoff.md).

### Architecture

This project follows **SOLID principles** with clean separation:

- **Models** (`models.py`): Data structures and relationships only
- **Repositories** (`repositories.py`): Database access, no business logic
- **Services** (`services/`): Business logic with dependency injection
- **Routes** (`routes/`): HTTP handling, delegates to services
- **Factory** (`factory.py`): Application composition root

---

## Deployment Notes

- The image runs `uvicorn main:app` on port 8000 as a non-root user, with a health check on `/`.
- The database schema needs no migration step. On every start, and after every restore, the app creates missing tables, adds missing columns and removes rows left behind by deleted months, people or components. Upgrading is `docker compose pull && docker compose up -d`.
- Merges to `main` trigger CI, which runs the full test suite and publishes a multi-arch image to `ghcr.io/phdwight/billsonline` (`latest`, version, branch and SHA tags).
- There is no login (see the note under User Interface). Do not expose the app directly to the internet.
- Set `SESSION_COOKIE_SECURE=1` when serving over HTTPS only.
- Each restore leaves a `billsonline.db.backup_<timestamp>` file in the data directory; delete old ones when you no longer need them.
- PDF exports send `Cache-Control: no-store`. If you front the app with a CDN that caches by file extension (Cloudflare does for `.pdf`), this keeps exports fresh; purge any copies cached before this header existed.
- The browser loads Chart.js from jsDelivr and fonts from Google Fonts. Without internet access the Reports charts do not render and text falls back to system fonts.

## Troubleshooting

**Port already in use:**

```bash
flask --app wsgi run --debug --port 5001
# or
uvicorn asgi:app --port 8001
```

**App starts against the wrong database:** `flask run` picks up `.env` files from parent directories — set `DATABASE_URL` explicitly.

**CSRF 400 error on form submit:**
- Ensure the page was loaded in the same browser session
- If behind a proxy, run via `asgi.py` (uvicorn) or a server that handles chunked request bodies

**Docker container won't start:**

```bash
docker logs billsonline  # Check logs
docker rm billsonline    # Remove and recreate
```

---

## CI/CD

GitHub Actions ([docker-build.yml](.github/workflows/docker-build.yml)):
- On PRs to `main`: runs all tests including the Playwright UI suite (minimum 80% coverage required) and builds the image without pushing
- On merge to `main`: works out the next version, tags the merged commit (`vX.Y.Z`), then builds and pushes multi-arch images (`linux/amd64`, `linux/arm64`) to GitHub Container Registry (`ghcr.io/phdwight/billsonline`) with that version written into the image — so the UI footer, git tag, and image version tag always match
- Tags images with `latest`, the version, branch name, and git SHA

### Versions

CI never commits to `main`. The released version lives in the git tag and in the image:

- Each merge to `main` releases the latest `v*` tag's version with the patch number increased by one ([scripts/next_version.sh](scripts/next_version.sh)). Re-running the workflow for a commit that is already tagged rebuilds that same version.
- To start a new minor or major line, raise the `VERSION` file in a PR (for example to `2.1.0`). When `VERSION` is higher than every tag, it is used as is.
- Otherwise leave `VERSION` alone. In the repository it is only the base for local development, so a local run can show an older number than the published image.

### Branch protection

`main` is protected: changes reach it only through a pull request, for administrators too. The `test` check must pass and the branch must be up to date with `main` before merging. Force pushes and branch deletion are blocked. Release tags are not affected, which is why the release workflow tags instead of committing.

## Contributing

1. Branch from `develop`, make your changes, and keep the test suite green (`pytest --ignore=tests/ui --ignore=tests/smoke` for a quick pass)
2. For anything touching runtime behavior, verify against the Docker image with `bash scripts/smoke.sh` — it matches how production runs
3. Open a PR from `develop` to `main`; CI must pass before merge. `main` accepts changes only through pull requests.

## License

Licensed under the [Apache License, Version 2.0](LICENSE).
