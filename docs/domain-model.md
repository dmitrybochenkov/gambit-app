# Domain Model

This document records current entities and business invariants. Database-level
details are in [database.md](database.md).

## User And Access

`User` is the canonical player and actor identity.

- `telegram_id` is nullable for imported/offline users and unique when present.
- Display names are canonical presentation data but are not identity and may be
  duplicated for historical users.
- Status is `active` or `blocked`; role is `player`, `admin`, or `superadmin`.
- ADMIN and SUPERADMIN users remain eligible to play.
- Gender is nullable (`male`/`female` when known), is never inferred, and can be
  completed during check-in.

Administrative services authorize by internal `User.id`. Telegram IDs remain
transport identifiers for linking and delivery.

## RegistrationRequest

A request is either a new-player registration or a request to link Telegram to
an existing user. It moves from `pending` to `approved` or `rejected`.
SUPERADMIN review decisions are claimed and committed atomically. Notifications
use the committed outcome and are sent best effort after commit.

## Season And ScoringConfig

Seasons are date ranges. Lifecycle is derived from `starts_at`, `ends_at`, and
the club business date; no mutable season status exists. At most one season is
open ended. `is_statistics_visible` controls public statistical visibility.

`ScoringConfig` remains a versioned compatibility and season-default record.
Variant-bound tournament calculations use immutable variant rules. A
tournament keeps its own `scoring_config_id` for historical compatibility.

## Tournament Family And Variant

`ConstructorTournamentType` is the family:

- mutable `name` and `description`;
- mutable compact `calendar_prefix`;
- `is_archived` availability state.

An active prefix is unique. Renaming a family changes current presentation but
does not modify variant IDs or game rules.

`TournamentVariant` is an immutable configuration occurrence:

- family and positive `variant_number`;
- complete SHA-256 semantic `fingerprint`;
- KO and BKO enablement with independent point values;
- bonus-point capability;
- common prize multiplier;
- archival and `legacy_unknown` flags.

Within one family, variant number and fingerprint are unique. New variants are
created from a full source snapshot, must differ from it, and are inserted
atomically. Existing variants are archived rather than edited.

### Economy

`EconomyOperation` deduplicates an operation by `(kind, fee_rub, chips)`.
`VariantOperation` gives it variant ownership and position.

- Every non-legacy variant has exactly one entry at position 1.
- Addon is optional and, when present, is position 1.
- Rebuys are ordered, repeatable, and contiguous from position 1.
- Fees are nonnegative; chip amounts are positive.

### Prize Rules And Scoring

Each `VariantPrizeRule` has a unique positive place, nonnegative coefficient,
and nonnegative place multiplier. Places are contiguous from 1. Coefficients
are independent multipliers of the tournament fund and are not required to sum
to 100%.

For a prize result, tournament points are calculated from:

```text
tournament_fund
  * place coefficient
  * variant common multiplier
  * place multiplier
```

The calculation rounds with `ROUND_HALF_UP` to two decimals. KO and BKO points
come from independent variant flags/values. `bonus_points` is a nonnegative
integer entered as a result fact and contributes directly to total points.

The special `legacy_unknown` variant has no invented economy, prize, reward, or
KO rules. Stored imported points remain readable, but operations requiring
recalculation fail closed.

### Reward Rules

`VariantRewardRule` currently represents only `prize_stack_bonus` behavior:

- unique place within a variant;
- positive chip amount;
- positive validity in calendar days;
- place must exist in the variant's prize rules.

An empty rule set means no automatic rewards. Reward rules are part of the
variant fingerprint and therefore historical semantics.

## Tournament

A `Tournament` is one scheduled occurrence:

- exactly one calendar date;
- season and compatibility scoring config;
- immutable `variant_id` for current runtime rules;
- nullable legacy `tournament_type_id` during transition;
- status `active` or `closed`;
- `registration_open` independent from publication;
- nullable `tournament_fund`.

One tournament per date is enforced by service validation and a DB unique
constraint. Live close requires a positive fund divisible by 10. Imported
legacy closed tournaments may retain `NULL` because their saved points are
authoritative.

New calendar and weekly-template creation use selectable, non-archived,
non-legacy variants. Archiving a variant prevents future selection and removes
it from active templates without rewriting existing tournaments.

## WeeklyTournamentTemplate

