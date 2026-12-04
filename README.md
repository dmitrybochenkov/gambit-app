# Gambit

Gambit is the production Telegram application and async Python backend for a
private poker club. It supports the complete tournament workflow: club
registration, calendar planning, player registration and check-in, results,
scoring, rewards, publications, ratings, history, and Hall of Fame management.

## Stack

- Python 3.12, FastAPI, Uvicorn
- aiogram 3 and Telegram webhooks
- SQLAlchemy 2 with SQLite/aiosqlite
- Alembic migrations
- Pydantic Settings
- pytest, Ruff, Pyright, and uv
- systemd and Caddy in production

## Capabilities

Players can browse the schedule, register for tournaments, inspect ratings,
profile statistics, history, rewards, and Hall of Fame entries. ADMIN users can
check players in and enter live results. SUPERADMIN users additionally manage
registrations, users, seasons, the tournament calendar and constructor,
tournament close/correction/publication, and Hall of Fame occurrences.

Tournament families contain immutable variants. A variant owns its economy,
ordered rebuys, KO/BKO capabilities and values, bonus-point capability, prize
coefficients and multipliers, and reward rules. A created tournament is bound
to the selected variant, so later family edits cannot rewrite historical game
rules.

The versioned HTTP API under `/api/v1` exposes player and privileged workflows
through the same application services used by Telegram. Telegram Mini App
requests authenticate with signed `initData`; frontend-supplied identity and
role values are never trusted.

## Architecture

Both transports use the same application boundary:

```text
Telegram handler or HTTP route
    -> application service
    -> repository
    -> SQLAlchemy ORM / SQLite
```

Services own authorization, transactions, and business rules. Repositories use
an existing session and never commit. Transport code works with immutable DTOs,
not ORM instances. Notifications are delivered after commit unless they are an
explicit part of an atomic use-case.

See [Architecture](docs/architecture.md),
[Domain model](docs/domain-model.md), and
[Development contract](docs/development-contract.md).

## Local Development

Clone the repository, create local configuration, and install dependencies:

```bash
git clone <repository-url> gambit-app
cd gambit-app
cp .env.example .env
cd backend
uv sync --extra dev
uv run alembic upgrade head
```

Before running any application or Alembic command, configure the four required
operational values in `.env`: `CLUB_TIMEZONE`,
`TOURNAMENT_DAY_START_HOUR`, `REWARD_REMINDER_RUN_HOUR`, and
`TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS`. The provided template contains the
standard Gambit values; startup fails validation when any of them is missing or
invalid.

For a brand-new database, create the first SUPERADMIN explicitly before starting
the application:

```bash
uv run python -m app.cli.create_initial_superadmin \
  --telegram-id <id> \
  --display-name "<name>"
```

Start the backend:

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8100 --reload
```

The command above exposes the health endpoint at
`http://127.0.0.1:8100/health`. Host and port are process-launch settings, not
application environment variables. The root `.env` is the standard
configuration file; `backend/.env` is also supported. Never commit tokens,
webhook secrets, production database files, or backups.

Alembic creates the scoring configurations, seasons, tournament format and
variant catalog, weekly template, and achievement-type metadata required by a
clean installation. It intentionally does not create users. The initial
SUPERADMIN command is only for an empty user database; it is not an account
recovery or role-promotion mechanism for an existing installation.

## Validation

Run targeted tests while developing. The standard full checkpoint is:

```bash
cd backend
uv run ruff check .
uv run ruff format . --check
uv run pyright app
uv run pytest -q
uv run python -m compileall -q app
uv run alembic check
git diff --check
```

Schema changes additionally require fresh and production-like SQLite migration
tests, `alembic current`, `PRAGMA foreign_key_check`, and
`PRAGMA integrity_check`. See [Testing](docs/testing.md).

## Database

SQLite is the current production store. Schema changes are made only through
Alembic. Migrations must account for populated databases, preserve historical
identities, and fail closed when source data cannot be mapped safely.

Constructor-era compatibility columns and legacy tournament configuration
tables remain during the migration period. Variant-bound runtime operations use
the immutable variant as their rule source. See [Database](docs/database.md).

## Deployment

Production runs on the `gambit-oz` SSH target from `/opt/apps/gambit` as
`gambit.service`, behind Caddy at
`https://gambit-oz.dynv6.net`. The operator entrypoint is:

```bash
scripts/deploy.sh
```

The server-side script performs preflight checks, stops SQLite writers, creates
and verifies a consistent backup, fast-forwards Git, syncs dependencies,
migrates, validates the database, starts the service, and checks health. Read
[Deployment](docs/deployment.md) before any production operation.

## Documentation

- [Architecture](docs/architecture.md) - layers, services, authorization, and transactions
- [Domain model](docs/domain-model.md) - entities and business invariants
- [Database](docs/database.md) - schema, constraints, and migration policy
- [Bot flows](docs/bot-flows.md) - current player, ADMIN, and SUPERADMIN scenarios
- [Testing](docs/testing.md) - automated tiers and manual smoke checks
- [Deployment](docs/deployment.md) - production topology, backup, recovery, and rollback
- [Development contract](docs/development-contract.md) - contributor guardrails
- [Roadmap](docs/roadmap.md) - confirmed remaining work and limitations
