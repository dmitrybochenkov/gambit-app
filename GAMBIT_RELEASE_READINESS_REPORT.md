# Gambit Release Readiness Report

Date: 2026-10-13
Scope: Stages 1-5A and GambitAwards
Local base/production Git revision: `dd08fa611f66ed69751e5ae614cd6eecd9acbd76`
Target Alembic revision: `4e5f6a7b8c9d`

## 1. Executive summary

The accumulated implementation is internally coherent and passes the complete local
validation suite. The four new migrations form one linear chain, upgrade both a fresh
database and a read-only copy of the actual production database, preserve historical
rows, and leave SQLite foreign-key and integrity checks clean.

The release is **NO-GO at the time of this audit** for two operational reasons:

1. `gambit.service` is currently `inactive (dead)` and the local health endpoint is
   unavailable. The service has been stopped since 2026-10-08 according to systemd.
   The reason must be understood before using a deployment as an implicit recovery.
2. The release is still an uncommitted working tree. Local `main`, `origin/main`, and
   production all point to `dd08fa6`; running the deployment wrapper now would deploy
   no Stage 1-5A changes.

After those gates are resolved, the code and migration data checks support a controlled
release using the repository-owned deployment script. Stage 5B is explicitly excluded.

## 2. Release scope

### Included

- Constructor domain and ORM: mutable tournament families, immutable variants,
  reusable economy operations, prize rules, and reward rules.
- Deterministic fingerprinting and complete variant snapshots.
- Historical backfill and runtime rule resolution.
- Variant-bound calendar creation, weekly templates, rotation, and presentation.
- Variant-specific scoring, KO/BKO, bonus capability, prize multipliers, and rewards.
- Telegram constructor UI and its FSM/keyboards/formatters.
- GambitAwards HTML custom emoji rendering and the guarded synchronization script.
- Tests and the architecture/data reports produced during Stages 1-5A.

### Excluded

- Stage 5B and deletion of legacy tables/columns.
- Automatic GambitAwards mutation during deployment.
- Any production data correction outside the four Alembic migrations.

## 3. Git working tree audit

### Repository state

- Branch: `main`.
- HEAD: `dd08fa611f66ed69751e5ae614cd6eecd9acbd76`.
- `origin/main`: the same revision after `git fetch origin main`.
- Divergence: `0 ahead / 0 behind` before committing this release.
- Remote: `git@github.com:dmitrybochenkov/gambit-app.git`.
- The worktree is intentionally dirty and contains no conflict markers reported by Git.
- `git diff --check`: clean.

### Tracked files to include

The following modified files are part of the release:

```text
backend/app/api/v1/admin_planning.py
backend/app/api/v1/schemas/admin_planning.py
backend/app/api/v1/schemas/admin_tournaments.py
backend/app/api/v1/schemas/tournaments.py
backend/app/bot/telegram/formatters/statistics/hall_of_fame.py
backend/app/bot/telegram/formatters/tournaments.py
backend/app/bot/telegram/handlers/superadmin/__init__.py
backend/app/bot/telegram/handlers/superadmin/tournaments.py
backend/app/bot/telegram/handlers/user/hall_of_fame.py
backend/app/bot/telegram/handlers/user/rating.py
backend/app/bot/telegram/keyboards/superadmin/tournaments.py
backend/app/bot/telegram/states.py
backend/app/bot/telegram/texts/user/rating.py
backend/app/db/models/__init__.py
backend/app/db/models/tournament.py
backend/app/db/models/tournament_type.py
backend/app/db/repositories/player_reward_repository.py
backend/app/db/repositories/profile_repository.py
backend/app/db/repositories/tournament_registration_repository.py
backend/app/db/repositories/tournament_repository.py
backend/app/services/closed_tournament_correction_service.py
backend/app/services/dto/results.py
backend/app/services/dto/tournaments.py
backend/app/services/player_reward_service.py
backend/app/services/player_reward_views.py
backend/app/services/result_field_policy.py
backend/app/services/result_rules.py
backend/app/services/result_service.py
backend/app/services/tournament_participant_service.py
backend/app/services/tournament_planning_service.py
backend/app/services/tournament_publication_service.py
backend/app/services/tournament_service.py
backend/tests/conftest.py
backend/tests/test_calendar_service.py
backend/tests/test_hall_of_fame.py
backend/tests/test_hall_of_fame_finalization_migration.py
backend/tests/test_import_rating_history.py
backend/tests/test_merge_duplicate_users.py
backend/tests/test_rating.py
backend/tests/test_telegram_bot.py
backend/tests/test_tournament_combination_migration.py
backend/tests/test_tournament_type_calendar_code_migration.py
backend/tests/test_webapp_admin_api.py
scripts/import_rating_history.py
```

