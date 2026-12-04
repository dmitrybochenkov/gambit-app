# Testing

## Principles

Use focused tests while implementing and run the agreed final tier once. Tests
must use isolated temporary databases and must never target development or
production data.

## Validation Tiers

### Tier A: Read-Only Or Documentation

```bash
rg ...
git status --short
git diff --check
```

For documentation changes, also validate every relative Markdown link.

### Tier B: Presentation Or Navigation

```bash
cd backend
uv run pytest <targeted tests> -q
uv run ruff check .
uv run ruff format . --check
uv run pyright app
git diff --check
```

### Tier C: Service Or Domain

```bash
cd backend
uv run pytest <targeted tests> -q
uv run pytest -q
uv run ruff check .
uv run ruff format . --check
uv run pyright app
uv run python -m compileall app
git diff --check
```

### Tier D: Schema Or Migration

Run Tier C plus:

```bash
cd backend
uv run alembic heads
uv run alembic upgrade head
uv run alembic current
uv run alembic check
```

Use a fresh temporary SQLite database and a separate production-like copy at the
previous revision. Check `PRAGMA foreign_key_check` and
`PRAGMA integrity_check`. For data migrations, assert preserved IDs, values,
relationships, idempotency/fail-closed behavior, and downgrade limitations.
Repository tests build these databases from Alembic revisions and synthetic
records; they must not depend on a local production snapshot or contain real
player data.

### Tier E: Release

Run Tier D, inspect the complete commit range, confirm a clean release tree,
review the backup/rollback plan, and perform the manual smoke checks below.
Production deployment is a separate explicit authorization.

## Important Automated Coverage

- architecture tests protect transport/service/repository dependencies and
  public service boundaries;
- dispatcher tests exercise real aiogram callback/FSM transitions;
- API tests verify auth, error shape, and Telegram/API parity;
- result tests cover partial attendance, close, correction, publication, and
  rewards;
- constructor tests cover fingerprints, immutable variants, planning, and
  variant-only runtime;
- migration tests cover fresh and populated SQLite paths;
- deployment tests use stubs and must never invoke real SSH, sudo, systemd, or
  production commands.

## Manual Smoke Checks

Use disposable local data unless performing an explicitly authorized production
verification.

### Player

- registration request and review outcome;
- weekly schedule and self-registration/cancellation;
- ratings, profile, history, Hall of Fame, and rewards;
- standard emoji fallback when custom emoji is unavailable.

### ADMIN

- registered, existing, and new-player check-in;
- gender completion and optional reward redemption;
- erroneous ACTIVE check-in removal;
- result entry with the selected variant's capabilities;
- partial attendance: only checked-in players require places;
- close preview, confirmation, short success state, and separate publication.

### SUPERADMIN

- calendar navigation, cross-month week, create/edit/delete, approval, and
  publication;
- weekly template and editable autofill draft;
- constructor family creation, first-variant external copy, draft editing, and
  immutable save;
- CLOSED correction preview/apply, including manual bonus input and stale draft;
- season, user/admin, registration-review, and Hall of Fame management.

### Operations

After an authorized deployment verify:

- `gambit.service` is active;
- local and public health endpoints respond;
- production Git SHA and Alembic revision match the release;
- SQLite integrity and foreign keys are clean;
- the recorded backup path and SHA-256 are available;
- recent service logs contain no startup, webhook, or migration errors.
