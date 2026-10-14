from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.bot.telegram.formatters import tournaments as tournament_fmt
from app.bot.telegram.keyboards import labels
from app.bot.telegram.keyboards.admin.common import _adjust_paged_keyboard


class SuperadminTournamentHubAction(StrEnum):
    CALENDAR = "calendar"
    CONSTRUCTOR = "constructor"
    OPEN = "open"
    CLOSED = "closed"
    BACK = "back"


class SuperadminTournamentHubCallback(CallbackData, prefix="superadmin_tournaments"):
    action: SuperadminTournamentHubAction


class SuperadminOpenTournamentAction(StrEnum):
    PAGE = "page"
    OPEN = "open"
    DELETE_PLAYER_LIST = "delete_player_list"
    DELETE_PLAYER_PREVIEW = "delete_player_preview"
    DELETE_PLAYER_CONFIRM = "delete_player_confirm"
    CANCEL = "cancel"
    CLOSE = "close"
    BACK_TO_HUB = "back_hub"
    BACK_TO_LIST = "back_list"


class SuperadminOpenTournamentCallback(CallbackData, prefix="superadmin_open_tours"):
    action: SuperadminOpenTournamentAction
    page: int = 0
    tournament_id: int = 0
    player_id: int = 0


class SuperadminTournamentCalendarAction(StrEnum):
    MONTH = "month"
    WEEK = "week"
    DAY = "day"
    CREATE_LIST = "create_list"
    CREATE_PAGE = "create_page"
    CREATE_TYPE = "create_type"
    MANAGE_FORMATS = "manage_formats"
    CREATE_CONFIRM = "create_confirm"
    AUTOFILL_PREVIEW = "autofill_preview"
    AUTOFILL_CONFIRM = "autofill_confirm"
    APPROVE_PREVIEW = "approve_preview"
    APPROVE_CONFIRM = "approve_confirm"
    CHANGE_TYPE = "change_type"
    CHANGE_CONFIRM = "change_confirm"
    CHANGE_APPLY = "change_apply"
    DELETE_PREVIEW = "delete_preview"
    DELETE_CONFIRM = "delete_confirm"
    BACK_HUB = "back_hub"
    BACK_MONTH = "back_month"
    BACK_WEEK = "back_week"
    CANCEL = "cancel"


class SuperadminTournamentCalendarFormatAction(StrEnum):
    LIST = "list"
    PAGE = "page"
    DETAIL = "detail"
    BACK_LIST = "back_list"
    BACK_CALENDAR = "back_calendar"


class WeeklyTemplateAction(StrEnum):
    OPEN = "open"
    DAY = "day"
    ADD_LIST = "add_list"
    ADD_PAGE = "add_page"
    ADD = "add"
    ITEM = "item"
    UP = "up"
    DOWN = "down"
    REMOVE = "remove"
    CLEAR = "clear"
    BACK_DAY = "back_day"
    BACK_MAIN = "back_main"
    SAVE = "save"
    CANCEL = "cancel"


class WeeklyAutofillAction(StrEnum):
    DAY = "day"
    PICK = "pick"
    PICK_PAGE = "pick_page"
    SELECT = "select"
    REMOVE = "remove"
    BACK_MAIN = "back_main"
    BACK_WEEK = "back_week"
    CONFIRM = "confirm"
    CANCEL = "cancel"


class TournamentFormatAction(StrEnum):
    LIST = "list"
    PAGE = "page"
    DETAIL = "detail"
    ENABLE = "enable"
    DISABLE_PREVIEW = "disable_preview"
    DISABLE_CONFIRM = "disable_confirm"
    BACK_TEMPLATE = "back_template"


class SuperadminTournamentCalendarCallback(
    CallbackData,
    prefix="superadmin_tour_cal",
):
    action: SuperadminTournamentCalendarAction
    year: int = 0
    month: int = 0
    row: int = 0
    day: str = ""
    tournament_id: int = 0
    variant_id: int = 0
    page: int = 0


class SuperadminTournamentCalendarFormatCallback(
    CallbackData,
    prefix="superadmin_tour_fmt",
):
    action: SuperadminTournamentCalendarFormatAction
    year: int
    month: int
    page: int = 0
    variant_id: int = 0
    tournament_type_id: int = 0


