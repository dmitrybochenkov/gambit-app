from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage

from app.bot.telegram.formatters import tournament_constructor as fmt
from app.bot.telegram.handlers.superadmin import tournament_constructor as handler
from app.bot.telegram.handlers.superadmin.tournament_constructor import (
    _PROMPT_CHAT_ID,
    _PROMPT_MESSAGE_ID,
    _TYPE_FORM,
    _apply_value,
    _spec_from_data,
    enter_type_description,
    enter_type_name,
    enter_type_prefix,
    handle_constructor_callback,
)
from app.bot.telegram.keyboards.superadmin import tournament_constructor as kb
from app.bot.telegram.keyboards.superadmin.tournaments import tournament_hub_keyboard
from app.domain.tournament_constructor import (
    EconomyOperationKind,
    EconomyOperationSpec,
    TournamentVariantSpec,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    VariantRewardRuleSpec,
    canonical_variant_data,
)
from app.services.tournament_constructor_service import (
    ConstructorTypeDetailView,
    ConstructorTypePageView,
    ConstructorTypeView,
    ConstructorVariantView,
)


def _spec(entry: int = 600) -> TournamentVariantSpec:
    return TournamentVariantSpec(
        operations=(
            VariantOperationSpec(
                EconomyOperationSpec(EconomyOperationKind.ENTRY, entry, 20_000), 1
            ),
            VariantOperationSpec(EconomyOperationSpec(EconomyOperationKind.REBUY, 800, 30_000), 1),
        ),
        prize_rules=(VariantPrizeRuleSpec(1, Decimal("0.6")),),
        reward_rules=(VariantRewardRuleSpec(1, 40_000, 7),),
        knockout_enabled=True,
        knockout_points=Decimal("30"),
    )


def test_type_comparison_groups_equal_values_and_shows_disabled_values() -> None:
    tournament_type = ConstructorTypeView(1, "Bounty", "Description", "B", False)
    view = ConstructorTypeDetailView(
        tournament_type,
        (
            ConstructorVariantView(1, 1, "B1", _spec()),
            ConstructorVariantView(2, 2, "B2", _spec()),
            ConstructorVariantView(3, 3, "B3", _spec(800)),
        ),
    )
    text = fmt.type_detail(view)
    assert "B1 · B2 → 600 ₽ — 20 000 фишек" in text
    assert "B3 → 800 ₽ — 20 000 фишек" in text
    assert "BKO выключены" in text
    assert "🎁 <b>Награды</b>" in text


def test_draft_hides_disabled_optional_values_and_has_one_button_per_row() -> None:
    spec = _spec()
    text = fmt.draft("Bounty", "B1", spec)
    keyboard = kb.draft_keyboard()
    assert "BKO" not in text
    assert "Аддон" not in text
    assert "На основе B1 · не сохранён" in text
    assert all(len(row) == 1 for row in keyboard.inline_keyboard)
    assert [row[0].text for row in keyboard.inline_keyboard] == [
        "💵 Экономика",
        "⚙️ Параметры",
        "🎁 Награды",
        "✅ Сохранить вариант",
        "◀️ Назад",
    ]


def test_type_without_variants_offers_external_copy() -> None:
    view = ConstructorTypeDetailView(ConstructorTypeView(1, "New", None, "N", False), ())
    text = fmt.type_detail(view)
    labels = [
        button.text for row in kb.type_detail_keyboard(view).inline_keyboard for button in row
    ]
    assert "Первый вариант можно создать только на основе существующего" in text
    assert "📋 Копировать другой вариант" in labels


def test_type_list_pagination_has_conditional_navigation() -> None:
    items = tuple(ConstructorTypeView(i, f"Type {i}", None, f"T{i}", False) for i in range(8))
    first = kb.type_list_keyboard(ConstructorTypePageView(items, 0, 3))
    middle = kb.type_list_keyboard(ConstructorTypePageView(items, 1, 3))
    last = kb.type_list_keyboard(ConstructorTypePageView(items, 2, 3))

    assert "◀️" not in [button.text for row in first.inline_keyboard for button in row]
    assert "▶️" not in [button.text for row in last.inline_keyboard for button in row]
    assert {"◀️", "▶️", "Страница 2/3"} <= {
        button.text for row in middle.inline_keyboard for button in row
    }


def test_constructor_callbacks_fit_telegram_limit() -> None:
    callback = kb.ConstructorCallback(
        action=kb.ConstructorAction.SOURCE_VARIANT,
        tournament_type_id=999_999,
        source_type_id=999_999,
        variant_id=999_999,
        return_page=999,
    ).pack()
    assert len(callback.encode()) <= 64


def test_fsm_snapshot_round_trip_preserves_complete_variant() -> None:
    original = _spec()
    restored = _spec_from_data(canonical_variant_data(original))
    assert restored == original


def test_draft_edits_change_only_requested_value() -> None:
    original = _spec()
    changed = _apply_value(original, "reward", 1, "50000 14", False)
    assert changed.reward_rules == (VariantRewardRuleSpec(1, 50_000, 14),)
    assert changed.operations == original.operations
    assert changed.prize_rules == original.prize_rules


def test_tournament_hub_exposes_constructor_entry() -> None:
    labels = [button.text for row in tournament_hub_keyboard(2).inline_keyboard for button in row]
    assert "⚙️ Конструктор" in labels


