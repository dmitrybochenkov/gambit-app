# Gambit: аудит перед внедрением конструктора турниров

Дата аудита: 8 октября 2026 года.

Статус документа: архитектурное исследование. Он не является реализацией или
готовой спецификацией миграции. В разделах ниже явно разделены фактическое
поведение текущего кода и предлагаемая модель.

## Краткий вывод

Существующая схема уже хранит почти все необходимые параметры в БД, но
`TournamentType` одновременно играет две несовместимые роли:

1. изменяемая пользовательская сущность с названием и календарным кодом;
2. версия неизменяемой игровой конфигурации с экономикой и правилами.

Это видно по семействам `classic`, `classic_v2`, `classic_v3`, `bounty_v2`,
`bounty_v3` и другим. Версия зашита в stable code вместо отдельной сущности.
Конкретный `Tournament` ссылается непосредственно на такую строку и на
`ScoringConfig` сезона. Поэтому изменение текущих `TournamentTypeRule` или
экономики ретроактивно меняет карточку исторического турнира и конфигурацию,
которую CLOSED correction использует для повторного расчёта.

Минимально безопасная целевая граница:

```text
TournamentType (изменяемая identity/presentation)
  -> TournamentVariant (неизменяемая версия игровых правил)
       -> TournamentVariantOperation -> EconomyOperation (неизменяемая операция)
       -> TournamentPrizeRule (место + доля + множитель)
  -> Tournament (ссылка на неизменяемый variant)
```

Физически копировать конфигурацию варианта в каждую строку `Tournament` не
нужно, если variant и его дочерние строки после первого использования строго
неизменяемы, удаление запрещено FK `RESTRICT`, а любые изменения создают новый
variant. Для дополнительной защиты и диагностики полезен `config_fingerprint`
и snapshot fingerprint в `Tournament`, но не дублирование всех полей.

До реализации требуется решение владельца по двум блокирующим вопросам:

- новые prize shares должны суммироваться до 100%, тогда как текущий scoring v2
  намеренно содержит 120% базовых коэффициентов;
- KO/BKO point values сегодня принадлежат сезонному `ScoringConfig`, а целевая
  формулировка относит независимые настройки KO/BKO к variant.

## 1. Фактическая архитектура существующих турниров

### 1.1 Слои и транзакции

Текущий runtime следует границе
`Telegram/HTTP -> DTO -> Service -> Repository -> ORM`, зафиксированной в
`docs/development-contract.md`.

- `TournamentPlanningService` владеет календарём, недельным шаблоном,
  доступностью форматов и созданием `Tournament`.
- `TournamentService` владеет пользовательским расписанием и регистрациями.
- `TournamentCheckInService` создаёт участника (`TournamentResult`) и погашает
  reward в одной транзакции.
- `ResultService` редактирует ACTIVE results, проверяет readiness и закрывает
  турнир.
- `ClosedTournamentCorrectionService` пересчитывает исправленный CLOSED
  tournament по конфигурации, на которую тот ссылается сейчас.
- `TournamentPublicationService` строит preview/publication.

Repositories не коммитят. Mutation commit/rollback принадлежит service.
Конструктор должен сохранить эту границу: draft живёт в FSM/HTTP request,
canonicalization, semantic comparison и persistence принадлежат отдельному
application service, а не handler.

### 1.2 Что сейчас называется tournament type

ORM находится в `backend/app/db/models/tournament_type.py`.

`TournamentType` хранит:

- `code` — уникальный stable code, сейчас также кодирует версию;
- `name`, `short_name`, `calendar_code`, `description`;
- `is_creatable` — доступность для нового календаря, не полноценный archive;
- timestamps.

Один-к-одному к нему привязаны:

- `TournamentTypeRule`;
- `TournamentEconomyConfig`.

Один-ко-многим привязаны `TournamentRebuyConfig` и
`WeeklyTournamentTemplate`.

Примеры фактического versioning: `classic`, `classic_v2`, `classic_v3`,
`bounty_v2`, `bounty_v3`, `freezeout_v2`, `deep_stack_v2`, `satellite_v2`.
Это фактически variants, реализованные как отдельные types.

`TournamentTypeRepository.get_config()` загружает type, одну economy row,
упорядоченные rebuys и одну rule row. Semantic equality/fingerprint отсутствует.