### New files to include

```text
TOURNAMENT_CONSTRUCTOR_AUDIT.md
TOURNAMENT_CONSTRUCTOR_DATA_AUDIT.md
TOURNAMENT_CONSTRUCTOR_MIGRATION_REPORT.md
TOURNAMENT_CONSTRUCTOR_PLANNING_REPORT.md
TOURNAMENT_CONSTRUCTOR_REWARDS_REPORT.md
TOURNAMENT_CONSTRUCTOR_RUNTIME_REPORT.md
TOURNAMENT_CONSTRUCTOR_STAGE4_REPORT.md
TOURNAMENT_REWARDS_AUDIT.md
TOURNAMENT_TYPE_SCHEMA_AUDIT.md
TOURNAMENT_VARIANT_STAGE5A_REPORT.md
GAMBIT_RELEASE_READINESS_REPORT.md
backend/alembic/versions/1b2c3d4e5f6a_expand_tournament_constructor.py
backend/alembic/versions/2c3d4e5f6a7b_bind_planning_to_variants.py
backend/alembic/versions/3d4e5f6a7b8c_add_variant_reward_rules.py
backend/alembic/versions/4e5f6a7b8c9d_allow_variant_only_planning.py
backend/app/bot/telegram/formatters/statistics/custom_emoji.py
backend/app/bot/telegram/formatters/tournament_constructor.py
backend/app/bot/telegram/handlers/superadmin/tournament_constructor.py
backend/app/bot/telegram/keyboards/superadmin/tournament_constructor.py
backend/app/db/models/tournament_constructor.py
backend/app/db/repositories/tournament_variant_repository.py
backend/app/domain/tournament_constructor.py
backend/app/services/tournament_constructor_service.py
backend/app/services/tournament_runtime_rules.py
backend/tests/test_achievement_custom_emoji_sync.py
backend/tests/test_tournament_constructor.py
backend/tests/test_tournament_constructor_migration.py
backend/tests/test_tournament_constructor_planning_migration.py
backend/tests/test_tournament_constructor_service.py
backend/tests/test_tournament_constructor_telegram.py
backend/tests/test_tournament_reward_rules_migration.py
backend/tests/test_tournament_runtime_rules.py
backend/tests/test_tournament_variant_only_planning_migration.py
backend/tests/test_tournament_variant_rewards.py
scripts/sync_achievement_custom_emoji.py
```

No dependency files, deployment scripts, environment files, or historical migrations
were modified by this release. No debug files, merge artifacts, generated databases,
or credentials were found in the release set. Repository-wide secret-pattern search
returned no match.

`.gitignore` excludes `.env`, virtual environments, caches, logs, `*.db`, `*.sqlite3`,
SQLite WAL/SHM files, and `data/*.db`. The local production snapshot and all temporary
migration databases are therefore excluded from a future commit.

## 4. Architecture findings

### Constructor and immutable variants

- `TournamentVariantSpec` is validated before persistence. Fingerprints are SHA-256 of
  canonical JSON containing ordered economy operations, KO/BKO capability and values,
  bonus capability, common multiplier, per-place coefficients/multipliers, and reward
  rules. Archival state and mutable family presentation are intentionally excluded.
- Rebuy order is part of the fingerprint; equivalent decimal representations normalize
  to one identity. A fingerprint is unique inside a constructor tournament family.
- A new variant is created only from a real non-legacy source variant and must differ
  from it. Creation is one service-owned transaction. The repository flushes but does
  not commit.
- Concurrent duplicate number/fingerprint inserts are protected by database unique
  constraints. An `IntegrityError` rolls the complete operation back and is reported as
  a duplicate; retry is safe.
- Updating a family changes only its name, description, and prefix. Existing variant
  IDs, snapshots, and fingerprints remain unchanged.
- SUPERADMIN authorization is enforced by the application service, not only Telegram.

### Planning and runtime

- Selectable calendar/template options come from non-archived, non-legacy variants in
  non-archived constructor families. There is no format-code allowlist.
- New calendar tournaments and weekly-template rows persist `variant_id` and leave the
  old `tournament_type_id` null. Creation revalidates selectability in the service.
- Archiving a variant removes it from future creation and active templates; existing
  tournaments remain readable from the immutable variant.
