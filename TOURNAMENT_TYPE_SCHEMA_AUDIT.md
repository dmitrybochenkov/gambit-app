# Gambit: аудит модели типов турниров и интеграции конструктора с календарём

## Вывод

Репозиторий уже содержит целевое ядро: `constructor_tournament_types` хранит
изменяемые метаданные семейства, а `tournament_variants` и дочерние таблицы —
immutable конфигурацию. Проблема календаря вызвана не отсутствием данных, а
переходным требованием одновременно записывать старый `tournament_types.id`.

Рекомендуемый путь — **вариант C**: сделать новую пару Type/Variant единственным
источником истины, перевести все чтения и создание на `variant_id`, затем удалить
старые конфигурационные таблицы и bridge. Эволюционировать старую 23-строчную
таблицу «на месте» невыгодно: её строки означают версии, а не семейства, тогда как
новая таблица уже корректно группирует их в 16 типов.

## 1. Таблицы и связи

### Legacy-каталог

#### `tournament_types` — `TournamentType`

Источник: `backend/app/db/models/tournament_type.py:20`.

- PK: `id`.
- Unique: `code`.
- Поля: `code`, `name`, `short_name`, `calendar_code`, `description`,
  `is_creatable`.
- Семантика: одна строка фактически соответствует конкретной исторической версии
  (`classic`, `classic_v2`, `classic_v3`), а не только семейству Classic.
- Данные изменяемы. `is_creatable` управляется старым экраном доступности форматов.
- Исторические FK: `tournaments.tournament_type_id`; дополнительно старый FK хранит
  `weekly_tournament_templates.tournament_type_id`.

#### `tournament_type_rules` — `TournamentTypeRule`

Источник: `backend/app/db/models/tournament_type.py:37`.

- PK: `id`; FK `tournament_type_id -> tournament_types.id ON DELETE CASCADE`.
- Unique: один rule на type.
- Поля: общий `points_multiplier`, один `prize_place_multiplier` и текстовый набор
  мест, `knockout_mode`, `supports_bonus_points`.
- Это mutable legacy-конфигурация. Она недостаточно выразительна для независимых
  multiplier каждого места.

#### `tournament_economy_configs` — `TournamentEconomyConfig`

Источник: `backend/app/db/models/tournament_type.py:85`.

- PK: `id`; FK на `tournament_types`; unique один config на type.
- Поля entry fee/stack и обязательные addon fee/stack.
- Mutable legacy-конфигурация; отсутствие addon выразить нельзя без соглашения.

#### `tournament_rebuy_configs` — `TournamentRebuyConfig`

Источник: `backend/app/db/models/tournament_type.py:111`.

- PK: `id`; FK на `tournament_types`.
- Поля `rebuy_order`, `fee`, `stack`; checks положительности.
- В ORM нет unique `(tournament_type_id, rebuy_order)`, порядок является
  application/data convention.

#### `scoring_configs` — `ScoringConfig`

Источник: `backend/app/db/models/scoring_config.py:11`.

- PK: `id`; коэффициенты мест 1–5 и KO/BKO point values.
- На него ссылаются `seasons.scoring_config_id` и
  `tournaments.scoring_config_id` (`RESTRICT`).
- После Stage 3A не является источником расчёта для bound tournament, но остаётся
  fallback для `tournaments.variant_id IS NULL`.

### Новая constructor-модель

#### `constructor_tournament_types` — `ConstructorTournamentType`

Источник: `backend/app/db/models/tournament_constructor.py:24`.

- PK: `id`.
- Поля: mutable `name`, `description`, `calendar_prefix`, `is_archived`.
- Partial unique: `calendar_prefix` среди неархивных строк.
- Это уже фактическая правильная сущность «тип/семейство»: Bounty имеет один type и
  варианты B1/B2/B3.
- На неё ссылается `tournament_variants.tournament_type_id` с `RESTRICT`.

#### `tournament_variants` — `TournamentVariant`

