from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from html import escape
from typing import Protocol

from app.domain.tournament_constructor import EconomyOperationKind, TournamentVariantSpec


class _TypeView(Protocol):
    name: str
    description: str | None
    calendar_prefix: str


class _VariantView(Protocol):
    code: str
    spec: TournamentVariantSpec


class _TypeDetailView(Protocol):
    tournament_type: _TypeView
    variants: tuple[_VariantView, ...]


def type_list() -> str:
    return "⚙️ <b>Конструктор турниров</b>\n\nВыберите тип турнира:"


def source_type_list(*, has_items: bool) -> str:
    if not has_items:
        return "Нет доступных вариантов для копирования."
    return "📋 <b>Выберите тип исходного варианта:</b>"


def source_variant_list(type_name: str) -> str:
    return f"📋 <b>{escape(type_name)}</b>\n\nВыберите исходный вариант:"


def type_detail(view: _TypeDetailView) -> str:
    item = view.tournament_type
    variants = view.variants
    heading = (
        f"{escape(item.name.upper())} · {escape(item.calendar_prefix)} · "
        f"{len(variants)} {_variant_word(len(variants))}"
    )
    lines = [f"<b>{heading}</b>"]
    if item.description:
        lines.extend(("", escape(item.description)))
    if not variants or not any(not variant.spec.is_legacy_unknown for variant in variants):
        lines.extend(
            (
                "",
                "У этого типа пока нет вариантов. Первый вариант можно создать "
                "только на основе существующего.",
            )
        )
        return "\n".join(lines)
    lines.extend(("", "💵 <b>Вход</b>", *_group_operation(variants, EconomyOperationKind.ENTRY)))
    lines.extend(("", "🔄 <b>Ребаи</b>", *_group_rebuys(variants)))
    lines.extend(("", "➕ <b>Аддон</b>", *_group_operation(variants, EconomyOperationKind.ADDON)))
    lines.extend(("", "⚙️ <b>Параметры (не видны игрокам)</b>"))
    lines.extend(
        (
            "",
            "🥊 <b>Нокауты</b>",
            *_group_value(variants, lambda spec: _knockout_text(spec, complete=True)),
        )
    )
    lines.extend(
        (
            "",
            "🎁 <b>Бонусные очки</b>",
            *_group_value(
                variants, lambda spec: "включены" if spec.supports_bonus_points else "выключены"
            ),
        )
    )
    lines.extend(
        (
            "",
            "✖️ <b>Множитель турнирных очков</b>",
            *_group_value(variants, lambda spec: f"×{_decimal(spec.common_prize_multiplier)}"),
        )
    )
    lines.extend(
        ("", "🏅 <b>Множители призовых мест</b>", *_group_value(variants, _prize_multipliers))
    )
    lines.extend(("", "🏆 <b>Призовые места</b>", *_group_value(variants, _prize_rules)))
    lines.extend(("", "🎁 <b>Награды</b>", *_group_value(variants, _reward_rules)))
    return "\n".join(lines)


def draft(type_name: str, source_code: str, spec: TournamentVariantSpec) -> str:
    lines = [
        f"📋 <b>Новый вариант {escape(type_name.upper())}</b>",
        f"На основе {escape(source_code)} · не сохранён",
        "",
        "💵 <b>Вход</b>",
        _operation_text(_operation(spec, EconomyOperationKind.ENTRY)),
    ]
    rebuys = _operations(spec, EconomyOperationKind.REBUY)
    if rebuys:
        lines.extend(("", "🔄 <b>Ребаи</b>"))
        lines.extend(f"{index}️⃣ {_operation_text(item)}" for index, item in enumerate(rebuys, 1))
    addon = _operation(spec, EconomyOperationKind.ADDON)
    if addon:
        lines.extend(("", "➕ <b>Аддон</b>", _operation_text(addon)))
    lines.extend(("", "⚙️ <b>Параметры (не видны игрокам)</b>"))
    if spec.knockout_enabled or spec.big_knockout_enabled:
        lines.extend(("", "🥊 <b>Нокауты</b>", _knockout_text(spec)))
    if spec.supports_bonus_points:
        lines.extend(("", "🎁 <b>Бонусные очки</b>", "включены"))
    if spec.common_prize_multiplier != 1:
        lines.extend(
            ("", "✖️ <b>Множитель турнирных очков</b>", f"×{_decimal(spec.common_prize_multiplier)}")
        )
    non_default = [rule for rule in spec.prize_rules if rule.multiplier != 1]
    if non_default:
        lines.extend(
            (
                "",
                "🏅 <b>Множители призовых мест</b>",
                " · ".join(f"{rule.place}️⃣ ×{_decimal(rule.multiplier)}" for rule in non_default),
            )
        )
    lines.extend(("", "🏆 <b>Призовые места</b>", _prize_rules(spec)))
    if spec.reward_rules:
        lines.extend(("", "🎁 <b>Награды</b>", _reward_rules(spec)))
    return "\n".join(lines)


