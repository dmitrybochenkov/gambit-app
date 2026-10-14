# Gambit: аудит системы наград перед расширением конструктора турниров

Дата аудита: 2026-10-12
Режим: read-only анализ актуального рабочего дерева после этапов конструктора 1, 2, 3A и 3B.

## 1. Текущая модель и жизненный цикл

### 1.1. Что в коде является reward

В текущем домене reward — это только бонус фишками к первому стеку. Он не является
`bonus_points`, рейтинговыми очками или Hall of Fame achievement.

- Единственный enum: `PlayerRewardType.PRIZE_STACK_BONUS = "prize_stack_bonus"`
  (`backend/app/db/models/enums.py:49-50`).
- ORM-сущность: `PlayerReward`, таблица `player_rewards`
  (`backend/app/db/models/player_reward.py:19-96`).
- Канонические параметры выдачи захардкожены в
  `backend/app/services/player_reward_service.py:35-41`:
  1 место — 40 000, 2 место — 30 000, 3 место — 20 000 фишек;
  срок — 7 дней; reminder — за 4 дня.
- DB CHECK разрешает только `prize_stack_bonus`, только положительное количество
  фишек и только source place 1..3
  (`backend/app/db/models/player_reward.py:80-94`).

`PlayerReward` хранит уже материализованный факт награды: игрока, тип, количество
фишек, исходный турнир и место, даты выдачи/окончания, а также полный факт
использования (`redeemed_at`, турнир, администратор и игровой день). Отдельного
статуса `active/expired/revoked` в БД нет. Active/expired вычисляется запросом;
API сейчас возвращает только активные записи и проставляет DTO status=`active`
(`backend/app/services/player_reward_views.py:10-36`).

### 1.2. Связи и ограничения

- `player_id -> users.id`, `ON DELETE RESTRICT`.
- `source_tournament_id -> tournaments.id`, `ON DELETE CASCADE`.
- `redeemed_tournament_id -> tournaments.id`, `ON DELETE SET NULL`.
- `redeemed_by_user_id -> users.id`, `ON DELETE SET NULL`.
- Unique `(source_tournament_id, player_id, reward_type)` обеспечивает одну
  награду данного типа игроку от турнира.
- Unique `(player_id, redeemed_tournament_day)` обеспечивает не более одной
  использованной награды за игровой день.

Источники: ORM `backend/app/db/models/player_reward.py:22-94`, исходная migration
`backend/alembic/versions/f4b5c6d7e8f9_add_player_rewards.py:20-123` и reminder
migration `backend/alembic/versions/f5c6d7e8f9a0_add_reward_expiration_reminders.py`.

Прямой FK на `TournamentResult`, `Season`, старый `TournamentType` или новый
`TournamentVariant` отсутствует. Provenance идёт через `source_tournament_id` и
`source_place`; турнир уже хранит `variant_id`.

### 1.3. Выдача при закрытии

`ResultService.close_tournament()`:

1. проверяет SUPERADMIN и готовность;
2. загружает runtime rules;
3. записывает fund/status и пересчитывает points;
4. вызывает `PlayerRewardService.issue_prize_stack_bonuses_for_closed_tournament()`;
5. делает один commit.

См. `backend/app/services/result_service.py:198-237`. Выдача выбирает результаты с
местами 1..3, берёт глобальные константы, проверяет существование reward и создаёт
строки (`backend/app/services/player_reward_service.py:259-317`). Таким образом
закрытие, points и rewards атомарны. Тест rollback при ошибке выдачи находится в
`backend/tests/test_result_service.py:1754-1815`.

Идемпотентность обеспечена двумя слоями: `exists_for_source()`
(`backend/app/db/repositories/player_reward_repository.py:131-145`) и DB unique.
Обычное повторное закрытие также не проходит status guard. При конкурентной гонке
DB unique остаётся последним барьером; ошибка не проглатывается и откатывает close.

### 1.4. Уведомление после commit