class WeeklyTemplateCallback(CallbackData, prefix="weekly_template"):
    action: WeeklyTemplateAction
    year: int = 0
    month: int = 0
    row: int = 0
    weekday: int = -1
    index: int = -1
    variant_id: int = 0
    page: int = 0


class WeeklyAutofillCallback(CallbackData, prefix="weekly_autofill"):
    action: WeeklyAutofillAction
    weekday: int = -1
    variant_id: int = 0
    page: int = 0


class TournamentFormatCallback(CallbackData, prefix="tournament_format"):
    action: TournamentFormatAction
    variant_id: int = 0
    page: int = 0


CALENDAR_FORMATS_PAGE_SIZE = 5
TOURNAMENT_PICKER_PAGE_SIZE = 6
TOURNAMENT_FORMATS_PAGE_SIZE = 6
TOURNAMENT_LIST_MANAGEMENT_LABEL = "⚙️ Настроить список турниров"
CALENDAR_FORMAT_HELP_LABEL = "💡 Подсказка по форматам"
CALENDAR_FORMAT_BACK_LABEL = "◀️ Назад в календарь"


def tournament_hub_keyboard(open_tournaments_count: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="📅 Календарь",
        callback_data=SuperadminTournamentHubCallback(
            action=SuperadminTournamentHubAction.CALENDAR
        ),
    )
    builder.button(
        text="⚙️ Конструктор",
        callback_data=SuperadminTournamentHubCallback(
            action=SuperadminTournamentHubAction.CONSTRUCTOR
        ),
    )
    builder.button(
        text=f"🔑 Открытые ({open_tournaments_count})",
        callback_data=SuperadminTournamentHubCallback(action=SuperadminTournamentHubAction.OPEN),
    )
    builder.button(
        text="🔒 Закрытые",
        callback_data=SuperadminTournamentHubCallback(action=SuperadminTournamentHubAction.CLOSED),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminTournamentHubCallback(action=SuperadminTournamentHubAction.BACK),
    )
    builder.adjust(1)
    return builder.as_markup()


def calendar_month_keyboard(view: object) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for week in view.weeks:
        builder.button(
            text=str(week.row_number),
            callback_data=SuperadminTournamentCalendarCallback(
                action=SuperadminTournamentCalendarAction.WEEK,
                year=view.year,
                month=view.month,
                row=week.row_number,
            ),
        )
    previous_year, previous_month = _shift_month(view.year, view.month, -1)
    next_year, next_month = _shift_month(view.year, view.month, 1)
    builder.button(
        text="⬅️ Месяц",
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.MONTH,
            year=previous_year,
            month=previous_month,
        ),
    )
    builder.button(
        text="Месяц ➡️",
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.MONTH,
            year=next_year,
            month=next_month,
        ),
    )
    if view.tournament_types:
        builder.button(
            text=CALENDAR_FORMAT_HELP_LABEL,
            callback_data=SuperadminTournamentCalendarFormatCallback(
                action=SuperadminTournamentCalendarFormatAction.LIST,
                year=view.year,
                month=view.month,
                page=0,
            ),
        )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.BACK_HUB,
        ),
    )
    week_rows = [len(view.weeks)] if view.weeks else []
    builder.adjust(*week_rows, 2, *([1] if view.tournament_types else []), 1)
    return builder.as_markup()


