# Gambit: проверка исторических данных перед миграцией конструктора турниров

Дата аудита: 8 октября 2026 года.

Статус: read-only исследование production snapshot. Этот документ не является
Alembic-миграцией и не изменяет данные.

## Краткое резюме

- Проверен актуальный snapshot Gambit-OZ
  `gambit-production-snapshot.db`, SHA-256
  `b03ada740db4a1719b626bce20786c26249db0a8033b5d316fe411c9d7857506`.
- В базе 184 турнира: 180 CLOSED и 4 ACTIVE, диапазон дат
  28 января -- 11 октября 2026 года.
- 139 турниров относятся к `legacy_unknown`; их исходные правила и фонды
  отсутствуют и в соответствии с согласованным решением не восстанавливаются.
- Для остальных 45 турниров полная конфигурация восстанавливается из
  `TournamentType`, economy/rebuy/rule rows и конкретного `ScoringConfig`.
- 22 использованных non-legacy type rows образуют 20 уникальных полных
  semantic fingerprints. Два совпадения находятся между разными типами:
  `bounty` = `boss_bounty` и `white_party` = `black_party` по правилам, но их
  identity остаётся разной.
- При сохранении согласованных семейств потребуется 22 нормальных immutable
  variants плюс один специальный unknown variant для `legacy_unknown`: всего 23.
- Номера Classic 1/2/3, Bounty 1/2/3, Freezeout 1/2, Deep Stack 1/2 и
  Satellite 1/2 можно сохранить без конфликтов.
- 137 назначений экономических операций у 22 конфигураций сводятся к 30
  уникальным kind-aware operations: 8 entry, 16 rebuy и 6 addon.
- Для 668 result rows в 41 CLOSED non-legacy турнире текущая runtime-формула
  воспроизвела `tournament_points` и `knockout_points` без расхождений.
- Отдельная таблица `TournamentConfig` не требуется, если Variant действительно
  хранит полный набор scoring/economy/rule values и после создания неизменяем.

Блокирующих противоречий в фактических данных для миграции не найдено. Перед
реализацией всё же нужны решения о точной family mapping для отдельных форматов
и о представлении специального `legacy_unknown` variant.

## 1. Источник данных и актуальность

Проверен файл:

```text
/Users/krang/Projects/gambit-app/gambit-production-snapshot.db
size: 1.1 MiB
mtime: 2026-10-08 17:43:42 +0300
SHA-256: b03ada740db4a1719b626bce20786c26249db0a8033b5d316fe411c9d7857506
Alembic revision: 0a1b2c3d4e5f
```

Все SQL-запросы выполнялись через URI:

```text
file:gambit-production-snapshot.db?mode=ro&immutable=1
```

Дополнительно использовался `PRAGMA query_only=ON`. Результаты проверки:

```text
PRAGMA integrity_check: ok
PRAGMA foreign_key_check: 0 rows
```

Локальная `data/gambit.db` не использовалась: это служебная база с пятью
турнирами и без пользователей/results, а не production snapshot.

Состав проверенного snapshot:

| Объект | Количество |
|---|---:|
| Tournaments | 184 |
| CLOSED tournaments | 180 |
| ACTIVE tournaments | 4 |
| Tournament results | 2 857 |
| Users | 350 |
| Tournament type rows | 23 |
| Scoring configs | 2 |

Ограничение доказательности: текущая схема не хранит immutable snapshot правил
на дату турнира. Аудит видит текущие строки type/rule/economy, на которые
ссылается tournament. Для CLOSED non-legacy турниров точное совпадение всех
сохранённых очков с расчётом является сильной фактической проверкой scoring
части, но не доказывает, что presentation/economy rows никогда не менялись.

## 2. Как построен semantic fingerprint

Fingerprint не включает row IDs, timestamps, name, short name, calendar code и
`is_creatable`. Он включает только значения, влияющие на правила турнира:

1. entry `(fee, stack)`;
2. упорядоченный список rebuys `(order, fee, stack)`;
3. addon `(fee, stack)`;
4. `knockout_mode` и `supports_bonus_points`;
5. коэффициенты мест 1--5 конкретного `ScoringConfig`;
6. значения small/big/main/main-final KO конкретного `ScoringConfig`;
7. общий `points_multiplier`;
8. `prize_place_multiplier` и нормализованный список мест его применения.

