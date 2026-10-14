# Gambit Tournament Constructor Stage 3C: Rewards

Дата: 2026-10-12

## Реализованный контракт

- `TournamentVariantSpec` содержит упорядоченные `VariantRewardRuleSpec`:
  `place`, `chips_amount`, `validity_days`.
- Пустой набор разрешён и означает отсутствие автоматической выдачи.
- Валидация требует уникальное существующее призовое место и положительные
  `chips_amount`/`validity_days`.
- Reward rules входят в canonical JSON и fingerprint; row ID и порядок входного
  списка на fingerprint не влияют.
- Единственный поддержанный вид остаётся `prize_stack_bonus`.

## ORM и migration

Новая revision: `3d4e5f6a7b8c`, parent: `2c3d4e5f6a7b`.

Таблица `variant_reward_rules`:

- PK `id`;
- FK `variant_id -> tournament_variants.id ON DELETE CASCADE`;
- `place`, `chips_amount`, `validity_days` с positive CHECK;
- unique `(variant_id, place)`;
- индекс `variant_id`.

До создания таблицы migration fail-closed проверяет, что каждый non-legacy
variant содержит prize places 1, 2 и 3. Read-only проверка production snapshot
подтвердила места 1–5 у всех 22 non-legacy variants, конфликтов нет.

Backfill создаёт 66 правил:

- place 1: 40 000 / 7 календарных дней;
- place 2: 30 000 / 7 календарных дней;
- place 3: 20 000 / 7 календарных дней.

`legacy_unknown` остаётся без правил. Fingerprints пересчитываются
детерминированно, variant IDs и tournament bindings сохраняются. Таблицы
`player_rewards`, tournaments/results/points не меняются.

Downgrade восстанавливает прежние fingerprints и удаляет expand-table только
если все non-legacy rules точно представимы прежним global contract. Custom или
пустая non-legacy конфигурация вызывает fail-closed `RuntimeError`.

## Runtime

`TournamentVariantRepository.get_spec()` загружает reward rules отдельным
фиксированным batch-query для одного variant и проверяет полный fingerprint.
`TournamentRuntimeRules` содержит semantic `RuntimeRewardRule`.

Для variant-bound tournament единственным источником являются его immutable
rules. Global 40k/30k/20k fallback сохранён только для transitional tournament с
`variant_id IS NULL`. Поэтому variant-bound `legacy_unknown` и вариант с пустым
набором ничего не выдают.

Close остаётся одной транзакцией: status/fund/points/rewards -> commit.
Idempotency и существующие DB unique constraints сохранены. Telegram/API DTO,
уведомления, check-in redemption и reminders не менялись.

## CLOSED correction

Preview/apply загружают rules исходного `Tournament.variant_id`:

- потеря места удаляет reward;
- получение места создаёт reward;
- переход между местами меняет amount/place/validity;
- used reward по-прежнему может удаляться и даёт warning;
- пустая конфигурация удаляет ставшие неактуальными source rewards.

Для индивидуальных сроков source lifecycle date восстанавливается из persisted
`valid_through - validity_days` текущего source-place rule. Это сохраняет
историческую дату выдачи даже когда `issued_at` timestamp и business issued date
различались. Unchanged reward row не переписывается.

## Подготовка Stage 4

Domain spec, validation, fingerprint, ORM и repository round-trip готовы для
future create-from-copy draft. Полный authorized create-new-variant use-case и
Telegram handlers/keyboards намеренно не добавлены: сейчас в проекте ещё нет
общего constructor variant creation service, а добавление неиспользуемого
repository mutation без application transaction/policy boundary было бы
преждевременным. Stage 4 должен создать новый immutable variant из полного spec,
проверив существующий fingerprint в рамках tournament type; существующий variant
не редактируется.

## Тесты

Покрыто:

- domain validation и empty rules;
- fingerprint place/chips/validity и независимость от порядка;
- DB fingerprint uniqueness;
- migration backfill, history preservation и deterministic fingerprints;
- migration fail-closed при missing prize place;
- downgrade restore и fail-closed custom rules;
- два variants одного type с разными rewards;
- empty variant;
- close issuance, individual validity, idempotency;
- correction source rules, different lifetime и used warning;
- существующие legacy reward/close/correction/check-in/reminder contracts;
- runtime snapshot score equivalence после current head.

## Изменённые файлы Stage 3C

- `backend/alembic/versions/3d4e5f6a7b8c_add_variant_reward_rules.py`
- `backend/app/domain/tournament_constructor.py`
- `backend/app/db/models/tournament_constructor.py`
- `backend/app/db/models/__init__.py`
- `backend/app/db/repositories/tournament_variant_repository.py`
- `backend/app/services/tournament_runtime_rules.py`
- `backend/app/services/player_reward_service.py`
- `backend/tests/test_tournament_constructor.py`
- `backend/tests/test_tournament_constructor_migration.py`
- `backend/tests/test_tournament_runtime_rules.py`
- `backend/tests/test_tournament_reward_rules_migration.py`
- `backend/tests/test_tournament_variant_rewards.py`
- `backend/tests/test_hall_of_fame_finalization_migration.py` (current head expectation)

## Ограничения

- Legacy `variant_id IS NULL` fallback остаётся до завершения transitional period.
- Physical delete/redeemed warning correction policy сохранена по продуктовому
  решению.
- Нет UI или ручной issue/revoke.
- Нет новых reward types и универсального payload.

## Проверки

- Focused constructor/reward/result tests: 82 passed.
- Full pytest: 959 passed, 4 pre-existing Starlette deprecation warnings.
- Ruff check: clean.
- Ruff format check: 385 files already formatted.
- Pyright: 0 errors, 0 warnings.
- Compileall: successful.
- Alembic: one head `3d4e5f6a7b8c`; fresh and production-snapshot-copy upgrades
  successful; `alembic current/check` clean on both.
- Fresh/prod-like `PRAGMA foreign_key_check`: no rows;
  `PRAGMA integrity_check`: `ok`.
- Prod-like copy: 66 variant reward rules and unchanged 96 player reward rows.
- `git diff --check`: clean.