Источник: `backend/app/db/models/tournament_constructor.py:48`.

- PK: `id`.
- FK `tournament_type_id -> constructor_tournament_types.id RESTRICT`.
- Переходный nullable FK `legacy_tournament_type_id -> tournament_types.id
  RESTRICT`.
- Unique `(tournament_type_id, variant_number)` и
  `(tournament_type_id, fingerprint)`; unique legacy FK.
- Поля immutable snapshot: KO/BKO enable+points, bonus capability, общий multiplier,
  version number, fingerprint; `is_archived` управляет дальнейшим выбором.
- Immutability обеспечивается application contract и отсутствием edit-use-case;
  сама БД технически не запрещает `UPDATE`.
- На вариант исторически ссылаются `tournaments.variant_id`; планирование хранит
  `weekly_tournament_templates.variant_id`.

#### `economy_operations` — `EconomyOperation`

Источник: `backend/app/db/models/tournament_constructor.py:123`.

- PK: `id`; unique `(kind, fee_rub, chips)` и `(id, kind)`.
- Нормализованный переиспользуемый каталог entry/rebuy/addon.
- Связи вариантов задаются через `variant_operations`; строка рассматривается как
  value object, хотя DB не запрещает update.

#### `variant_operations` — `VariantOperation`

Источник: `backend/app/db/models/tournament_constructor.py:152`.

- PK: `id`; FK `variant_id` CASCADE.
- Composite FK `(economy_operation_id, operation_kind)` к operation.
- Unique `(variant_id, operation_kind, position)`.
- Хранит полный ordered snapshot: один entry, ноль/много rebuys, optional addon.

#### `variant_prize_rules` — `VariantPrizeRule`

Источник: `backend/app/db/models/tournament_constructor.py:193`.

- PK: `id`; FK variant CASCADE; unique `(variant_id, place)`.
- Для каждого места хранит независимые `coefficient` и `multiplier`.
- Это единственный целевой источник prize/scoring rules варианта.

#### `variant_reward_rules` — `VariantRewardRule`

Источник: `backend/app/db/models/tournament_constructor.py:222`.

- PK: `id`; FK variant CASCADE; unique `(variant_id, place)`.
- Поля `chips_amount`, `validity_days`; поддерживается текущий
  `prize_stack_bonus` contract.
- Конкретно выданные награды хранятся отдельно в `player_rewards` и не зависят от
  последующего изменения каталога.

### Календарь и фактическая история

#### `tournaments` — `Tournament`

Источник: `backend/app/db/models/tournament.py:26`.

- PK `id`, unique `date`.
- Обязательные legacy FK: `tournament_type_id -> tournament_types`,
  `scoring_config_id -> scoring_configs`.
- Nullable новый FK: `variant_id -> tournament_variants RESTRICT`.
- Также хранит season, date, instance-level fund, registration state и status.
- На `tournaments.id` ссылаются results, registrations, photos, combinations,
  publications и rewards. Поэтому **ID tournament нельзя пересоздавать**.
- Stage 2 backfill назначил variant всем существовавшим tournament; nullable остался
  для rolling compatibility.

#### `weekly_tournament_templates` — `WeeklyTournamentTemplate`

Источник: `backend/app/db/models/tournament_type.py:131`.

- PK `id`; weekday, rotation order, active flag.
- Одновременно обязательный legacy `tournament_type_id` и nullable `variant_id`.
- Stage 3B backfill заполнил `variant_id`, но runtime при сохранении шаблона всё ещё
  требует оба FK.

#### `player_rewards` — `PlayerReward`

Источник: `backend/app/db/models/player_reward.py:19`.

- Историческая reward occurrence с PK и source/redeemed tournament FK.
- Содержит выданные chips/place/issued/expiry/redemption facts; эти строки нельзя
  пересчитывать или перепривязывать при выводе legacy-каталога.

## 2. `legacy_tournament_type_id`

### Назначение и происхождение