Decimal values нормализованы по числовому значению, поэтому `1`, `1.0` и
`1.00` эквивалентны. Rebuy order является семантической частью конфигурации.
Canonical JSON хешировался SHA-256; ниже показаны первые 12 hex-символов.

Важно: поля KO из `ScoringConfig` включены даже для `knockout_mode=none`, потому
что задача определяет полную конфигурацию как type rules плюс scoring config.
При более узком fingerprint можно игнорировать неактивные KO values, но это не
меняет mapping вариантов в этом snapshot.

## 3. Проверенные турниры и уникальные конфигурации

### 3.1 Общая статистика

| Показатель | Значение |
|---|---:|
| Все турниры | 184 |
| `legacy_unknown` | 139 |
| Турниры с восстановимой полной конфигурацией | 45 |
| Использованные non-legacy old type rows | 22 |
| Уникальные полные fingerprints | 20 |
| Old codes, использованные с более чем одним fingerprint | 0 |
| Fingerprints, разделяемые разными old codes | 2 |
| Конфигурации, различающиеся только ScoringConfig | 0 |

Последний показатель проверен как для согласованных семейств, так и для всех
использованных type-level economy/rule fingerprints: в snapshot нет пары, где
economy и type rules полностью совпадают, а отличается только scoring profile.

### 3.2 Полная таблица восстановимых конфигураций

`SC1` имеет place coefficients `45/25/15/10/5%`, small/big KO `15/60`,
main values отсутствуют. `SC2` имеет `45/30/20/15/10%`, small/big/main/final
KO `15/60/30/100`. Сумма SC2 равна 120% и является корректной исторической
семантикой.

Сокращения в таблице:

- `E`, `A`: `fee/stack` entry и addon;
- `R`: последовательность `order:fee/stack`;
- `M`: `points_multiplier`;
- `PM`: special prize multiplier `value@[places]`;
- `KO`: mode; `B`: supports bonus points.

| Old code (type ID) | SC | Fingerprint | Tournament IDs | E; R; A | KO; B; M; PM |
|---|---:|---|---|---|---|
| `bounty` (1) | 1 | `b6148966e2c8` | 138,145,150 | 600/20000; 1:600/30000, 2:800/50000, 3:800/70000, 4:800/90000, 5:1000/100000, 6:1000/100000; 800/125000 | small_big; no; 1; 1@[] |
| `classic` (2) | 1 | `6c08c4502c5e` | 139,146,151 | 600/20000; same six rebuys as `bounty`; 800/125000 | none; no; 1; 1@[] |
| `freezeout` (3) | 1 | `f539de8bd4f3` | 140,147,152 | 1000/50000; 1:1000/75000; 1000/175000 | none; no; 1; 1.5@[1,2] |
| `double_double` (4) | 1 | `8cea3342658a` | 141,148,153 | 800/40000; 1:800/60000, 2:800/80000, 3:800/80000, 4:1000/100000, 5:1000/100000; 800/150000 | none; no; 2; 1@[] |
| `mystery_bounty` (5) | 1 | `0df544dfc4a7` | 149,154 | 600/20000; same six rebuys as `bounty`; 800/125000 | small; yes; 1; 1@[] |
| `boss_bounty` (6) | 1 | `b6148966e2c8` | 142 | identical to `bounty` | small_big; no; 1; 1@[] |
| `bounty_v2` (8) | 2 | `87af96969966` | 155 | 600/30000; 1:800/30000, 2:800/50000, 3:800/70000, 4:800/90000, 5:1000/100000, 6:1000/100000; 800/125000 | small_big; no; 1; 1@[] |
| `classic_v2` (9) | 2 | `d27f6202136e` | 157 | same economy as `bounty_v2` | none; no; 1; 1@[] |
| `freezeout_v2` (10) | 2 | `e95ad7d6b7d2` | 156,163,174,180,182 | 1000/50000; 1:1000/75000; 1000/150000 | none; no; 1; 1.5@[1,2] |
| `deep_stack` (11) | 2 | `6480025ad293` | 158 | 800/40000; 1:800/60000, 2:800/80000, 3:800/80000, 4:1000/100000, 5:1000/100000; 800/150000 | none; no; 1; 1@[] |
| `white_party` (12) | 2 | `ffd24cd8a89d` | 159 | 800/30000; 1:800/40000, 2:800/50000, 3:1000/80000, 4:1000/100000; 1000/150000 | none; no; 1; 1@[] |
| `bounty_v3` (13) | 2 | `229c75f165f1` | 160,166,171,179,181 | 600/20000; 1:800/30000, 2:800/50000, 3:800/60000, 4:1000/80000, 5:1000/80000; 800/125000 | small_big; no; 1; 1@[] |
| `freeroll` (14) | 2 | `a0544b468e79` | 161,167,172 | 0/15000; same five rebuys as `bounty_v3`; 800/125000 | none; no; 1; 1@[] |
| `deep_stack_v2` (15) | 2 | `238bcb6272ba` | 162,173,178,183 | 800/40000; 1:800/50000, 2:800/70000, 3:1000/90000, 4:1000/90000, 5:1000/100000; 800/150000 | none; no; 1; 1@[] |
| `main_ko` (16) | 2 | `54249f9d3d46` | 164 | 800/30000; 1:1000/40000, 2:1000/60000; 1000/150000 | main_ko; no; 1; 1@[] |
| `slow_blinds` (17) | 2 | `270aea99a631` | 165 | 800/30000; 1:800/30000; 800/60000 | none; no; 1; 1@[] |
| `satellite` (18) | 2 | `091861e248d2` | 168 | 800/30000; 1:1000/50000, 2:1000/70000; 1000/150000 | none; no; 1; 1@[] |
| `black_party` (19) | 2 | `ffd24cd8a89d` | 169 | identical to `white_party` | none; no; 1; 1@[] |
| `month_main` (20) | 2 | `44cbb51806ba` | 170 | 1000/30000; 1:1000/40000, 2:1000/50000, 3:1000/60000; 1000/125000 | none; no; 1; 1@[] |
| `satellite_v2` (21) | 2 | `a701eb7a1584` | 175 | 1000/30000; 1:1000/40000, 2:1000/50000, 3:1000/70000; 1000/125000 | none; no; 1; 1@[] |
| `mystery_quest` (22) | 2 | `8bc686937583` | 177,184 | 800/20000; same five rebuys as `bounty_v3`; 800/125000 | none; yes; 1; 1@[] |
| `classic_v3` (23) | 2 | `a2959073edca` | 185 | 800/30000; 1:800/30000, 2:800/50000, 3:800/70000, 4:800/90000, 5:1000/100000, 6:1000/100000; 800/125000 | none; no; 1; 1@[] |