Templates bind weekday and rotation order to `variant_id`; the legacy type FK
is nullable compatibility data. They are defaults for future planning only.
Autofill creates a draft/preview and revalidates before apply. Sunday rotation
is deterministic from active rows and existing calendar history.

## TournamentRegistration And Check-In

`TournamentRegistration` records intent to attend. It is not a result and is
not deleted when a normally registered player checks in.

Check-in creates one `TournamentResult` with source:

- `registered`;
- `walk_in_existing`;
- `walk_in_new`.

Registered candidates are registrations minus existing results. Optional
gender completion, optional reward redemption, and result creation are atomic.
Repeated check-in is idempotent.

Only checked-in result rows count as participants. If five players register and
three check in, close requires places 1-3, not fictitious places 4-5. A mistaken
OPEN check-in can be removed by SUPERADMIN before close; that operation removes
the result and scoped registration/combinations but never the `User`.

## TournamentResult

The row is both check-in evidence and the final result:

- player and source;
- optional place;
- KO/BKO counts;
- nonnegative integer bonus points;
- persisted tournament and knockout points;
- audit actor/timestamps.

One player has at most one result per tournament. Live validation rejects
duplicate positive places and requires every configured prize place up to the
actual participant count. Total points are tournament points + knockout points
+ bonus points.

## Close And Publication

Close readiness validates participants, required fields, capabilities, fund,
and photos. Successful close atomically calculates result points, issues
variant-configured rewards, and changes status to `closed`. Player reward
notifications occur after commit and are best effort.

Schedule and result publication are separate from approval, registration-open,
and close. `TournamentPublication` records destination and content hash so an
unchanged publication is idempotent.

## CLOSED Correction

CLOSED correction is a staged SUPERADMIN use-case. The immutable draft contains
original and proposed fund/result snapshots. Editing place, KO, BKO, bonus,
players, or fund changes only the draft. Telegram bonus input accepts any
nonnegative integer, including zero and values above 15.

Preview validates draft freshness and shows result/reward changes. Explicit
apply revalidates, recalculates through the source variant, reconciles rewards,
commits atomically, and then sends best-effort notifications. Used rewards can
produce warnings; correction does not silently alter publication state.

## PlayerReward

`PlayerReward` records a concrete `prize_stack_bonus` occurrence:

- player, source tournament/place, chips, issue date, and validity;
- optional complete redemption state;
- optional expiration-reminder timestamp.

Issuance is unique per source tournament, player, and reward type. At most one
reward may be redeemed by a player per business day. Redemption is part of the
check-in transaction. Correction derives desired rewards from the source
tournament's immutable rules and preserves lifecycle semantics.

## TournamentCombination

Each row is an independently identified achievement event with type
`four_of_a_kind`, `straight_flush`, or `royal_flush`. Four of a kind stores an
optional rank; other types must not. Identical type and rank occurrences may be
recorded repeatedly for the same player and tournament. Deletion addresses one
row by ID, and publication preserves duplicates in deterministic order.

## Photos And Browser Media

Tournament and Hall of Fame photos store Telegram file identifiers and stable
ordering. Telegram uses them directly. Browser routes fetch and stream content
through the bot adapter; raw file identifiers are not browser URLs.

## Hall Of Fame

`HallOfFameAchievement` is the canonical occurrence. It stores player, season,
stable kind, and `awarded_at`. `AchievementType` stores canonical title,
standard emoji, and nullable `custom_emoji_id`.

Canonical hierarchy:

1. `grand_season` - 💍 Победитель Grand Season
2. `rating_winner` - 🏆 Победитель Season Rating
3. `ko_rating_winner` - 💥 Победитель KO Season Rating
4. `grand_month` - 🏅 Победитель Grand Month
5. `grand_knockout` - 🥊 Победитель Grand Knockout

Singleton kinds are unique per season; repeatable Grand Month and Grand
Knockout occurrences retain independent IDs. Hierarchical legends use the
canonical order. Player history may use chronological order where explicitly
intended. Custom emoji are Telegram presentation metadata, not domain identity.

## Historical Import

Rating-history import creates closed `legacy_unknown` tournaments bound to the
unique unknown variant. Source result point columns are authoritative and are
never reconstructed from a missing fund. Import is dry-run by default,
transactional, idempotent, and fail-closed for unresolved identities or
incompatible schema/data.
