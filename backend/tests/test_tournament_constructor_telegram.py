from decimal import Decimal

from app.bot.telegram.formatters import tournament_constructor as fmt
from app.bot.telegram.handlers.superadmin.tournament_constructor import (
    _apply_value,
    _spec_from_data,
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


def test_type_without_variants_has_no_copy_buttons() -> None:
    view = ConstructorTypeDetailView(ConstructorTypeView(1, "New", None, "N", False), ())
    text = fmt.type_detail(view)
    labels = [
        button.text for row in kb.type_detail_keyboard(view).inline_keyboard for button in row
    ]
    assert "Первый вариант можно создать только на основе существующего" in text
    assert not any(label.startswith("📋") for label in labels)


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
