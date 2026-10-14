# Gambit: Tournament Constructor, этап 2 — отчёт expand migration

Дата: 8 октября 2026 года.

## Результат

Создана expand migration `1b2c3d4e5f6a`, основанная на
`0a1b2c3d4e5f`. Она создаёт изолированную схему конструктора, добавляет nullable
`tournaments.variant_id` и детерминированно переносит существующие type/rule/
economy/scoring configurations. Старые таблицы и связи остаются authoritative
для текущего runtime.

На чистой копии проверенного production snapshot получено:

| Сущность | Количество |
|---|---:|
| `constructor_tournament_types` | 16 |
| `tournament_variants` | 23 |
| `economy_operations` | 30 |
| `variant_operations` | 137 |
| `variant_prize_rules` | 110 |
| Tournaments с `variant_id` | 184 |
| Non-legacy tournaments | 45 |
| Legacy tournaments | 139 |

## Изменённые файлы

- `backend/alembic/versions/1b2c3d4e5f6a_expand_tournament_constructor.py`
- `backend/app/db/models/tournament.py`
- `backend/app/db/models/tournament_constructor.py`
- `backend/app/db/models/__init__.py`
- `backend/app/domain/tournament_constructor.py`
- `backend/tests/test_tournament_constructor.py`
- `backend/tests/test_tournament_constructor_migration.py`
- `backend/tests/test_hall_of_fame_finalization_migration.py`
- `backend/tests/test_tournament_combination_migration.py`
- `backend/tests/test_tournament_type_calendar_code_migration.py`
- `TOURNAMENT_CONSTRUCTOR_AUDIT.md`
- `TOURNAMENT_CONSTRUCTOR_DATA_AUDIT.md`
- `TOURNAMENT_CONSTRUCTOR_MIGRATION_REPORT.md`

Последние три существующих migration tests были синхронизированы с новой head:
Hall of Fame проверяет актуальную head, а Combination и Month Main tests теперь
явно останавливаются на revision, которую они тестируют, вместо неустойчивого
алиаса `head`.

## Схема expand

Migration создаёт:

1. `constructor_tournament_types`;
2. `tournament_variants`;
3. `economy_operations`;
4. `variant_operations`;
5. `variant_prize_rules`.

В `tournaments` добавлены:

- nullable `variant_id`;
- индекс `ix_tournaments_variant_id`;
- FK `variant_id -> tournament_variants.id ON DELETE RESTRICT`.

Ключевые ограничения:

- active calendar prefix unique;
- `(type_id, variant_number)` unique;
- `(type_id, fingerprint)` unique;
- economy `(kind, fee_rub, chips)` unique;
- variant operation `(variant_id, kind, position)` unique;
- prize rule `(variant_id, place)` unique;
- fee/coefficient/multiplier nonnegative, chips/place/position positive;
- KO/BKO enabled flags согласованы с nullable point values;
- composite FK запрещает связать operation с чужим kind.

## Mapping старых типов

| Новый тип | Variant | Старый code | Tournament IDs в snapshot |
|---|---:|---|---|
| Bounty | 1 | `bounty` | 138,145,150 |
| Bounty | 2 | `bounty_v2` | 155 |
| Bounty | 3 | `bounty_v3` | 160,166,171,179,181 |
| Классика | 1 | `classic` | 139,146,151 |
| Классика | 2 | `classic_v2` | 157 |
| Классика | 3 | `classic_v3` | 185 |
| Freezeout | 1 | `freezeout` | 140,147,152 |
| Freezeout | 2 | `freezeout_v2` | 156,163,174,180,182 |
| Deep Stack | 1 | `deep_stack` | 158 |
| Deep Stack | 2 | `deep_stack_v2` | 162,173,178,183 |
| Satellite | 1 | `satellite` | 168 |
| Satellite | 2 | `satellite_v2` | 175 |
| Double Double | 1 | `double_double` | 141,148,153 |
| Mystery Bounty | 1 | `mystery_bounty` | 149,154 |
| Boss Bounty | 1 | `boss_bounty` | 142 |
| Freeroll | 1 | `freeroll` | 161,167,172 |
| White Party | 1 | `white_party` | 159 |
| Black Party | 1 | `black_party` | 169 |
| MAIN KO | 1 | `main_ko` | 164 |
| Slow Blinds | 1 | `slow_blinds` | 165 |
| Month Main | 1 | `month_main` | 170 |
| Mystery Quest | 1 | `mystery_quest` | 177,184 |
| Неопределенный турнир | 1 | `legacy_unknown` | 1--137,143,144 |

Mapping использует old stable code и фактический полный configuration
fingerprint. Даты, сезоны и SQLite IDs новых строк не участвуют в выборе номера.

## Scoring backfill

Для обычных variants перенесены:

- entry, ordered rebuys и addon;
- place coefficients конкретного tournament scoring profile;
- общий points multiplier;
- per-place multiplier;
- KO/BKO flags и активные point values;
- bonus capability.

`main_ko` преобразован в общий контракт:

```text
KO enabled  = true, points = knockout_main_points (30)
BKO enabled = true, points = knockout_main_final_points (100)
```

Отдельная новая main-KO formula не создавалась. SC2 coefficients
`0.45/0.30/0.20/0.15/0.10` сохранены без нормализации; их сумма остаётся 120%.

Legacy variant имеет fingerprint `legacy_unknown`, но не имеет economy
operations или prize rules. Его 2 189 authoritative result rows не
пересчитываются.

## Fail-closed

До первого DDL migration проверяет:

- точный набор 23 old codes;
- наличие ровно двух content-matched scoring profiles;
- scoring binding каждого существующего tournament;
- ровно одну rule/economy row для каждого non-legacy type;
- отсутствие economy у `legacy_unknown`;
- непрерывность rebuy order;
- валидность prize multiplier places;
- полный SHA-256 fingerprint каждого old code.

Неизвестный code, scoring profile или configuration завершает migration с
`RuntimeError`. Проверка намеренно повреждённого `classic.entry_fee` доказала:

- upgrade завершается ошибкой;
- Alembic revision остаётся `0a1b2c3d4e5f`;
- expand tables и `variant_id` не создаются;
- старые данные не исправляются и не угадываются.

Это важно для SQLite, где Alembic сообщает non-transactional DDL: source
validation намеренно выполняется до DDL.

## Score equivalence и сохранность

На migrated production snapshot проверены все 668 result rows в 41 CLOSED
non-legacy tournament:

| Проверка | Строк | Расхождений |
|---|---:|---:|
| Tournament points | 668 | 0 |
| KO/BKO points | 668 | 0 |

До/после upgrade побайтно по SQL values сравнены old authoritative rows:

- users;
- scoring configs и seasons;
- old tournament types/rules/economy/rebuys;
- tournaments, кроме нового nullable FK;
- все 2 857 tournament results;
- rewards;
- Hall of Fame achievements.

Изменений old values и IDs нет. Финальные проверки:

```text
PRAGMA integrity_check = ok
PRAGMA foreign_key_check = 0 rows
```

SHA-256 исходного snapshot после всех проверок остался:

```text
b03ada740db4a1719b626bce20786c26249db0a8033b5d316fe411c9d7857506
```

Рабочая `data/gambit.db` не содержит новых constructor tables.

## Fresh DB и production drift

Fresh `alembic upgrade head` успешен. При проверке обнаружен ранее не
зафиксированный migration drift: fresh history и production snapshot имеют
разные economy values для шести codes (`double_double`, `bounty_v2`,
`classic_v2`, `freezeout_v2`, `deep_stack`, `classic_v3`). Например,
Double Double addon равен `800/200000` на fresh history и `800/150000` в
production snapshot.

Migration не выбирает одно состояние вместо другого. Для этих codes она
принимает только два заранее проверенных полных fingerprints и переносит
фактическую source configuration. Любое третье состояние fail-closed. Поэтому:

- production snapshot создаёт 30 unique EconomyOperation rows;
- fresh history создаёт 31 row;
- variant numbering и semantic integrity одинаковы;
- production начисления воспроизводятся точно.

Этот drift следует документировать/устранить отдельно, но переписывать старые
migrations или production data в expand migration нельзя.

## Downgrade

Downgrade `1b2c3d4e5f6a -> 0a1b2c3d4e5f`:

1. удаляет nullable FK/index/column `tournaments.variant_id`;
2. удаляет пять новых таблиц в child-first порядке;
3. не изменяет старые type/scoring/tournament/result rows.

На отдельной migrated копии downgrade сохранил 184 tournament rows, вернул
revision `0a1b2c3d4e5f`; FK/integrity checks чистые.

## Проверки

```text
Focused constructor + migration + scoring/model tests: 74 passed
Affected legacy migration tests: 15 passed
Full pytest: 944 passed, 4 existing deprecation warnings
Ruff check: clean
Ruff format --check: clean
Pyright: 0 errors
Alembic heads: 1b2c3d4e5f6a (single head)
Fresh upgrade: successful
Production-copy upgrade: successful twice in tests and once final verification
Alembic check: no new upgrade operations
git diff --check: clean
```

## Ограничения и следующий этап

- Runtime по-прежнему читает old `TournamentType`, `ScoringConfig` и related
  tables. `variant_id` не используется сервисами.
- `variant_id` намеренно nullable до runtime switch.
- ORM/application immutability не запрещает произвольный ручной SQL UPDATE;
  следующий этап должен предоставлять только read/reuse/create-next contracts.
- SQLite infrastructure failure после начала DDL требует restore backup; все
  data-dependent ошибки обнаруживаются до DDL.
- До contract migration старые таблицы должны оставаться для rollback.

Для runtime-switch нужны variant repositories/read DTO, dual-read equivalence,
перевод calendar/template/tournament creation на immutable variant, перевод
result/close/correction/publication на variant scoring и отдельный deployment
rehearsal. `variant_id NOT NULL` и удаление legacy schema относятся только к
последующему contract release.
