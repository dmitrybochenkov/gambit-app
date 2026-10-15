from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from app.services.tournament_constructor_service import (
    ConstructorTypeDetailView,
    ConstructorTypePageView,
    ConstructorVariantView,
)


class ConstructorAction(StrEnum):
    LIST = "list"
    TYPE = "type"
    COPY = "copy"
    EDIT_TYPE = "edit_type"
    CREATE_TYPE = "create_type"
    DRAFT = "draft"
    ECONOMY = "economy"
    PARAMETERS = "parameters"
    REWARDS = "rewards"
    FIELD = "field"
    ADD = "add"
    DELETE = "delete"
    TOGGLE = "toggle"
    SAVE = "save"
    BACK = "back"
    DISCARD = "discard"
    DISCARD_CONFIRM = "discard_confirm"
    CANCEL_INPUT = "cancel_input"
    TYPE_PAGE = "type_page"
    COPY_EXTERNAL = "copy_external"
    SOURCE_TYPE = "source_type"
    SOURCE_VARIANT = "source_variant"


class ConstructorCallback(CallbackData, prefix="tour_ctor"):
    action: ConstructorAction
    tournament_type_id: int = 0
    variant_id: int = 0
    field: str = ""
    index: int = 0
    source_type_id: int = 0
    page: int = 0
    return_page: int = 0


def type_list_keyboard(view: ConstructorTypePageView) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for item in view.items:
        builder.button(
            text=f"{item.calendar_prefix} · {item.name}",
            callback_data=ConstructorCallback(
                action=ConstructorAction.TYPE,
                tournament_type_id=item.id,
                page=view.page,
            ),
        )
    _pagination(builder, view, ConstructorAction.TYPE_PAGE)
    builder.button(
        text="➕ Создать тип",
        callback_data=ConstructorCallback(action=ConstructorAction.CREATE_TYPE, page=view.page),
    )
    builder.button(text="◀️ Назад", callback_data=ConstructorCallback(action=ConstructorAction.BACK))
    builder.adjust(1)
    return builder.as_markup()


def type_detail_keyboard(view: ConstructorTypeDetailView, *, page: int = 0) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    copyable_variants = tuple(item for item in view.variants if not item.spec.is_legacy_unknown)
    if copyable_variants:
        builder.button(
            text="📋 Создать вариант на основе:",
            callback_data=ConstructorCallback(
                action=ConstructorAction.TYPE,
                tournament_type_id=view.tournament_type.id,
                page=page,
            ),
        )
        for item in copyable_variants:
            builder.button(
                text=item.code,
                callback_data=ConstructorCallback(
                    action=ConstructorAction.COPY,
                    tournament_type_id=view.tournament_type.id,
                    variant_id=item.id,
                    page=page,
                ),
            )
    elif not view.variants:
        builder.button(
            text="📋 Копировать другой вариант",
            callback_data=ConstructorCallback(
                action=ConstructorAction.COPY_EXTERNAL,
                tournament_type_id=view.tournament_type.id,
                page=page,
                return_page=page,
            ),
        )
    builder.button(
        text="✏️ Изменить тип",
        callback_data=ConstructorCallback(
            action=ConstructorAction.EDIT_TYPE,
            tournament_type_id=view.tournament_type.id,
            page=page,
        ),
    )
    builder.button(
        text="◀️ Назад",
        callback_data=ConstructorCallback(action=ConstructorAction.TYPE_PAGE, page=page),
    )
    builder.adjust(1)
    return builder.as_markup()


