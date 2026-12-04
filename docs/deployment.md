# Deployment

## Production Topology

| Component | Value |
| --- | --- |
| SSH alias | `gambit-oz` |
| Checkout | `/opt/apps/gambit` |
| Service | `gambit.service` |
| Database | `/opt/apps/gambit/data/gambit.db` |
| Backups | `/opt/apps/gambit/data/backups` |
| Application | `127.0.0.1:8100` |
| Local health | `http://127.0.0.1:8100/health` |
| Public origin | `https://gambit-oz.dynv6.net` |

Caddy terminates public TLS and proxies to the loopback application. The old
`gambit-oz.dimension-x.dedyn.io` name is not a production endpoint.

When `PUBLIC_BASE_URL` is set, runtime uses Telegram webhook mode and requires
both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_WEBHOOK_SECRET`. Telegram requests
without the matching secret-token header are rejected. Secrets belong in
production environment configuration and must never be printed or committed.

The production `.env` must explicitly define `CLUB_TIMEZONE`,
`TOURNAMENT_DAY_START_HOUR`, `REWARD_REMINDER_RUN_HOUR`, and
`TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS`; application and Alembic initialization
fail validation if any is missing or invalid. `DATABASE_URL=` intentionally
selects `/opt/apps/gambit/data/gambit.db`. Club channel and chat IDs are
independent optional publication integrations: leaving either value empty
disables only that destination.

## Standard Deployment

From the local repository run:

```bash
scripts/deploy.sh
```

This thin wrapper connects to `gambit-oz` and executes the authoritative
`/opt/apps/gambit/scripts/deploy-production.sh`. It forwards output and exit
status and contains no deployment logic or credentials.

Direct fallback:

```bash
ssh gambit-oz
cd /opt/apps/gambit
scripts/deploy-production.sh
```

The current conservative fail-safe procedure is:

1. validate commands, checkout, branch, deployment lock, and that the
   runtime/Alembic SQLite path is exactly the database selected for backup;
2. fetch `origin/main` without changing the checkout;
3. require a fast-forward and exactly one target Alembic head;
4. stop `gambit.service` and verify no known SQLite writer remains;
5. create a timestamped SQLite `.backup`;
6. verify backup integrity, foreign keys, and SHA-256;
7. fast-forward the checkout;
8. run `uv sync`;
9. migrate to the target Alembic head and verify it;
10. verify production SQLite integrity and foreign keys;
11. start the service and require systemd active;
12. run a bounded local health check and recheck Alembic revision.
13. retain the current verified pre-deployment backup and prune older matching copies.

The invariant is that code requiring a new schema must not serve traffic before
the migration succeeds. The present stop/update/migrate/start sequence is an
operational implementation of that invariant, not a permanent architectural
requirement for all future deployment automation.

Schedule deployment outside active tournaments. The service stop deliberately
interrupts Telegram FSM state, and webhook setup uses
`drop_pending_updates=True`; an in-progress operational flow must not straddle a
deployment.

The database consistency preflight resolves `DATABASE_URL` through application
Settings, compares its canonical filesystem path with `GAMBIT_DB_PATH` (relative
overrides are rooted at the checkout), and verifies that systemd loads
`/opt/apps/gambit/.env`. Non-SQLite, in-memory, SQLite URI, mismatched, or
non-filesystem configurations fail before the service is stopped. Runtime,
Alembic, bootstrap CLI, backup, integrity checks, and migrations consequently
operate on one database.

A non-blocking lock rejects parallel deploys. Tracked or staged production
changes block deployment. Existing untracked runtime/archive files are not
deleted.

The local wrapper invokes the deployment script already present in the
production checkout. Therefore the first rollout of a changed deployment script
is executed by the previously installed version; its new checks apply on the
next invocation unless that rollout is handled as an explicitly reviewed
bootstrap operation.

## Failure Semantics

- A preflight, fetch, or fast-forward failure leaves the service running.
- A stop, backup, dependency, migration, or database-check failure after stop
  leaves the service stopped.
- A failed `systemctl start` means the service is not successfully running.
- A health or post-start revision failure occurs after a start attempt; the
  script reports diagnostics but does not automatically stop or roll back.
- A retention cleanup failure after all deployment checks reports a warning but
  does not mark the healthy release as failed.
- The script never performs automatic Alembic downgrade, database restore, or
  Git reset. Backup deletion is limited to the successful post-deploy retention
  stage described below; failed deployments do not delete backups.

Do not rerun a failed deployment until the failed stage and current
service/database state are understood.

## Read-Only Preflight

The deployment script performs its own checks. An operator may inspect the state
before authorization:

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

`git fetch` is read-only with respect to the checkout. Do not substitute
`pull`, `merge`, migration, service restart, or a backup creation during a
read-only preflight.

## Backup

Deployment creates:

```text
/opt/apps/gambit/data/backups/
  gambit-before-deploy-<UTC timestamp>-<source commit>.db
```

The backup is made only after writers stop, through SQLite `.backup`, and is
accepted only after:

```sql
PRAGMA integrity_check;
PRAGMA foreign_key_check;
```

The script also records its SHA-256. A plain copy of a live SQLite file is not
an acceptable backup.

After every mandatory deployment check has succeeded, the script runs backup
retention cleanup while still holding the deployment lock. It keeps the backup
created by the current deployment and removes older files only when their names
strictly match `gambit-before-deploy-<UTC timestamp>-<source commit>.db`, along
with an associated `.sha256` checksum file when present. Unknown files, external
backup archives, the live database, and SQLite WAL/SHM files are never selected.

A failed or interrupted deployment does not run cleanup, so both the previous
backups and the current attempt's verified backup remain available. Cleanup
errors are reported as warnings after a successful deployment and do not turn a
healthy release into a failed one. Long-term backups are retained externally on
Technodrome; local pre-deployment retention intentionally keeps one latest
verified copy.

## Recovery And Rollback

Recovery is a supervised incident operation, never an automatic deployment
step.

1. Keep the service and every other writer stopped.
2. Identify the last successful deployment stage.
3. Select the backup recorded by that deployment attempt.
4. Verify its SHA-256, integrity, and foreign keys.
5. Preserve the failed database under a new incident filename.
6. Restore through SQLite, not by overwriting a live file.
7. pair the restored database with the recorded source Git commit;
8. verify Alembic revision, integrity, and foreign keys before considering start.

Skeleton procedure:

```bash
cd /opt/apps/gambit
sudo systemctl stop gambit.service
sudo fuser data/gambit.db
sha256sum data/backups/<verified-backup>.db
sqlite3 data/backups/<verified-backup>.db \
  "PRAGMA integrity_check; PRAGMA foreign_key_check;"
mv data/gambit.db data/gambit.failed-$(date -u +%Y%m%d-%H%M%S).db
sqlite3 data/gambit.db ".restore 'data/backups/<verified-backup>.db'"
sqlite3 data/gambit.db "PRAGMA integrity_check; PRAGMA foreign_key_check;"
git switch --detach <recorded-source-git-sha>
cd backend
uv run alembic current
```

Do not use `alembic downgrade` as a substitute for restoring a database and
application revision known to match. Returning to `main` or retrying deploy
requires a separate decision after diagnosis.

## Schema Initialization

Create the schema first:

```bash
cd /opt/apps/gambit/backend
uv sync
uv run alembic upgrade head
```
