# Architecture

This document describes the current production architecture. Contributor rules
and non-negotiable guardrails are in
[development-contract.md](development-contract.md).

## Runtime

FastAPI owns the process lifespan. Startup configures the Telegram webhook and
the reward-reminder scheduler; shutdown closes the bot and SQLAlchemy engine.
The application exposes:

- `GET /health`;
- `POST /webhooks/tg` for aiogram updates;
- versioned player and privileged routes under `/api/v1`.

The repository reserves `site/` and `webapp/`, but neither browser frontend is
implemented or served by the current runtime.

Production uses one systemd service and one SQLite database. Caddy terminates
public HTTPS and proxies to `127.0.0.1:8100`.

## Layers

```text
Telegram handler             HTTP route/dependency
        \                         /
         -> application service <-
                    |
              repository
                    |
          SQLAlchemy ORM / SQLite
```

### Transport

Telegram handlers and HTTP routes parse transport input, call an application
use-case, map typed errors, and render DTOs. They must not query SQLAlchemy,
calculate scoring, own transactions, or trust client-supplied actor identity.

Telegram presentation is split by scenario under `handlers/`, `keyboards/`,
`texts/`, and `formatters/`. FSM stores transport-local drafts and navigation
context; durable business state remains in services and the database.

### Application Services

Services own public use-cases, authorization, transaction boundaries, and
coordination of domain rules and repositories. Major boundaries include:

- `RegistrationService` and `RegistrationReviewService`;
- `TournamentPlanningService`, `TournamentConstructorService`, and
  `SeasonService`;
- `TournamentCheckInService` and `TournamentParticipantService`;
- `ResultService` and `ClosedTournamentCorrectionService`;
- `TournamentCombinationService`, `TournamentPhotoService`, and
  `TournamentPublicationService`;
- `PlayerRewardService`;
- `RatingService`, `ProfileService`, and `UserStatisticsService`;
- `HallOfFameManagementService`;
- `AdminManagementService`, `UserAccessService`, and `UserRenameService`;
- `MediaReadService` for browser-safe Telegram media reads.

Services return immutable DTOs from `app/services/dto`; ORM objects do not
cross into presentation code.

### Domain

Pure validation, enums, codecs, and calculations live in `app/domain` and
small rule modules. Important examples are constructor validation/fingerprints,
result-field capability policy, scoring calculations, achievement hierarchy,
business-day resolution, and prize-multiplier parsing.

### Repositories

Repositories accept an existing `AsyncSession`, perform persistence queries,
and may flush. They do not create sessions, commit, call services, or encode
transport behavior. Architecture tests guard these boundaries.

## Transactions And Side Effects

One mutation use-case owns one session and one commit/rollback boundary.
Repositories participating in it share that session.

Critical SQLite read-then-write use-cases acquire a database write reservation
before authorization and authoritative state reads. This serializes result
editing/close, correction apply, check-in, participant deletion, and reward
redemption across independent processes without relying on in-memory locks.

Atomic examples include:

- registration-review decisions;
- check-in plus optional gender completion and reward redemption;
- tournament close, scoring, and initial reward issuance;
- CLOSED correction apply plus rescoring and reward reconciliation;
- constructor variant creation with all immutable child rows;
- calendar creation, template changes, and season timeline changes.

Telegram notifications are normally best effort after commit. A failed delivery
does not undo a successful mutation. Notification ports carry semantic data;
application services do not depend on aiogram types.

Telegram intentionally uses `MemoryStorage` for FSM state and requests
`drop_pending_updates=True` when installing the webhook. FSM drafts therefore do
not survive process restarts, and updates queued while the bot is offline are
discarded when the webhook is reinstalled.

## Authorization And Identity

`AccessPolicy` is authoritative. Every public administrative service method
accepts canonical internal `users.id` and checks active status and role inside
the service. Telegram handlers resolve `from_user.id` through
`UserAccessService`; HTTP obtains `AuthenticatedActor.user_id` from verified
Telegram Mini App `initData`.

