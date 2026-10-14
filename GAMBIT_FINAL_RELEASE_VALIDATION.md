# Gambit Final Release Validation

Date: 2026-10-14
Scope: Stages 1-5A and GambitAwards
Target Alembic revision: `4e5f6a7b8c9d`
Result: **NO-GO until deployment routing/order and Git release gates are fixed**

## 1. Fresh backup identification

The validated source is exactly:

```text
/Users/krang/Desktop/gambit-2026-10-14_11-11-45.db
```

It was never opened for writing. Two byte-identical copies were created under `/tmp`:

```text
/tmp/gambit-final-release-pre.db
/tmp/gambit-final-release-work.db
```

Identity and baseline:

| Check | Result |
| --- | --- |
| Size | 1,134,592 bytes |
| SHA-256 | `1f423aaedb1c251596bc7c25dc998c02632a43f781bc7a3c7deb8f637e91c472` |
| Alembic revision | `0a1b2c3d4e5f` |
| Tournaments | 189 |
| Tournament results | 2,910 |
| Registrations | 305 |
| Player rewards | 108 |
| `foreign_key_check` | no rows |
| `integrity_check` | `ok` |

The source SHA-256 was checked again after migration work and remained unchanged.

The backup uses SQLite WAL-compatible header settings. `sqlite3 -readonly` could not
open it because that mode still needed WAL-side setup in the containing directory;
normal access to the temporary copy with `PRAGMA query_only=ON` succeeded. This did not
require or cause a write to the source backup.

## 2. Database migration validation

Only `/tmp/gambit-final-release-work.db` was upgraded:

```text
0a1b2c3d4e5f
  -> 1b2c3d4e5f6a
  -> 2c3d4e5f6a7b
  -> 3d4e5f6a7b8c
  -> 4e5f6a7b8c9d
```

The graph is linear and has exactly one target head.

### Counts before and after

| Entity | Before | After |
| --- | ---: | ---: |
| tournaments | 189 | 189 |
| tournament_results | 2,910 | 2,910 |
| tournament_registrations | 305 | 305 |
| player_rewards | 108 | 108 |
| constructor_tournament_types | - | 16 |
| tournament_variants | - | 23 |
| economy_operations | - | 30 |
| variant_operations | - | 137 |
| variant_prize_rules | - | 110 |
| variant_reward_rules | - | 66 |
| tournaments without `variant_id` | - | 0 |
| weekly templates without `variant_id` | - | 0 |

Post-upgrade checks:

- Alembic current: `4e5f6a7b8c9d (head)`.
- Alembic check: no new upgrade operations.
- `PRAGMA foreign_key_check`: no rows.
- `PRAGMA integrity_check`: `ok`.

### Historical row comparison

Every pre-existing column, excluding only the newly added `variant_id`, was compared
before and after with bidirectional SQL set differences. Both directions returned zero
for:

```text
users
seasons
tournaments
tournament_results
tournament_registrations
player_rewards
hall_of_fame_achievements
achievement_types
tournament_combinations
tournament_photos
```

Therefore the migration preserved historical IDs, values, and relationships in those
tables. No result, fund, place, registration, reward, achievement, combination, or
photo row was rewritten.

### Scoring equivalence

All CLOSED non-legacy results were independently recomputed from the migrated immutable
variant data:

- checked rows: **721**;
- tournament-point mismatches: **0**;
- KO/BKO-point mismatches: **0**.

The calculation used each variant's actual common multiplier, per-place coefficient,
per-place multiplier, KO value, and BKO value. Coefficients with a deliberate total
above 100% remain preserved.

### Legacy and rewards

- Legacy tournaments: **139**.
- Operations attached to `legacy_unknown`: **0**.
- Prize rules attached to `legacy_unknown`: **0**.
- Reward rules attached to `legacy_unknown`: **0**.
- Thus no rules were fabricated for unverifiable history.
- Each non-legacy migrated variant received the immutable reward rules represented in
  its fingerprint.
- Existing 108 reward rows, including identity and redemption state, were unchanged.

## 3. Actual production topology

The previous Dimension-X assumption is obsolete. The active production topology is:

| Item | Actual value |
| --- | --- |
| SSH alias | `gambit-oz` |
| Hostname | `gambit-oz` |
| Checkout | `/opt/apps/gambit` |
| Branch | `main` |
| Git SHA | `dd08fa611f66ed69751e5ae614cd6eecd9acbd76` |
| Git worktree | clean |
| Git remote | `git@github-gambit:dmitrybochenkov/gambit-app.git` |
| Database | `/opt/apps/gambit/data/gambit.db` |
| Alembic | `0a1b2c3d4e5f` |
| systemd unit | `gambit.service` |
| Unit user/group | `gambit:gambit` |
| Unit state | enabled, active/running |
| Process | `/opt/apps/gambit/backend/.venv/bin/uvicorn` |
| Bind address | `127.0.0.1:8100` |
| Environment file | `/opt/apps/gambit/.env`, mode 640; contents not read |
| Caddy hostname | `gambit-oz.dimension-x.dedyn.io` |
| Caddy target | `127.0.0.1:8100` |
| Local health | `{"status":"ok"}` |
| Public HTTPS health | `{"status":"ok"}` |
| `uv` | `/home/krang/.local/bin/uv`, version 0.12.23 |
| Disk | 23 GB free, 22% used |

Only one Gambit writer was found: the systemd uvicorn process. The unrelated Python
service on the former host is not part of this topology.

The live database had 306 registrations when queried, one more than the 11:11:45
backup. This is expected production activity and proves the supplied backup is a valid
point-in-time artifact, not the current rollback point. A fresh backup is mandatory in
the release window.

The live SQLite files include a non-empty WAL. Deployment must stop the writer before
the authoritative release backup/checkpoint or use SQLite's `.backup` API and account
for writes occurring before the writer stops.

The directory `/opt/apps/gambit/data/backups` does not currently exist. The server-side
script can create it because `/opt/apps/gambit/data` is group-writable by the operator's
group, but this capability must be exercised in a dry/preflight check before relying on
it for rollback.

`sudo -n` requires a password. This is compatible with an SSH wrapper using a TTY, but
a non-TTY deployment will fail at `systemctl`; no password handling should be added.

## 4. Deployment scripts

### Current local wrapper

`scripts/deploy.sh` currently executes:

```bash
ssh -t dimension-x \
  'export PATH="$HOME/.local/bin:$PATH"; cd /opt/apps/gambit && scripts/deploy-production.sh'
```

This points at the retired host and is a **release blocker**. Running the documented
deployment command would target the wrong machine.

Required narrow correction, subject to separate approval:

```diff
-exec ssh -t dimension-x \
+exec ssh -t gambit-oz \
```

All `dimension-x` operator examples in `docs/deployment.md` must change to `gambit-oz`.
The production path, service name, DB path, port, and server-side entrypoint remain the
same.

### Current server-side order

`scripts/deploy-production.sh` currently performs:

```text
preflight
-> git fetch + merge --ff-only
-> online SQLite backup + integrity check
-> stop service
-> uv sync
-> migration
-> start
-> service/health/revision checks
```

The script has good fail-fast behavior, one-head verification, bounded health checks,
and no automatic destructive rollback. However, the current order is not the safest
one for this migration:

1. It changes the checkout before a rollback backup exists.
2. It changes files underneath a running Python process before stopping it. Most modules
   are already imported, but lazy imports/file reads could observe a mixed revision.
3. The online backup is consistent at its own instant, but legitimate writes can occur
   after backup completion and before service stop. Restoring it would lose that window.
4. The migrations contain SQLite batch table recreation and Alembic explicitly reports
   non-transactional DDL, making the final coherent backup especially important.

### Recommended exact order

The server-side script should be changed in a separate task to:

```text
preflight commands/paths/branch/clean tracked tree
-> git fetch origin main (fetch only; no checkout mutation)
-> verify fast-forward target and exactly one target Alembic head
-> stop gambit.service and confirm inactive
-> create authoritative SQLite .backup with writer stopped
-> verify backup integrity and record SHA-256
-> git merge --ff-only origin/main
-> uv sync
-> alembic upgrade head
-> alembic current verification
-> PRAGMA foreign_key_check + integrity_check
-> start service
-> systemd active check
-> bounded local HTTP health check
-> post-start Alembic revision verification
```

If minimizing downtime requires an early online backup, it may be created additionally,
but it must not replace the authoritative backup made after stopping the writer.

The error trap must continue to leave the service stopped after dependency, backup, or
migration failure. No automatic downgrade or DB restore should be introduced.

No deployment script was modified during this audit.

## 5. Code and test validation

Commands were run from `backend` unless noted:

| Check | Result |
| --- | --- |
| `uv run pytest -q` | **980 passed**, 4 warnings in 202.83s |
| Constructor migration regression set | **16 passed** |
| `uv run ruff check .` | clean |
| `uv run ruff format . --check` | 395 files already formatted |
| `uv run pyright app` | 0 errors, 0 warnings |
| `uv run python -m compileall -q app` | passed |
| Alembic upgrade/check on fresh backup copy | passed |
| `git diff --check` | clean after report creation |