Persisted reward возвращается как `PlayerRewardNotificationView`. Обёртка
`TournamentRewardUseCases.close_tournament()` вызывает delivery только после
возврата из сервиса, то есть после commit, и делает это best-effort
(`backend/app/services/business_notification_use_cases.py:147-175`). Telegram
пропускает игроков без реального `telegram_id` и изолирует ошибку каждого send
(`backend/app/bot/telegram/notifications.py:47-65`). Публичная публикация
результатов к выдаче reward не относится.

Риск: transactional outbox отсутствует. Crash между commit и отправкой не
откатывает reward, но уведомление не будет автоматически воспроизведено. Это
соответствует текущему best-effort contract, однако важно для будущих наград.

### 1.5. CLOSED correction

Preview и apply строят желаемое состояние наград из актуальных мест результатов.
`ClosedTournamentCorrectionService` вызывает preview/apply reconciliation
(`backend/app/services/closed_tournament_correction_service.py:420-432,
494-507,823-869`). Сам алгоритм находится в
`PlayerRewardService._plan_prize_stack_bonus_reconciliation_for_closed_tournament()`
(`backend/app/services/player_reward_service.py:347-487`):

- игрок выпал из top-3 — reward удаляется;
- место в top-3 изменилось — amount/place обновляются;
- новый игрок вошёл в top-3 — reward создаётся;
- unchanged row не меняется;
- при отсутствии исходных reward lifecycle восстанавливается от даты турнира;
  при наличии — сохраняются минимальные исходные `issued_at/valid_through`
  (`backend/app/services/player_reward_service.py:506-523`).

Результаты, rescoring и reconciliation коммитятся одной транзакцией, а исключение
вызывает rollback (`backend/app/services/closed_tournament_correction_service.py:439-515`).
Уведомления отправляются после commit через тот же use-case boundary
(`backend/app/services/business_notification_use_cases.py:177-193`).

Существенная текущая семантика: использованный reward не блокирует correction.
Он попадает в `used_reward_warnings`, но если перестал соответствовать месту, ORM
row всё равно удаляется (`backend/app/services/player_reward_service.py:381-411`).
То есть отдельного audit/revoked состояния нет, и история redemption может быть
физически потеряна. Пользовательский текст называет это «аннулирован», но в БД это
delete (`backend/app/bot/telegram/texts/user/rewards.py:105-116`).

Legacy unknown correction фактически fail-closed: пересчёт вызывает runtime
resolver с `require_recalculable=True`, а legacy unknown отвергается
(`backend/app/services/closed_tournament_correction_service.py:872-887`,
`backend/app/services/tournament_runtime_rules.py:66-84`).

### 1.6. Использование при check-in

Активная награда означает `redeemed_at IS NULL` и `valid_through >= business_date`;
список сортируется по сроку, времени выдачи и ID
(`backend/app/db/repositories/player_reward_repository.py:28-53`). ADMIN выбирает
reward в check-in UI. Redemption записывает турнир, администратора и игровой день
(`backend/app/services/player_reward_service.py:229-257`).

`TournamentCheckInService._check_in_user()` выполняет redemption и создание
`TournamentResult` в одной session/transaction, затем один commit
(`backend/app/services/tournament_check_in_service.py:520-571`). Поэтому неуспешный
check-in не должен оставить использованный reward, и наоборот. Отдельный public
`redeem_reward()` также проверяет доступ к открытому турниру и переводит unique
ошибку одного reward/day в typed error
(`backend/app/services/player_reward_service.py:195-227`).

### 1.7. Отображение и доступные административные операции

Telegram:

- профиль показывает активные бонусы: `backend/app/bot/telegram/texts/user/profile.py:118-130`;
- check-in даёт выбрать/подтвердить/пропустить reward:
  `backend/app/bot/telegram/handlers/admin/check_in.py:338-472`,
  `backend/app/bot/telegram/keyboards/admin/check_in.py:402-485`;