Tournament IDs 182--185 являются ACTIVE. Их конфигурации включены в migration
model, но результатов для проверки начислений у них ещё нет.

### 3.3 Полные дубликаты между разными codes

| Fingerprint | Codes | Вывод |
|---|---|---|
| `b6148966e2c8` | `bounty`, `boss_bounty` | Правила полностью одинаковы, но business identity разная; варианты не объединять между типами. |
| `ffd24cd8a89d` | `white_party`, `black_party` | Полный clone правил; сохранить два TournamentType и по Variant 1 у каждого. |

Других cross-code полных дубликатов нет.

## 4. Проверка существующей нумерации и предлагаемый mapping

### 4.1 Версионированные семейства

| Новый type | Новый variant | Old code / type ID | Fingerprint | Tournament IDs | Решение |
|---|---:|---|---|---|---|
| Classic | 1 | `classic` / 2 | `6c08c4502c5e` | 139,146,151 | Сохранить номер 1 |
| Classic | 2 | `classic_v2` / 9 | `d27f6202136e` | 157 | Сохранить номер 2 |
| Classic | 3 | `classic_v3` / 23 | `a2959073edca` | 185 | Сохранить номер 3 |
| Bounty | 1 | `bounty` / 1 | `b6148966e2c8` | 138,145,150 | Сохранить номер 1 |
| Bounty | 2 | `bounty_v2` / 8 | `87af96969966` | 155 | Сохранить номер 2 |
| Bounty | 3 | `bounty_v3` / 13 | `229c75f165f1` | 160,166,171,179,181 | Сохранить номер 3 |
| Freezeout | 1 | `freezeout` / 3 | `f539de8bd4f3` | 140,147,152 | Сохранить номер 1 |
| Freezeout | 2 | `freezeout_v2` / 10 | `e95ad7d6b7d2` | 156,163,174,180,182 | Сохранить номер 2 |
| Deep Stack | 1 | `deep_stack` / 11 | `6480025ad293` | 158 | Сохранить номер 1 |
| Deep Stack | 2 | `deep_stack_v2` / 15 | `238bcb6272ba` | 162,173,178,183 | Сохранить номер 2 |
| Satellite | 1 | `satellite` / 18 | `091861e248d2` | 168 | Сохранить номер 1 |
| Satellite | 2 | `satellite_v2` / 21 | `a701eb7a1584` | 175 | Сохранить номер 2 |