`telegram_id` is transport metadata. It is intentionally used for onboarding,
account linking, and Telegram delivery, but not as the application authorization
identity. UI visibility is never an authorization boundary.

## Tournament Configuration

`ConstructorTournamentType` is mutable family metadata: name, description,
calendar prefix, and archival state. `TournamentVariant` is the immutable rule
identity for economy, KO/BKO, bonus capability, scoring multipliers, prize
places, and rewards. The canonical fingerprint covers the complete rule spec.

New calendar and weekly-template operations select `variant_id`. A created
tournament keeps that binding. Current family metadata may change presentation,
but historical calculations resolve the immutable variant snapshot.

Legacy tournament tables and compatibility FKs still exist. They support
unbound historical rows and safe migration/downgrade boundaries; they are not
the rule source for variant-bound tournaments. `legacy_unknown` exposes stored
historical results without fabricated rules and fails closed for recalculation.

## Results, Close, And Correction

Check-in creates `TournamentResult`; registration alone does not. Result
capabilities come from the tournament's runtime variant rules. Close readiness
validates required places and other format requirements. Required prize places
are capped by actual checked-in result rows, so no-show registrations do not
require fictitious participants.

Normal close calculates points and rewards atomically. Public publication is a
separate idempotent operation.

CLOSED correction uses a staged contract:

```text
begin immutable draft
-> edit proposed fund/results/players
-> preview and stale validation
-> explicit apply
-> commit
-> best-effort notifications
```

Draft editing never writes result rows. Apply revalidates the authoritative
closed tournament, recalculates through shared rules, reconciles rewards, and
preserves publication semantics. Telegram supports arbitrary nonnegative manual
bonus-point input in both open result entry and CLOSED correction.

## Rewards

Variant reward rules currently support `prize_stack_bonus` with place, chip
amount, and calendar-day validity. Close issues one source reward per eligible
player. Check-in can redeem an active reward in the same transaction as result
creation. CLOSED correction reconciles source rewards, including warnings for
already used rewards. Expiration reminders are scheduled and idempotent.

## Hall Of Fame

`hall_of_fame_achievements` is the occurrence source of truth.
`achievement_types` contains canonical title, standard emoji, and optional
Telegram custom emoji ID. Domain/API identity is the stable kind, never emoji.

The canonical hierarchy is:

1. `grand_season`
2. `rating_winner`
3. `ko_rating_winner`
4. `grand_month`
5. `grand_knockout`

Singleton and repeatable occurrence constraints are enforced independently.
Chronological profile/history views may intentionally order occurrences by
award date instead of hierarchy.

## HTTP API

The HTTP API is a second adapter over shared services. Player routes expose
bootstrap, schedule/registration, ratings, profile, history, Hall of Fame,
rewards, and browser media. Privileged routes cover registration review,
planning, seasons, check-in/participants, live results and combinations,
tournament close/correction, users, and Hall of Fame management.

Authentication uses:

```http
Authorization: tma <raw Telegram WebApp initData>
```

The backend verifies signature and age. Application/auth errors use the stable
top-level shape:

```json
{"error": {"code": "forbidden", "message": "..."}}
```

Browser media endpoints stream content through the configured Telegram bot;
Telegram `file_id` values are not exposed as public browser URLs.

## Time And Scheduling

Domain date decisions use `Clock`, `ClubClock`, or `FixedClock`. The tournament
business day changes at `TOURNAMENT_DAY_START_HOUR` in `CLUB_TIMEZONE`.

The calendar is the scheduling surface. Manual create, editable autofill,
template autofill, week approval, variant change, and deletion all re-read
authoritative state before mutation. One tournament per date is enforced in the
service and by `uq_tournaments_date`. Weekly templates are defaults only;
changing a template never changes an existing tournament.