- CLOSED correction показывает diff и warning использованной награды:
  `backend/app/bot/telegram/formatters/results.py:260-286`;
- выдача, correction и expiration reminder имеют отдельные тексты:
  `backend/app/bot/telegram/texts/user/rewards.py`;
- scheduler reminder выбирает ещё активные записи и помечает sent только после
  успешной отправки (`backend/app/bot/telegram/notifications.py:92-126`).

API:

- `GET /api/v1/me/rewards` возвращает активные rewards текущего actor
  (`backend/app/api/v1/rewards.py:12-18`, schema
  `backend/app/api/v1/schemas/rewards.py:9-44`);
- close response содержит newly issued rewards, correction response — reward diff
  и used warnings (`backend/app/api/v1/schemas/admin_tournament_close.py:50-86,
  154-185`).

Настройки правил наград администратору сейчас **не доступны**. ADMIN может только
выбрать существующую награду при check-in; SUPERADMIN видит последствия correction.
Ручной issue/edit/revoke PlayerReward отсутствует. Экран Hall of Fame «Награды»
управляет achievement occurrences и не является UI для `player_rewards`.

## 2. Карта зависимостей и потенциальных регрессий

Текущая цепочка:

```text
TournamentResult.place
  -> PlayerRewardService (global top-3/amount/lifetime constants)
  -> PlayerReward persisted fact
  -> post-commit notification
  -> active reward query
  -> ADMIN check-in selection
  -> atomic redemption + TournamentResult creation
```

Зависимости изменения reward rules:

| Область | Текущая зависимость | Риск расширения |
|---|---|---|
| Close | глобальная map place -> chips | выдача по неверной версии правил |
| Correction | та же глобальная map | старый турнир может быть reconciled по новым правилам |
| Idempotency | player/source/type | несколько наград одного type за разные правила пока невозможны |
| DB CHECK | один type, place 1..3 | новые виды/места не вставятся |
| Redemption | все rewards имеют stack-bonus semantics | новый вид может требовать другой способ использования |
| API/DTO | обязательны chips/place/validity | не универсален для ticket/cash/non-consumable reward |
| Notification | текст жёстко про первый стек | новый вид потребует type-aware presentation |
| Reminder | общий срок и один reminder timestamp | не все виды имеют expiration/reminder |
| Correction | удаляет даже redeemed row | теряется audit trail использованной награды |
| Tournament delete | source FK CASCADE | удаление source уничтожает rewards; live delete guards ограничивают сценарии |

Удаление игрока из OPEN tournament уже запрещается, если от него существует
reward (`backend/app/services/tournament_participant_service.py:245-265`). Для
CLOSED турнира participant mutations проходят только через correction и reward
reconciliation.

## 3. Совместимость с TournamentVariant

### 3.1. Фактически реализованный вариант

`TournamentVariantSpec` содержит economy, prize rules, KO/BKO, bonus-points
capability и archive/legacy flags, но не rewards
(`backend/app/domain/tournament_constructor.py:21-60`). Canonical JSON/fingerprint
тоже не содержит reward rules (`backend/app/domain/tournament_constructor.py:129-195`).
ORM `TournamentVariant` и его дочерние operation/prize-rule таблицы не имеют
reward relation (`backend/app/db/models/tournament_constructor.py:48-120`).
Repository восстанавливает spec и сверяет fingerprint
(`backend/app/db/repositories/tournament_variant_repository.py:89-147`). Runtime
resolver переносит в `TournamentRuntimeRules` только существующие rule fields
(`backend/app/services/tournament_runtime_rules.py:30-49,192-208`).

Этап 3B уже привязывает конкретный `Tournament.variant_id` с `ON DELETE RESTRICT`
(`backend/app/db/models/tournament.py:45-49`). Следовательно, immutable variant —
естественная version boundary для будущих reward rules.

### 3.2. Ответы на ключевые вопросы