### 1.3 Создание и изменение конкретного турнира

`TournamentPlanningService.create_calendar_tournament()`:

1. проверяет SUPERADMIN;
2. запрещает вторую строку на дату;
3. принимает только `is_creatable=true` и не `legacy_unknown`;
4. находит Season по дате;
5. создаёт `Tournament` с `tournament_type_id` и
   `season.scoring_config_id`;
6. оставляет `registration_open=false`.

`TournamentPlanningService.change_calendar_tournament_type()` может менять type
только у будущего ACTIVE tournament без fact data. Текущая модель меняет ссылку
целиком, потому что type и variant не разделены.

Название/код исторических турниров читаются через join к текущей строке
`TournamentType` (`tournament_view()`, repository projections, API schemas).
Поэтому изменение `name`, `short_name` или `calendar_code` отражается в истории,
что соответствует целевой модели. Но тот же join используется для economy/rules,
что уже не соответствует требованию immutable tournament configuration.

### 1.4 Архивация и недельная ротация

Полноценного archive state сейчас нет. Старое поле `status` удалено migration
`5d6e7f8a9b0c`. `is_creatable` означает только доступность для новых турниров.

`TournamentPlanningService.set_tournament_format_creatable()` при отключении
также удаляет type из активных `WeeklyTournamentTemplate`. Historical
`Tournament` не меняется.

Ротация хранит `tournament_type_id`, то есть сейчас указывает на конкретную
версию. В целевой схеме template должен указывать на конкретный immutable
variant, а не на mutable type: иначе сохранение нового variant незаметно изменит
будущие autofill semantics.

## 2. Таблицы и связи

### 2.1 Текущая схема

| Таблица | Важные поля | Связи/ограничения |
|---|---|---|
| `tournament_types` | code, name, short_name, calendar_code, description, is_creatable | unique code |
| `tournament_type_rules` | points_multiplier, prize_place_multiplier, selected places JSON, knockout_mode, supports_bonus_points | unique FK type, CASCADE |
| `tournament_economy_configs` | entry fee/stack, addon fee/stack | unique FK type, CASCADE |
| `tournament_rebuy_configs` | rebuy_order, fee, stack | FK type, order not unique in DB |
| `weekly_tournament_templates` | weekday, type FK, rotation_order, is_active | type CASCADE |
| `scoring_configs` | five place coefficients, KO/BKO/Main KO values | referenced by Season and Tournament |
| `seasons` | starts/ends, scoring_config_id | one open-ended season |
| `tournaments` | date, type FK, scoring FK, fund, status, registration_open | unique date, both FKs RESTRICT |
| `tournament_results` | participant, place, KO/BKO, persisted point buckets | unique tournament/player |

Смежные fact tables (`tournament_registrations`, photos, combinations,
publications, rewards, Hall of Fame) ссылаются на Tournament/result/player и не
нуждаются в type-specific migration при сохранении Tournament IDs.

### 2.2 Где конфигурация изменяема сейчас

ORM не запрещает UPDATE rules/economy/rebuys. Runtime в основном меняет только
`is_creatable`, однако schema contract не защищает historical semantics от
будущего editor. Это критично перед внедрением конструктора.

`Tournament.scoring_config_id` уже является правильным примером tournament-bound
version reference: изменение Season default не меняет существующий Tournament.
Аналогичный принцип нужен для variant.

## 3. Формулы начисления очков

Canonical pure functions находятся в `backend/app/services/result_rules.py`.

### 3.1 Призовые очки

`calculate_tournament_points()` вычисляет:

```text
tournament_fund
* scoring_config.place_N_coefficient
* tournament_type_rule.points_multiplier
* optional tournament_type_rule.prize_place_multiplier
```

Последний множитель применяется, если место входит в JSON
`prize_place_multiplier_places`. Один общий coefficient применяется ко всему
выбранному набору мест; индивидуальных значений по месту сейчас нет.

Поддерживаются только места 1..5. Коэффициенты находятся в `ScoringConfig`, а не
в type rule. Текущий scoring v2 имеет `0.45, 0.30, 0.20, 0.15, 0.10`; сумма 1.20
намеренна и документация прямо говорит, что это независимые коэффициенты, а не
распределение одного 100%-ного пула.