def calendar_format_help_keyboard(view: object, *, page: int = 0) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total_items = len(view.tournament_types)
    total_pages = max(
        1, (total_items + CALENDAR_FORMATS_PAGE_SIZE - 1) // CALENDAR_FORMATS_PAGE_SIZE
    )
    current_page = min(max(page, 0), total_pages - 1)
    start = current_page * CALENDAR_FORMATS_PAGE_SIZE
    items = view.tournament_types[start : start + CALENDAR_FORMATS_PAGE_SIZE]
    for tournament_type in items:
        builder.button(
            text=f"{tournament_type.calendar_code} — {tournament_type.short_name}",
            callback_data=SuperadminTournamentCalendarFormatCallback(
                action=SuperadminTournamentCalendarFormatAction.DETAIL,
                year=view.year,
                month=view.month,
                page=current_page,
                variant_id=tournament_type.variant_id or 0,
                tournament_type_id=tournament_type.tournament_type_id or 0,
            ),
        )
    if total_pages > 1:
        previous_page = current_page - 1 if current_page > 0 else current_page
        next_page = current_page + 1 if current_page < total_pages - 1 else current_page
        builder.button(
            text="◀️",
            callback_data=SuperadminTournamentCalendarFormatCallback(
                action=SuperadminTournamentCalendarFormatAction.PAGE,
                year=view.year,
                month=view.month,
                page=previous_page,
            ),
        )
        builder.button(
            text=f"{current_page + 1}/{total_pages}",
            callback_data=SuperadminTournamentCalendarFormatCallback(
                action=SuperadminTournamentCalendarFormatAction.PAGE,
                year=view.year,
                month=view.month,
                page=current_page,
            ),
        )
        builder.button(
            text="▶️",
            callback_data=SuperadminTournamentCalendarFormatCallback(
                action=SuperadminTournamentCalendarFormatAction.PAGE,
                year=view.year,
                month=view.month,
                page=next_page,
            ),
        )
    builder.button(
        text=CALENDAR_FORMAT_BACK_LABEL,
        callback_data=SuperadminTournamentCalendarFormatCallback(
            action=SuperadminTournamentCalendarFormatAction.BACK_LIST,
            year=view.year,
            month=view.month,
        ),
    )
    builder.adjust(*([1] * len(items)), 3 if total_pages > 1 else 1, 1)
    return builder.as_markup()


def calendar_format_detail_keyboard(*, year: int, month: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=CALENDAR_FORMAT_BACK_LABEL,
        callback_data=SuperadminTournamentCalendarFormatCallback(
            action=SuperadminTournamentCalendarFormatAction.BACK_CALENDAR,
            year=year,
            month=month,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def calendar_week_keyboard(view: object) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for day in view.days:
        builder.button(
            text=_calendar_week_day_button(day),
            callback_data=SuperadminTournamentCalendarCallback(
                action=SuperadminTournamentCalendarAction.DAY,
                year=view.year,
                month=view.month,
                row=view.row_number,
                day=day.date.isoformat(),
                tournament_id=day.tournament.id if day.tournament is not None else 0,
            ),
        )
    if view.is_empty:
        builder.button(
            text="✨ Заполнить по шаблону",
            callback_data=SuperadminTournamentCalendarCallback(
                action=SuperadminTournamentCalendarAction.AUTOFILL_PREVIEW,
                year=view.year,
                month=view.month,
                row=view.row_number,
            ),
        )
    builder.button(
        text="⚙️ Настроить шаблон",
        callback_data=WeeklyTemplateCallback(
            action=WeeklyTemplateAction.OPEN,
            year=view.year,
            month=view.month,
            row=view.row_number,
        ),
    )
    if view.has_unapproved_tournaments:
        builder.button(
            text="✅ Утвердить неделю",
            callback_data=SuperadminTournamentCalendarCallback(
                action=SuperadminTournamentCalendarAction.APPROVE_PREVIEW,
                year=view.year,
                month=view.month,
                row=view.row_number,
            ),
        )
    if view.has_tournaments:
        from app.bot.telegram.keyboards.admin.calendar import (
            CalendarPlanAction,
            CalendarPlanCallback,
        )

        builder.button(
            text="📣 Опубликовать расписание",
            callback_data=CalendarPlanCallback(action=CalendarPlanAction.PUBLISH_PREVIEW),
        )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.BACK_MONTH,
            year=view.year,
            month=view.month,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.CANCEL,
        ),
    )
    builder.adjust(*([1] * len(view.days)), 1, 1, 1, 1)
    return builder.as_markup()