**Можно ли сейчас задать разные награды B1 и B2?** Нет. B1/B2 могут иметь разные
variant rules, но любой закрываемый турнир получает одинаковые 40k/30k/20k на
семь дней. `tournament_type`, `variant_id`, season и scoring config на решение
о reward не влияют.

**От чего фактически зависят правила?** Только от `TournamentResult.place` и
глобальных констант `PRIZE_STACK_BONUS_BY_PLACE`/`REWARD_VALID_DAYS`. Eligibility
не проверяет тип или variant.

**Можно ли добавить настройки в immutable TournamentVariant?** Да, технически и
семантически. Но их необходимо включить в domain validation, canonical data и
fingerprint; иначе две конфигурации с разными rewards будут считаться одним
variant. Repository/runtime resolver и migration/backfill должны читать те же
immutable данные.

**Что требуется изменить:**

- domain: типизированный `VariantRewardRuleSpec`, validation, deterministic order,
  canonical JSON/fingerprint;
- ORM/migration: child reward-rule rows либо FK на immutable reward config;
- repository: загрузка полного rule set без N+1 и fingerprint verification;
- runtime DTO/resolver: semantic reward rules, не Telegram strings;
- service: issuance и correction получают rules исходного `Tournament.variant_id`,
  а не глобальные constants;
- DTO/API: оставить materialized outcome, но сделать payload type-aware, если
  появятся не-stack rewards;
- constructor draft/UI: редактировать rules до создания нового immutable variant;
  существующий variant не мутировать.

**История:** `PlayerReward` уже хранит фактические amount/place/lifecycle, поэтому
существующие выданные rewards нельзя пересчитывать массово. Для будущего audit
желательно сохранить `source_reward_rule_id` (или immutable config/rule identity),
хотя source tournament -> variant уже позволяет восстановить правило при строгой
immutability. Прямая ссылка делает provenance устойчивее и упрощает расследования.

**139 legacy_unknown:** не создавать им фиктивные reward rules. Эти турниры уже
закрыты, а correction для них fail-closed по scoring. Existing `player_rewards`,
если такие есть, остаются самостоятельными materialized facts. Нельзя запускать
ретроактивную выдачу при backfill.

**CLOSED correction после расширения:** reconciliation обязана загружать rule set
из source tournament variant. Нельзя использовать «текущую последнюю версию» типа.
Уже used/expired/revoked состояния требуют заранее выбранной политики; текущий
physical-delete contract недостаточен для строгой исторической сохранности.

## 4. Архитектурные варианты

### Вариант 1. Reward rules принадлежат TournamentVariant

Практическая форма: дочерняя immutable таблица `variant_reward_rules` с FK на
variant, ordered place/rule identity, reward type, amount и lifecycle parameters.

Плюсы:

- правило версионируется вместе с gameplay/economy и однозначно восстанавливается
  для source tournament;
- B1/B2 естественно получают разные rules;
- correction использует ту же snapshot-конфигурацию;
- нет второй версии/жизненного цикла конфигурации;
- простой fail-closed backfill и понятный fingerprint.

Минусы:

- одинаковые rule sets физически повторяются у вариантов;
- fingerprint и constructor DTO становятся шире;
- новые reward kinds требуют эволюции PlayerReward payload/redemption semantics.

Миграция: добавить child table, backfill текущий top-3 набор всем применимым
non-legacy variants, не выдавая rewards. Legacy unknown получает пустой набор.

### Вариант 2. Отдельная immutable RewardConfiguration, variant ссылается на неё

Плюсы:

- reuse одинаковых конфигураций;
- отдельное versioning и потенциально удобная библиотека preset-ов;
- reward domain можно развивать независимо от poker/scoring rules.

Минусы:

- две immutable identity/version boundaries и более сложный fingerprint;
- shared config усложняет edit-as-copy и lifecycle/archive rules;
- опасность случайного изменения общего config сразу для многих variants;
- дополнительный join, repository и UI выбора/копирования.