async def test_type_name_transition_clears_old_keyboard_and_tracks_new_prompt() -> None:
    bot = SimpleNamespace(edit_message_reply_markup=AsyncMock())
    prompt = SimpleNamespace(chat=SimpleNamespace(id=10), message_id=101)
    message = SimpleNamespace(
        text="New type",
        chat=SimpleNamespace(id=10),
        bot=bot,
        answer=AsyncMock(return_value=prompt),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(
            return_value={
                _TYPE_FORM: {},
                _PROMPT_CHAT_ID: 10,
                _PROMPT_MESSAGE_ID: 100,
            }
        ),
        update_data=AsyncMock(),
        set_state=AsyncMock(),
    )

    await enter_type_name(message, state)

    bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=10, message_id=100, reply_markup=None
    )
    assert state.update_data.await_args_list[-1].kwargs == {
        _PROMPT_CHAT_ID: 10,
        _PROMPT_MESSAGE_ID: 101,
    }


async def test_type_description_transition_clears_old_keyboard() -> None:
    bot = SimpleNamespace(edit_message_reply_markup=AsyncMock())
    prompt = SimpleNamespace(chat=SimpleNamespace(id=10), message_id=102)
    message = SimpleNamespace(
        text="-",
        chat=SimpleNamespace(id=10),
        bot=bot,
        answer=AsyncMock(return_value=prompt),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(
            return_value={
                _TYPE_FORM: {"name": "New"},
                _PROMPT_CHAT_ID: 10,
                _PROMPT_MESSAGE_ID: 101,
            }
        ),
        update_data=AsyncMock(),
        set_state=AsyncMock(),
    )

    await enter_type_description(message, state)

    bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=10, message_id=101, reply_markup=None
    )
    assert state.update_data.await_args_list[-1].kwargs == {
        _PROMPT_CHAT_ID: 10,
        _PROMPT_MESSAGE_ID: 102,
    }


async def test_stale_cancel_does_not_mutate_current_fsm_but_current_cancel_works(
    monkeypatch,
) -> None:
    show_list = AsyncMock()
    monkeypatch.setattr(handler, "resolve_admin_actor_user_id", AsyncMock(return_value=1))
    monkeypatch.setattr(handler, "_show_type_list", show_list)
    data = {
        _TYPE_FORM: {"name": "New"},
        _PROMPT_CHAT_ID: 10,
        _PROMPT_MESSAGE_ID: 101,
        handler._TYPE_PAGE: 2,
    }
    state = SimpleNamespace(
        get_data=AsyncMock(return_value=data),
        clear=AsyncMock(),
    )

    stale = SimpleNamespace(
        from_user=SimpleNamespace(id=77),
        message=SimpleNamespace(chat=SimpleNamespace(id=10), message_id=100),
        answer=AsyncMock(),
    )
    callback_data = kb.ConstructorCallback(action=kb.ConstructorAction.CANCEL_INPUT)
    await handle_constructor_callback(stale, callback_data, state)

    assert state.get_data.await_count == 1
    state.clear.assert_not_awaited()
    show_list.assert_not_awaited()
    stale.answer.assert_awaited_once_with("Эта кнопка уже неактуальна.", show_alert=True)
    assert data[_TYPE_FORM] == {"name": "New"}

    bot = SimpleNamespace(edit_message_reply_markup=AsyncMock())
    current = SimpleNamespace(
        from_user=SimpleNamespace(id=77),
        message=SimpleNamespace(
            chat=SimpleNamespace(id=10),
            message_id=101,
            bot=bot,
        ),
        answer=AsyncMock(),
    )
    await handle_constructor_callback(current, callback_data, state)

    bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=10, message_id=101, reply_markup=None
    )
    state.clear.assert_awaited_once()
    show_list.assert_awaited_once_with(current, page=2)


async def test_type_prefix_success_clears_last_keyboard_and_opens_type(
    monkeypatch,
) -> None:
    bot = SimpleNamespace(edit_message_reply_markup=AsyncMock())
    message = SimpleNamespace(
        text="N",
        from_user=SimpleNamespace(id=77),
        chat=SimpleNamespace(id=10),
        bot=bot,
        answer=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(
            return_value={
                _TYPE_FORM: {"name": "New", "description": None},
                _PROMPT_CHAT_ID: 10,
                _PROMPT_MESSAGE_ID: 102,
            }
        ),
        clear=AsyncMock(),
    )
    created = ConstructorTypeView(2, "New", None, "N", False)
    detail = ConstructorTypeDetailView(created, ())
    service = SimpleNamespace(
        create_type=AsyncMock(return_value=created),
        get_type_detail=AsyncMock(return_value=detail),
    )
    monkeypatch.setattr(handler, "resolve_admin_actor_user_id", AsyncMock(return_value=1))
    monkeypatch.setattr(handler, "tournament_constructor_service", service)

    await enter_type_prefix(message, state)

    bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=10, message_id=102, reply_markup=None
    )
    state.clear.assert_awaited_once()
    assert "✅ Тип New сохранён" in message.answer.await_args.args[0]


async def test_prompt_cleanup_api_failure_does_not_lose_accepted_input(monkeypatch) -> None:
    cleanup = AsyncMock(
        side_effect=TelegramBadRequest(
            method=SendMessage(chat_id=10, text="x"), message="message is unavailable"
        )
    )
    monkeypatch.setattr(handler, "edit_message_reply_markup_by_id_if_changed", cleanup)
    prompt = SimpleNamespace(chat=SimpleNamespace(id=10), message_id=101)
    message = SimpleNamespace(
        text="New type",
        chat=SimpleNamespace(id=10),
        bot=SimpleNamespace(),
        answer=AsyncMock(return_value=prompt),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(
            return_value={
                _TYPE_FORM: {},
                _PROMPT_CHAT_ID: 10,
                _PROMPT_MESSAGE_ID: 100,
            }
        ),
        update_data=AsyncMock(),
        set_state=AsyncMock(),
    )

    await enter_type_name(message, state)

    assert state.update_data.await_args_list[0].kwargs[_TYPE_FORM]["name"] == "New type"
    state.set_state.assert_awaited_once()
    message.answer.assert_awaited_once()
