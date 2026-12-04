# Database

## Engine And Configuration

Production uses SQLite through SQLAlchemy 2 and aiosqlite. Unless
`DATABASE_URL` is set, the database path is the repository-root
`data/gambit.db`, calculated from the installed application source rather than
the process working directory.

Useful local commands:

```bash
cd backend
uv run alembic heads
uv run alembic current
uv run alembic check
uv run alembic upgrade head
```

Use an explicit temporary `DATABASE_URL` for migration experiments. Never run
tests or migration validation against the development or production database.

## Clean Installation

A new Gambit database is initialized without imports or snapshots:

```bash
git clone <repository-url> gambit-app
cd gambit-app
cp .env.example .env
cd backend
uv sync --extra dev
uv run alembic upgrade head
uv run python -m app.cli.create_initial_superadmin \
  --telegram-id <id> \
  --display-name "<name>"
uv run uvicorn app.main:app --host 127.0.0.1 --port 8100 --reload
```

The migration chain creates the scoring configurations, dated/open-ended
seasons, legacy compatibility format data, constructor families and immutable
variants, economy/prize/reward rules, weekly template, and achievement-type
metadata. It does not create users, tournaments, registrations, results, issued
rewards, or achievements.

`create_initial_superadmin` is an explicit one-time operation for a database
whose `users` table is empty. An identical retry is safe, but any other existing
user state is rejected without mutation. The command cannot promote users and
must not be used to recover administrative access to an existing installation.

## Current Schema Areas

### Identity And Seasons

- `users`: player/actor identity, Telegram binding, role, status, gender.
- `registration_requests`: registration and account-link review lifecycle.
- `seasons`: date boundaries, statistics visibility, default scoring config.
- `scoring_configs`: versioned legacy/compatibility scoring values.

### Tournament Constructor

- `constructor_tournament_types`: mutable family metadata and active prefix.
- `tournament_variants`: immutable variant identity, fingerprint, capabilities,
  multipliers, archival and legacy flags.
- `economy_operations`: reusable entry/rebuy/addon values.
- `variant_operations`: ordered economy rows for one variant.
- `variant_prize_rules`: coefficient and multiplier per prize place.
- `variant_reward_rules`: prize-stack chip amount and validity per place.

Compatibility tables remain during the transition:

- `tournament_types`;
- `tournament_type_rules`;
- `tournament_economy_configs`;
- `tournament_rebuy_configs`.

Variant-bound runtime calculations do not use these old rule tables. The bridge
`tournament_variants.legacy_tournament_type_id` and nullable legacy FKs preserve
old identities and safe fallback/downgrade boundaries.

### Tournament Lifecycle

- `weekly_tournament_templates`: weekday defaults bound to variants.
- `tournaments`: dated occurrences and immutable variant binding.
- `tournament_registrations`: intent to attend.
- `tournament_results`: check-in/result facts and persisted points.
- `tournament_photos`: ordered Telegram photo references.
- `tournament_combinations`: independent combination occurrences.
- `tournament_publications`: content-hash publication idempotency.
- `player_rewards`: issued/redeemed prize-stack bonuses and reminder state.

### Achievements

- `achievement_types`: canonical metadata by stable achievement kind.
- `hall_of_fame_achievements`: awarded occurrences.
- `hall_of_fame_photos`: ordered season photo references.

## Important Constraints

- `users.telegram_id` is unique when non-null; display names are not unique.
- At most one season is open ended.
- `tournaments.date` is unique.
- Tournament status is only `active` or `closed`.
- A non-null tournament fund is positive and divisible by 10.
- New tournaments and templates may have a null legacy type FK but must use a
  valid variant in supported creation flows.
- Variant number and fingerprint are unique within a constructor family.
- A non-legacy variant has one entry, at most one addon, contiguous ordered
  rebuys, and contiguous unique prize places.
- Prize coefficients/multipliers are nonnegative and need not sum to 1.
- Reward rules reference an existing prize place and have positive amount and
  validity.
- One player has one result per tournament; duplicate positive places are
  rejected by runtime validation rather than historical DB uniqueness.
- Combination rows are not unique by player/type/rank; every occurrence has its
  own ID.
- Reward issuance is unique by source tournament/player/type. Redemption is
  unique by player/business day and has all-or-none redemption fields.
- Hall of Fame singleton kinds use partial uniqueness; repeatable kinds do not.

## Constructor Migration History

The constructor transition is intentionally expand-first:

| Revision | Permanent effect |
| --- | --- |
| `1b2c3d4e5f6a` | Creates constructor families, variants, economy/prize tables, nullable tournament binding, and deterministic historical backfill. |
| `2c3d4e5f6a7b` | Binds weekly planning/templates to variants. |
| `3d4e5f6a7b8c` | Adds immutable variant reward rules and deterministic backfill. |
| `4e5f6a7b8c9d` | Allows variant-only tournament/template creation by making legacy type FKs nullable. |

The backfill preserves old IDs and result rows, maps by stable old type identity
and exact configuration rather than date or new SQLite IDs, and creates a
special `legacy_unknown` variant without fabricated rules. Constructor
fingerprints include reward rules. Downgrades fail closed when current data
cannot be represented by the preceding contract.

## Other Significant History

- User identity was consolidated from the former player model into `users`.
- Season lifecycle became date driven.
- `TournamentResult` became the check-in and result row.
- Tournament status was restricted to ACTIVE/CLOSED; cancellation deletes an
  eligible future row.
- Tournament fund replaced the old points-pool name and remains nullable for
  imported closed history.
- Combination rank was added, then uniqueness by player/type was removed so
  repeated occurrences are preserved.
- Player rewards, reminder state, Hall of Fame occurrences/photos, and
  achievement metadata were added through data-preserving migrations.
- Hall of Fame legacy winner columns/table were removed only after occurrence
  backfill and fail-closed downgrade guards.

Already-applied migrations are immutable. Do not edit them to change a current
contract; create a new revision.

## Migration Policy

Every schema change must:

1. start from exactly one current head;
2. support a populated database, not only a fresh install;
3. preserve stable IDs and unrelated rows;
4. validate assumptions before writes and fail closed on ambiguity;
5. avoid formulas or business logic duplicated as ad hoc SQL when an explicit
   maintenance operation is safer;
6. define downgrade behavior honestly, including refusal when data cannot be
   represented;
7. include focused migration tests for fresh and production-like data.

For SQLite batch recreation, stop writers and create a verified SQLite
`.backup` first. Validate both the backup and migrated DB:

```sql
PRAGMA foreign_key_check;
PRAGMA integrity_check;
```

Expected results are no FK rows and `ok`.

## Historical Data Guarantees

Imported `legacy_unknown` tournaments intentionally have no reconstructed
variant rules or fund. Their persisted result points are authoritative. Reads,
ratings, profiles, and history remain available; recalculation/correction that
requires unknown rules fails closed.

Historical constructor migrations were validated against production snapshot
copies for row/ID preservation and score equivalence. Snapshot-specific counts
belong in test fixtures or release evidence, not in this permanent schema
contract.

## Removed Runtime Tables

Historical migrations removed obsolete tables including `players`,
`admin_prompts`, `tournament_participants`, `tournament_result_drafts`, result
submission/review tables, and `season_hall_of_fame`. Do not reintroduce them as
compatibility shortcuts.