Миграция средняя/высокая: deduplicate config по canonical fingerprint, затем
связать variants. Нужны строгие immutable constraints или запрет update сервисом.

### Вариант 3. Reward rules привязаны к Tournament

Плюсы:

- максимальная per-event гибкость;
- конкретный турнир сам содержит snapshot независимо от variant;
- легко сделать разовую акцию.

Минусы:

- противоречит текущей цели immutable variant как полной конфигурации формата;
- дублирует данные на каждом tournament;
- планирование должно создавать/copy rules атомарно;
- ручное изменение перед/после close создаёт сложные stale/correction кейсы;
- fingerprint variant больше не описывает фактическую конфигурацию.

Миграция и регрессионный риск высокие. Нужны snapshot rows на все non-legacy
tournaments и отдельные правила запрета mutation после использования.

### Вариант 4. Variant template + tournament reward snapshot

Variant содержит rule template, а при создании tournament он копируется в
immutable tournament snapshot. Это оправдано только если продукт действительно
требует per-tournament override без создания нового variant.

Плюсы: сильная provenance и one-off overrides. Минусы: два слоя данных,
copy/version semantics, сложнее constructor и correction. Сейчас это лишняя
сложность: требование говорит «потенциально индивидуально для каждого варианта»,
не для каждого экземпляра турнира.

## 5. Рекомендованное решение

Рекомендация: **вариант 1 — variant-owned immutable reward rules как дочерняя часть
aggregate `TournamentVariant`**.

Минимальный целевой контракт:

```text
TournamentVariant
  1 -> N VariantRewardRule
       position/place
       reward_type
       amount/payload (для первой версии: chips_amount)
       validity_days
```

Для первой итерации не следует проектировать универсальный JSON reward engine.
Можно поддержать только `prize_stack_bonus`, но сделать type enum и rule DTO
расширяемыми. Rule rows должны входить в canonical serialization/fingerprint.
Variant после использования остаётся immutable; изменение rules создаёт новый
variant number.

`PlayerReward` остаётся ledger/materialized outcome и не вычисляет сумму заново
при чтении. Выдача и correction читают rules **source variant конкретного
tournament**. Existing rows не переписываются. Для новых rows желательно
`source_reward_rule_id`; если это откладывается, необходимо документировать, что
provenance восстанавливается через immutable tournament.variant_id + place/type.

До добавления новых видов reward нужно отдельно решить lifecycle model. Текущий
row shape подходит именно stack bonus. Ticket/qualification/cash потребуют либо
typed child payloads, либо отдельных reward outcome tables; добавлять nullable
колонки «на всякий случай» сейчас не стоит.

## 6. План безопасной реализации по этапам

1. **Domain-only contract.** Добавить `VariantRewardRuleSpec`, validation,
   deterministic canonical serialization и fingerprint tests. Зафиксировать
   empty rules = no automatic rewards.
2. **Expand schema.** Добавить immutable `variant_reward_rules`; при необходимости
   nullable provenance FK в `player_rewards`. Старую service logic пока не
   переключать.
3. **Deterministic backfill.** Всем применимым non-legacy variants добавить
   эквивалент 1/40k, 2/30k, 3/20k, validity 7. Legacy unknown оставить без rules.
   Не создавать и не менять `player_rewards`.
4. **Dual-read verification.** На snapshot сравнить global legacy outcome с
   variant rules для каждого closeable/recalculable tournament. Проверить, что
   fingerprint и counts стабильны.
5. **Runtime switch.** Issuance и correction загружают source variant rules
   fail-closed. Никакого fallback на global constants для variant-bound турниров;
   transitional legacy path должен быть явно ограничен.
6. **Constructor DTO/service.** Добавить rules в draft и create-new-variant flow.
   UI редактирует черновик; существующий variant не изменяется.
7. **Presentation/API.** Для текущего stack bonus сохранить контракт. Перед новым
   reward type добавить semantic type-specific DTO/formatter, не Telegram identity
   в domain.