The warnings are existing Starlette deprecations for the old HTTP 422 constant and are
unrelated to Stages 1-5A.

The working tree still contains the full intended Stages 1-5A and GambitAwards set:

- four new migrations `1b2...` through `4e5...`;
- constructor domain, ORM, repository, runtime resolver, service, Telegram UI;
- variant-aware calendar, templates, scoring, correction, registration, presentation,
  publication, and rewards;
- custom emoji formatter and guarded sync script;
- focused tests and audit reports.

No production snapshot or local SQLite database is present in `git status`; `*.db`, WAL,
and SHM files remain ignored. The supplied backup is outside the repository.

## 6. Blockers

### BLOCKER 1: deploy wrapper targets the retired host

- File: `scripts/deploy.sh`.
- Current target: `dimension-x`.
- Required target: `gambit-oz`.
- Impact: the standard command can deploy to the wrong server.

### BLOCKER 2: deployment documentation targets the retired host

- File: `docs/deployment.md`.
- Impact: manual fallback and operator guidance point to the wrong server.

### BLOCKER 3: unsafe deployment sequencing for this release

- File: `scripts/deploy-production.sh`.
- Current behavior updates the checkout before backup/stop and takes the only rollback
  backup while the writer remains active.
- Required correction: fetch-only preflight, stop writer, authoritative backup and
  integrity/hash verification, then fast-forward/update/dependencies/migrations.

### BLOCKER 4: release changes are not committed or pushed

- Local `main`, `origin/main`, and production all remain at `dd08fa6`.
- Running any deploy now would not deliver Stages 1-5A.

## 7. Risks

1. SQLite DDL is non-transactional. An interrupted migration requires restore from the
   coherent release backup, not blind continuation or downgrade.
2. Once constructor-only variants/tournaments/templates or new rewards are created,
   downgrade is intentionally fail-closed or lossy. Post-write rollback requires a
   forward fix or explicit reconciliation.
3. Restoring a pre-release backup after users create new data loses those writes.
4. `data/backups` has not yet been exercised on the new host.
5. GambitAwards still requires a separate post-code-deploy dry-run and approval gate.

## 8. Required changes before release

No application, schema, or migration correction is required by this validation.

Separate, narrowly scoped operational changes are required:

1. Change `scripts/deploy.sh` SSH alias from `dimension-x` to `gambit-oz`.
2. Update deployment documentation to name `gambit-oz`.
3. Reorder `scripts/deploy-production.sh` as described in section 4.
4. Extend deployment tests to prove:
   - target host is `gambit-oz`;
   - checkout merge happens only after service stop and verified backup;
   - migration failure never starts the service;
   - successful flow performs integrity checks before start;
   - health/revision verification remains after start.
5. Rerun full validation after those script-only changes.
6. Review, commit, and push the complete release as one immutable release SHA.
7. Rerun read-only production preflight immediately before deployment.

## 9. Release and rollback preparation

After blockers are fixed, the only operator deployment command should remain:

```bash
scripts/deploy.sh
```

Expected production target after the wrapper correction: `gambit-oz`.

Before service start, any failure should keep the service stopped. Preserve the failed
DB, restore the verified stopped-writer backup, restore the old Git SHA, run `uv sync`,
verify revision/FK/integrity, and only then start.

After service start and any new user write, do not automatically restore the backup.
Stop affected writes, preserve both DB versions, enumerate the delta, and choose a
forward fix or supervised reconciliation with product-owner approval.

GambitAwards is not part of the schema deployment transaction:

1. deploy code and migrations;
2. run `scripts/sync_achievement_custom_emoji.py` without `--apply` on `gambit-oz`;
3. verify all five exact Unicode mappings and absence of conflict/ambiguity;
4. obtain explicit approval;
5. run once with `--apply`;
6. rerun dry-run and smoke-test Rating/Hall of Fame.

## 10. Final recommendation

**NO-GO.**

The fresh 14 October backup validates successfully and no data/model defect was found:
the Stage 1-5A migration chain is ready for this production data shape. The release is
blocked solely by operational preparation: the wrapper/documentation still target the
retired host, the server-side sequence should create its authoritative backup after
stopping the writer and before checkout mutation, and the release has not yet been
committed/pushed.

After those corrections and a final immutable-SHA preflight, the data evidence supports
a controlled deployment to `gambit-oz`.