Каждый old code в таблице соответствует ровно одному полному fingerprint за
всю доступную историю. Внутри каждого семейства все variants различаются.
Дополнительные номера из-за исторической вариативности не требуются.

### 4.2 Самостоятельные типы

Следующие rows предлагается преобразовать в Variant 1 собственного type:

| Новый type | Old code / type ID | Fingerprint | Tournament IDs |
|---|---|---|---|
| Double Double | `double_double` / 4 | `8cea3342658a` | 141,148,153 |
| Mystery Bounty | `mystery_bounty` / 5 | `0df544dfc4a7` | 149,154 |
| Boss Bounty | `boss_bounty` / 6 | `b6148966e2c8` | 142 |
| Freeroll | `freeroll` / 14 | `a0544b468e79` | 161,167,172 |
| White Party | `white_party` / 12 | `ffd24cd8a89d` | 159 |
| Black Party | `black_party` / 19 | `ffd24cd8a89d` | 169 |
| MAIN KO | `main_ko` / 16 | `54249f9d3d46` | 164 |
| Slow Blinds | `slow_blinds` / 17 | `270aea99a631` | 165 |
| Month Main | `month_main` / 20 | `44cbb51806ba` | 170 |
| Mystery Quest | `mystery_quest` / 22 | `8bc686937583` | 177,184 |

`legacy_unknown` (old type ID 7, tournament IDs 1--137,143,144) должен остаться
отдельным специальным типом с unknown Variant 1. У него есть rule row, но нет
economy config; fund у всех 139 tournaments равен NULL. Нельзя создавать для
него выдуманные economy/prize rules.

Итого после объединения versioned codes ожидается 16 TournamentType rows и 23
TournamentVariant rows, включая unknown variant. Если владелец решит объединить
какие-либо самостоятельные identities, число типов изменится, число variants
для сохранения исторических данных -- нет.

### 4.3 Конфликты нумерации

Фактических конфликтов нет:

- один старый variant code не использовался с разными fingerprints;
- разные variants внутри согласованного семейства не совпадают полностью;
- ни одному семейству не нужен дополнительный исторический номер;
- текущие номера 1/2/3 можно сохранить.

Изменения `updated_at` у type identity (`classic`, `classic_v2`, `freeroll`,
`satellite`) относятся к presentation/data migrations; соответствующие rule и
economy timestamps не менялись после создания. Это дополнительно снижает риск,
но immutable snapshot в старой модели всё равно отсутствует.

## 5. Повторно используемые экономические операции

При kind-aware identity `(kind, fee, stack)` обнаружено:

| Kind | Назначений в 22 type configs | Уникальных operations |
|---|---:|---:|
| Entry | 22 | 8 |
| Rebuy | 93 | 16 |
| Addon | 22 | 6 |
| Всего | 137 | 30 |

Таким образом, общая library заменяет 137 повторяющихся назначений 30 rows
операций плюс связи `VariantOperation`.

### 5.1 Entry library

```text
0/15000
600/20000
600/30000
800/20000
800/30000
800/40000
1000/30000
1000/50000
```

### 5.2 Addon library

```text
800/60000
800/125000
800/150000
1000/125000
1000/150000
1000/175000
```

### 5.3 Rebuy library

```text
600/30000
800/30000
800/40000
800/50000
800/60000
800/70000
800/80000
800/90000
1000/40000
1000/50000
1000/60000
1000/70000
1000/75000
1000/80000
1000/90000
1000/100000
```

Одинаковые `(fee, stack)` для разных kinds намеренно являются разными rows,
потому что `kind` входит в согласованный контракт `EconomyOperation`.

## 6. Сезонные scoring configurations

В snapshot две scoring rows:

| ID | Places 1--5 | Sum | small/big KO | main/final KO | Использование |
|---:|---|---:|---|---|---|
| 1 | 0.45, 0.25, 0.15, 0.10, 0.05 | 1.00 | 15 / 60 | NULL / NULL | legacy_unknown и non-legacy турниры до 29 августа |
| 2 | 0.45, 0.30, 0.20, 0.15, 0.10 | 1.20 | 15 / 60 | 30 / 100 | турниры с 2 сентября |

