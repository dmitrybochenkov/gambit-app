# Tournament Constructor Runtime Report

## Scope

Stage 3A switches rule reads and calculations for existing variant-bound tournaments to the
immutable `TournamentVariant` model. Tournament creation, calendar planning, Telegram and HTTP
contracts, lifecycle, publication delivery, rewards, and the legacy schema remain in place.

## Changed files

- `backend/app/db/repositories/tournament_variant_repository.py`
- `backend/app/services/tournament_runtime_rules.py`
- `backend/app/services/result_service.py`
- `backend/app/services/closed_tournament_correction_service.py`
- `backend/app/services/tournament_participant_service.py`
- `backend/app/services/tournament_publication_service.py`
- `backend/app/services/result_field_policy.py`
- `backend/app/services/result_rules.py`
- `backend/app/services/dto/results.py`
- `backend/tests/test_tournament_runtime_rules.py`
- `backend/tests/test_tournament_constructor_migration.py`

No migration was added in stage 3A.

## Rule-source map

| Runtime concern | Previous source | Variant-bound source |
| --- | --- | --- |
| Prize coefficients | `ScoringConfig.place_*_coefficient` | ordered `VariantPrizeRule` rows |
| Common multiplier | `TournamentTypeRule.points_multiplier` | `TournamentVariant.common_prize_multiplier` |
| Per-place multiplier | shared legacy multiplier plus a place list | each `VariantPrizeRule.multiplier` |
| KO/BKO capability and value | `KnockoutMode` plus `ScoringConfig` | independent enabled flags and values |
| Bonus capability | `TournamentTypeRule.supports_bonus_points` | `TournamentVariant.supports_bonus_points` |
| Economy | legacy economy/rebuy tables | ordered variant operations |

`TournamentVariantRepository` assembles a complete immutable `TournamentVariantSpec`, validates
its structure, and verifies its stored fingerprint. Partial or altered variant data fails closed.

## Transitional fallback

`TournamentRuntimeRulesResolver` selects one source atomically:

- `Tournament.variant_id IS NOT NULL`: only constructor tables are read;
- `Tournament.variant_id IS NULL`: the existing `ScoringConfig` and `TournamentTypeRule` path is
  adapted into the same runtime rules contract.

Values from the two sources are never mixed. Every fallback emits a diagnostic warning containing
only the tournament ID. The fallback is required until stage 3B makes new tournament creation bind
a variant.

## Converted services

- `ResultService`: capabilities, result-field validation, readiness, close preview, final close.
- `ClosedTournamentCorrectionService`: stored/draft views, field validation, preview and apply
  recalculation.
- `TournamentParticipantService`: result views and capabilities.
- `TournamentPublicationService`: result-publication KO capability; pre-close calculation already
  delegates to `ResultService`.

One pair of pure calculations is used by close and correction. Prize calculation is:

`fund × coefficient × common_multiplier × place_multiplier`, rounded with `ROUND_HALF_UP` to two
decimal places. Prize-rule count is not limited to five and coefficient sums are not constrained to
100%.

## Legacy unknown protection

The special legacy variant is readable and keeps authoritative stored result points available to
history, rating, statistics, and result views. It exposes no invented capabilities or rules.
Any operation requesting recalculation raises the existing controlled
`ResultInvalidTournamentTypeRuleError` before commit.

## Backfill compatibility

Stage 2 mapping is independent of tournament IDs and tournament dates. A newly created tournament
of an already audited old type receives that type's variant. The migration validates the complete
known type/configuration set and fails closed for unknown or modified configurations. Consequently,
deployment must use a current snapshot/preflight if production type configuration changes after the
08.10.2026 audit; this restriction is intentional rather than heuristic.

## Verification

- Runtime and result focused tests: 55 passed.
- Correction/close focused tests: 17 passed.
- Rewards/publication/architecture focused tests: 40 passed.
- Constructor runtime and migration tests: 10 passed.
- Migrated production snapshot: all 668 CLOSED non-legacy result rows reproduce both tournament
  and KO points through the production runtime resolver.
- Historical 2,857 stored result rows are not mutated by stage 3A.
- Full suite: 948 passed, with 4 pre-existing Starlette deprecation warnings.
- Ruff and Ruff format: clean.
- Pyright: 0 errors.
- Alembic: one head (`1b2c3d4e5f6a`), no new upgrade operations detected.
- `git diff --check`: clean.

## Known limitations and stage 3B

- New tournaments created by the unchanged planning flow still have `variant_id = NULL` and use the
  isolated fallback.
- Presentation retains the legacy `knockout_mode` field for compatibility. Runtime authorization
  and calculation use independent KO/BKO flags, including BKO-only variants.
- Constructor economy is loaded by the common repository contract but schedule/type presentation
  remains on the old tables until stage 3B.
- Old ORM models and tables remain required during the transition.

Stage 3B must bind variants during every tournament-creation path, switch constructor/editor reads,
remove the fallback only after all active/future tournaments are bound, and then plan a separate
contract migration before any legacy-schema removal.

## Deployment prerequisites

1. Re-run the stage 2 migration against a fresh copy of the latest production database.
2. Confirm every existing tournament is bound and score equivalence remains exact.
3. Confirm no unknown or modified old type configuration has appeared.
4. Back up SQLite and stop the service for the batch migration according to the current deployment
   procedure.
5. Deploy migration and runtime code together; do not serve variant-reading code before the expand
   migration completes successfully.