### 3.2 KO/BKO

`calculate_knockout_points()` разделяет capability и value:

- `TournamentTypeRule.knockout_mode` выбирает доступные поля;
- `ScoringConfig` задаёт point values.

Режимы:

- `none`: KO points всегда 0;
- `small`: только `knockouts_count * knockout_small_points`;
- `small_big`: KO small + BKO big;
- `main_ko`: KO/BKO используют отдельные
  `knockout_main_points/knockout_main_final_points`.

`main_ko` — отдельный algorithm branch в `result_rules.py`,
`result_field_policy.py`, result DTOs, Telegram result formatters/keyboards и
publication service. Для отказа от режима недостаточно убрать label: historical
variants должны быть материализованы как обычные независимые KO/BKO values.

### 3.3 Бонусные очки

Capability хранится в `TournamentTypeRule.supports_bonus_points`. Значение
вводится вручную и сохраняется в `TournamentResult.bonus_points`. Оно не
пересчитывается при close:

```text
total_points = tournament_points + knockout_points + bonus_points
```

Специальная презентационная ветка обнаружена в
`TournamentResultsView.bonus_points_label`:

```text
mystery_bounty -> "Доп. очки"
остальные      -> "Бонус"
```

Её используют Telegram result handlers/formatters. Целевое единое название
«Бонусные очки» следует хранить как presentation constant, а branch по stable
type code удалить отдельным behavior-preserving этапом.

### 3.4 Фонд

Фонд не вычисляется из экономики. `ResultService.preview_tournament_close()` и
`close_tournament()` принимают введённый SUPERADMIN fund. `validate_tournament_fund()`
требует положительное целое, кратное 10. Для imported CLOSED tournament допускается
NULL. Это полностью совместимо с целевой моделью.

## 4. Текущие проверки результатов

### 4.1 До close

Чекины создают `TournamentResult` сразу. Отдельного статуса «игра началась» нет.
ACTIVE tournament остаётся доступен для check-in/result editing по текущей
business-day/role policy.

`ResultService._readiness_view()` и `validate_game_results()` требуют:

- хотя бы одного участника;
- места `1..min(5, number_of_players)` без пропусков;
- отсутствие duplicate places;
- минимум один KO для `small`;
- минимум один KO или BKO для `small_big`/`main_ko`;
- хотя бы одно фото.

Bonus capability не создаёт readiness requirement: нули допустимы.
BKO отдельно не обязателен; в двухрежимном турнире достаточно любого KO/BKO.

### 4.2 Доступность полей

`result_field_policy.is_result_field_allowed()`:

- place всегда доступно;
- bonus доступен при `supports_bonus_points`;
- KO доступен для small/small_big/main_ko;
- BKO доступен для small_big/main_ko.

Эта pure policy переиспользуется ACTIVE results и correction. В target она
должна принимать semantic variant capabilities (`ko_enabled`, `bko_enabled`,
`bonus_enabled`) без знания type code.

### 4.3 Close

`ResultService.close_tournament()` повторно проверяет readiness, получает
Tournament-bound `ScoringConfig` и current rule по `tournament_type_id`, считает
points, переводит status в CLOSED, выдаёт rewards и делает один commit.
Publication является отдельным use-case.

### 4.4 CLOSED correction

`ClosedTournamentCorrectionService` хранит transport-neutral draft, проверяет
stale snapshot, capabilities, duplicate players/places, пересчитывает points,
reconciles rewards и коммитит атомарно.

Риск текущей схемы: correction читает rule/economy через текущий
`tournament_type_id`. После появления mutable editor изменение type config
изменило бы повторный расчёт старого турнира. Новый variant boundary обязан быть
введён до разрешения редактирования игровых параметров.

### 4.5 Динамическая target validation

В target readiness должна выводиться из variant:

- `required_prize_places = min(configured_prize_places, participant_count)`;
- требуются последовательные места от 1 до этого числа;
- доли существуют ровно для configured places и для authorable variants дают
  сумму 100%;
- отсутствующее место не перераспределяет долю;
- KO requirement задаётся явно. Не следует автоматически считать
  `ko_enabled=true` требованием «минимум один KO», пока владелец не подтвердит
  это правило;