Поле ссылается на `tournament_types.id`. Оно добавлено expand migration
`1b2c3d4e5f6a` как однозначный bridge «одна старая version row ↔ один новый
variant». Migration создала 23 variants, записала old ID в каждый variant и через
эту карту backfill-нула `tournaments.variant_id`
(`backend/alembic/versions/1b2c3d4e5f6a_expand_tournament_constructor.py:601-689`).
Migration `2c3d4e5f6a7b` тем же bridge backfill-нула weekly templates.

### Где заполняется

- Stage 2 migration: old type ID записывается при создании каждого исторического
  variant.
- Fixtures: `backend/tests/conftest.py` создаёт compatibility mapping.
- Stage 4 repository намеренно создаёт новые variants с `NULL`:
  `TournamentVariantRepository.create_variant()`.

### Где читается в runtime

Прямые runtime consumers исчерпываются следующими местами:

1. `TournamentVariantRepository.get_record()` и `list_records_for_type()` делают
   outer join к старой таблице ради compatibility DTO.
2. `list_selectable()` требует `legacy_tournament_type_id IS NOT NULL`, поэтому
   исключает constructor-only variants.
3. `set_archived_by_legacy_type_id()` синхронизирует старый availability UI с variant.
4. `TournamentPlanningService.replace_weekly_template()` записывает в template оба
   ID.
5. `create_calendar_tournament()` и `_create_calendar_autofill_draft()` записывают
   старый ID в новый Tournament.
6. `change_calendar_tournament_type()` одновременно меняет оба FK.
7. `_require_selectable_variant()` fail-closed отклоняет variant с NULL bridge.

Остальные совпадения находятся в migration/tests/reports, не в production runtime.

### Что происходит при NULL

- Constructor UI читает и сохраняет такой variant нормально.
- `get_record()` возвращает `legacy_tournament_type=None`.
- Calendar picker его не показывает.
- Forged/stale calendar callback отвергается service-side.
- Даже если убрать этот guard, текущая вставка Tournament невозможна: обязательный
  `tournaments.tournament_type_id` получит NULL и нарушит schema contract.
- Часть schedule/profile/reward queries всё равно inner-join-ит старый type и не
  сможет представить такую строку.

### Можно ли удалить

Да. Поле не содержит уникальной business-информации: type metadata и immutable
rules уже присутствуют в новой модели. Удалению мешают не данные, а переходные
контракты:

- NOT NULL/FK `tournaments.tournament_type_id`;
- NOT NULL/FK `weekly_tournament_templates.tournament_type_id`;
- старые joins для presentation/history/reward notifications;
- old format-management UI и repositories;
- DTO/API-поля с неоднозначным названием `tournament_type_id`;
- fallback runtime для unbound tournaments;
- maintenance/import scripts, создающие Tournament через old codes.

## 3. Фактический путь создания турнира

### Telegram

1. Empty day создаёт callback `CREATE_LIST`.
2. Handler `_render_calendar_create_selection()` вызывает
   `TournamentPlanningService.list_calendar_tournament_type_options()`.
3. `_calendar_type_options()` вызывает `TournamentVariantRepository.list_selectable()`.
4. Option `id` равен **`TournamentVariant.id`**, хотя callback/DTO поле называется
   `tournament_type_id`.
5. Keyboard передаёт этот variant ID в callback.
6. Preview повторно проверяет option service-side.
7. Confirm вызывает `create_calendar_tournament()`.

Файлы: handlers/keyboards `backend/app/bot/telegram/.../superadmin/tournaments.py`,
service `backend/app/services/tournament_planning_service.py:241-247,484-545`.

### Application → repository → DB

`create_calendar_tournament()`:

- проверяет SUPERADMIN и свободную дату;
- повторно резолвит selectable variant;
- получает season по дате;
- вставляет Tournament с `variant_id`, старым `tournament_type_id` из bridge и
  compatibility `scoring_config_id` из season;
- ставит ACTIVE и `registration_open=False`;
- commit принадлежит service.