def weekly_template_main_keyboard(*, year: int, month: int, row: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for weekday, label in enumerate(
        ("Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье")
    ):
        builder.button(
            text=label,
            callback_data=WeeklyTemplateCallback(
                action=WeeklyTemplateAction.DAY,
                weekday=weekday,
            ),
        )
    builder.button(
        text=TOURNAMENT_LIST_MANAGEMENT_LABEL,
        callback_data=TournamentFormatCallback(action=TournamentFormatAction.LIST),
    )
    builder.button(
        text="✅ Сохранить шаблон",
        callback_data=WeeklyTemplateCallback(action=WeeklyTemplateAction.SAVE),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=WeeklyTemplateCallback(
            action=WeeklyTemplateAction.CANCEL,
            year=year,
            month=month,
            row=row,
        ),
    )
    builder.adjust(4, 3, 1, 1, 1)
    return builder.as_markup()


def tournament_format_list_keyboard(
    *, formats: list[object], page: int, page_size: int = TOURNAMENT_FORMATS_PAGE_SIZE
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total_pages = max(1, (len(formats) + page_size - 1) // page_size)
    current_page = min(max(page, 0), total_pages - 1)
    items = formats[current_page * page_size : (current_page + 1) * page_size]
    for item in items:
        status = "🟢" if item.is_creatable else "⚪️"
        builder.button(
            text=f"{status} {item.calendar_code} — {item.display_name}",
            callback_data=TournamentFormatCallback(
                action=TournamentFormatAction.DETAIL,
                variant_id=item.id,
                page=current_page,
            ),
        )
    if total_pages > 1:
        for label, target in (
            ("◀️", max(0, current_page - 1)),
            (f"{current_page + 1}/{total_pages}", current_page),
            ("▶️", min(total_pages - 1, current_page + 1)),
        ):
            builder.button(
                text=label,
                callback_data=TournamentFormatCallback(
                    action=TournamentFormatAction.PAGE,
                    page=target,
                ),
            )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=TournamentFormatCallback(action=TournamentFormatAction.BACK_TEMPLATE),
    )
    builder.adjust(*([1] * len(items)), *([3] if total_pages > 1 else []), 1)
    return builder.as_markup()


def tournament_format_detail_keyboard(
    *, variant_id: int, is_creatable: bool, page: int
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text=("🚫 Отключить для новых турниров" if is_creatable else "✅ Сделать доступным"),
        callback_data=TournamentFormatCallback(
            action=(
                TournamentFormatAction.DISABLE_PREVIEW
                if is_creatable
                else TournamentFormatAction.ENABLE
            ),
            variant_id=variant_id,
            page=page,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=TournamentFormatCallback(
            action=TournamentFormatAction.LIST,
            page=page,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def tournament_format_disable_confirmation_keyboard(
    *, variant_id: int, page: int
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🚫 Отключить и убрать",
        callback_data=TournamentFormatCallback(
            action=TournamentFormatAction.DISABLE_CONFIRM,
            variant_id=variant_id,
            page=page,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=TournamentFormatCallback(
            action=TournamentFormatAction.DETAIL,
            variant_id=variant_id,
            page=page,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def weekly_autofill_main_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for weekday, label in enumerate(("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")):
        builder.button(
            text=label,
            callback_data=WeeklyAutofillCallback(
                action=WeeklyAutofillAction.DAY,
                weekday=weekday,
            ),
        )
    builder.button(
        text="✅ Создать турниры",
        callback_data=WeeklyAutofillCallback(action=WeeklyAutofillAction.CONFIRM),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=WeeklyAutofillCallback(action=WeeklyAutofillAction.BACK_WEEK),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=WeeklyAutofillCallback(action=WeeklyAutofillAction.CANCEL),
    )
    builder.adjust(4, 3, 1, 1, 1)
    return builder.as_markup()


def weekly_autofill_day_keyboard(*, weekday: int, has_tournament: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🔄 Изменить формат" if has_tournament else "➕ Добавить турнир",
        callback_data=WeeklyAutofillCallback(
            action=WeeklyAutofillAction.PICK,
            weekday=weekday,
        ),
    )
    if has_tournament:
        builder.button(
            text="🗑 Убрать турнир",
            callback_data=WeeklyAutofillCallback(
                action=WeeklyAutofillAction.REMOVE,
                weekday=weekday,
            ),
        )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=WeeklyAutofillCallback(action=WeeklyAutofillAction.BACK_MAIN),
    )
    builder.adjust(1)
    return builder.as_markup()


def weekly_autofill_type_keyboard(
    *, weekday: int, options: list[object], page: int, page_size: int = 5
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total_pages = max(1, (len(options) + page_size - 1) // page_size)
    current_page = min(max(page, 0), total_pages - 1)
    items = options[current_page * page_size : (current_page + 1) * page_size]
    for option in items:
        builder.button(
            text=f"{option.calendar_code} — {option.display_name}",
            callback_data=WeeklyAutofillCallback(
                action=WeeklyAutofillAction.SELECT,
                weekday=weekday,
                variant_id=option.variant_id,
            ),
        )
    if total_pages > 1:
        for label, target in (
            ("◀️", max(0, current_page - 1)),
            (f"{current_page + 1}/{total_pages}", current_page),
            ("▶️", min(total_pages - 1, current_page + 1)),
        ):
            builder.button(
                text=label,
                callback_data=WeeklyAutofillCallback(
                    action=WeeklyAutofillAction.PICK_PAGE,
                    weekday=weekday,
                    page=target,
                ),
            )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=WeeklyAutofillCallback(action=WeeklyAutofillAction.BACK_MAIN),
    )
    builder.adjust(*([1] * len(items)), *([3] if total_pages > 1 else []), 1)
    return builder.as_markup()


def weekly_template_day_keyboard(*, weekday: int, item_count: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for index in range(item_count):
        builder.button(
            text=str(index + 1),
            callback_data=WeeklyTemplateCallback(
                action=WeeklyTemplateAction.ITEM,
                weekday=weekday,
                index=index,
            ),
        )
    builder.button(
        text="➕ Добавить формат",
        callback_data=WeeklyTemplateCallback(
            action=WeeklyTemplateAction.ADD_LIST,
            weekday=weekday,
        ),
    )
    if item_count:
        builder.button(
            text="🗑 Очистить день",
            callback_data=WeeklyTemplateCallback(
                action=WeeklyTemplateAction.CLEAR,
                weekday=weekday,
            ),
        )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=WeeklyTemplateCallback(action=WeeklyTemplateAction.BACK_MAIN),
    )
    builder.adjust(*([1] * item_count), 1, *([1] if item_count else []), 1)
    return builder.as_markup()


def weekly_template_item_keyboard(
    *, weekday: int, index: int, item_count: int
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if index > 0:
        builder.button(
            text="⬆️ Выше",
            callback_data=WeeklyTemplateCallback(
                action=WeeklyTemplateAction.UP, weekday=weekday, index=index
            ),
        )
    if index < item_count - 1:
        builder.button(
            text="⬇️ Ниже",
            callback_data=WeeklyTemplateCallback(
                action=WeeklyTemplateAction.DOWN, weekday=weekday, index=index
            ),
        )
    builder.button(
        text="🗑 Удалить",
        callback_data=WeeklyTemplateCallback(
            action=WeeklyTemplateAction.REMOVE, weekday=weekday, index=index
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=WeeklyTemplateCallback(action=WeeklyTemplateAction.BACK_DAY, weekday=weekday),
    )
    builder.adjust(2, 1, 1)
    return builder.as_markup()


def weekly_template_add_keyboard(
    *, weekday: int, options: list[object], page: int, page_size: int = 5
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total_pages = max(1, (len(options) + page_size - 1) // page_size)
    current_page = min(max(page, 0), total_pages - 1)
    items = options[current_page * page_size : (current_page + 1) * page_size]
    for option in items:
        builder.button(
            text=option.display_name,
            callback_data=WeeklyTemplateCallback(
                action=WeeklyTemplateAction.ADD,
                weekday=weekday,
                variant_id=option.variant_id,
            ),
        )
    if total_pages > 1:
        for label, target in (
            ("◀️", max(0, current_page - 1)),
            (f"{current_page + 1}/{total_pages}", current_page),
            ("▶️", min(total_pages - 1, current_page + 1)),
        ):
            builder.button(
                text=label,
                callback_data=WeeklyTemplateCallback(
                    action=WeeklyTemplateAction.ADD_PAGE,
                    weekday=weekday,
                    page=target,
                ),
            )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=WeeklyTemplateCallback(
            action=WeeklyTemplateAction.BACK_DAY,
            weekday=weekday,
        ),
    )
    builder.adjust(*([1] * len(items)), *([3] if total_pages > 1 else []), 1)
    return builder.as_markup()


def calendar_type_keyboard(
    *,
    options: list[object],
    action: SuperadminTournamentCalendarAction,
    year: int,
    month: int,
    row: int,
    day: str = "",
    tournament_id: int = 0,
    page: int = 0,
    show_management: bool = False,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    total_pages = max(
        1,
        (len(options) + TOURNAMENT_PICKER_PAGE_SIZE - 1) // TOURNAMENT_PICKER_PAGE_SIZE,
    )
    current_page = min(max(page, 0), total_pages - 1)
    items = options[
        current_page * TOURNAMENT_PICKER_PAGE_SIZE : (current_page + 1)
        * TOURNAMENT_PICKER_PAGE_SIZE
    ]
    for option in items:
        builder.button(
            text=option.display_name,
            callback_data=SuperadminTournamentCalendarCallback(
                action=action,
                year=year,
                month=month,
                row=row,
                day=day,
                tournament_id=tournament_id,
                variant_id=option.variant_id,
                page=current_page,
            ),
        )
    if total_pages > 1:
        page_action = (
            SuperadminTournamentCalendarAction.CREATE_PAGE
            if action == SuperadminTournamentCalendarAction.CREATE_TYPE
            else SuperadminTournamentCalendarAction.CHANGE_TYPE
        )
        for label, target in (
            ("◀️", max(0, current_page - 1)),
            (f"{current_page + 1}/{total_pages}", current_page),
            ("▶️", min(total_pages - 1, current_page + 1)),
        ):
            builder.button(
                text=label,
                callback_data=SuperadminTournamentCalendarCallback(
                    action=page_action,
                    year=year,
                    month=month,
                    row=row,
                    day=day,
                    tournament_id=tournament_id,
                    page=target,
                ),
            )
    if show_management:
        builder.button(
            text=TOURNAMENT_LIST_MANAGEMENT_LABEL,
            callback_data=SuperadminTournamentCalendarCallback(
                action=SuperadminTournamentCalendarAction.MANAGE_FORMATS,
                year=year,
                month=month,
                row=row,
                day=day,
                page=current_page,
            ),
        )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminTournamentCalendarCallback(
            action=(
                SuperadminTournamentCalendarAction.DAY
                if day
                else SuperadminTournamentCalendarAction.BACK_WEEK
            ),
            year=year,
            month=month,
            row=row,
            day=day,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.CANCEL,
        ),
    )
    builder.adjust(
        *([1] * len(items)),
        *([3] if total_pages > 1 else []),
        *([1] if show_management else []),
        1,
        1,
    )
    return builder.as_markup()


def calendar_empty_day_keyboard(
    *, year: int, month: int, row: int, day: str
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="➕ Создать турнир",
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.CREATE_LIST,
            year=year,
            month=month,
            row=row,
            day=day,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.BACK_WEEK,
            year=year,
            month=month,
            row=row,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.CANCEL,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def calendar_create_preview_keyboard(
    *,
    year: int,
    month: int,
    row: int,
    day: str,
    variant_id: int,
) -> InlineKeyboardMarkup:
    return _confirmation_keyboard(
        confirm=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.CREATE_CONFIRM,
            year=year,
            month=month,
            row=row,
            day=day,
            variant_id=variant_id,
        ),
        back=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.BACK_WEEK,
            year=year,
            month=month,
            row=row,
        ),
    )


def calendar_simple_confirmation_keyboard(
    *,
    confirm_action: SuperadminTournamentCalendarAction,
    year: int,
    month: int,
    row: int,
    tournament_id: int = 0,
    variant_id: int = 0,
) -> InlineKeyboardMarkup:
    return _confirmation_keyboard(
        confirm=SuperadminTournamentCalendarCallback(
            action=confirm_action,
            year=year,
            month=month,
            row=row,
            tournament_id=tournament_id,
            variant_id=variant_id,
        ),
        back=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.BACK_WEEK,
            year=year,
            month=month,
            row=row,
        ),
    )


def calendar_occupied_tournament_keyboard(
    day: object,
    *,
    year: int,
    month: int,
    row: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if day.editable_future and day.tournament is not None:
        builder.button(
            text="✏️ Изменить тип",
            callback_data=SuperadminTournamentCalendarCallback(
                action=SuperadminTournamentCalendarAction.CHANGE_TYPE,
                year=year,
                month=month,
                row=row,
                tournament_id=day.tournament.id,
            ),
        )
        builder.button(
            text="🗑 Удалить турнир",
            callback_data=SuperadminTournamentCalendarCallback(
                action=SuperadminTournamentCalendarAction.DELETE_PREVIEW,
                year=year,
                month=month,
                row=row,
                tournament_id=day.tournament.id,
            ),
        )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.BACK_WEEK,
            year=year,
            month=month,
            row=row,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.CANCEL,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def _confirmation_keyboard(
    *,
    confirm: SuperadminTournamentCalendarCallback,
    back: SuperadminTournamentCalendarCallback,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Подтвердить", callback_data=confirm)
    builder.button(text=labels.ADMIN_CALENDAR_BACK, callback_data=back)
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=SuperadminTournamentCalendarCallback(
            action=SuperadminTournamentCalendarAction.CANCEL
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def _calendar_week_day_button(day: object) -> str:
    weekday = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"][day.date.weekday()]
    base = f"{day.date.day:02d} {weekday}"
    if day.tournament is None:
        return base
    return f"{base} — {day.tournament.tournament_type_name} ({day.registrations_count})"


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    month += delta
    if month < 1:
        return year - 1, 12
    if month > 12:
        return year + 1, 1
    return year, month


def open_tournament_list_keyboard(page: object) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for item in page.items:
        builder.button(
            text=tournament_fmt.short_label(item.tournament),
            callback_data=SuperadminOpenTournamentCallback(
                action=SuperadminOpenTournamentAction.OPEN,
                page=page.page,
                tournament_id=item.tournament.id,
            ),
        )
    if page.total_pages > 1:
        if page.has_previous:
            builder.button(
                text="⬅️",
                callback_data=SuperadminOpenTournamentCallback(
                    action=SuperadminOpenTournamentAction.PAGE,
                    page=page.previous_page,
                ),
            )
        builder.button(
            text=f"{page.page + 1}/{page.total_pages}",
            callback_data=SuperadminOpenTournamentCallback(
                action=SuperadminOpenTournamentAction.PAGE,
                page=page.page,
            ),
        )
        if page.has_next:
            builder.button(
                text="➡️",
                callback_data=SuperadminOpenTournamentCallback(
                    action=SuperadminOpenTournamentAction.PAGE,
                    page=page.next_page,
                ),
            )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.BACK_TO_HUB,
            page=page.page,
        ),
    )
    _adjust_paged_keyboard(builder, page, item_rows=[1] * len(page.items))
    return builder.as_markup()


def open_tournament_card_keyboard(
    *,
    tournament_id: int,
    page: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🗑 Удалить игрока",
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.DELETE_PLAYER_LIST,
            tournament_id=tournament_id,
            page=page,
        ),
    )
    builder.button(
        text=labels.ADMIN_PANEL_CLOSE_TOURNAMENT,
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.CLOSE,
            tournament_id=tournament_id,
            page=page,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.BACK_TO_LIST,
            tournament_id=tournament_id,
            page=page,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def open_tournament_player_delete_list_keyboard(
    *,
    tournament_id: int,
    page: object,
    tournament_page: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for player in page.items:
        builder.button(
            text=player.display_name,
            callback_data=SuperadminOpenTournamentCallback(
                action=SuperadminOpenTournamentAction.DELETE_PLAYER_PREVIEW,
                tournament_id=tournament_id,
                player_id=player.player_id,
                page=tournament_page,
            ),
        )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.OPEN,
            tournament_id=tournament_id,
            page=tournament_page,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def open_tournament_player_delete_confirmation_keyboard(
    *,
    tournament_id: int,
    player_id: int,
    page: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🗑 Да, удалить",
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.DELETE_PLAYER_CONFIRM,
            tournament_id=tournament_id,
            player_id=player_id,
            page=page,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_BACK,
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.DELETE_PLAYER_LIST,
            tournament_id=tournament_id,
            page=page,
        ),
    )
    builder.button(
        text=labels.ADMIN_CALENDAR_CANCEL,
        callback_data=SuperadminOpenTournamentCallback(
            action=SuperadminOpenTournamentAction.CANCEL,
            tournament_id=tournament_id,
            page=page,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()
