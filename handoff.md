# Handoff — Bills Online

A guide for future agents and humans to ramp up on this codebase in one read.
Every statement here describes what the code does today; when you change
behavior, change this file in the same commit. User-facing documentation is in
[README.md](README.md).

## 1. What this app is

Bills Online is a small Flask application for splitting monthly household
utility bills among housemates. A user keeps a directory of participants,
creates one `MonthlyBill` per calendar month, attaches `BillComponent`s
(Electricity, Water, Rent, ...), enters meter readings for usage-based
components, and optionally adds redistribution rules that move one person's
share of a component to others. The app shows a per-person contribution table,
exports it as a PDF, and charts multi-month reports.

Traits worth knowing before you touch anything:

- **Server-rendered monolith.** Jinja2 templates plus vanilla JS. No SPA, no
  build step, no bundler.
- **No authentication.** Anyone who can reach the app can read and change
  everything, including downloading and replacing the whole database. It is
  meant for a trusted network or behind an authenticating proxy.
- **SQLite only in practice.** Backup and restore work on the raw `.db` file.
- **The app manages its own schema.** `app/schema.py:ensure_schema()` runs at
  startup and after every restore. The Alembic revisions under `migrations/`
  are historical; nothing runs them (see section 4).
- **Money is Philippine pesos**, formatted with a literal `₱`. There is no
  locale layer.
- **Meters register tenths of a kWh.** Usage is `(current - previous) / 10`
  (`MeterReading.METER_DIVISOR`).

## 2. Architecture

### Stack

| Concern | Choice | Where |
| --- | --- | --- |
| Language | Python 3.12 | `Dockerfile`, CI workflow |
| Web | Flask 3.1 (app factory), Flask-WTF for CSRF | `app/factory.py`, `app/extensions.py` |
| Server | uvicorn serving `main:app`, an ASGI wrapper around the WSGI app | `asgi.py`, `main.py`, `Dockerfile` |
| Data | SQLite through Flask-SQLAlchemy / SQLAlchemy 2.0 | `app/models.py`, `app/repositories.py` |
| Calculation result type | pydantic (`DynamicContribution` only; not used for request validation) | `app/services/bill_calculator.py` |
| Images | Pillow + pillow-heif | `app/services/image_service.py` |
| PDF | reportlab with bundled DejaVu fonts | `app/services/pdf_service.py` |
| Charts | Chart.js 4.4.1 from the jsDelivr CDN with SRI (reports page only) | `app/templates/reports.html` |
| Fonts | Google Fonts via `<link>`; DejaVu bundled for PDFs | `app/templates/base.html`, `app/static/fonts/` |
| Tests | pytest, pytest-bdd, pytest-cov, Playwright, pypdf | `requirements-dev.txt`, `pytest.ini` |

Exact pins are in `requirements.txt` (runtime) and `requirements-dev.txt`
(adds the test tools).

### Layout

```
app/
  factory.py        create_app(): extensions, ensure_schema(), blueprints,
                    static URL versioning, security headers
  config.py         Config (reads SECRET_KEY, DATABASE_URL, SESSION_COOKIE_SECURE)
  schema.py         ensure_schema(): create tables, add missing columns,
                    migrate legacy photos, purge orphan rows
  models.py         7 models (see below)
  repositories.py   all database access; delete cascades live here
  forms.py          MonthForm (the only WTForm)
  version.py        get_version() reads ./VERSION (the released version in
                    published images, the base version in the repository)
  routes/           one blueprint per area + _parsing.py helpers
  services/         bill_calculator, month_service, adjustment_service,
                    image_service, pdf_service
  templates/        base, index, month_detail, new_month, edit_month, archived,
                    admin, participants, reports, settings, offline, sw.js
  static/           style.css, js/, icons/, fonts/, favicons
tests/
  bdd/              backend tests (pytest-bdd step files and plain pytest)
  features/         16 Gherkin files for the backend
  ui/               Playwright tests against an in-process server (port 5099)
  smoke/            Playwright tests against the deployed Docker image
migrations/         historical Alembic revisions (not run by the app)
scripts/smoke.sh    build billsonline:local, run it, smoke it
scripts/next_version.sh   version CI gives the next release
asgi.py, main.py    ASGI entrypoints      wsgi.py   WSGI entrypoint (dev)
Dockerfile, compose.yaml, VERSION, pytest.ini, requirements*.txt
```

