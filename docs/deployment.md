# Deployment

Production project path:

```text
/opt/apps/gambit
```

Production SSH host alias and systemd unit:

```text
gambit-oz
gambit.service
```

Python executable:

```text
/opt/apps/gambit/backend/.venv/bin/python
```

Database:

```text
/opt/apps/gambit/data/gambit.db
```

The service listens on `127.0.0.1:8100`; its local health endpoint is
`http://127.0.0.1:8100/health`.

## Standard Deploy

The deployment invariant is that application code requiring a new schema must
not serve traffic before the required migrations complete successfully. The
manual procedure below uses `preflight -> stop -> backup -> update -> migrate ->
start` as the current
conservative fail-safe implementation of that invariant. It is not a permanent
architectural requirement for every future deployment: automation may preserve
availability with a different ordering when compatibility and migration safety
have been established.

The preferred operator workflow starts from the local Gambit repository and
uses the thin SSH wrapper:

```bash
# from the local Gambit repository
scripts/deploy.sh
```

The wrapper connects through the `gambit-oz` SSH host alias and
runs the authoritative server-side entrypoint. It allocates a PTY only so
remote `sudo` can prompt when required; it does not open a persistent
interactive shell, contain credentials, or duplicate deployment steps. Remote
output and exit status are forwarded to the local terminal.

Direct server-side fallback:

```bash
ssh gambit-oz
cd /opt/apps/gambit
scripts/deploy-production.sh
```

`scripts/deploy-production.sh` remains the authoritative deployment mechanism.
It validates the checkout and production branch, fetches without changing the
checkout, verifies a fast-forward and exactly one target Alembic head, stops
`gambit.service`, rejects another process holding the database open, and creates
a verified SQLite backup. Only after that consistent backup exists does it
fast-forward the checkout, synchronize dependencies, migrate to the target
head, verify the database, start the service, and perform bounded
service/health/revision checks. A non-blocking deployment lock rejects parallel
runs.

The wrapper and entrypoint support non-login SSH execution by adding
`$HOME/.local/bin` to `PATH`, which covers the standard per-user `uv`
installation and lets the wrapper bootstrap an older remote entrypoint. Tracked
or staged checkout changes block deployment. Untracked, non-conflicting runtime
or archive data is left untouched and does not by itself block the fast-forward
update.

Failures before the stop phase leave the running service untouched. Dependency
or migration failures after stop leave it stopped. A `systemctl start` failure
means the service was not successfully started. Health or post-start revision
verification failures occur after a start attempt; the script reports failure
and diagnostics but does not automatically stop or roll back the service. The
script never runs an automatic Alembic downgrade, database restore, git
rollback, hard reset, or clean operation.