- Runtime rules choose the variant whenever `Tournament.variant_id` is present. Legacy
  scoring/type/economy tables are read only for a tournament with null `variant_id`.
- Migrated historical tournaments all receive a variant. `legacy_unknown` remains
  readable but is explicitly not recalculable and has no fabricated rules.
- Scoring uses the immutable per-place coefficient, common multiplier, per-place
  multiplier, and KO/BKO values. Place coefficients are not forced to sum to 100%.
- Calendar family name/prefix changes affect current presentation but do not mutate
  historical rules.

### Rewards and correction

- Variant reward rules are part of the immutable snapshot and fingerprint.
- Issuance and CLOSED correction resolve rules from the source tournament variant.
- Existing source reward rows make issuance idempotent. Correction retains the original
  lifecycle, updates/moves/removes source rewards as required, and reports redeemed
  reward warnings while preserving the established correction semantics.
- A variant with no reward rules issues no prize-stack reward.
- Reward persistence remains in the close/correction transaction; notification remains
  a post-commit best-effort side effect.

### Findings

#### BLOCKER: production service is stopped

- Location: production `gambit.service` / health endpoint.
- Evidence: `systemctl is-active gambit.service` returned `inactive`; systemd shows the
  process shut down cleanly on 2026-10-08 07:26, and `127.0.0.1:8100/health` refuses the
  connection.
- Required action: determine why it was stopped and whether this was intentional. Do
  not use the release as an unreviewed recovery mechanism.

#### BLOCKER: release is not yet deployable from Git

- Location: local worktree and `origin/main`.
- Evidence: all release changes are uncommitted; local, origin, and production remain at
  `dd08fa6`.
- Required action: review and commit every intended tracked/untracked file, push, then
  rerun preflight against that immutable SHA.

#### IMPORTANT: SQLite migration interruption requires backup restore

- Location: revisions `1b2c3d4e5f6a` through `4e5f6a7b8c9d`.
- Alembic reports `SQLiteImpl` with non-transactional DDL. The migrations validate
  source data before writes where practical, but table creation and batch recreation
  cannot provide a single transactional rollback guarantee if the process or host is
  interrupted.
- Mitigation: stop every writer, keep the verified `.backup`, and restore that backup
  on migration failure. Do not continue from an unknown partially migrated database.

#### IMPORTANT: downgrade is not the release rollback after new data

- `4e5f6a7b8c9d` intentionally refuses downgrade once variant-only tournaments or
  templates exist. `3d4e5f6a7b8c` refuses reward downgrade for non-default variant reward
  rules. Dropping the expand schema would also discard constructor-only definitions.
- Mitigation: use coordinated code plus database-backup restore before new writes. Once
  production has accepted new registrations/tournaments/rewards, prefer a forward fix
  or a supervised reconciliation plan.

#### MINOR: no single test drives every E2E transport step

- Constructor copy, calendar creation, immutable runtime scoring, close/rewards,
  correction, registration, and presentation are covered by the full suite and focused
  integration tests, but not by one monolithic Telegram-to-history test.
- This is acceptable for release if the manual smoke checklist below is completed.

No defect was found in immutable snapshot ownership, archived-variant filtering,
variant-bound scoring, or variant reward reconciliation during this audit.

## 5. Migration and data validation

### Revision path

Production starts at `0a1b2c3d4e5f`. The target graph has exactly one head:

```text
0a1b2c3d4e5f
  -> 1b2c3d4e5f6a  expand constructor schema and deterministic backfill
  -> 2c3d4e5f6a7b  bind weekly planning to variants
  -> 3d4e5f6a7b8c  add immutable variant reward rules
  -> 4e5f6a7b8c9d  allow variant-only planning rows
```

The path is linear. Stage 5B is absent.

### Actual production copy

The live database was copied read-only while the service was stopped and no DB writer
was visible. The remote source hash was
`4fc120a9f4220627898e316fbaee6ced48a74546b2233f9ae52bc8be8e99dc29`.
Only the local `/tmp` copy was migrated.

Before and after migration:

| Entity | Before | After |
| --- | ---: | ---: |
| tournaments | 184 | 184 |
| tournament_results | 2,857 | 2,857 |
| tournament_registrations | 282 | 282 |
| player_rewards | 96 | 96 |
| constructor_tournament_types | - | 16 |
| tournament_variants | - | 23 |
| economy_operations | - | 30 |
| tournaments without variant | - | 0 |
| templates without variant | - | 0 |

