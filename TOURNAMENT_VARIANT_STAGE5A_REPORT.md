# Tournament Variant Stage 5A Report

## Result

Stage 5A switches supported runtime creation and read paths to
`ConstructorTournamentType` + immutable `TournamentVariant`.
Constructor-only variants no longer require a `tournament_types` row.

New tournaments and weekly-template rows are written with `variant_id` and a
NULL legacy `tournament_type_id`. Existing rows remain intact.

## Migration

- Revision: `4e5f6a7b8c9d`
- Parent: `3d4e5f6a7b8c`
- Makes `tournaments.tournament_type_id` nullable.
- Makes `weekly_tournament_templates.tournament_type_id` nullable.
- Does not delete or rewrite legacy tables, bridge columns, results, rewards,
  registrations, or historical tournament rows.
- Downgrade fails before schema mutation when variant-only rows cannot be
  represented by the old NOT NULL contract.

## Runtime changes

- Calendar picker lists all non-archived, non-legacy variants, including rows
  with `legacy_tournament_type_id IS NULL`.
- Calendar create/change/autofill and weekly templates use `variant_id`.
- Telegram callback and calendar draft DTO contracts distinguish `variant_id`
  from transitional `tournament_type_id`.
- Privileged HTTP planning payloads and responses expose `variant_id`; the
  selectable endpoint is `/api/v1/admin/planning/variants`.
- Format availability is now variant archival. Disabling a variant removes it
  from active weekly templates but does not alter existing tournaments.
- Economy, KO/BKO capability, bonus capability, scoring, prize-place rules,
  and reward rules are read from the immutable variant for every bound
  tournament.
- Current family name, description, and prefix come from
  `constructor_tournament_types`, including historical/profile/reward views.
- Registrations, profiles, history, schedule/publication data, and reward
  notifications use constructor metadata for bound tournaments.
- Rating-history import binds newly imported `legacy_unknown` tournaments to
  the unique existing legacy variant and fails closed if that variant is
  missing or ambiguous.

## Transitional compatibility until Stage 5B

- Legacy schema, repository, bridge, and old FK columns remain present.
- A tournament whose `variant_id` is actually NULL still has an explicit
  read-only legacy rules/presentation fallback. Variant-bound tournaments
  never use that fallback.
- Calendar format help carries separate `variant_id` and legacy
  `tournament_type_id` identities so an unbound historical row remains
  inspectable without confusing the two ID namespaces.
- `Tournament.scoring_config_id` remains for old-schema compatibility, but
  variant-bound result calculations use variant rules.
- Historical one-off September schedule/recalculation scripts still describe
  the legacy release procedure and must not be reused as current tournament
  creation entrypoints. Supported calendar/template creation is variant-based.
- Legacy tables and the bridge can be removed only in Stage 5B after production
  confirms there are no NULL `variant_id` rows and retired scripts are removed
  or replaced.

## Tests

Coverage added or strengthened for:

- constructor-only variant picker visibility;
- calendar creation without a legacy FK;
- immutable economy after family rename;
- current family name/prefix in historical presentation;
- variant archival and preservation of an existing tournament;
- variant-based weekly template, rotation, and autofill writes;
- explicit variant IDs in Telegram and HTTP transport contracts;
- migration preservation on a production snapshot copy;
- fail-closed downgrade with variant-only tournament/template rows;
- rating-history import binding to `legacy_unknown` variant;
- variant-based runtime scoring, KO/BKO, rewards, correction, publication,
  profile, and registration paths through the existing suites.

## Production snapshot validation

Source snapshot:
`/Users/krang/Projects/gambit-app/gambit-production-snapshot.db`

The source was read only. Its SHA-256 before and after validation was:
`b03ada740db4a1719b626bce20786c26249db0a8033b5d316fe411c9d7857506`.

A separate temporary copy upgraded from `0a1b2c3d4e5f` to
`4e5f6a7b8c9d` with:

- tournaments: 184 -> 184;
- tournament results: 2,857 -> 2,857;
- registrations: 283 -> 283;
- player rewards: 96 -> 96;
- tournaments without variant: 0;
- weekly templates without variant: 0;
- `PRAGMA foreign_key_check`: no rows;
- `PRAGMA integrity_check`: `ok`.

The migration regression test compares complete preserved rows (including IDs)
for tournaments, results, registrations, rewards, Hall of Fame achievements,
and weekly templates.

## Files added for Stage 5A

- `backend/alembic/versions/4e5f6a7b8c9d_allow_variant_only_planning.py`
- `backend/tests/test_tournament_variant_only_planning_migration.py`
- `TOURNAMENT_VARIANT_STAGE5A_REPORT.md`

Stage 5A also updates the existing planning, tournament presentation,
registration/profile/history/reward repositories and services, Telegram/API
transport contracts, test fixtures, calendar/runtime tests, and
`scripts/import_rating_history.py`.

## Readiness for Stage 5B

The runtime is ready to operate constructor-only variants. Stage 5B should be
gated by a production query proving all tournaments and active weekly templates
have `variant_id`, followed by removal of the explicit fallback, retired legacy
maintenance paths, old FKs/configuration tables, and bridge columns.

Final validation results are recorded in the task report after the final run.