### Models

| Model | Table | Notes |
| --- | --- | --- |
| `Participant` | `participants` | unique `name` |
| `MonthlyBill` | `monthly_bills` | unique `(year, month)`, `archived`; legacy `electricity_amount` / `water_amount` / `internet_amount` columns |
| `MeterReading` | `meter_readings` | `reading_current`, nullable `reading_previous`; `usage()` |
| `MonthParticipant` | `month_participants` | who is in a month; unique `(month_id, participant_id)` |
| `BillComponent` | `bill_components` | `amount`, `split_method`, JSON `distribution`, `position`; unique `(month_id, name)` |
| `ComponentAdjustment` | `component_adjustments` | `zero`, JSON `redis_rule`, `notes`; unique `(month_id, component_id, participant_id)` |
| `Photo` | `photos` | JPEG blob; `kind='component'` (`ref_id` = component id, max 2) or `kind='reading'` (`ref_id` 0, max 1) |

### Routes

All state changes are POST; there is no PUT/DELETE.

| Blueprint | Routes |
| --- | --- |
| `home` | `GET /` — month cards grouped by year, archived included, 12 per page. `?year=<yyyy>` or `?year=all`; default is the current year, or the latest year with months when the current one has none (`_select_year`). Year headings show the whole year's count and total. Creating, archiving or deleting a month redirects to `/?year=<that year>`, and the month page's Back link points there too (plain `/` when that is the default year, so the cached home page still serves it offline; `home_year_param`) |
| `admin` | `GET /admin` — management page (active months 10 per page, participants, new-month form) |
| `months` | `GET /months/` (redirects to `/admin`), `POST /months/`, `GET /months/new`, `GET /months/archived`, `GET|POST /months/<id>`, `GET /months/<id>/edit`, `POST /months/<id>/delete`, `/archive`, `/unarchive`, `POST /months/<id>/readings`, `POST /months/<id>/participants`, `POST /months/<id>/participants/<pid>/delete`, `GET|POST /months/<id>/reading-photo`, `POST /months/<id>/reading-photo/delete`, `GET /months/<id>/export.pdf` |
| `components` | `POST /months/<id>/components/`, `POST .../<cid>`, `POST .../<cid>/delete`, `POST .../convert-legacy`, `POST .../<cid>/photos`, `GET .../<cid>/photos/<photo_id>`, `POST .../<cid>/photos/<photo_id>/delete` |
| `adjustments` | `POST /months/<id>/adjustments/` |
| `participants` | `GET|POST /participants/`, `POST /participants/<pid>`, `POST /participants/<pid>/delete` |
| `reports` | `GET /reports/`, `GET /reports/data` (JSON) |
| `settings` | `GET /settings/`, `GET /settings/database` (download), `POST /settings/database` (restore) |
| `pwa` | `GET /manifest.webmanifest`, `GET /sw.js`, `GET /offline` |

### Request flow

`route` → (`service`) → `repository` → SQLAlchemy. Routes parse and validate
input, flash a message and redirect (POST-redirect-GET everywhere). The month
page, the PDF and the reports all get their numbers from the same calculator.

## 3. Behavior you must preserve

### Split math (`app/services/bill_calculator.py`)

`compute_base_map()` is the single definition of each split method. The
calculator, the month view (`dynamic_base_maps`) and redistribution validation
all call it, so the three can never disagree.