- bonus остаётся optional numeric field, если не введён отдельный requirement;
- фото остаётся отдельным close policy, не свойством variant.

## 5. Карта зависимостей от типов и режимов

### 5.1 Реальные type-code branches

| Место | Текущее поведение | Предлагаемое изменение |
|---|---|---|
| `TournamentResultsView.bonus_points_label` | `mystery_bounty` называется «Доп. очки» | удалить branch, общий label «Бонусные очки» |
| `UserStatisticsService.historical_tournament_display_name()` | special fallback только для `legacy_unknown` | сохранить explicit legacy marker, не использовать real type code для математики |
| `TournamentPlanningService` / `TournamentTypeRepository` | исключают `legacy_unknown` из создания | заменить semantic flags `is_archived/is_legacy_unknown` |
| `tournament_type_display_name()` | presentation mapping version codes | после миграции имя берётся из mutable type, variant number добавляется отдельным formatter |
| maintenance/import scripts | stable codes выбирают конкретные configs | после migration резолвить type slug + variant number/fingerprint |

Фактических специальных scoring branches для Satellite, Month Main, Classic,
Freeroll или Mystery Quest не найдено. Их поведение задаётся data rows. Satellite
qualification 1–2 остаётся текстом description; отдельной ticket/reward domain
нет. Mystery Quest отличается data-driven `supports_bonus_points`, но не имеет
уникального calculation algorithm.

### 5.2 Knockout-mode dependencies

Значения `none/small/small_big/main_ko` используются в:

- `result_rules.py` — расчёт и validation;
- `result_field_policy.py` — capability;
- `ResultService`, `ClosedTournamentCorrectionService`,
  `TournamentParticipantService` — сбор DTO;
- `TournamentPublicationService` — top knockouters;
- `TournamentResultsView` — entered-result logic;
- Telegram result/admin/close formatters и keyboards;
- planning cards и API schemas.

Нужно заменить string-set checks на один DTO/value object capabilities, иначе
новый constructor будет размазывать комбинации флагов по presentation.

### 5.3 Количество призовых мест

Сейчас оно не хранится. `TournamentResultsView.required_places` жёстко выводит
максимум пять из числа участников. Place DB check также ограничивает 1..5.
Target требует новую persisted collection prize rules и изменение DB constraint.

### 5.4 Season scoring

Season содержит default `scoring_config_id`; при создании Tournament ссылка
копируется в него. Это защищает существующий Tournament от последующего
изменения Season boundary/default. `ScoringConfig` при этом не имеет stable code,
а его строки технически изменяемы.

Target должен либо:

1. сохранить immutable scoring profile как отдельную часть composite tournament
   config; либо
2. материализовать place/KO values непосредственно в immutable variant.

Смешивать оба источника после migration нельзя: должен существовать один
authoritative calculation input.

### 5.5 Presentation, API и статистика

- Calendar/month/week/buttons используют current type name/calendar code.
- Player schedule и registration API строят details из current type config.
- History/profile/rating используют persisted result points; пересчёта нет.
- Rewards и notifications читают current tournament type name для текста.
- Achievements/Hall of Fame не зависят от tournament type для выдачи в текущем
  runtime и сохраняются без изменений.
- Publication строит point totals из calculated/persisted results и использует
  knockout capabilities для секции top knockouters.

В target API должен возвращать `type {id,name,prefix}` и
`variant {id,number,calendar_code,configuration}` отдельно. Telegram custom
presentation не должна становиться domain identity.

## 6. Предлагаемая целевая схема БД

### 6.1 TournamentType

```text
tournament_types
  id PK
  slug/code UNIQUE immutable technical identity
  name NOT NULL
  description NULL
  calendar_prefix NOT NULL
  is_archived NOT NULL
  next_variant_number NOT NULL (monotonic; optional cached allocator)
  created_at, updated_at
```

`short_name` можно удалить после migration, если отдельный UX действительно не
нужен. Если нужен — оставить как presentation field type, не variant.

Constraints:

- normalized non-empty name;
- prefix уникален среди non-archived types;
- prefix содержит разрешённые Telegram-visible characters;
- при decimal suffix и лимите 3 символа prefix должен быть длиной 1–2.