def source_type_keyboard(
    view: ConstructorTypePageView, *, target_type_id: int, return_page: int
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for item in view.items:
        builder.button(
            text=f"{item.calendar_prefix} · {item.name}",
            callback_data=ConstructorCallback(
                action=ConstructorAction.SOURCE_TYPE,
                tournament_type_id=target_type_id,
                source_type_id=item.id,
                page=view.page,
                return_page=return_page,
            ),
        )
    _pagination(
        builder,
        view,
        ConstructorAction.COPY_EXTERNAL,
        tournament_type_id=target_type_id,
        return_page=return_page,
    )
    builder.button(
        text="◀️ Назад",
        callback_data=ConstructorCallback(
            action=ConstructorAction.TYPE,
            tournament_type_id=target_type_id,
            page=return_page,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def source_variant_keyboard(
    variants: tuple[ConstructorVariantView, ...],
    *,
    target_type_id: int,
    source_type_id: int,
    source_page: int,
    return_page: int,
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for item in variants:
        builder.button(
            text=item.code,
            callback_data=ConstructorCallback(
                action=ConstructorAction.SOURCE_VARIANT,
                tournament_type_id=target_type_id,
                source_type_id=source_type_id,
                variant_id=item.id,
                return_page=return_page,
            ),
        )
    builder.button(
        text="◀️ Назад",
        callback_data=ConstructorCallback(
            action=ConstructorAction.COPY_EXTERNAL,
            tournament_type_id=target_type_id,
            page=source_page,
            return_page=return_page,
        ),
    )
    builder.adjust(1)
    return builder.as_markup()


def _pagination(
    builder: InlineKeyboardBuilder,
    view: ConstructorTypePageView,
    action: ConstructorAction,
    *,
    tournament_type_id: int = 0,
    return_page: int = 0,
) -> None:
    if view.page > 0:
        builder.button(
            text="◀️",
            callback_data=ConstructorCallback(
                action=action,
                tournament_type_id=tournament_type_id,
                page=view.page - 1,
                return_page=return_page,
            ),
        )
    builder.button(
        text=f"Страница {view.page + 1}/{view.total_pages}",
        callback_data=ConstructorCallback(
            action=action,
            tournament_type_id=tournament_type_id,
            page=view.page,
            return_page=return_page,
        ),
    )
    if view.page + 1 < view.total_pages:
        builder.button(
            text="▶️",
            callback_data=ConstructorCallback(
                action=action,
                tournament_type_id=tournament_type_id,
                page=view.page + 1,
                return_page=return_page,
            ),
        )


def draft_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for text, action in (
        ("💵 Экономика", ConstructorAction.ECONOMY),
        ("⚙️ Параметры", ConstructorAction.PARAMETERS),
        ("🎁 Награды", ConstructorAction.REWARDS),
        ("✅ Сохранить вариант", ConstructorAction.SAVE),
        ("◀️ Назад", ConstructorAction.DISCARD),
    ):
        builder.button(text=text, callback_data=ConstructorCallback(action=action))
    builder.adjust(1)
    return builder.as_markup()


def economy_keyboard(rebuy_count: int, has_addon: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="💵 Изменить вход", callback_data=_field("entry"))
    for index in range(1, rebuy_count + 1):
        builder.button(text=f"🔄 Изменить ребай {index}", callback_data=_field("rebuy", index))
        builder.button(
            text=f"🗑 Удалить ребай {index}",
            callback_data=ConstructorCallback(
                action=ConstructorAction.DELETE, field="rebuy", index=index
            ),
        )
    builder.button(
        text="➕ Добавить ребай",
        callback_data=ConstructorCallback(action=ConstructorAction.ADD, field="rebuy"),
    )
    if has_addon:
        builder.button(text="➕ Изменить аддон", callback_data=_field("addon"))
        builder.button(
            text="🗑 Отключить аддон",
            callback_data=ConstructorCallback(action=ConstructorAction.DELETE, field="addon"),
        )
    else:
        builder.button(
            text="➕ Включить аддон",
            callback_data=ConstructorCallback(action=ConstructorAction.ADD, field="addon"),
        )
    builder.button(
        text="◀️ Назад", callback_data=ConstructorCallback(action=ConstructorAction.DRAFT)
    )
    builder.adjust(1)
    return builder.as_markup()


def parameters_keyboard(prize_count: int, ko: bool, bko: bool, bonus: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for text, field in (
        (f"🥊 KO: {'вкл' if ko else 'выкл'}", "ko"),
        (f"💥 BKO: {'вкл' if bko else 'выкл'}", "bko"),
        (f"🎁 Бонусные очки: {'вкл' if bonus else 'выкл'}", "bonus"),
    ):
        builder.button(
            text=text,
            callback_data=ConstructorCallback(action=ConstructorAction.TOGGLE, field=field),
        )
    builder.button(text="✖️ Множитель турнирных очков", callback_data=_field("common_multiplier"))
    for index in range(1, prize_count + 1):
        builder.button(
            text=f"🏆 Место {index}: коэффициент", callback_data=_field("prize_coefficient", index)
        )
        builder.button(
            text=f"🏅 Место {index}: множитель", callback_data=_field("prize_multiplier", index)
        )
    builder.button(
        text="➕ Добавить призовое место",
        callback_data=ConstructorCallback(action=ConstructorAction.ADD, field="prize"),
    )
    if prize_count > 1:
        builder.button(
            text="🗑 Удалить последнее место",
            callback_data=ConstructorCallback(
                action=ConstructorAction.DELETE, field="prize", index=prize_count
            ),
        )
    builder.button(
        text="◀️ Назад", callback_data=ConstructorCallback(action=ConstructorAction.DRAFT)
    )
    builder.adjust(1)
    return builder.as_markup()


def rewards_keyboard(reward_places: tuple[int, ...], prize_count: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for place in reward_places:
        builder.button(
            text=f"🎁 Изменить награду за {place} место", callback_data=_field("reward", place)
        )
        builder.button(
            text=f"🗑 Удалить награду за {place} место",
            callback_data=ConstructorCallback(
                action=ConstructorAction.DELETE, field="reward", index=place
            ),
        )
    available = next(
        (place for place in range(1, prize_count + 1) if place not in reward_places), None
    )
    if available is not None:
        builder.button(
            text=f"➕ Добавить награду за {available} место",
            callback_data=ConstructorCallback(
                action=ConstructorAction.ADD, field="reward", index=available
            ),
        )
    builder.button(
        text="◀️ Назад", callback_data=ConstructorCallback(action=ConstructorAction.DRAFT)
    )
    builder.adjust(1)
    return builder.as_markup()


def input_cancel_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="❌ Отмена", callback_data=ConstructorCallback(action=ConstructorAction.CANCEL_INPUT)
    )
    return builder.as_markup()


def discard_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="✅ Сбросить черновик",
        callback_data=ConstructorCallback(action=ConstructorAction.DISCARD_CONFIRM),
    )
    builder.button(
        text="◀️ Продолжить редактирование",
        callback_data=ConstructorCallback(action=ConstructorAction.DRAFT),
    )
    builder.adjust(1)
    return builder.as_markup()


def _field(field: str, index: int = 0) -> ConstructorCallback:
    return ConstructorCallback(action=ConstructorAction.FIELD, field=field, index=index)