Согласованное правило «сумма не обязана быть 100%» подтверждается production
данными: SC2 имеет 120%, и сохранённые результаты рассчитаны именно так.

Каждый non-legacy old code использован только с одним ScoringConfig. Внутри
согласованных families нет случая, когда два варианта отличаются исключительно
SC: economy и/или type rule тоже различаются. Поэтому перенос scoring values в
immutable Variant не создаёт скрытых дополнительных variants на этом snapshot.

При этом Variant обязан хранить именно фактические coefficients/KO values, а не
только ссылку на «текущий сезон»: иначе исторический расчёт не станет
неизменяемым. Отдельный `TournamentConfig` для этого не нужен.

## 7. Проверка воспроизводимости начислений

Использована текущая реализация из `backend/app/services/result_rules.py`:

```text
tournament_points = fund * place_coefficient * points_multiplier
                    * optional prize_place_multiplier
ROUND_HALF_UP to 0.01
```

KO points рассчитаны по `knockout_mode`:

- `none`: 0;
- `small`: small_count * small_points;
- `small_big`: small_count * small_points + big_count * big_points;
- `main_ko`: KO * main_points + BKO * main_final_points.

Проверены все 668 result rows в 41 CLOSED non-legacy турнире:

| Проверка | Строк | Расхождений |
|---|---:|---:|
| `tournament_points` | 668 | 0 |
| `knockout_points` | 668 | 0 |

Все их funds заданы, все необходимые type/rule/economy/scoring rows существуют.
Следовательно, предлагаемое представление полного immutable Variant способно
воспроизвести текущие начисления без изменения результата.

`bonus_points` не пересчитываются формулой: это введённое значение, разрешение
на которое задаёт `supports_bonus_points`. Оно должно переноситься как часть
Variant, а persisted bonus points остаются без изменений.

### 7.1 Что нельзя воспроизвести

У 139 `legacy_unknown` tournaments:

- `tournament_fund` = NULL;
- economy config отсутствует;
- исходный tournament type неизвестен;
- 2 189 result rows содержат authoritative imported values;
- 607 rows имеют ненулевые tournament points;
- 628 rows имеют ненулевые KO points;
- 151 row имеет ненулевые bonus points.

Эти значения нельзя честно получить из текущего `legacy_unknown` rule и SC1.
Они должны переноситься как уже начисленные authoritative values без
пересчёта. Это не ошибка миграции, а согласованная legacy boundary.

## 8. Проблемные и особые исторические записи

1. **`legacy_unknown`:** tournament IDs 1--137,143,144. Полная конфигурация
   невосстановима; запрещено подставлять фиктивный fund/economy.
2. **Ничья за пятое место:** tournament ID 31 имеет два result rows с
   `place=5`. Это валидные historical authoritative data после снятия DB unique
   place constraint. Миграция variant не должна валидировать/переписывать их.
3. **ACTIVE rows:** IDs 182 (`freezeout_v2`), 183 (`deep_stack_v2`), 184
   (`mystery_quest`), 185 (`classic_v3`). Они должны получить тот же immutable
   mapping, но score-equivalence для них пока проверить нельзя.
4. **Cross-type duplicates:** bounty/boss bounty и white/black party нельзя
   сливать только из-за совпадения правил: identity и история различаются.
5. **Mutable-source limitation:** старая схема не доказывает историческую
   неизменность economy. До миграции snapshot следует считать authoritative
   источником mapping и зафиксировать его hash/counts в migration test fixture.

## 9. Предварительная модель миграции

Модель была построена в памяти из read-only строк; схема и БД не менялись.

### 9.1 Ожидаемый результат

- 16 new identity types при предложенном family mapping;
- 22 fully specified immutable variants;
- 1 special unknown variant без выдуманной economy;
- 30 unique EconomyOperation rows;
- VariantOperation rows для entry/rebuy/addon с явным order;
- VariantPrizeRule rows для каждого реально поддерживаемого места;
- все 184 Tournament rows получают variant FK;
- tournament/result/user/reward/achievement IDs и persisted points не меняются.

### 9.2 Рекомендуемый алгоритм

1. До deployment снова проверить revision/hash snapshot и сделать backup.
2. Expand migration создаёт новые таблицы и nullable `tournaments.variant_id`,
   не удаляя старые FKs/columns.
3. Создать type identities по явной mapping table old code -> family.
4. Canonicalize полные configs строго по числовым значениям и ordered rebuys.
5. Создать 30 kind-aware EconomyOperation rows через guarded exact match.
6. Создать variants с явными согласованными номерами. Добавить DB unique
   `(tournament_type_id, variant_number)` и semantic fingerprint.
