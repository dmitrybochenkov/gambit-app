from __future__ import annotations

import logging
from dataclasses import replace
from decimal import Decimal, InvalidOperation

from aiogram import Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.bot.telegram.formatters import tournament_constructor as fmt
from app.bot.telegram.handlers.admin.shared import resolve_admin_actor_user_id
from app.bot.telegram.keyboards.superadmin import tournament_constructor as kb
from app.bot.telegram.message_edit import (
    edit_message_if_changed,
    edit_message_reply_markup_by_id_if_changed,
)
from app.bot.telegram.states import TournamentConstructorStates
from app.domain.tournament_constructor import (
    EconomyOperationKind,
    EconomyOperationSpec,
    TournamentVariantSpec,
    TournamentVariantValidationError,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    VariantRewardRuleSpec,
    canonical_variant_data,
    validate_tournament_variant,
)
from app.services.access_policy import AdminAccessDeniedError
from app.services.tournament_constructor_service import (
    TournamentConstructorDuplicateTypeError,
    TournamentConstructorDuplicateVariantError,
    TournamentConstructorNotFoundError,
    TournamentConstructorUnchangedVariantError,
    tournament_constructor_service,
)

router = Router(name="superadmin.tournament_constructor")
logger = logging.getLogger(__name__)

_DRAFT = "constructor_draft"
_TYPE_ID = "constructor_type_id"
_TYPE_NAME = "constructor_type_name"
_SOURCE_ID = "constructor_source_id"
_SOURCE_CODE = "constructor_source_code"
_PENDING = "constructor_pending"
_TYPE_FORM = "constructor_type_form"
_TYPE_PAGE = "constructor_type_page"
_SOURCE_TYPE_ID = "constructor_source_type_id"
_INITIAL_COPY = "constructor_initial_copy"
_PROMPT_CHAT_ID = "constructor_prompt_chat_id"
_PROMPT_MESSAGE_ID = "constructor_prompt_message_id"