All pre-existing columns of `users`, `seasons`, `tournaments`,
`tournament_results`, `tournament_registrations`, `player_rewards`,
`hall_of_fame_achievements`, and `achievement_types` compared equal before and after.
Therefore their IDs, values, and relationships were preserved.

- `PRAGMA foreign_key_check`: no rows.
- `PRAGMA integrity_check`: `ok`.
- `alembic current`: `4e5f6a7b8c9d (head)`.
- `alembic check`: no new upgrade operations.

The supplied local snapshot is not byte-identical to current production: it contains
283 registrations rather than 282. It was also upgraded successfully without changing
the source file hash, but the live-copy result above is the authoritative release check.

Fresh SQLite bootstrap to head also succeeded with 23 variants, clean FK check, and
`integrity_check = ok`.

Focused migration regression suite: `16 passed`. It covers deterministic backfill,
score and KO equivalence, old-row preservation, legacy boundary, fail-closed source
configuration, planning binding, rewards, nullable planning IDs, and downgrade guards.

## 6. Production environment findings

- Checkout: `/opt/apps/gambit`.
- Branch/HEAD: `main`, `dd08fa611f66ed69751e5ae614cd6eecd9acbd76`.
- Git status: no tracked, staged, or untracked files reported by `git status --short`.
- Production HEAD is an ancestor of and currently equal to `origin/main`.
- Service: `/etc/systemd/system/gambit.service`, currently inactive and disabled.
- Working directory: `/opt/apps/gambit/backend`.
- Command: `/opt/apps/gambit/backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8100`.
- Environment file: `/opt/apps/gambit/.env`, mode `600`, owner `krang:krang`.
  Its contents were not read or reported.
- Database: `/opt/apps/gambit/data/gambit.db`, 1,118,208 bytes.
- Production Alembic revision: `0a1b2c3d4e5f`.
- Health: unavailable because the service is stopped.
- No Gambit/uvicorn process was found using this database. Another unrelated app uses
  its own checkout and port.
- DB WAL exists but is zero bytes; no DB opener was reported by `lsof`.
- Disk: 30 GB total, 15 GB available (52% used), ample for this database and backup.
- Existing backup directory contains multiple historical verified-size database files.
- `uv`: `/home/krang/.local/bin/uv`, version `0.11.32` under non-login SSH.
- The production database currently contains the five canonical achievement types and
  all `custom_emoji_id` values are null.

## 7. GambitAwards readiness

- Rating and Hall of Fame use HTML `<tg-emoji emoji-id="...">fallback</tg-emoji>` only
  when `custom_emoji_id` is numeric. Otherwise the escaped standard Unicode emoji is
  rendered.
- The same markup is compatible with current message/edit paths because those screens
  already use HTML parse mode. Names/titles are escaped independently.
- `scripts/sync_achievement_custom_emoji.py` requests the exact `GambitAwards` custom
  emoji sticker set and uses `Sticker.custom_emoji_id`, not `file_id`.
- Matching is exact after removing only U+FE0E/U+FE0F variation selectors. Missing
  values remain unchanged. Multiple IDs for one normalized Unicode emoji abort.
- Dry-run is the default. `--apply` validates all conflicts before mutations, changes
  only empty IDs, commits once, rolls back on error, and is idempotent.
- Existing IDs are never overwritten: a different pack ID is a fail-closed conflict.
- Standard emoji, achievement metadata, and achievement occurrences are untouched.

Post-deploy dry-run, which contacts Telegram but does not mutate the DB:

```bash
ssh -t dimension-x \
  'export PATH="$HOME/.local/bin:$PATH"; cd /opt/apps/gambit/backend && \
   uv run python ../scripts/sync_achievement_custom_emoji.py'
```

Stop if any required emoji is `missing`, any mapping is ambiguous, or any row is a
`conflict`. After explicit owner approval only:

```bash
ssh -t dimension-x \
  'export PATH="$HOME/.local/bin:$PATH"; cd /opt/apps/gambit/backend && \
   uv run python ../scripts/sync_achievement_custom_emoji.py --apply'
```

Then rerun dry-run; every mapped item should be `unchanged`. GambitAwards application
is deliberately outside `deploy-production.sh`.

## 8. Test results

Commands were run from `backend` unless noted:

| Check | Result |
| --- | --- |
| `uv run pytest -q` | `980 passed, 4 warnings in 132.83s` |
| Migration regression tests | `16 passed` |
| `uv run ruff check .` | clean |
| `uv run ruff format . --check` | 395 files already formatted |
| `uv run pyright app` | 0 errors, 0 warnings |
| `uv run python -m compileall -q app` | passed |
| `git diff --check` | clean |
| Fresh/snapshot/live-copy Alembic upgrade | passed |
| Alembic check on upgraded temporary DBs | no pending operations |
| Fresh/live-copy FK checks | clean |
| Fresh/live-copy integrity checks | `ok` |

The four warnings are existing Starlette deprecations for the old HTTP 422 constant;
they are unrelated to the release behavior.

Running `alembic check` against the intentionally untouched local dev database reports
that it is not at head. This is not a release failure; all authoritative checks were run
against isolated upgraded databases.

## 9. Blocking issues

1. Establish why production `gambit.service` is inactive and decide whether it should
   be restored before release or intentionally remain stopped until the release window.
2. Commit the complete intended release set, push it to `origin/main`, and rerun Git,
   migration-head, production-health, and deploy-script preflight against that SHA.
3. Obtain an explicit release approval after reviewing the final immutable diff.

## 10. Non-blocking risks

1. SQLite schema migrations are restore-based on interruption, not transactionally
   reversible.
2. The production unit is disabled, so it will not automatically start after a host
   reboot. This predates the release but should be an explicit operations decision.
3. A backup restore after post-release writes can lose registrations, tournament edits,
   results, rewards, or constructor variants created after the backup.
4. The deployment script fast-forwards code before creating the backup. If backup
   creation fails, the service process still has old code loaded but the checkout is at
   the new SHA; operators must not restart it until they deliberately resolve or revert
   the checkout.
5. Telegram custom emoji behavior needs a real post-deploy smoke test; tests safely use
   local fakes and send nothing to production users.

## 11. Exact deployment runbook

Do not execute this runbook until all blockers are cleared.

### A. Freeze and preflight (read-only)

```bash
cd /path/to/local/gambit-app
git status --short
git branch --show-current
git fetch origin main
git rev-parse HEAD
git rev-parse origin/main
git diff --check HEAD^..HEAD
cd backend
uv run alembic heads
```

Expected: clean local tree, `main`, local HEAD equals `origin/main`, exactly one head
`4e5f6a7b8c9d`. Stop if any condition differs.

```bash
ssh -T dimension-x '
  export PATH="$HOME/.local/bin:$PATH"
  cd /opt/apps/gambit
  git status --short
  git branch --show-current
  git rev-parse HEAD
  systemctl is-active gambit.service || true
  curl --fail --silent --show-error --max-time 5 http://127.0.0.1:8100/health || true
  cd backend && uv run alembic current
'
```

Expected before a normal release: clean production checkout, `main`, known old SHA,
known revision `0a1b2c3d4e5f`, and understood service state. Stop for dirty Git, unknown
revision, unexplained service failure, or another DB writer.

### B. Authoritative deployment (mutating)

From the clean local repository:

```bash
scripts/deploy.sh
```

This is the only normal deployment command. It performs:

1. production preflight;
2. `git fetch` plus fast-forward-only update;
3. SQLite online backup and backup integrity check;
4. `systemctl stop gambit.service`;
5. `uv sync`;
6. single-head check and `alembic upgrade head`;
7. revision verification;
8. service start and active check;
9. bounded HTTP health check;
10. post-start revision verification.

Any nonzero exit stops the release. A dependency/migration failure leaves the service
stopped. A health failure occurs after a start attempt and requires manual diagnosis;
the script does not automatically stop or roll back.

### C. Post-migration integrity (read-only)

```bash
ssh -T dimension-x '
  cd /opt/apps/gambit
  sqlite3 -readonly data/gambit.db "PRAGMA foreign_key_check; PRAGMA integrity_check;"
  sqlite3 -readonly data/gambit.db "
    SELECT COUNT(*) AS missing_variant FROM tournaments WHERE variant_id IS NULL;
    SELECT COUNT(*) AS missing_template_variant
      FROM weekly_tournament_templates WHERE variant_id IS NULL;
  "
  cd backend
  uv run alembic current
  systemctl is-active gambit.service
  curl --fail --silent --show-error --max-time 5 http://127.0.0.1:8100/health
'
```

Expected: no FK rows, `ok`, both missing counts zero, revision `4e5f6a7b8c9d`, service
active, and healthy endpoint. Stop before business smoke tests on any mismatch.

### D. Telegram and constructor smoke tests

Use a SUPERADMIN account and a future unused date. Do not close a real tournament.

