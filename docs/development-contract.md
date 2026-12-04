# Development Contract

This is the working contract for human contributors and coding agents. It
describes current behavior and enforceable boundaries, not a feature plan.

## Source Of Truth

Use the current code, tests, ORM models, Alembic chain, and production runbooks
as authoritative. Historical reports and task descriptions are evidence only.
Do not describe planned behavior as implemented.

## Layer Boundaries

Runtime dependencies flow in this direction:

```text
Telegram / HTTP transport -> DTO -> application service -> repository -> ORM / SQLite
```

Transports parse input, resolve transport identity, call services, map typed
errors, and render DTOs. They must not query SQLAlchemy, construct ORM rows, or
reimplement authorization and business filtering.

Application services own use cases, authorization, transaction boundaries, and
cross-repository orchestration. Public methods return DTOs or semantic outcomes,
not ORM objects. A service must not reach into another service's private state or
use `AsyncSession` as a general public service-to-service protocol.

Repositories receive an existing session, own query/persistence details, and do
not commit, roll back, call services, or encode transport presentation.

ORM models represent persistence. Pure domain rules and immutable constructor
contracts must remain independent of Telegram, HTTP, and SQLAlchemy sessions.

## Transactions And Side Effects

One public mutation use case owns one coherent transaction. The owning service
opens the session, flushes when generated IDs are required, and commits or rolls
back. Repositories never complete transactions.

Notifications and other external effects run only after the required database
commit. They are currently best effort: delivery failure does not undo a
successful mutation. There is no durable notification outbox or retry queue.
Publication is a separate explicit use case and must not be coupled implicitly
to close, correction, or approval.

## Identity And Authorization

Application authorization uses internal `users.id` through `AccessPolicy`.
Transport code resolves Telegram identity before calling shared services.
Telegram IDs remain valid for authentication, account linking, onboarding, and
delivery, but are not application actor IDs.

HTTP trusts only verified Telegram Mini App initData. Never accept a client
supplied `user_id`, `telegram_id`, or role as authority. Hiding a button is a UX
choice; every privileged service mutation still performs its own authorization.

Naming:

- `telegram_id`: external Telegram identity;
- `user_id`: internal `users.id` in identity/access contexts;
- `player_id`: internal `users.id` in gameplay contexts.

## Time

Inject `Clock` and use `resolve_tournament_day()` for game-day decisions. Do not
use `date.today()` or `datetime.now()` directly in domain behavior. The business
day begins at `TOURNAMENT_DAY_START_HOUR` in `CLUB_TIMEZONE`.

`Settings` and the root `.env.example` form one environment contract. Every
supported Settings field must appear in the template, and every active template
key must map to a Settings field. Changes to either side require a regression
test proving this synchronization. Tests must provide required environment
values explicitly and must not depend on a developer's local `.env`.

## Telegram And FSM

Unconfirmed multi-step input belongs in aiogram FSM; the database stores only
confirmed facts. FSM drafts are intentionally ephemeral across bot restarts.
Stale callbacks and missing draft state must fail through controlled paths and
must not mutate state.

Deactivate superseded inline keyboards when a flow advances. Telegram cleanup
is best effort and must not invalidate an accepted business transaction.
Handlers use concrete role/scenario keyboard, formatter, and text modules; do
not recreate broad flat facades.

## HTTP API

The `/api/v1` API is another adapter over the same application services. It
returns semantic schemas, not ORM objects or Telegram-only presentation. API
errors owned by the application use the top-level shape:

```json
{"error": {"code": "conflict", "message": "..."}}
```

Stable application codes include `unauthorized`, `forbidden`, `not_found`,
`validation_error`, and `conflict`. Telegram `file_id` values are not browser
media URLs; browser media is exposed through the dedicated read-only adapter.

## Tournament Constructor

`ConstructorTournamentType` owns mutable family metadata. `TournamentVariant`
owns an immutable rule snapshot: economy operations, scoring capabilities,
prize rules, and reward rules. Fingerprints prevent equivalent duplicates
within a family. Editing means creating a new variant, never rewriting a variant
used by historical tournaments.

Runtime planning, scoring, close, correction, and reward evaluation use the
bound variant. `legacy_unknown` remains readable but has no fabricated rules and
cannot be recalculated or manually planned. Legacy type/rule tables remain only
as a migration compatibility boundary until the documented cleanup criteria are
met.

## Results And Correction

`TournamentResult` is both the check-in/participation record and the final result
record. One player has at most one result per tournament. Registrations are
separate attendance intent and are not deleted by check-in.

Normal close validates all checked-in participants, calculates points from the
bound variant, closes atomically, and issues configured rewards in the same
transaction. Absent registered players receive no result, points, statistics,
or rewards.

CLOSED correction is staged: create canonical draft, edit proposed persisted
fields, preview the complete delta, then apply atomically with stale-state
validation. Reward reconciliation is part of apply; player notifications happen
after commit. Unsupported or legacy-unknown recalculation fails closed.

## Current Domain Guardrails

- `Tournament.date` is unique.
- Tournament status is `active` or `closed`; cancellation deletes eligible
  future tournaments instead of adding a status.
- `tournament_fund` may be null for imported historical tournaments; live close
  requires the configured valid fund semantics.
- Live result editing rejects duplicate assigned positive places even though
  historical persistence can contain ties.
- Poker combinations are independent occurrences identified by row ID; repeated
  identical type and rank are valid.
- Prize-stack rewards come from immutable variant reward rules and retain their
  issued/used/cancelled history.
- Hall of Fame occurrences are canonical achievement history. Repeated kinds
  remain separate where allowed and are addressed by occurrence ID.

## Database And Migrations

Never edit an applied Alembic migration. Add a new revision, preserve one linear
head, and make data migrations deterministic and fail closed. Do not infer
historical identity from mutable labels, dates, or SQLite-assigned numeric IDs.

SQLite schema changes that recreate tables must preserve IDs, FKs, checks,
indexes, and data. Validate schema work on both a fresh database and a copy at
the previous production revision. Never run migration experiments against the
development or production database.

## Git And Scope

Work may start from a dirty tree. Do not revert or reformat unrelated user work.
Keep changes inside the requested ownership boundary and avoid opportunistic
refactors. Do not commit, push, deploy, alter production, or send real Telegram
messages unless explicitly authorized.

Do not commit databases, WAL/SHM files, backups, `.env`, secrets, generated
reports, or temporary validation artifacts.

## Validation

Use targeted checks while developing, then run the tier required by the change.
The canonical tiers and commands live in [testing.md](testing.md). Migration
changes additionally require fresh and production-like SQLite validation.

## Accepted Technical Debt

- Legacy tournament type/rule tables and compatibility FKs remain until runtime
  coverage and production data permit their removal.
- `TournamentPlanningService`, `ResultService`, and
  `ClosedTournamentCorrectionService` remain large orchestration boundaries;
  decomposition requires a separate behavior-preserving task.
- FSM drafts are not durable across bot restarts.
- Notifications have no durable outbox/retry mechanism.
- Some tournament copy is still presentation-specific; capability decisions
  must remain variant/service-driven.

Confirmed future work belongs in [roadmap.md](roadmap.md), not in this contract.