- **usage** — proportional to each member's kWh. Only members of the month
  count, so a leftover reading from an unlinked person cannot dilute the
  split. With no usage recorded, nobody is charged for the component.
- **equal** — amount / number of members. Also the fallback for an unknown
  method.
- **percentage** — `distribution` holds percents, normalized to their sum.
  With no percents the bill is split equally.
- **amount** — `distribution` holds fixed pesos. The component editor
  rejects shares that do not add up to the bill total. Shares that go stale
  afterwards (bill total edited, a member with a share unlinked) are scaled
  to the bill total; with no shares at all the bill is split equally.

Then, per component: anyone with a redistribution rule (or the `zero` flag)
is set to 0. A rule hands the person's whole base share to its targets in
proportion to the target values, for both `percent` and `amount` mode, so an
`amount` rule saved against an older share keeps its proportions. Targets
that are not members of the month are ignored, and so are rule rows that
belong to a non-member. A share nobody placed (no
rule, or no valid target) is split equally among members still paying; if
nobody is left it stays with its owner. Finally amounts are rounded to
centavos and any rounding difference is handed out one centavo at a time,
largest share first.

Invariant: with at least one member, the per-person amounts of a component
add up to the component amount. The one exception is a usage split with no
recorded usage, which charges nobody.

### Redistribution rules (`app/services/adjustment_service.py`)

- A `percent` rule must total 100 (±0.01). An `amount` rule must total the
  person's base share for that component (±0.01), for any split method.
- The whole form is validated before anything is written. One invalid rule
  rejects the save and leaves existing rules untouched.
- Notes are trimmed to 255 characters.

### Membership and deletes (`app/repositories.py`)

SQLite does not enforce the declared foreign keys and reuses the highest
row id, so a row left pointing at a deleted id would attach itself to the next
month, person or component created. Deletes therefore clean up explicitly:

- Deleting a **month** removes its components, readings, photos, membership
  rows and adjustments.
- Deleting a **component** removes its adjustments and photos.
- Deleting a **participant** removes their readings, memberships and
  adjustments everywhere, and drops them from every redistribution target and
  custom share. This rewrites archived months too. The route refuses while
  the person is the only member of any month.
- **Unlinking** a participant from a month removes their rules for that month
  and drops them from other people's targets there. Their reading and custom
  shares are kept (the component editor carries non-members' shares through
  a save), so re-linking restores them. The last member cannot be
  unlinked: a month with no membership rows means "everyone" (months from
  before membership tracking), and `get_month_detail_data()` backfills such a
  month with all participants on first view. For an archived month it shows
  everyone without writing.
- `purge_orphan_rows()` (run by `ensure_schema()`) removes leftovers written
  by versions that did not clean up, including ids of deleted people inside
  rule targets and custom shares, and rules of people no longer linked to a
  month.

### Archived months

Every mutation of an archived month's contents is refused with "This month is
archived. Unarchive to make changes." Deleting, archiving and unarchiving the
month itself remain allowed. Component routes also check that the component
belongs to the month in the URL.

### Input handling

- `app/routes/_parsing.py`: `parse_amount()` accepts only finite,
  non-negative numbers; `parse_money()` also rounds to centavos (all bill
  amounts and custom shares); `parse_id()` accepts ASCII digits within SQLite's
  integer range; `parse_position()` clamps to ±1,000,000; `parse_page()`
  never raises and caps at 100,000.
- Ids in URLs beyond 64 bits return 404 (`OverflowError` handler in
  `factory.py`).
- Meter readings: a blank "current" leaves that person untouched (it is not
  stored as 0); any invalid value rejects the whole form; ids that are not
  members of the month are ignored.
- `MonthForm` amounts must be finite and at most 10^12.
- Participant names are limited to 80 characters and component names to 64
  (checked in the routes; SQLite does not enforce column lengths). A custom
  share that is not a number rejects the component save.

### Photos (`app/services/image_service.py`)