async def open_constructor(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await _show_type_list(callback, page=0)


@router.callback_query(kb.ConstructorCallback.filter())
async def handle_constructor_callback(
    callback: CallbackQuery,
    callback_data: kb.ConstructorCallback,
    state: FSMContext,
) -> None:
    try:
        actor_id = await resolve_admin_actor_user_id(callback.from_user.id)
        action = callback_data.action
        if action in {kb.ConstructorAction.LIST, kb.ConstructorAction.TYPE_PAGE}:
            await state.clear()
            await _show_type_list(callback, page=callback_data.page)
        elif action is kb.ConstructorAction.BACK:
            await state.clear()
            from app.bot.telegram.handlers.superadmin.tournaments import _edit_tournament_hub

            await _edit_tournament_hub(callback, state)
        elif action is kb.ConstructorAction.TYPE:
            await _show_type(
                callback, actor_id, callback_data.tournament_type_id, page=callback_data.page
            )
        elif action is kb.ConstructorAction.COPY:
            await _start_draft(
                callback,
                state,
                actor_id,
                callback_data.tournament_type_id,
                callback_data.variant_id,
                page=callback_data.page,
            )
        elif action is kb.ConstructorAction.COPY_EXTERNAL:
            await _show_copy_source_types(
                callback,
                actor_id,
                target_type_id=callback_data.tournament_type_id,
                page=callback_data.page,
                return_page=callback_data.return_page,
            )
        elif action is kb.ConstructorAction.SOURCE_TYPE:
            await _show_copy_source_variants(
                callback,
                actor_id,
                target_type_id=callback_data.tournament_type_id,
                source_type_id=callback_data.source_type_id,
                source_page=callback_data.page,
                return_page=callback_data.return_page,
            )
        elif action is kb.ConstructorAction.SOURCE_VARIANT:
            await _start_initial_draft(
                callback,
                state,
                actor_id,
                target_type_id=callback_data.tournament_type_id,
                source_type_id=callback_data.source_type_id,
                source_variant_id=callback_data.variant_id,
                page=callback_data.return_page,
            )
        elif action is kb.ConstructorAction.DRAFT:
            await _show_draft(callback, state)
        elif action is kb.ConstructorAction.ECONOMY:
            await _show_economy(callback, state)
        elif action is kb.ConstructorAction.PARAMETERS:
            await _show_parameters(callback, state)
        elif action is kb.ConstructorAction.REWARDS:
            await _show_rewards(callback, state)
        elif action is kb.ConstructorAction.FIELD:
            await _request_value(callback, state, callback_data.field, callback_data.index)
        elif action is kb.ConstructorAction.ADD:
            if callback_data.field == "prize":
                await _add_prize(callback, state)
            else:
                await _request_value(
                    callback, state, callback_data.field, callback_data.index, add=True
                )
        elif action is kb.ConstructorAction.DELETE:
            await _delete_item(callback, state, callback_data.field, callback_data.index)
        elif action is kb.ConstructorAction.TOGGLE:
            await _toggle(callback, state, callback_data.field)
        elif action is kb.ConstructorAction.SAVE:
            await _save(callback, state, actor_id)
        elif action is kb.ConstructorAction.DISCARD:
            await callback.answer()
            await _edit(callback, "Несохранённые изменения будут потеряны.", kb.discard_keyboard())
        elif action is kb.ConstructorAction.DISCARD_CONFIRM:
            data = await state.get_data()
            type_id = int(data.get(_TYPE_ID, 0))
            page = int(data.get(_TYPE_PAGE, 0))
            await state.clear()
            await _show_type(callback, actor_id, type_id, page=page)
        elif action is kb.ConstructorAction.CANCEL_INPUT:
            data = await state.get_data()
            if not _is_current_prompt(callback, data):
                await callback.answer("Эта кнопка уже неактуальна.", show_alert=True)
                return
            await _clear_prompt_markup(callback.message, data)
            if _DRAFT in data:
                await state.set_state(TournamentConstructorStates.editing_draft)
                await _show_draft(callback, state)
            else:
                page = int(data.get(_TYPE_PAGE, 0))
                await state.clear()
                await _show_type_list(callback, page=page)
        elif action is kb.ConstructorAction.CREATE_TYPE:
            await state.update_data(**{_TYPE_PAGE: callback_data.page})
            await state.set_state(TournamentConstructorStates.creating_type_name)
            await callback.answer()
            await _edit(callback, "Введите название типа турнира:", kb.input_cancel_keyboard())
            await _store_callback_prompt(callback, state)
        elif action is kb.ConstructorAction.EDIT_TYPE:
            detail = await tournament_constructor_service.get_type_detail(
                actor_id, callback_data.tournament_type_id
            )
            await state.update_data(
                **{
                    _TYPE_ID: detail.tournament_type.id,
                    _TYPE_FORM: {"mode": "edit"},
                    _TYPE_PAGE: callback_data.page,
                }
            )
            await state.set_state(TournamentConstructorStates.creating_type_name)
            await callback.answer()
            await _edit(
                callback,
                "Введите новое название типа. Изменение префикса позже изменит "
                "отображаемые коды существующих вариантов, но не их identity:",
                kb.input_cancel_keyboard(),
            )
            await _store_callback_prompt(callback, state)
    except AdminAccessDeniedError:
        await callback.answer("Недостаточно прав.", show_alert=True)
    except TournamentConstructorNotFoundError:
        await callback.answer("Данные устарели. Откройте конструктор заново.", show_alert=True)


@router.message(TournamentConstructorStates.creating_type_name)
async def enter_type_name(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    data = await state.get_data()
    form = dict(data.get(_TYPE_FORM, {}))
    form["name"] = message.text.strip()
    await _clear_prompt_from_message(message, data)
    await state.update_data(**{_TYPE_FORM: form})
    await state.set_state(TournamentConstructorStates.creating_type_description)
    prompt = await message.answer(
        "Введите описание типа или «-», если описания нет:", reply_markup=kb.input_cancel_keyboard()
    )
    await _store_message_prompt(prompt, state)


@router.message(TournamentConstructorStates.creating_type_description)
async def enter_type_description(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    data = await state.get_data()
    form = dict(data.get(_TYPE_FORM, {}))
    form["description"] = None if message.text.strip() == "-" else message.text.strip()
    await _clear_prompt_from_message(message, data)
    await state.update_data(**{_TYPE_FORM: form})
    await state.set_state(TournamentConstructorStates.creating_type_prefix)
    prompt = await message.answer(
        "Введите короткий префикс кода (например B):", reply_markup=kb.input_cancel_keyboard()
    )
    await _store_message_prompt(prompt, state)


@router.message(TournamentConstructorStates.creating_type_prefix)
async def enter_type_prefix(message: Message, state: FSMContext) -> None:
    if not message.text or message.from_user is None:
        return
    data = await state.get_data()
    form = dict(data.get(_TYPE_FORM, {}))
    try:
        actor_id = await resolve_admin_actor_user_id(message.from_user.id)
        if form.get("mode") == "edit":
            result = await tournament_constructor_service.update_type(
                actor_id,
                int(data[_TYPE_ID]),
                name=str(form.get("name", "")),
                description=form.get("description"),
                calendar_prefix=message.text,
            )
        else:
            result = await tournament_constructor_service.create_type(
                actor_id,
                name=str(form.get("name", "")),
                description=form.get("description"),
                calendar_prefix=message.text,
            )
    except (TournamentVariantValidationError, TournamentConstructorDuplicateTypeError):
        await message.answer(
            "Название или префикс некорректны либо уже используются. Введите другой префикс:"
        )
        return
    await _clear_prompt_from_message(message, data)
    page = int(data.get(_TYPE_PAGE, 0))
    await state.clear()
    detail = await tournament_constructor_service.get_type_detail(actor_id, result.id)
    await message.answer(
        f"✅ Тип {result.name} сохранён.\n\n{fmt.type_detail(detail)}",
        reply_markup=kb.type_detail_keyboard(detail, page=page),
        parse_mode="HTML",
    )


@router.message(TournamentConstructorStates.entering_value)
async def enter_draft_value(message: Message, state: FSMContext) -> None:
    if not message.text:
        return
    data = await state.get_data()
    pending = dict(data.get(_PENDING, {}))
    try:
        spec = _spec_from_data(data[_DRAFT])
        spec = _apply_value(
            spec,
            str(pending.get("field", "")),
            int(pending.get("index", 0)),
            message.text,
            bool(pending.get("add")),
        )
        validate_tournament_variant(spec)
    except (ValueError, InvalidOperation, TournamentVariantValidationError):
        await message.answer("Некорректное значение. Проверьте формат и положительные числа.")
        return
    await _clear_prompt_from_message(message, data)
    await _store_spec(state, spec)
    await state.set_state(TournamentConstructorStates.editing_draft)
    await message.answer(
        fmt.draft(str(data[_TYPE_NAME]), str(data[_SOURCE_CODE]), spec),
        reply_markup=kb.draft_keyboard(),
        parse_mode="HTML",
    )


async def _show_type_list(callback: CallbackQuery, *, page: int) -> None:
    actor_id = await resolve_admin_actor_user_id(callback.from_user.id)
    types = await tournament_constructor_service.list_type_page(actor_id, page=page)
    await callback.answer()
    await _edit(callback, fmt.type_list(), kb.type_list_keyboard(types))


async def _show_type(
    callback: CallbackQuery, actor_id: int, type_id: int, *, page: int = 0
) -> None:
    detail = await tournament_constructor_service.get_type_detail(actor_id, type_id)
    await callback.answer()
    await _edit(callback, fmt.type_detail(detail), kb.type_detail_keyboard(detail, page=page))


async def _start_draft(callback, state, actor_id, type_id, variant_id, *, page=0):
    detail = await tournament_constructor_service.get_type_detail(actor_id, type_id)
    source = next((item for item in detail.variants if item.id == variant_id), None)
    if source is None:
        raise TournamentConstructorNotFoundError
    await state.set_state(TournamentConstructorStates.editing_draft)
    await state.update_data(
        **{
            _DRAFT: canonical_variant_data(source.spec),
            _TYPE_ID: type_id,
            _TYPE_NAME: detail.tournament_type.name,
            _SOURCE_ID: variant_id,
            _SOURCE_CODE: source.code,
            _TYPE_PAGE: page,
            _INITIAL_COPY: False,
        }
    )
    await callback.answer()
    await _edit(
        callback,
        fmt.draft(detail.tournament_type.name, source.code, source.spec),
        kb.draft_keyboard(),
    )


async def _show_copy_source_types(callback, actor_id, *, target_type_id, page, return_page):
    view = await tournament_constructor_service.list_copy_source_type_page(
        actor_id, target_type_id=target_type_id, page=page
    )
    await callback.answer()
    await _edit(
        callback,
        fmt.source_type_list(has_items=bool(view.items)),
        kb.source_type_keyboard(view, target_type_id=target_type_id, return_page=return_page),
    )


async def _show_copy_source_variants(
    callback, actor_id, *, target_type_id, source_type_id, source_page, return_page
):
    variants = await tournament_constructor_service.list_copy_source_variants(
        actor_id, target_type_id=target_type_id, source_type_id=source_type_id
    )
    source_detail = await tournament_constructor_service.get_type_detail(actor_id, source_type_id)
    if not variants:
        raise TournamentConstructorNotFoundError
    await callback.answer()
    await _edit(
        callback,
        fmt.source_variant_list(source_detail.tournament_type.name),
        kb.source_variant_keyboard(
            variants,
            target_type_id=target_type_id,
            source_type_id=source_type_id,
            source_page=source_page,
            return_page=return_page,
        ),
    )


async def _start_initial_draft(
    callback,
    state,
    actor_id,
    *,
    target_type_id,
    source_type_id,
    source_variant_id,
    page,
):
    target = await tournament_constructor_service.get_type_detail(actor_id, target_type_id)
    variants = await tournament_constructor_service.list_copy_source_variants(
        actor_id, target_type_id=target_type_id, source_type_id=source_type_id
    )
    source = next((item for item in variants if item.id == source_variant_id), None)
    if source is None:
        raise TournamentConstructorNotFoundError
    await state.set_state(TournamentConstructorStates.editing_draft)
    await state.update_data(
        **{
            _DRAFT: canonical_variant_data(source.spec),
            _TYPE_ID: target_type_id,
            _TYPE_NAME: target.tournament_type.name,
            _SOURCE_TYPE_ID: source_type_id,
            _SOURCE_ID: source_variant_id,
            _SOURCE_CODE: source.code,
            _INITIAL_COPY: True,
            _TYPE_PAGE: page,
        }
    )
    await callback.answer()
    await _edit(
        callback,
        fmt.draft(target.tournament_type.name, source.code, source.spec),
        kb.draft_keyboard(),
    )


async def _show_draft(callback, state):
    data, spec = await _draft(state)
    await callback.answer()
    await _edit(
        callback,
        fmt.draft(str(data[_TYPE_NAME]), str(data[_SOURCE_CODE]), spec),
        kb.draft_keyboard(),
    )


async def _show_economy(callback, state):
    _, spec = await _draft(state)
    rebuys = _operations(spec, EconomyOperationKind.REBUY)
    await callback.answer()
    await _edit(
        callback,
        fmt.economy(spec),
        kb.economy_keyboard(len(rebuys), bool(_operations(spec, EconomyOperationKind.ADDON))),
    )


async def _show_parameters(callback, state):
    _, spec = await _draft(state)
    await callback.answer()
    await _edit(
        callback,
        fmt.parameters(spec),
        kb.parameters_keyboard(
            len(spec.prize_rules),
            spec.knockout_enabled,
            spec.big_knockout_enabled,
            spec.supports_bonus_points,
        ),
    )


async def _show_rewards(callback, state):
    _, spec = await _draft(state)
    places = tuple(rule.place for rule in spec.reward_rules)
    await callback.answer()
    await _edit(callback, fmt.rewards(spec), kb.rewards_keyboard(places, len(spec.prize_rules)))


async def _request_value(callback, state, field, index, add=False):
    await _draft(state)
    prompts = {
        "entry": "Введите стоимость и фишки через пробел:",
        "rebuy": "Введите стоимость и фишки ребая через пробел:",
        "addon": "Введите стоимость и фишки аддона через пробел:",
        "ko": "Введите очки KO:",
        "bko": "Введите очки BKO:",
        "common_multiplier": "Введите множитель турнирных очков:",
        "prize_coefficient": "Введите коэффициент призового места:",
        "prize_multiplier": "Введите множитель призового места:",
        "reward": "Введите количество фишек и срок действия в днях через пробел:",
    }
    if field not in prompts:
        await callback.answer("Некорректное действие.", show_alert=True)
        return
    await state.update_data(**{_PENDING: {"field": field, "index": index, "add": add}})
    await state.set_state(TournamentConstructorStates.entering_value)
    await callback.answer()
    await _edit(callback, prompts[field], kb.input_cancel_keyboard())
    await _store_callback_prompt(callback, state)


async def _delete_item(callback, state, field, index):
    _, spec = await _draft(state)
    if field == "rebuy":
        if index not in {item.position for item in _operations(spec, EconomyOperationKind.REBUY)}:
            raise TournamentConstructorNotFoundError
        items = [
            item
            for item in spec.operations
            if not (item.operation.kind is EconomyOperationKind.REBUY and item.position == index)
        ]
        rebuys = [item for item in items if item.operation.kind is EconomyOperationKind.REBUY]
        others = [item for item in items if item.operation.kind is not EconomyOperationKind.REBUY]
        spec = replace(
            spec,
            operations=tuple(
                others + [replace(item, position=i) for i, item in enumerate(rebuys, 1)]
            ),
        )
    elif field == "addon":
        if not _operations(spec, EconomyOperationKind.ADDON):
            raise TournamentConstructorNotFoundError
        spec = replace(
            spec,
            operations=tuple(
                item
                for item in spec.operations
                if item.operation.kind is not EconomyOperationKind.ADDON
            ),
        )
    elif field == "prize" and index == len(spec.prize_rules) and index > 1:
        spec = replace(
            spec,
            prize_rules=spec.prize_rules[:-1],
            reward_rules=tuple(rule for rule in spec.reward_rules if rule.place != index),
        )
    elif field == "reward":
        if index not in {rule.place for rule in spec.reward_rules}:
            raise TournamentConstructorNotFoundError
        spec = replace(
            spec, reward_rules=tuple(rule for rule in spec.reward_rules if rule.place != index)
        )
    else:
        await callback.answer("Некорректное действие.", show_alert=True)
        return
    validate_tournament_variant(spec)
    await _store_spec(state, spec)
    if field in {"rebuy", "addon"}:
        await _show_economy(callback, state)
    elif field == "reward":
        await _show_rewards(callback, state)
    else:
        await _show_parameters(callback, state)


async def _add_prize(callback, state):
    _, spec = await _draft(state)
    place = len(spec.prize_rules) + 1
    spec = replace(
        spec,
        prize_rules=spec.prize_rules + (VariantPrizeRuleSpec(place, Decimal("0"), Decimal("1")),),
    )
    await _store_spec(state, spec)
    await _show_parameters(callback, state)


async def _toggle(callback, state, field):
    _, spec = await _draft(state)
    if field == "bonus":
        spec = replace(spec, supports_bonus_points=not spec.supports_bonus_points)
        await _store_spec(state, spec)
        await _show_parameters(callback, state)
    elif field in {"ko", "bko"}:
        enabled = spec.knockout_enabled if field == "ko" else spec.big_knockout_enabled
        if enabled:
            spec = replace(
                spec,
                **(
                    {"knockout_enabled": False, "knockout_points": None}
                    if field == "ko"
                    else {"big_knockout_enabled": False, "big_knockout_points": None}
                ),
            )
            await _store_spec(state, spec)
            await _show_parameters(callback, state)
        else:
            await _request_value(callback, state, field, 0)
    else:
        raise TournamentConstructorNotFoundError


async def _save(callback, state, actor_id):
    data, spec = await _draft(state)
    try:
        if data.get(_INITIAL_COPY):
            result = await tournament_constructor_service.create_initial_variant_from_copy(
                actor_id,
                tournament_type_id=int(data[_TYPE_ID]),
                source_variant_id=int(data[_SOURCE_ID]),
                spec=spec,
            )
        else:
            result = await tournament_constructor_service.create_variant_from_copy(
                actor_id,
                tournament_type_id=int(data[_TYPE_ID]),
                source_variant_id=int(data[_SOURCE_ID]),
                spec=spec,
            )
    except TournamentConstructorUnchangedVariantError:
        await callback.answer("Измените хотя бы один параметр.", show_alert=True)
        return
    except TournamentConstructorDuplicateVariantError:
        await callback.answer("Вариант с такими параметрами уже существует.", show_alert=True)
        return
    type_id = int(data[_TYPE_ID])
    page = int(data.get(_TYPE_PAGE, 0))
    await state.clear()
    await callback.answer(f"Создан вариант {result.code}.", show_alert=True)
    await _show_type(callback, actor_id, type_id, page=page)


async def _draft(state):
    data = await state.get_data()
    if _DRAFT not in data:
        raise TournamentConstructorNotFoundError
    return data, _spec_from_data(data[_DRAFT])


async def _store_spec(state, spec):
    await state.update_data(**{_DRAFT: canonical_variant_data(spec)})


def _apply_value(spec, field, index, raw, add):
    if field in {"entry", "rebuy", "addon"}:
        fee, chips = (int(value) for value in raw.replace("₽", "").split())
        kind = EconomyOperationKind(field if field != "rebuy" else "rebuy")
        operations = list(spec.operations)
        if field == "rebuy" and add:
            index = len(_operations(spec, kind)) + 1
        operations = [
            item
            for item in operations
            if not (item.operation.kind is kind and item.position == (index or 1))
        ]
        operations.append(VariantOperationSpec(EconomyOperationSpec(kind, fee, chips), index or 1))
        return replace(spec, operations=tuple(operations))
    if field in {"ko", "bko"}:
        value = Decimal(raw.replace(",", "."))
        return replace(
            spec,
            **(
                {"knockout_enabled": True, "knockout_points": value}
                if field == "ko"
                else {"big_knockout_enabled": True, "big_knockout_points": value}
            ),
        )
    if field == "common_multiplier":
        return replace(spec, common_prize_multiplier=Decimal(raw.replace(",", ".")))
    if field in {"prize_coefficient", "prize_multiplier"}:
        if index not in {rule.place for rule in spec.prize_rules}:
            raise ValueError
        value = Decimal(raw.replace(",", "."))
        rules = [
            replace(
                rule,
                **(
                    {"coefficient": value}
                    if field == "prize_coefficient"
                    else {"multiplier": value}
                ),
            )
            if rule.place == index
            else rule
            for rule in spec.prize_rules
        ]
        return replace(spec, prize_rules=tuple(rules))
    if field == "reward":
        chips, days = (int(value) for value in raw.split())
        rules = [rule for rule in spec.reward_rules if rule.place != index]
        rules.append(VariantRewardRuleSpec(index, chips, days))
        return replace(spec, reward_rules=tuple(sorted(rules, key=lambda rule: rule.place)))
    raise ValueError


def _spec_from_data(data) -> TournamentVariantSpec:
    economy = data["economy"]
    operations = []
    for kind in EconomyOperationKind:
        values = (
            economy["rebuys"]
            if kind is EconomyOperationKind.REBUY
            else ([economy[kind.value]] if economy[kind.value] else [])
        )
        for position, value in enumerate(values, 1):
            operations.append(
                VariantOperationSpec(
                    EconomyOperationSpec(kind, int(value["fee_rub"]), int(value["chips"])),
                    int(value.get("position", position)),
                )
            )
    knockouts = data["knockouts"]
    return TournamentVariantSpec(
        operations=tuple(operations),
        prize_rules=tuple(
            VariantPrizeRuleSpec(
                int(row["place"]), Decimal(row["coefficient"]), Decimal(row["multiplier"])
            )
            for row in data["prize_points"]["places"]
        ),
        reward_rules=tuple(
            VariantRewardRuleSpec(
                int(row["place"]), int(row["chips_amount"]), int(row["validity_days"])
            )
            for row in data.get("rewards", [])
        ),
        knockout_enabled=bool(knockouts["regular"]["enabled"]),
        knockout_points=Decimal(knockouts["regular"]["points"])
        if knockouts["regular"]["points"] is not None
        else None,
        big_knockout_enabled=bool(knockouts["big"]["enabled"]),
        big_knockout_points=Decimal(knockouts["big"]["points"])
        if knockouts["big"]["points"] is not None
        else None,
        supports_bonus_points=bool(data["bonus_points_enabled"]),
        common_prize_multiplier=Decimal(data["prize_points"]["common_multiplier"]),
    )


def _operations(spec, kind):
    return sorted(
        (item for item in spec.operations if item.operation.kind is kind),
        key=lambda item: item.position,
    )


async def _edit(callback, text, markup):
    if callback.message is not None:
        await edit_message_if_changed(
            callback.message,
            text=text,
            reply_markup=markup,
            parse_mode="HTML",
        )


async def _store_callback_prompt(callback: CallbackQuery, state: FSMContext) -> None:
    if callback.message is None:
        return
    await state.update_data(
        **{
            _PROMPT_CHAT_ID: callback.message.chat.id,
            _PROMPT_MESSAGE_ID: callback.message.message_id,
        }
    )


async def _store_message_prompt(message: Message, state: FSMContext) -> None:
    await state.update_data(
        **{
            _PROMPT_CHAT_ID: message.chat.id,
            _PROMPT_MESSAGE_ID: message.message_id,
        }
    )


def _is_current_prompt(callback: CallbackQuery, data: dict) -> bool:
    return bool(
        callback.message is not None
        and callback.message.message_id == int(data.get(_PROMPT_MESSAGE_ID, 0))
        and callback.message.chat.id == int(data.get(_PROMPT_CHAT_ID, 0))
    )


async def _clear_prompt_from_message(message: Message, data: dict) -> None:
    await _clear_prompt_markup(message, data)


async def _clear_prompt_markup(message, data: dict) -> None:
    chat_id = int(data.get(_PROMPT_CHAT_ID, 0))
    message_id = int(data.get(_PROMPT_MESSAGE_ID, 0))
    if chat_id <= 0 or message_id <= 0:
        return
    try:
        await edit_message_reply_markup_by_id_if_changed(
            message.bot,
            chat_id=chat_id,
            message_id=message_id,
            reply_markup=None,
        )
    except TelegramAPIError:
        logger.info("Failed to clear tournament constructor prompt markup", exc_info=True)