Backups are created after the service and other known SQLite writers are stopped,
using SQLite's `.backup` mechanism under
`/opt/apps/gambit/data/backups` and named
`gambit-before-deploy-<UTC timestamp>-<commit>.db`. Existing backups are never
overwritten or pruned automatically. Before any checkout update, the backup must
pass `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, and SHA-256 generation.

### Manual Preflight

The deployment script performs these checks itself. For operator inspection
before running it:

```bash
ssh gambit-oz
cd /opt/apps/gambit
git branch --show-current
git status --short
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
cd backend
uv run alembic current
uv run alembic heads
sudo systemctl is-active gambit.service
curl --fail --silent --show-error --max-time 5 http://127.0.0.1:8100/health
df -h /opt/apps/gambit/data
```

The branch must be `main`, tracked/staged files must be clean, the history must
permit a fast-forward, and the target code must contain exactly one Alembic
head. `git fetch` updates remote references only; it does not change the checked
out application.

### Manual Recovery Reference

For diagnosis, the critical deployment sequence is:

```bash
cd /opt/apps/gambit
git fetch origin main
git merge-base --is-ancestor HEAD origin/main
sudo systemctl stop gambit.service
sudo systemctl is-active --quiet gambit.service && exit 1 || true
sudo fuser data/gambit.db
sqlite3 data/gambit.db ".backup 'data/backups/gambit-manual-backup.db'"
sqlite3 data/backups/gambit-manual-backup.db "PRAGMA integrity_check; PRAGMA foreign_key_check;"
sha256sum data/backups/gambit-manual-backup.db
git merge --ff-only origin/main
cd backend
uv sync
uv run alembic upgrade head
uv run alembic current
sqlite3 ../data/gambit.db "PRAGMA foreign_key_check; PRAGMA integrity_check;"
sudo systemctl start gambit.service
sudo systemctl is-active --quiet gambit.service
curl --fail --silent http://127.0.0.1:8100/health
```

Use a unique timestamped backup name in a real manual procedure. An empty
`fuser` result is expected; any process holding the database open must be
identified and stopped before backup.

If dependency installation, migration, or database verification fails, the
script leaves the service stopped. It does not downgrade Alembic, restore the
database, or rewind Git automatically. A start failure means the service is not
successfully running. A health or post-start revision failure happens after a
start attempt; the script reports diagnostics without automatically stopping or
rolling back the service.

### Backup Restore

Restore is an explicit, supervised incident operation. First identify the last
successful deployment stage and verify the selected backup's recorded SHA-256,
`PRAGMA integrity_check`, and `PRAGMA foreign_key_check`. Keep all writers
stopped. Preserve the failed database under a new incident filename, restore
through SQLite rather than overwriting a live database file, and pair the
restored schema with its recorded source Git commit:

```bash
cd /opt/apps/gambit
sudo systemctl stop gambit.service
sudo systemctl is-active --quiet gambit.service && exit 1 || true
sudo fuser data/gambit.db
sha256sum data/backups/<verified-backup>.db
sqlite3 data/backups/<verified-backup>.db "PRAGMA integrity_check; PRAGMA foreign_key_check;"
mv data/gambit.db data/gambit.failed-$(date -u +%Y%m%d-%H%M%S).db
sqlite3 data/gambit.db ".restore 'data/backups/<verified-backup>.db'"
sqlite3 data/gambit.db "PRAGMA integrity_check; PRAGMA foreign_key_check;"
git switch --detach <recorded-source-git-sha>
```

Review the restored revision with `uv run alembic current` before deciding to
start the service. Do not use `alembic downgrade` as a substitute for restoring
the matching database and application revision. Returning to `main` and
re-attempting deployment is a separate operator decision after the incident is
understood.

When `PUBLIC_BASE_URL` is set, webhook deployment requires
`TELEGRAM_WEBHOOK_SECRET`. Startup fails without it, and webhook updates without
the matching `X-Telegram-Bot-Api-Secret-Token` header are rejected.

Optional Telegram publication destinations can be configured in the environment:

```env
CLUB_TIMEZONE=Europe/Moscow
TOURNAMENT_DAY_START_HOUR=11
REWARD_REMINDER_RUN_HOUR=12
TELEGRAM_CLUB_CHAT_ID=
TELEGRAM_CLUB_CHANNEL_ID=
TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS=86400
```

Empty values mean that the destination is not configured. These settings only
prepare the runtime configuration; schedule/result publication flows send only
to configured destinations.

## WebApp API

The Telegram WebApp player endpoints are:

```text
GET /api/v1/me
GET /api/v1/tournaments/week
GET /api/v1/tournaments/{tournament_id}
GET /api/v1/me/registrations
POST /api/v1/tournaments/{tournament_id}/registration
DELETE /api/v1/tournaments/{tournament_id}/registration
GET /api/v1/ratings
GET /api/v1/ratings/knockouts
GET /api/v1/me/profile
GET /api/v1/me/history
GET /api/v1/me/history/{tournament_id}
GET /api/v1/hall-of-fame
GET /api/v1/me/rewards
```

It requires signed Telegram Mini App initData in one header:

```http
Authorization: tma <raw Telegram WebApp initData>
```

The backend verifies the initData signature with `TELEGRAM_BOT_TOKEN` and
rejects stale auth data older than `TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS`
seconds. The endpoint does not trust Telegram ids, user ids, or roles supplied
in request bodies or query parameters.

Example health-style check for routing only, without real auth:

```bash
curl --fail --silent http://127.0.0.1:8100/api/v1/me
```

Expected result without the Authorization header is a JSON `unauthorized`
error. A real WebApp request must provide fresh Telegram initData from the
Telegram client.

Tournament registration endpoints use the same current club business week and
`registration_open` rules as the Telegram bot. Requests do not include
`user_id`, `telegram_id`, or role; the backend derives the actor only from the
signed Telegram initData.

Read-heavy endpoints return structured semantic data for ratings, profile,
history, Hall of Fame, and current active rewards. Hall of Fame photo file ids
remain Telegram-only storage and are not exposed as WebApp media URLs.

## Fresh DB Bootstrap

After `alembic upgrade head` on a clean database, create the first superadmin
without starting Telegram:

```bash
cd /opt/apps/gambit

/opt/apps/gambit/backend/.venv/bin/python \
  scripts/bootstrap_superadmin.py \
  --db /opt/apps/gambit/data/gambit.db \
  --telegram-id <telegram_id> \
  --display-name "Dima Bochenkov"
```

The command is idempotent for the same Telegram user. It requires an existing
SQLite database with `users` and `alembic_version` tables and does not create a
new database if the path is mistyped.

## Safety Before Migrations

Before applying migrations:

1. Check `git status`.
2. Read new migration files.
3. Decide whether a migration is data-preserving or destructive.
4. Backup production-like data before destructive or uncertain migrations.

Manual backup example:

```bash
mkdir -p /opt/apps/gambit/data/backups
sqlite3 /opt/apps/gambit/data/gambit.db \
  ".backup '/opt/apps/gambit/data/backups/gambit-before-deploy-$(date +%Y%m%d-%H%M%S).db'"
sha256sum /opt/apps/gambit/data/backups/gambit-before-deploy-*.db | tail -n 1
```

Rollback for an application/database migration failure uses the verified backup
and its recorded source commit as described above. Do not assume `alembic
downgrade` is available for irreversible migrations, and never restore while a
writer is active.