В Tournament **не копируются rules**: immutable snapshot остаётся за FK variant.
Это правильная модель. Runtime scoring/KO/reward resolution для bound tournament
идёт через `TournamentRuntimeRulesResolver` и `TournamentVariantRepository.get_spec()`.

### Где всё ещё читаются старые правила

- `build_tournament_schedule_details()` строит public schedule economy/rules из
  `TournamentTypeRepository.get_config(old_id)`, а не из variant.
- Calendar tournament detail получает old economy/rules и KO values из old scoring.
- Calendar month format help группирует `tournament.tournament_type`.
- Несколько profile/history/registration/reward queries inner-join old
  `TournamentType` ради name/short_name/code.
- Reward issuance rules уже variant-driven, но notification tournament name пока
  загружается из old type.

Следствие: calculation source уже новый, но presentation source местами старый.
Если две конфигурации разойдутся, UI может описывать не те правила, по которым
турнир считается.

### Constructor-only variant

Он не попадает в picker из-за двух explicit guards. Если guard убрать без schema
cutover, insert всё равно нарушит обязательный old FK. Нужны изменения не в
Telegram handler, а в schema + application/repository readers.

## 4. Оценка стратегий

### A. Автоматически создавать legacy row для каждого variant

- **Изменения:** небольшие; Stage 4 мог бы записывать old type/economy/rebuys/rule и
  bridge.
- **Production risk:** умеренный сейчас, высокий долгосрочно из-за dual-write.
- **История:** сохраняется, но появляется второй mutable источник тех же rules.
- **Миграции:** почти не нужны немедленно.
- **Долгосрочно:** худший вариант. Каждая новая функция rewards/prize rules требует
  lossy projection в старую schema; partial failure создаёт рассинхронизацию.
- **Вердикт:** не рекомендуется.

### B. Эволюционировать старую `tournament_types` в основную type-сущность

- **Изменения:** большие. Текущие 23 rows означают variants; их надо свести к 16
  families, перенести/перепривязать 184 tournament и variants, решить судьбу
  version-specific `code/short_name/calendar_code`.
- **Production risk:** высокий: меняются исторические FK и semantics существующих
  PK.
- **История:** rules сохранятся в variants, но старые type identity будут
  переосмыслены.
- **Дублирование:** можно устранить, но только ценой сложного merge.
- **Миграции:** table reconstruction, FK rewrite, merge/dedup, многочисленные reader
  changes.
- **Долгосрочно:** приемлемо после завершения, но выполняет уже сделанную Stage 2
  работу второй раз.
- **Вердикт:** технически возможно, но нерационально относительно текущего кода.

### C. Новые Type/Variant основные, старая модель выводится из эксплуатации

- **Изменения:** средние, хорошо делятся на expand/read-switch/contract.
- **Production risk:** управляемый: historical Tournament IDs и variant IDs не
  меняются.
- **История:** Tournament продолжает ссылаться на тот же immutable variant;
  rewards/results не переписываются.
- **Дублирование:** после contract migration отсутствует.
- **Миграции:** сначала nullable/remove old FKs, затем drop bridge и legacy config
  tables после полного reader audit.
- **Долгосрочно:** минимальная сложность и один источник каждого вида данных.
- **Вердикт:** рекомендуется.

После удаления старой таблицы `constructor_tournament_types` можно отдельно
переименовать в `tournament_types`, а ORM `ConstructorTournamentType` — в
`TournamentType`. Это косметический финальный шаг C, а не reason переиспользовать
старые version rows.

## 5. Предлагаемая целевая схема

### Сейчас

```text
tournament_types (version row) ─┬─ economy/rebuys/rule
                                ├─ tournaments.tournament_type_id
                                └─ TournamentVariant.legacy_tournament_type_id

constructor_tournament_types (family)
    └─ tournament_variants (immutable snapshot)
          ├─ variant_operations → economy_operations
          ├─ variant_prize_rules
          ├─ variant_reward_rules
          ├─ tournaments.variant_id
          └─ weekly_tournament_templates.variant_id
```

