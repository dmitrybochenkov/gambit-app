# Tournament Constructor Stage 4 Report

## Реализованные экраны и переходы

- В `🏆 Турниры` добавлен вход `⚙️ Конструктор`.
- Список типов показывает constructor-типы и позволяет создать новый тип.
- Карточка типа показывает все его варианты и группирует одинаковые значения.
- Новый вариант начинается только с полного immutable snapshot существующего варианта.
- Черновик хранится в FSM конкретного администратора и не создаёт строки в БД.
- Реализованы редакторы экономики, KO/BKO, бонусных очков, общего и призовых
  множителей, призовых коэффициентов и `prize_stack_bonus` rewards.
- Выход из изменённого черновика требует подтверждения сброса.
- После сохранения администратор возвращается к обновлённой карточке типа.

## Application service и сохранение

`TournamentConstructorService` является авторизованной application boundary. Он:

- требует роль SUPERADMIN;
- применяет существующую domain validation;
- проверяет type/source ownership;
- запрещает неизменённый snapshot и повторный fingerprint;
- вычисляет следующий `variant_number` внутри write transaction;
- сохраняет variant, ordered economy operations, prize rules и reward rules атомарно;
- переводит DB uniqueness race в контролируемую duplicate-ошибку.

Repository выполняет только query/flush и не владеет commit. Существующий source variant
не изменяется.

## Изменённые файлы Stage 4

- `backend/app/services/tournament_constructor_service.py`
- `backend/app/db/repositories/tournament_variant_repository.py`
- `backend/app/bot/telegram/handlers/superadmin/tournament_constructor.py`
- `backend/app/bot/telegram/formatters/tournament_constructor.py`
- `backend/app/bot/telegram/keyboards/superadmin/tournament_constructor.py`
- `backend/app/bot/telegram/handlers/superadmin/__init__.py`
- `backend/app/bot/telegram/handlers/superadmin/tournaments.py`
- `backend/app/bot/telegram/keyboards/superadmin/tournaments.py`
- `backend/app/bot/telegram/states.py`
- `backend/tests/test_tournament_constructor_service.py`
- `backend/tests/test_tournament_constructor_telegram.py`
- `backend/tests/test_telegram_bot.py`

Новая migration не нужна: таблицы и ограничения Stages 1-3C уже представляют все
сохраняемые поля.

## Проверки

- Constructor/domain/runtime focused tests: 27 passed.
- Constructor + Telegram focused tests: 311 passed.
- Presentation architecture + constructor tests: 22 passed.
- Full pytest: 977 passed, 4 pre-existing Starlette deprecation warnings.
- Ruff check: clean.
- Ruff format check: clean.
- Pyright: 0 errors.
- Compileall: clean.
- `git diff --check`: clean.

## Ограничения первой версии

- Тип без вариантов можно создать и редактировать, но первый variant нельзя выдумать:
  UI честно сообщает, что безопасного copy source нет.
- Переходная Stage 3B planning boundary допускает в календарь только variants с
  `legacy_tournament_type_id`. Новый constructor-only variant сохраняется корректно, но не
  становится selectable в календаре до отдельного снятия legacy compatibility binding.
- Список типов не пагинируется; при текущем количестве он укладывается в ограничения
  Telegram. Перед существенным ростом каталога потребуется pagination.
- Изменение prefix меняет вычисляемый display code (`prefix + immutable variant_number`),
  но не variant ID, number, fingerprint и исторические tournament links.

## Безопасное локальное тестирование

1. Использовать отдельный Telegram bot token и отдельную SQLite DB.
2. Выполнить локальные migrations на этой DB.
3. Запустить bot локально, открыть `🏆 Турниры → ⚙️ Конструктор` под тестовым SUPERADMIN.
4. Скопировать вариант, изменить по одному полю в каждом разделе и сохранить.
5. Проверить новый variant напрямую в тестовой DB и убедиться, что source row не изменился.
6. Не направлять локальный bot на production webhook или production DB.