8. **Ledger hardening (до сложных reward kinds).** Решить revoke/audit semantics:
   предпочтительно не удалять used reward, а хранить status/revoked reason и
   correction provenance. Это отдельная migration/product change.
9. **Contract phase.** Только после полного runtime switch и snapshot validation
   рассматривать удаление global constants/старых assumptions.

### Обязательные тесты

Уже хорошо покрыты:

- initial top-3 issuance, exact amounts, validity и idempotency:
  `backend/tests/test_player_rewards.py:70-179`;
- correction preview/apply, moved winner, original lifecycle, redeemed warning:
  `backend/tests/test_player_rewards.py:182-800`;
- expiration inclusive, one/day redemption, atomic check-in и invalid reward:
  `backend/tests/test_player_rewards.py:805-1101`;
- reminders: `backend/tests/test_player_rewards.py:1171-1287`;
- close/correction rollback on reward failure:
  `backend/tests/test_result_service.py:1754-1855`;
- post-commit best-effort delivery:
  `backend/tests/test_business_notification_use_cases.py:74-155`;
- player API active-only contract:
  `backend/tests/test_webapp_player_api.py:582-601`.

Нужно добавить при реализации:

- B1/B2 с разными immutable rules и correction по исходному variant;
- variant fingerprint меняется при любом reward rule и не зависит от row IDs;
- порядок reward rules детерминирован;
- variant без rules ничего не выдаёт;
- legacy unknown не получает выдуманных rules/rewards;
- backfill не меняет ни одного existing `player_rewards` поля/ID;
- correction после появления новой версии типа использует старую версию;
- used/expired reward correction по утверждённой revoke policy;
- concurrent close/idempotency;
- downgrade fail-closed, если новые rule types нельзя представить;
- API/Telegram корректно форматируют каждый поддержанный semantic reward type.

## 7. Неопределённости и вопросы владельцу продукта

1. Все ли новые variants по умолчанию должны наследовать нынешний top-3 набор,
   или отсутствие настройки означает «наград нет»?
2. Нужны ли reward rules только по месту, или также условия по типу турнира,
   количеству участников, KO, gender/registration source?
3. Разрешается ли несколько наград одному игроку от одного турнира? Текущий unique
   допускает одну на reward type, но не несколько одинакового type.
4. Срок — календарные дни или business/tournament days? Код прибавляет обычные
   `timedelta(days=7)`, несмотря на формулировку «business days» в документации.
5. Что означает «аннулировать» уже использованную награду: сохранить immutable
   ledger с revoked marker, компенсировать использование или оставить warning?
6. Должна ли correction менять expired reward и уведомлять игрока после истечения?
7. Нужна ли ручная выдача/revoke SUPERADMIN или только автоматическая выдача от
   результата?
8. Какие будущие виды нужны: chips, ticket/qualification, cash, free entry,
   achievement? Последний уже отдельный Hall of Fame domain и не должен смешиваться.
9. Требуются ли one-off overrides для конкретного Tournament? Если да, нужен
   вариант 4; если нет, новый immutable variant достаточно.
10. Нужна ли гарантированная доставка уведомлений? Если да, best-effort без outbox
    недостаточен и это отдельная инфраструктурная задача.
11. Следует ли сохранять источник rule прямым FK в `PlayerReward`, или достаточно
    цепочки source tournament -> immutable variant?
12. Как мигрировать variants, созданные до запуска rewards: всем дать current
    default или только тем, турниры которых закрывались после даты запуска системы?

## Итог

Сегодня reward rules не являются частью конструктора: они глобальны и одинаковы
для всех типов/вариантов. Новый `TournamentVariant` уже является подходящей
immutable границей. Наименьшее безопасное расширение — variant-owned child rules,
включённые в fingerprint, с materialized `PlayerReward` как историческим ledger.
До поддержки новых reward kinds необходимо отдельно утвердить revoke/history
семантику, потому что текущая correction физически удаляет в том числе ранее
использованную награду.
