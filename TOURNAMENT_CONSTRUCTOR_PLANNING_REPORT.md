# Tournament Constructor Planning Report

## Summary

Stage 3B binds every new calendar or weekly-autofill tournament to an immutable variant. Existing
legacy columns remain compatibility fields; runtime rules continue to come exclusively from the
variant for bound tournaments.

## Creation paths

- manual calendar create;
- editable weekly autofill draft;
- template-driven weekly autofill;
- future tournament variant replacement.

All paths resolve and revalidate a selectable variant inside the write transaction. Archived types,
archived variants, legacy unknown, missing compatibility bindings, duplicate dates, and tournaments
with factual data fail closed.

## Schema

Revision `2c3d4e5f6a7b` adds nullable `weekly_tournament_templates.variant_id`, preserves template IDs
and legacy type links, and backfills through the deterministic compatibility identity stored by the
constructor expand migration. The stage-2 expand schema stores `TournamentVariant.legacy_tournament_type_id`
so mandatory legacy `Tournament.tournament_type_id` is never guessed from a mutable name.

`scoring_config_id` remains the tournament season's compatibility FK but is not a rule source for a
variant-bound tournament.

## Display and rotation

Calendar codes are generated centrally as `current type prefix + immutable variant number`.
Historical bound tournaments use the current constructor type name and their original variant number.
Legacy unknown and unbound tournaments retain safe legacy display.

Weekly rotation stores variant IDs and applies the existing weekday-history and deterministic fallback
algorithm to those IDs. Editing a template cannot alter already-created tournament rules.

## Migration verification

On independent snapshot copies:

- 184 tournaments and 2,857 results remain unchanged;
- all weekly templates receive a variant without changing template IDs or rotation order;
- corrupted/unmapped template identity aborts before schema mutation;
- downgrade removes only the new template binding;
- foreign-key check is empty and integrity check is `ok`.

Functional verification: 39 focused planning/migration tests and the full 951-test suite pass.
Ruff, formatting, Pyright, Alembic drift check, and `git diff --check` are clean.

## Remaining legacy dependencies

- old tournament type and scoring FKs remain required during expand/transition;
- old format-management UI remains available but synchronizes availability to compatibility variants;
- the stage-3A fallback remains for old tournaments without a variant;
- constructor type/variant/economy editing UI is intentionally deferred.

## Deployment prerequisites

Run both constructor migrations against a fresh production copy, verify no new or modified legacy
configuration, ensure every tournament and template is mapped, back up SQLite, stop the service for
the batch migrations, then deploy migration and runtime code together. Production was not touched.