Uploads up to 15 MB; JPEG, PNG, HEIC/HEIF and anything else Pillow reads.
EXIF-rotated upright, metadata dropped, longest side reduced to 1600 px,
transparency flattened onto white, re-encoded as progressive JPEG quality 72,
stored in the `photos` table. Served with `Cache-Control: private,
max-age=3600`; the meter photo URL carries `?v=<photo id>` so a replaced photo
is not served from cache.

### PDF (`app/services/pdf_service.py`)

Built from `MonthService.get_month_detail_data()`, so it shows the same
numbers as the month page. User text placed in reportlab `Paragraph`s is
XML-escaped (`_esc`); do the same for any new user text. The response sends
`Cache-Control: no-store` because Cloudflare caches `.pdf` by extension.

### Backup and restore (`app/routes/settings.py`)

- Download sends a snapshot taken with SQLite's backup API, so it is
  consistent even during a write. The path comes from the engine
  (`_sqlite_path()`), not from parsing the URI; in-memory databases have
  nothing to download or restore.
- Restore stages the upload next to the database and validates it (SQLite
  header, `PRAGMA quick_check`, presence of `participants`, `monthly_bills`
  and `meter_readings`). A rejected file never touches the live database.
- An accepted file replaces the database after the current one is copied to
  `<db>.backup_<timestamp>` beside it. These copies are never cleaned up.
- `ensure_schema()` then upgrades the restored file in place; no restart.

### Legacy columns

`MonthlyBill` still has `electricity_amount`, `water_amount` and
`internet_amount`. The new-month form posts them and `months.create` turns
each non-zero one into a component named Electricity / Water / Internet. The
edit page (`/months/<id>/edit`) writes its three amounts to both the columns
and the same-named components, and is prefilled from those components. The
home page falls back to the columns only for months with no components;
`convert-legacy` turns such a month's columns into components.

### Security posture (`app/factory.py`, `app/config.py`)

- CSRF on every POST form (Flask-WTF).
- Response headers: `X-Content-Type-Options: nosniff`, `Referrer-Policy:
  strict-origin-when-cross-origin`, `X-Frame-Options: DENY`,
  `Content-Security-Policy: frame-ancestors 'none'; object-src 'none';
  base-uri 'none'`, `Cross-Origin-Resource-Policy: same-origin`,
  `Permissions-Policy` denying camera/geolocation/microphone, and
  `Cross-Origin-Opener-Policy` on HTTPS or localhost.
- HTML responses that carry flash messages are `Cache-Control: no-store`.
- Session cookie: HttpOnly, SameSite=Lax, Secure only when
  `SESSION_COOKIE_SECURE` is `1`/`true`/`yes`.
- Text shown in `confirm()` dialogs goes through a `data-confirm` attribute,
  never into inline JavaScript.

### PWA (`app/routes/pwa.py`, `app/templates/sw.js`, `app/static/js/pwa.js`)

