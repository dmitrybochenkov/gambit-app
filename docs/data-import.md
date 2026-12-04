# Data Import

Historical import is an explicit maintenance operation, not a runtime workflow.
Always use a verified backup and dry-run report before `--apply`.

## Historical Users

```bash
python scripts/import_historical_users.py \
  --input <csv> \
  --db <db> \
  [--apply] \
  [--export-report <directory>]
```

Without `--apply` the database is unchanged.

Identity rules:

- the CSV `users.id` value is authoritative;
- names are not identity and historical duplicate display names are allowed;
- existing users are not silently overwritten;
- identity, Telegram-binding, or incompatible row conflicts block apply.

## Historical Ratings

```bash
python scripts/import_rating_history.py \
  <xlsx> \
  --db <db> \
  [--apply] \
  [--export-report <directory>]
```

The importer does not invent users, seasons, or live format rules. It creates
CLOSED historical tournaments bound to the special `legacy_unknown` identity
and variant, with `TournamentResult.source = walk_in_existing`. The legacy
variant intentionally contains no fabricated economy or scoring specification.

Source tournament, knockout, and bonus points are authoritative historical
values. They are preserved exactly; the importer does not recalculate them.
Historical fund remains null when the source does not provide it.

The apply path is one transaction and repeated apply is idempotent for the same
source. Unknown, ambiguous, or incompatible mappings fail closed.

## Gender Import

`scripts/import_user_gender.py` imports known historical gender data without
making gender a public registration question. Use its dry-run/apply contract and
review every unresolved identity before apply.

## Duplicate User Maintenance

`scripts/merge_duplicate_users.py` is a controlled identity maintenance tool.
It must preserve gameplay, reward, registration, and achievement foreign-key
history. Never select merge identities by display name alone.

## Validation Rules

Import reports distinguish create, unchanged, conflict, invalid, unresolved,
ambiguous, and blank rows. Reports are deterministic local artifacts and are
not committed.

At minimum, fail on:

- unresolved or ambiguous identity in strict mode;
- invalid or duplicate positive place;
- fractional bonus points;
- invalid result source;
- incompatible tournament fund;
- unknown schema/mapping;
- FK or identity conflicts.

## Safe Procedure

1. Stop all writers.
2. Create and verify a SQLite `.backup` as described in
   [deployment.md](deployment.md).
3. Copy source files to a controlled import directory.
4. Run dry-run with exported reports.
5. Compare counts and conflicts with the approved source.
6. Run `--apply` once.
7. Run the same command in dry-run again and confirm it is unchanged.
8. Check `PRAGMA foreign_key_check` and `PRAGMA integrity_check`.
9. Start the service and inspect health and logs.

Typical production paths are:

```text
/opt/apps/gambit/data/import/historical-users.csv
/opt/apps/gambit/data/import/rating-history.xlsx
/opt/apps/gambit/data/gambit.db
```

Do not use file copying as the database backup mechanism and never run an import
against an unverified production path.