Рекомендуемое исчерпание: decimal numbering, номера не переиспользуются. Prefix
из одного символа поддерживает 1..99, из двух — 1..9. При исчерпании creation
fail-closed с предложением сократить prefix или создать новый type. Автоматически
переходить на base36 без отдельного решения нельзя, потому что номер перестанет
быть очевидным порядковым номером.

Изменение prefix пересчитывает отображаемый calendar code всех вариантов, но не
меняет variant number/configuration.

### 6.2 TournamentVariant

```text
tournament_variants
  id PK
  tournament_type_id FK RESTRICT
  variant_number > 0
  is_archived NOT NULL
  config_fingerprint UNIQUE within type
  bonus_points_enabled NOT NULL
  ko_enabled NOT NULL
  ko_points >= 0 NULL iff disabled
  bko_enabled NOT NULL
  bko_points >= 0 NULL iff disabled
  global_prize_multiplier NULL
  configuration_status ('canonical', 'legacy_unknown')
  created_at
  UNIQUE(type_id, variant_number)
  UNIQUE(type_id, config_fingerprint)
```

Не хранить editable name/description/calendar code в variant. Display:
`type.name + variant_number` и `type.calendar_prefix + variant_number`.

`config_fingerprint` строится application-side из canonical semantic structure:

- Decimal normalized to fixed canonical strings;
- ordered economy operations represented by kind/order/fee/stack;
- prize rules sorted by place;
- booleans and point values explicit;
- database IDs/timestamps absent.

Сравнение должно сначала искать fingerprint, затем для защиты от collision
сравнивать canonical structure field-by-field. Поиск включает archived variants.

### 6.3 Prize rules и multipliers

```text
tournament_variant_prize_rules
  variant_id FK CASCADE
  place > 0
  fund_share NUMERIC
  place_multiplier NUMERIC default 1
  PRIMARY KEY (variant_id, place)
```

Последовательность мест проверяется service до insert. Для новых canonical
variants сумма shares строго `1.0000`. DB может проверять отдельный range, но
межстрочную сумму/последовательность SQLite CHECK не обеспечит; service делает
authoritative validation в одной транзакции.

Взаимоисключающие UX modes нормализуются в одну структуру:

- global mode записывает одинаковый multiplier для всех prize rows;
- individual mode записывает выбранное значение по месту, остальные `1`.

В canonical payload дополнительно хранится mode, если необходимо восстановить
точно тот же editor UX. Иначе две семантически одинаковые конфигурации обязаны
deduplicate независимо от того, каким экраном они были введены.

### 6.4 Экономические операции

Минимальная нормализованная модель:

```text
economy_operations
  id PK
  kind ('entry','rebuy','addon')
  fee_rub >= 0
  stack > 0
  is_archived
  fingerprint UNIQUE(kind, fee, stack)

tournament_variant_operations
  variant_id FK RESTRICT
  operation_id FK RESTRICT
  position > 0
  PRIMARY KEY (variant_id, position)
```

Операция является immutable value/preset. «Редактирование» library preset
создаёт или переиспользует другую operation row и архивирует старую для выбора;
существующие variants остаются на прежнем ID. Одинаковые entry/rebuy/addon value
rows переиспользуются между types/variants. Kind входит в identity: одинаковые
800/30000 для entry и rebuy не являются одной operation семантически.

Variant validation: ровно один entry, не более одного addon, произвольная
упорядоченная последовательность rebuys; полный operation order входит в
fingerprint.

### 6.5 Tournament snapshot decision

Рекомендация: заменить `tournament_type_id` на `tournament_variant_id`, а type
получать через variant. Не копировать все child rows в Tournament.

Условия безопасности:

- variant и operations/prize rules нельзя UPDATE после создания;
- archive не удаляет rows;
- FK Tournament -> Variant использует RESTRICT;
- repository не предоставляет generic update;
- correction всегда резолвит config через Tournament.variant;
- migration/tests проверяют fingerprint и immutable equivalence.

Опционально `Tournament.config_fingerprint_at_creation` позволяет обнаружить
ручное повреждение DB, но не является вторым источником правил.

## 7. Стратегия миграции старых данных

### 7.1 Общий принцип

Миграцию выполнить expand -> backfill/verify -> switch runtime -> contract, а не
одним destructive batch rebuild. Production SQLite требует остановки сервиса и
backup перед schema switch.

