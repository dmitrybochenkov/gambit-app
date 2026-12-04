# Roadmap

This file contains only confirmed limitations and follow-up directions. It is
not a release promise.

## Tournament Constructor Transition

The immutable variant runtime is active, but legacy tournament type, economy,
rule, and scoring compatibility structures remain in the schema. A future
cleanup stage may remove them only after all of the following are proven:

- every relevant tournament and weekly template has a valid variant binding;
- runtime and supported operational tooling no longer read or write legacy
  rule data;
- production data has been audited on a current backup;
- downgrade/rollback strategy is explicitly approved;
- historical `legacy_unknown` data remains readable without fabricated rules.

This work must not duplicate rules in both models or rewrite historical
tournaments.

## Service Responsibility Audits

`TournamentPlanningService`, `ResultService`, and
`ClosedTournamentCorrectionService` are intentionally retained as tested
orchestration boundaries. Further decomposition is optional architecture work
and must be behavior preserving, audit first, and independently scoped.

## Durable Operations

Telegram FSM drafts are ephemeral. Notification delivery is post-commit and
best effort without a durable outbox or retry queue. Durable draft recovery or
delivery guarantees require separate product and operational decisions; neither
is implied by the current runtime.

## WebApp

The HTTP API exposes shared player and privileged application boundaries, but a
complete standalone WebApp frontend is not part of this repository's current
documented capability. New UI work must continue to consume semantic API data
rather than Telegram markup or emoji identifiers.

## Operational Follow-Up

Successful deployments retain the current verified pre-deployment backup and
prune only older backups with the repository-owned filename format. Failed
deployment recovery copies and unknown files are preserved.