1. Open `🏆 Турниры -> ⚙️ Конструктор`; verify the known families and variant cards.
2. Copy a variant, change one harmless rule, verify draft Back/Cancel behavior, and save.
3. Verify the new variant appears in calendar picker and weekly-template options.
4. Create a future tournament with it; verify family name/prefix and full details.
5. Verify player schedule and registration render and accept the new tournament.
6. In an isolated/test tournament only, complete check-in/results and preview close;
   verify scoring, KO/BKO, prize places, rewards, and history against the draft snapshot.
7. Archive the created variant; verify it disappears from new creation while the
   existing tournament remains readable.
8. Delete the future test tournament if eligible. Keep the immutable variant as an
   audit artifact or archive it.

### E. GambitAwards gate

Run the dry-run command in section 7. Record the five mappings and statuses. Obtain a
separate owner approval before `--apply`. After apply, rerun dry-run and manually open
Rating and Hall of Fame to verify custom rendering and Unicode fallback.

## 12. Rollback procedure

### Failure before service start and before new production writes

1. Keep `gambit.service` stopped.
2. Record the failed Git SHA, Alembic revision, logs, and backup path printed by the
   deployment script.
3. Preserve the failed database under a separate diagnostic filename.
4. Restore the verified pre-deploy backup to `data/gambit.db` while no writer is active.
5. Restore the previous Git SHA `dd08fa611f66ed69751e5ae614cd6eecd9acbd76` and run
   `uv sync` for that revision.
6. Confirm DB revision `0a1b2c3d4e5f`, FK/integrity checks, then start and health-check.

Representative supervised commands (paths must be replaced with the backup printed by
the failed deployment):

```bash
ssh -t dimension-x
cd /opt/apps/gambit
sudo systemctl stop gambit.service
cp data/gambit.db data/backups/gambit-failed-release-preserved.db
cp data/backups/<verified-predeploy-backup>.db data/gambit.db
git reset --hard dd08fa611f66ed69751e5ae614cd6eecd9acbd76
cd backend
uv sync
uv run alembic current
sqlite3 -readonly ../data/gambit.db 'PRAGMA foreign_key_check; PRAGMA integrity_check;'
sudo systemctl start gambit.service
sudo systemctl is-active --quiet gambit.service
curl --fail --silent --show-error http://127.0.0.1:8100/health
```

This is destructive recovery and requires explicit operator approval. Do not run an
Alembic downgrade as a substitute for restoring the coherent backup.

### Failure after new production writes

Do not automatically restore the backup: it would discard post-release registrations,
tournaments, results, rewards, and constructor data. Stop affected write paths or the
service, preserve the current DB, and choose one of:

- a forward code/migration fix;
- export/reconcile new rows into a restored database;
- a short maintenance window with explicit accepted data loss.

The choice requires product-owner approval after enumerating every post-backup write.
GambitAwards alone can normally be corrected forward by fixing IDs; it must not trigger
a whole-database restore.

## 13. Manual smoke-test checklist

- [ ] Production service state before release is understood.
- [ ] Final release SHA is on `origin/main` and production fast-forwards cleanly.
- [ ] Pre-deploy backup exists, is nonempty, and passes integrity check.
- [ ] Alembic reports the single target head `4e5f6a7b8c9d`.
- [ ] FK check is empty and integrity check is `ok`.
- [ ] Service is active and `/health` succeeds.
- [ ] `/start`, SUPERADMIN menu, rating, profile, and Hall of Fame render.
- [ ] Constructor lists all migrated families and variants.
- [ ] Copy/edit/save creates a new immutable variant without changing its source.
- [ ] New variant appears in calendar and weekly template pickers.
- [ ] Future tournament uses variant economy and runtime rules.
- [ ] Registration and check-in work for the new tournament.
- [ ] Result preview shows correct KO/BKO, bonus capability, and place multipliers.
- [ ] Test close/reward/history path is verified only on approved test data.
- [ ] Archived variant is unavailable for new creation but historical view remains.
- [ ] GambitAwards dry-run has no missing/ambiguous/conflicting mappings.
- [ ] Separate approval is recorded before GambitAwards `--apply`.
- [ ] Rating and Hall of Fame show custom emoji with Unicode fallback.

## 14. Final recommendation

**NO-GO** until the stopped production service is explained and the complete release is
committed, pushed, and re-audited as an immutable SHA. There are no additional code or
data blockers identified by local tests or by migration of the actual production DB
copy. Once the two operational blockers are cleared, use `scripts/deploy.sh`; do not
manually reproduce or reorder its migration sequence.