### 7.2 Mapping существующих version codes

Предварительное family mapping:

| Старые codes | Новый type | Номера |
|---|---|---|
| classic, classic_v2, classic_v3 | Classic | 1, 2, 3 |
| bounty, bounty_v2, bounty_v3 | Bounty | 1, 2, 3 |
| freezeout, freezeout_v2 | Freezeout | 1, 2 |
| deep_stack, deep_stack_v2 | Deep Stack | 1, 2 |
| satellite, satellite_v2 | Satellite | 1, 2 |
| freeroll | Freeroll | 1 |
| остальные real codes | отдельный type | 1 |
| legacy_unknown | archived Unknown | legacy unknown variant |

Это mapping требует явного owner approval для `double_double`, White/Black Party,
Boss Bounty, Mystery Bounty, Mystery Quest, MAIN KO, Month Main и Slow Blinds:
схожее название не доказывает принадлежность одному type.

`next_variant_number` устанавливается в `max(existing number)+1` и никогда не
уменьшается после archive. Номера Classic сохраняются.

### 7.3 Конфигурации и scoring

Для каждой старой type row canonicalizer читает rule/economy/rebuys. Отсутствие,
duplicate rebuy_order или malformed selected-place JSON должно fail closed либо
создавать явно `legacy_unknown`, но не молча подставлять defaults.

Главная неоднозначность: один старый type мог использоваться Tournament rows с
разными `scoring_config_id`. Если KO values и prize coefficients переходят в
variant, одной type row недостаточно для восстановления одного variant.

Безопасные варианты:

1. grandfathered tournament config snapshots для каждой distinct пары
   `(old_type_config, scoring_config)`; пользовательские номера variants
   назначаются только canonical lineage, snapshots скрыты от создания;
2. сохранить immutable scoring profile отдельной ссылкой Tournament и не считать
   его частью variant.

Первый вариант ближе к «variant содержит полный набор», второй проще и ближе к
текущей модели. Решение требуется до DDL.

Сумма scoring v2 120% не может пройти новый 100%-constraint. Рекомендация:
historical imported/grandfathered configs разрешить как immutable legacy, а все
новые constructor variants валидировать на 100%. Нельзя нормализовать 120% до
100%: это изменит historical/correction results.

### 7.4 Перепривязка данных

Порядок backfill:

1. создать новые type/variant/operation/prize tables;
2. вставить type families и immutable variants;
3. построить old type ID -> new variant ID mapping table;
4. добавить nullable `tournaments.tournament_variant_id`;
5. заполнить по mapping, сохраняя все Tournament IDs;
6. перепривязать `weekly_tournament_templates` к variant;
7. проверить every Tournament/template mapped exactly once;
8. сделать FK non-null;
9. переключить runtime;
10. только в отдельной contract migration удалить старые config tables/columns.

`TournamentResult` points, places, KO/BKO/bonus, rewards, publications,
achievements, registrations, photos и combinations не пересчитываются и не
пересоздаются.

### 7.5 Legacy unknown

Imported CLOSED tournaments с `legacy_unknown` имеют authoritative persisted
points, но конфигурацию нельзя восстановить однозначно. Для них нужен explicit
immutable unknown variant. Normal reads продолжаются. Correction, требующая
recalculation, должна либо быть запрещена с controlled error, либо требовать
SUPERADMIN выбрать verified config до apply. Молчаливые defaults небезопасны.

### 7.6 Проверки migration

На fresh и production-like SQLite:

- Alembic single head/current/check;
- row counts и IDs всех tournaments/results/rewards/achievements до/после;
- every Tournament has a valid variant;
- every variant has valid operation/prize configuration или explicit legacy flag;
- Classic variant numbers 1/2/3 preserved;
- no reused `(type_id, variant_number)`;
- no orphan FK, `PRAGMA foreign_key_check` empty;
- `PRAGMA integrity_check = ok`;
- sampled old/new calculations identical for every reconstructable CLOSED
  tournament;
- correction preview before/after migration produces the same values;
- type rename/prefix change changes display only;
- archived variants remain discoverable for semantic deduplication.

