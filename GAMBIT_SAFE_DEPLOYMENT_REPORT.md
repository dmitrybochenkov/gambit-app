# Gambit Safe Deployment Report

## Scope

Stage R1 changes only deployment automation, deployment documentation, and the
isolated deployment test harness. Application code, Stages 1-5A, Alembic
migrations, scoring, rewards, production services, and production databases were
not changed or invoked.

## Changed Files

- `scripts/deploy.sh`
- `scripts/deploy-production.sh`
- `docs/deployment.md`
- `backend/tests/test_deploy_production.py`
- `GAMBIT_SAFE_DEPLOYMENT_REPORT.md`

## SSH Target

The local wrapper now connects to the confirmed production SSH alias
`gambit-oz`. Its operator contract remains:

```bash
scripts/deploy.sh
```

The wrapper still delegates all deployment work to
`/opt/apps/gambit/scripts/deploy-production.sh` and propagates its output and
exit status.

## Deployment Order

Previous order:

```text
preflight -> fetch/merge -> backup -> stop -> sync -> migrate -> start -> verify
```

New fail-safe order:

```text
preflight and deployment lock
-> record source Git SHA and Alembic revision
-> fetch only
-> prove fast-forward and exactly one target Alembic head
-> stop gambit.service and verify inactive
-> reject another process holding the SQLite database open
-> create SQLite .backup
-> verify backup integrity, foreign keys, and SHA-256
-> fast-forward merge
-> uv sync
-> migrate to the previously verified target head
-> verify migrated revision, foreign keys, and integrity
-> start gambit.service and verify active
-> bounded HTTP health check
-> post-start Alembic revision verification
```

The checkout is not changed until the service is stopped and a verified backup
of the final pre-migration database state exists.

## Failure Behavior

- A lock held by another deployment aborts during preflight.
- Dirty tracked/staged files, the wrong branch, a non-fast-forward history, or
  an invalid target migration graph abort before service stop.
- Failure to stop the service or any other process holding the SQLite database
  blocks backup and all subsequent changes.
- Backup creation, integrity, foreign-key, or checksum failure blocks Git merge,
  dependency synchronization, and migration.
- Dependency, migration, or post-migration database failure leaves the service
  stopped.
- A service start failure is reported with systemd diagnostics.
- A health or post-start revision failure occurs after a start attempt and does
  not automatically stop or roll back the service.
- The script performs no automatic Alembic downgrade, database restore, Git
  reset, or backup deletion.

The final successful output records both the backup path/SHA-256 and the source
Git/Alembic state needed for a supervised restore.

## Test Coverage

The isolated harness uses command stubs and never invokes real SSH, sudo,
systemd, SQLite production data, or deployment. It verifies:

- the wrapper targets `gambit-oz` and the authoritative remote command;
- remote exit-code propagation and absence of duplicated local deploy logic;
- fetch/fast-forward validation before service stop;
- stop before backup and backup before merge;
- backup failure blocking merge and migration;
- migration failure leaving the service stopped;
- post-migration integrity failure blocking start;
- rejection of another database opener;
- rejection of a concurrent deployment;
- successful stop/backup/update/sync/migrate/start/health ordering;
- foreign-key, integrity, checksum, systemd, health, and revision checks;
- absence of automatic rollback or restore commands.

## Validation

- `bash -n scripts/deploy.sh`: passed.
- `bash -n scripts/deploy-production.sh`: passed.
- `uv run pytest -q tests/test_deploy_production.py`: 17 passed.
- `uv run pytest -q`: 985 passed, 4 existing Starlette deprecation warnings.
- `uv run ruff check .`: passed.
- `uv run ruff format . --check`: 395 files already formatted.
- `uv run pyright app`: 0 errors, 0 warnings.
- `uv run python -m compileall -q app`: passed.
- `git diff --check`: passed.

## Remaining Risks

- Deployment intentionally creates a maintenance window while the single
  SQLite writer is stopped.
- `fuser` is conservative: any remaining process with the database open blocks
  deployment, including a process that may only be reading it. This is safer
  than guessing which opener can write.
- The deployment account must have noninteractive access to required commands
  and sufficient `sudo` rights for the configured systemd/fuser operations; the
  SSH wrapper allocates a PTY for environments where sudo requires one.
- Backup retention and off-host backup replication remain operator concerns;
  the script never prunes backups.
- Restore remains an explicit incident procedure because code and database
  revision must be restored as a matching pair.

## Readiness

Stage R1 is ready for a release commit. No deployment was executed.