def economy(spec: TournamentVariantSpec) -> str:
    lines = [
        "💵 <b>Экономика</b>",
        "",
        f"Вход: {_operation_text(_operation(spec, EconomyOperationKind.ENTRY))}",
    ]
    rebuys = _operations(spec, EconomyOperationKind.REBUY)
    lines.append(
        "Ребаи: "
        + (
            "; ".join(f"{index}. {_operation_text(item)}" for index, item in enumerate(rebuys, 1))
            or "нет"
        )
    )
    lines.append("Аддон: " + _operation_text(_operation(spec, EconomyOperationKind.ADDON)))
    return "\n".join(lines)


def parameters(spec: TournamentVariantSpec) -> str:
    return "\n".join(
        (
            "⚙️ <b>Параметры (не видны игрокам)</b>",
            "",
            f"KO: {_points(spec.knockout_enabled, spec.knockout_points)}",
            f"BKO: {_points(spec.big_knockout_enabled, spec.big_knockout_points)}",
            f"Бонусные очки: {'включены' if spec.supports_bonus_points else 'выключены'}",
            f"Множитель турнирных очков: ×{_decimal(spec.common_prize_multiplier)}",
            f"Множители мест: {_prize_multipliers(spec)}",
            f"Призовые места: {_prize_rules(spec)}",
        )
    )


def rewards(spec: TournamentVariantSpec) -> str:
    return "🎁 <b>Награды</b>\n\n" + _reward_rules(spec)


def _group_operation(variants, kind: EconomyOperationKind) -> list[str]:
    return _group_value(variants, lambda spec: _operation_text(_operation(spec, kind)))


def _group_rebuys(variants) -> list[str]:
    return _group_value(
        variants,
        lambda spec: (
            "; ".join(
                f"{i}. {_operation_text(item)}"
                for i, item in enumerate(_operations(spec, EconomyOperationKind.REBUY), 1)
            )
            or "нет"
        ),
    )


def _group_value(variants, value_getter) -> list[str]:
    groups: dict[str, list[str]] = defaultdict(list)
    for item in variants:
        groups[value_getter(item.spec)].append(item.code)
    return [f"{' · '.join(codes)} → {value}" for value, codes in groups.items()]


def _operations(spec, kind):
    return [
        item.operation
        for item in sorted(spec.operations, key=lambda row: row.position)
        if item.operation.kind is kind
    ]


def _operation(spec, kind):
    return next(iter(_operations(spec, kind)), None)


def _operation_text(operation) -> str:
    return (
        "нет"
        if operation is None
        else f"{operation.fee_rub:,} ₽ — {operation.chips:,} фишек".replace(",", " ")
    )


def _knockout_text(spec, *, complete: bool = False):
    values = []
    if spec.knockout_enabled:
        values.append(f"KO {_decimal(spec.knockout_points)}")
    elif complete:
        values.append("KO выключены")
    if spec.big_knockout_enabled:
        values.append(f"BKO {_decimal(spec.big_knockout_points)}")
    elif complete:
        values.append("BKO выключены")
    return " · ".join(values) or "выключены"


def _points(enabled, value):
    return _decimal(value) if enabled else "выключены"


def _prize_multipliers(spec):
    values = [
        f"{rule.place}️⃣ ×{_decimal(rule.multiplier)}"
        for rule in spec.prize_rules
        if rule.multiplier != 1
    ]
    return " · ".join(values) or "нет"


def _prize_rules(spec):
    return " · ".join(f"{rule.place}️⃣ {_decimal(rule.coefficient)}" for rule in spec.prize_rules)


def _reward_rules(spec):
    return (
        " · ".join(
            f"{rule.place}️⃣ {rule.chips_amount:,} фишек · {rule.validity_days} дней".replace(
                ",", " "
            )
            for rule in spec.reward_rules
        )
        or "нет"
    )


def _decimal(value: Decimal | None) -> str:
    if value is None:
        return "0"
    return format(value.normalize(), "f").replace(".", ",")


def _variant_word(count: int) -> str:
    return "вариант" if count == 1 else "варианта" if 2 <= count <= 4 else "вариантов"