7. Создать VariantPrizeRule для коэффициентов мест. SC2 120% переносить без
   нормализации.
8. Создать VariantOperation links с role/kind и sequence; проверять отсутствие
   missing/duplicate orders.
9. Создать отдельный unknown variant и назначить ему IDs 1--137,143,144 без
   синтеза правил.
10. По явному old type ID mapping назначить `variant_id` всем Tournament rows.
11. Fail closed, если counts, IDs, fingerprints или expected mappings не
   совпали; никакого best-effort guessing.
12. До переключения runtime выполнить read-equivalence: 184 mapped rows,
   45 exact configs, 668+668 score comparisons, FK/integrity checks.
13. Перевести runtime read/write на Variant. Старые columns оставить на один
   rollback window.
14. Contract migration удаляет legacy config structure только после production
   verification и отдельного backup/restore rehearsal.

### 9.3 Transaction and rollback

Backfill должен выполняться одной транзакцией. SQLite table recreation требует
остановленного writer/service. Rollback до contract migration может просто
вернуть старый runtime, поскольку legacy references сохраняются. После удаления
старой структуры rollback возможен только через reverse mapping или restore
backup; поэтому contract phase должна быть отдельным release.

## 10. Ответы на ключевые вопросы

### Можно ли использовать TournamentVariant без TournamentConfig?

Да. На фактических данных отдельная таблица не нужна, если Variant является
aggregate root полного immutable набора:

- scoring coefficients и KO values;
- общие/special multipliers;
- capabilities;
- ordered economy operation links;
- prize rules.

Если Variant продолжит ссылаться на изменяемый сезонный ScoringConfig, целевая
гарантия не достигается. В таком варианте отдельный immutable scoring profile
фактически снова станет `TournamentConfig` под другим именем.

### Сколько реально потребуется вариантов?

Для snapshot: 22 обычных + 1 special unknown = **23 variants**. Они покрывают
184 турнира. Уникальных value fingerprints среди обычных variants 20, но
cross-type duplicates не объединяются.

### Можно ли сохранить Classic 1/2/3?

Да. Каждый code имеет ровно один distinct fingerprint, все три отличаются и
нет скрытого четвёртого historical config.

### Есть ли блокирующие проблемы?

Фактических data blockers нет. Есть product/migration decisions, которые нужно
зафиксировать до schema implementation; они перечислены ниже.

## 11. Вопросы владельцу проекта

1. Подтвердить family mapping: `boss_bounty`, `mystery_bounty`, `main_ko`,
   parties и Mystery Quest остаются самостоятельными types, несмотря на
   сходство naming/rules?
2. Подтвердить представление `legacy_unknown`: специальный Variant 1 с nullable
   configuration и явным флагом legacy, без economy/prize rows?
3. Должны ли неактивные KO values входить в semantic fingerprint variant с
   `knockout_mode=none`? Для воспроизводимости сохранённого полного config аудит
   включал их; для пользовательской semantic dedup их можно canonicalize в NULL.
4. Нужен ли `config_fingerprint` как persisted unique/audit field или достаточно
   вычисляемой canonical comparison в service?
5. Нужна ли уникальность EconomyOperation глобально по `(kind, fee, stack)` в
   БД или service-level reuse с обычным non-unique library?
6. Для `legacy_unknown` CLOSED correction остаётся запрещённым/ограниченным,
   либо позже появится ручное verified assignment реального Variant?
7. Подтвердить, что current ACTIVE IDs 182--185 мигрируют вместе с historical
   rows и продолжают обычный flow без пересоздания.

## Приложение: проверенные источники реализации

- `TOURNAMENT_CONSTRUCTOR_AUDIT.md`
- `backend/app/db/models/tournament_type.py`
- `backend/app/db/models/tournament.py`
- `backend/app/db/models/scoring_config.py`
- `backend/app/services/result_rules.py`
- `backend/app/services/result_service.py`
- `backend/app/services/closed_tournament_correction_service.py`
- `backend/app/services/tournament_planning_service.py`
- `backend/app/db/repositories/tournament_type_repository.py`
- production snapshot tables `tournament_types`, `tournament_type_rules`,
  `tournament_economy_configs`, `tournament_rebuy_configs`, `scoring_configs`,
  `tournaments`, `tournament_results`.