Installable; manifest at `/manifest.webmanifest`. The service worker's cache
names include the app version. It precaches the offline page and local static
assets, serves `/static/` stale-while-revalidate and pages network-first with
the cached copy or `/offline` as fallback, ignores non-GET requests, and never
caches `no-store` responses. Pages are cached as they are visited, but the
first visit loads before the worker controls the page, so the worker also
fetches the home page (`/`, the manifest's `start_url`) once at install into
the runtime cache; later visits refresh that copy. That is the default-year
view; a `?year=` view is cached once it has been visited. This fetch is best effort
and separate from the `addAll()` precache on purpose: a failure must not fail
the install, and a `no-store` (flash-bearing) response must not be stored.
Static URLs carry `?v=<version>` (added in `factory.py`) so a new release
never pairs new HTML with cached old JS/CSS.
A waiting worker is activated only when the user accepts the update prompt.

### ASGI wrapper (`asgi.py`)

Cloudflare Tunnel can forward POST bodies chunked with no `Content-Length`;
Werkzeug would then read an empty body and CSRF would fail. The wrapper marks
the buffered body as terminated and sets `CONTENT_LENGTH`. Keep serving
through `main:app` / `asgi:app`.

## 4. Schema changes

There is no migration step to run. To change the schema:

1. Edit `app/models.py`.
2. A new table is created by `db.create_all()`. A new column is added by
   `add_missing_columns()`: `NOT NULL` is applied only when the column has a
   scalar Python default (which becomes the SQL default); otherwise it is
   added nullable.
3. Anything else (renames, type changes, data moves) needs explicit code in
   `ensure_schema()`, like `migrate_component_images_to_photos()`.
4. Add a test that restores a database lacking the change
   (see `tests/bdd/test_review_hardening.py` and
   `tests/bdd/test_database_restore_schema.py`).

## 5. Working on the code

### Change loop

1. Follow the harness (`CLAUDE.md`, `.harness/`): one checklist component at
   a time, verify, set `in_review`, commit only after approval.
2. Backend tests: `python -m pytest --ignore=tests/ui --ignore=tests/smoke`.
3. Browser tests: `python -m pytest tests/ui` (needs `playwright install chromium` once).
4. Runtime or UI changes: `bash scripts/smoke.sh`, then look at the
   screenshots in `tests/smoke/screenshots/`.
5. Update README.md, this file and `.harness/state.json` when behavior or
   structure changes.

### Layering rules

- Routes: parse input, call a service or repository, flash, redirect. No math.
- Services: business rules. No `request`, no `flash`.
- Repositories (and `schema.py`) are the only places that commit. Every delete must clean up the
  rows that reference the deleted id.
- Split methods: validate against `VALID_SPLIT_METHODS`; compute shares only
  through `compute_base_map()`.
- Numbers from forms: `parse_money()` for pesos, `parse_amount()` for readings.

### Tests

- New backend behavior: plain pytest against the real app with a temporary
  SQLite file (pattern: the `env` fixture in `tests/bdd/test_review_hardening.py`).
  Pass the database URI through a `Config` object given to `create_app()`;
  the engine binds at creation, so `app.config.update()` afterwards has no
  effect on the database. Older fixtures do exactly that; `tests/conftest.py`
  sets `DATABASE_URL` to a temporary file before the app is imported so they
  land on a throwaway database instead of yours.
- Gherkin suites in `tests/features/` with steps in `tests/bdd/` cover the
  older layers; several use the mocks in `tests/bdd/conftest.py`.
- pytest markers are declared in `pytest.ini` (`bdd`, `ui`, `smoke`, `slow`,
  `integration`, and per-area UI markers).
- CI fails below 80% coverage of `app/`.

### Release

PR from `develop` to `main`; `main` is protected and accepts nothing else,
administrators included, and the `test` check must pass on an up-to-date
branch. On merge, CI computes the next version with
`scripts/next_version.sh` (latest `v*` tag, patch + 1), tags the merged commit
and publishes the image with that version written into it through the
`APP_VERSION` build argument. A commit that already carries a release tag
keeps it on a re-run. CI commits nothing to `main`. Leave the
`VERSION` file alone unless you are starting a new minor or major line: a
`VERSION` higher than every tag is released as is. Then
fast-forward `develop` to `origin/main` (see `.harness/phases/iterative_coding.md`).

## 6. Known limitations

- No authentication or per-user permissions.
- Restore backups (`*.backup_<timestamp>`) accumulate beside the database.
- The reports page needs internet access for Chart.js; fonts fall back to
  system fonts offline.
- Uploads are read into memory; there is no global request size limit beyond
  the 15 MB check on photos.
- A usage-split component with no meter readings charges nobody, so the
  per-person totals for that month are lower than the month's grand total
  until readings are entered.
- Deleting a participant rewrites every month they were in, archived ones
  included.