### Цель

```text
tournament_types (бывшая constructor_tournament_types; mutable metadata)
    └─ tournament_variants (immutable rules + version number/fingerprint)
          ├─ variant_operations → economy_operations
          ├─ variant_prize_rules
          ├─ variant_reward_rules
          ├─ tournaments.variant_id NOT NULL
          └─ weekly_tournament_templates.variant_id NOT NULL

tournaments ─ results/registrations/photos/combinations/publications/rewards
```

- Название, описание, prefix, archive state: canonical type.
- Economy, KO/BKO, bonus, common/prize multipliers, prize coefficients, rewards:
  immutable variant only.
- Calendar picker/callback/API: explicit `variant_id`.
- Created tournament: только `variant_id` для type/rules identity.
- History: Tournament ID и variant FK сохраняются; конкретные calculated results и
  issued rewards остаются фактами.
- `scoring_config_id` можно временно оставить как audit/compatibility поле. Его
  удаление — отдельное решение после выключения legacy fallback.

## 6. Безопасный план миграции

### Этап 1. Инварианты и read model

1. На production copy подтвердить: все Tournament и active weekly templates имеют
   variant; fingerprint валиден; legacy bridge однозначен.
2. Добавить variant-native presentation assembler для type metadata, economy,
   rules и reward summary.
3. Перевести schedule, calendar cards/help, registration, profile/history,
   publication и reward notifications на `Tournament.variant -> constructor type`.
4. Переименовать application/API параметры `tournament_type_id` в `variant_id` с
   versioned HTTP migration либо временным backward-compatible alias.

На этом этапе schema остаётся dual, но **reads уже не используют old rules**.

### Этап 2. Calendar/write cutover

1. Убрать `legacy_tournament_type_id IS NOT NULL` из `list_selectable()` и
   `_require_selectable_variant()`.
2. Calendar create/change/autofill записывает только `variant_id` как business
   identity.
3. Сделать `tournaments.tournament_type_id` nullable для rolling transition либо
   перестать его заполнять после coordinated stop/migrate/deploy.
4. Аналогично перестать записывать `weekly_tournament_templates.tournament_type_id`.
5. Перевести maintenance/import scripts на stable variant/type lookup, не old code.

После этого constructor-only variants становятся доступны без legacy rows.

### Этап 3. Contract schema

Fail-closed migration на production copy:

1. Assert `tournaments.variant_id IS NOT NULL` и templates variant completeness.
2. Assert все child/history row counts и IDs до/после.
3. Сделать `tournaments.variant_id NOT NULL` и templates variant NOT NULL.
4. Удалить old FK columns из Tournament/template.
5. Удалить `TournamentVariant.legacy_tournament_type_id` и unique/index.
6. Удалить old availability sync и `TournamentTypeRepository` consumers.

### Этап 4. Удаление legacy tables

Когда repository-wide grep и architecture tests докажут отсутствие readers:

- drop `tournament_rebuy_configs`;
- drop `tournament_economy_configs`;
- drop `tournament_type_rules`;
- drop old `tournament_types`;
- при желании rename constructor table/model в canonical `tournament_types` /
  `TournamentType`.

Downgrade после фактического создания constructor-only tournaments не может честно
восстановить old schema без синтетических legacy rows. Contract migration должна
быть обозначена как irreversible/fail-closed либо иметь downgrade, который
отказывается выполняться при непредставимых variants.

## 7. Риски и обязательные проверки

- **Presentation regression:** исторические названия сейчас берутся из old rows.
  Нужно решить, история показывает актуальное family name или frozen display name.
- **API breaking rename:** HTTP сейчас называет variant ID `tournament_type_id`.
- **Legacy unknown:** 139 исторических tournament используют специальный variant без
  выдуманных rules; его нужно сохранить, но исключать из creation picker.