Rollback: keep old tables and dual-read verification until runtime switch is
accepted. After contract migration, rollback requires DB backup restore; do not
attempt lossy reverse mapping for arbitrary new constructor variants.

## 8. Предлагаемый Telegram UX

### 8.1 Entry structure

Reuse current SUPERADMIN path `Турниры -> Календарь -> Шаблон расписания ->
Настроить список турниров`, but separate identity and variants:

```text
⚙️ Типы турниров
  -> Type card
       Название
       Описание
       Префикс
       Варианты
       Архивировать / восстановить
  -> ➕ Новый тип
```

Type card variant list:

```text
Классика
К1 — вариант 1
К2 — вариант 2
К3 — вариант 3
➕ Новый вариант
```

Archived variants доступны из отдельного filter и участвуют в deduplication, но
не предлагаются для календаря/template.

### 8.2 Variant editor

Draft хранится в FSM. Root card содержит готовое summary и отдельные кнопки:

```text
🎟 Вход
🔁 Ребаи
➕ Аддон
🏅 Призовые места
✖️ Множители
🥊 KO
👑🥊 BKO
🎁 Бонусные очки
✅ Проверить и сохранить
❌ Отмена
```

Каждый nested screen имеет Back к variant card и Cancel к type list. Handler
только управляет FSM/navigation; typed draft canonicalization и validation
выполняет `TournamentVariantManagementService`.

Final preview показывает все параметры, computed calendar code, сумму prize
shares, operation order и предупреждение «после создания не редактируется».

Save use-case повторно валидирует authoritative type/prefix, canonicalizes draft,
сравнивает со всеми variants включая archived:

- match -> возвращает existing variant без новой строки/номера;
- no match -> атомарно резервирует next number, создаёт variant и child rows;
- capacity exhausted -> controlled error без partial writes.

### 8.3 Economy library

Отдельный экран:

```text
💰 Операции
  Входы
  Ребаи
  Аддоны
  Архивные
  ➕ Создать операцию
```

Кнопка variant operation picker показывает `800 ₽ / 30 000`. Изменение preset
реализуется как «создать новую операцию на основе этой», не UPDATE существующей.

### 8.4 Calendar and templates

Calendar/manual picker выбирает конкретный variant. Type archive скрывает все
его active variants из новых selection; variant archive скрывает только его.
Existing Tournament и template draft остаются stable. При archive variant,
используемого active template, нужен текущий confirm flow с перечислением
affected weekdays.

Callback payload содержит variant ID, не type name/code. Page restoration и
fail-closed stale callback semantics повторяют текущий planning flow.

## 9. Риски и обратная совместимость

### Высокие

1. **120% против 100%.** Нельзя применить новый authoring invariant к scoring v2
   без grandfathering или изменения математики.
2. **Season scoring ownership.** Не определено, остаются ли коэффициенты/KO values
   в Season или полностью переходят в Variant.
3. **Mutable historical rules.** Editor нельзя выпускать до immutable variant FK
   для Tournament/correction.
4. **Legacy unknown.** Нельзя безопасно пересчитать исправление без config.
5. **SQLite migration.** Перенос FK/NOT NULL потребует batch rebuild и service
   downtime/backup.

### Средние

- type rename должен намеренно менять historical labels, но не publication
  snapshots, если уже опубликованный payload сравнивается с current name;
- operation dedup требует canonical decimals/order и collision-safe equality;
- prefix rename может создать collision календарных codes между types;
- variant allocation требует concurrency-safe unique constraint/retry;
- DB сейчас не запрещает duplicate rebuy_order;
- reward notification text читает current type name, что соответствует target,
  но может отличаться от текста, отправленного ранее;
- maintenance scripts содержат old stable codes и должны перейти на semantic
  type+variant lookup.

### Низкие

- API DTO versioning для WebApp;
- pagination после роста числа types/variants;
- Telegram callback length, если туда попадёт слишком много navigation state.

## 10. Пошаговый план реализации

Каждый этап должен быть отдельным проверяемым изменением.

1. **Зафиксировать решения владельца.** 100%/legacy 120%, Season scoring,
   decimal suffix capacity, KO readiness, family mapping.
2. **Ввести pure canonical config DTO/value objects.** Никакой DB/UI migration;
   semantic normalization, validation, fingerprint tests.
3. **Добавить expand schema.** Types identity, variants, prize rows, immutable
   economy operations; старый runtime продолжает работать.
4. **Backfill-only migration/maintenance validation.** Создать mapping и отчёт,
   ничего не переключать; проверить production copy.
5. **Variant read repository/service.** Dual-read equivalence tests для calendar,
   schedule cards, results capabilities and scoring.
6. **Перевести Tournament creation/template на variant IDs.** Existing create,
   autofill, edit/delete semantics без нового editor.
7. **Перевести result/close/correction/publication на immutable config.** Golden
   calculations against old implementation.
8. **Унифицировать capabilities и bonus label.** Удалить `main_ko` algorithm branch
   только после исторического mapping; label «Бонусные очки».
9. **Добавить read-only type/variant management screens/API.** Проверить UX и
   pagination.
10. **Добавить type editor.** Rename/description/prefix/archive с collision checks.
11. **Добавить economy library и variant FSM editor.** Preview, dedup, atomic save.
12. **Contract migration.** Удалить legacy config columns/tables только после
    production verification and rollback window.
13. **Documentation/manual tests/deployment rehearsal.** Fresh + production-like
    SQLite, full suite, backup/restore drill.

## 11. Вопросы, требующие решения владельца

1. Должны ли новые prize shares быть ровно 100%, а исторический scoring v2 120%
   остаться grandfathered, или меняется сама scoring semantics?
2. Являются ли place coefficients и KO/BKO point values свойствами Variant или
   Season scoring profile? Если Variant — как нумеровать один format, который
   исторически использовался с несколькими ScoringConfig?
3. Требует ли включённый KO/BKO хотя бы одного knockout для readiness, или
   capability лишь разрешает поле?
4. Нужны ли разные point values KO/BKO в каждом variant, либо только независимые
   toggles поверх season values?
5. Decimal numbering обязательно? Рекомендуемое ограничение prefix 1–2 символа
   и capacity 99/9 приемлемо?
6. При rename type historical screens должны меняться, а уже отправленные
   publication records, очевидно, нет. Нужно ли хранить published display
   snapshot для diff/audit?
7. `short_name` остаётся отдельным type field или UI полностью переходит на
   `name`?
8. Какие текущие codes принадлежат одной family помимо очевидных
   Classic/Bounty/Freezeout/Deep Stack/Satellite?
9. Разрешено ли создавать variant без rebuy или addon? Entry всегда обязателен?
10. Нужны ли нулевые fee operations как Freeroll entry в общей library?
11. Что делать с correction для `legacy_unknown`: запретить recalculation или
    требовать ручной verified config assignment?
12. Archive type должен автоматически убирать variants из weekly templates или
    только блокировать новые selections с отдельным confirm?

## Приложение: основные проверенные компоненты

- `backend/app/db/models/tournament_type.py`
- `backend/app/db/models/tournament.py`
- `backend/app/db/models/tournament_result.py`
- `backend/app/db/models/scoring_config.py`
- `backend/app/db/models/season.py`
- `backend/app/db/repositories/tournament_type_repository.py`
- `backend/app/db/repositories/tournament_repository.py`
- `backend/app/services/tournament_planning_service.py`
- `backend/app/services/tournament_service.py`
- `backend/app/services/tournament_check_in_service.py`
- `backend/app/services/tournament_participant_service.py`
- `backend/app/services/result_service.py`
- `backend/app/services/closed_tournament_correction_service.py`
- `backend/app/services/result_rules.py`
- `backend/app/services/result_field_policy.py`
- `backend/app/services/tournament_publication_service.py`
- `backend/app/services/dto/results.py`
- `backend/app/services/dto/tournaments.py`
- `backend/app/bot/telegram/handlers/superadmin/tournaments.py`
- `backend/app/bot/telegram/keyboards/superadmin/tournaments.py`
- `backend/app/bot/telegram/formatters/tournaments.py`
- `backend/app/api/v1/admin_planning.py`
- `backend/app/api/v1/schemas/admin_planning.py`
- migrations `d1fb9d1f0c4b`, `4c5d6e7f8a9b`, `5d6e7f8a9b0c`,
  `6e7f8a9b0c1d`, `7f8a9b0c1d2e` and current head lineage.