- **Mutable type metadata:** изменение prefix уже меняет display code всех variants.
  Это не меняет immutable rules, но влияет на историческое отображение.
- **Reward history:** не трогать `player_rewards`; менять только joins/name source.
- **Publication snapshots:** уже опубликованный текст не переписывать.
- **Scoring fallback:** удалить только после NOT NULL variant invariant.
- **SQLite migration:** table recreation требует stop-service, backup,
  `foreign_key_check`, `integrity_check`, row/ID checks.
- **Concurrency:** calendar date unique и variant fingerprint/type-number unique
  должны сохраниться.

Regression matrix должна включать fresh DB, production snapshot copy, all 184
tournaments, 2,857 result rows, legacy_unknown, calendar create/change/autofill,
weekly rotation, schedule/API/profile/history, close/correction/rewards/publication.

## 8. Файлы, которые потребуется изменить

### Schema/ORM/migrations

- `backend/app/db/models/tournament.py`
- `backend/app/db/models/tournament_type.py`
- `backend/app/db/models/tournament_constructor.py`
- `backend/app/db/models/__init__.py`
- новые Alembic expand/contract revisions; существующие migrations не переписывать.

### Repository/read paths

- `backend/app/db/repositories/tournament_variant_repository.py`
- `backend/app/db/repositories/tournament_repository.py`
- `backend/app/db/repositories/tournament_type_repository.py` (после switch удалить)
- `backend/app/db/repositories/tournament_registration_repository.py`
- `backend/app/db/repositories/player_reward_repository.py`
- `backend/app/db/repositories/profile_repository.py`

### Application/services/DTO/API

- `backend/app/services/tournament_planning_service.py`
- `backend/app/services/tournament_service.py`
- `backend/app/services/tournament_runtime_rules.py`
- `backend/app/services/player_reward_service.py`
- `backend/app/services/dto/tournaments.py`
- `backend/app/api/v1/admin_planning.py`
- `backend/app/api/v1/schemas/admin_planning.py`
- tournament/history API schemas that expose old code/name.

### Telegram/scripts/tests

- Superadmin calendar handlers/keyboards/formatters for explicit variant naming.
- `scripts/create_september_2026_tournaments.py`
- `scripts/create_september_16_2026_tournaments.py`
- `scripts/import_rating_history.py`
- `scripts/recalculate_september_2026_points.py`
- fixtures and calendar/runtime/history/reward/migration tests listed by repository
  grep.

## 9. Продуктовые вопросы

1. Должны ли старые турниры показывать **текущее** имя семейства/prefix или frozen
   name/code на дату турнира? Для frozen presentation нужен явный snapshot contract;
   использовать old table как случайный snapshot не следует.
2. Можно ли переименовать public API field `tournament_type_id` в `variant_id`
   breaking change, или нужен один versioned compatibility release?
3. Должен ли archived variant оставаться видимым в historical format help, но быть
   скрытым только в create picker? Рекомендация: да.
4. Нужен ли `scoring_config_id` на Tournament как audit metadata после полного
   variant cutover, или достаточно season link + variant snapshot?
5. Следует ли type name быть уникальным case-insensitive, как prefix, либо допустимы
   одинаковые display names у разных families?

## Краткое резюме для архитектурного решения

Новые варианты недоступны не из-за неполной constructor schema, а потому что
calendar creation всё ещё обязан заполнить `tournaments.tournament_type_id` и
поэтому фильтрует variants без `legacy_tournament_type_id`. При этом ID в picker уже
является `TournamentVariant.id`, а scoring/rewards уже variant-driven. Не следует
создавать legacy row на каждый новый variant. Следует завершить вариант C:
перевести все presentation/read paths на Variant + constructor type, переключить
calendar writes на `variant_id`, сделать variant FK обязательными, затем удалить old
FK, bridge и legacy economy/rules tables. Tournament/result/reward IDs при этом не
меняются; главный продуктовый вопрос — нужно ли замораживать историческое display
name отдельно.
