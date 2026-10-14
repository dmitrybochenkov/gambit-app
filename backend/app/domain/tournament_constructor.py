from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any


class EconomyOperationKind(StrEnum):
    ENTRY = "entry"
    REBUY = "rebuy"
    ADDON = "addon"


class TournamentVariantValidationError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TournamentTypeSpec:
    name: str
    description: str | None
    calendar_prefix: str
    is_archived: bool = False


@dataclass(frozen=True, slots=True)
class EconomyOperationSpec:
    kind: EconomyOperationKind
    fee_rub: int
    chips: int


@dataclass(frozen=True, slots=True)
class VariantOperationSpec:
    operation: EconomyOperationSpec
    position: int


@dataclass(frozen=True, slots=True)
class VariantPrizeRuleSpec:
    place: int
    coefficient: Decimal
    multiplier: Decimal = Decimal("1")


@dataclass(frozen=True, slots=True)
class VariantRewardRuleSpec:
    place: int
    chips_amount: int
    validity_days: int


@dataclass(frozen=True, slots=True)
class TournamentVariantSpec:
    operations: tuple[VariantOperationSpec, ...] = ()
    prize_rules: tuple[VariantPrizeRuleSpec, ...] = ()
    reward_rules: tuple[VariantRewardRuleSpec, ...] = ()
    knockout_enabled: bool = False
    knockout_points: Decimal | None = None
    big_knockout_enabled: bool = False
    big_knockout_points: Decimal | None = None
    supports_bonus_points: bool = False
    common_prize_multiplier: Decimal = Decimal("1")
    is_archived: bool = False
    is_legacy_unknown: bool = False


def validate_tournament_type(spec: TournamentTypeSpec) -> None:
    if not spec.name.strip():
        raise TournamentVariantValidationError("Tournament type name is required.")
    if not spec.calendar_prefix.strip():
        raise TournamentVariantValidationError("Calendar prefix is required.")


def validate_tournament_variant(spec: TournamentVariantSpec) -> None:
    if spec.is_legacy_unknown:
        if spec.operations or spec.prize_rules or spec.reward_rules:
            raise TournamentVariantValidationError(
                "Legacy unknown variant cannot contain reconstructed economy or prize rules."
            )
        return

    if spec.common_prize_multiplier < 0:
        raise TournamentVariantValidationError("Common prize multiplier cannot be negative.")

    operations_by_kind: dict[EconomyOperationKind, list[VariantOperationSpec]] = {
        kind: [] for kind in EconomyOperationKind
    }
    for item in spec.operations:
        _validate_operation(item)
        operations_by_kind[item.operation.kind].append(item)

    entries = operations_by_kind[EconomyOperationKind.ENTRY]
    addons = operations_by_kind[EconomyOperationKind.ADDON]
    if len(entries) != 1:
        raise TournamentVariantValidationError("Variant must contain exactly one entry.")
    if len(addons) > 1:
        raise TournamentVariantValidationError("Variant cannot contain more than one addon.")

    for singleton in (*entries, *addons):
        if singleton.position != 1:
            raise TournamentVariantValidationError("Entry and addon position must be 1.")

    rebuys = operations_by_kind[EconomyOperationKind.REBUY]
    rebuy_positions = sorted(item.position for item in rebuys)
    if rebuy_positions != list(range(1, len(rebuys) + 1)):
        raise TournamentVariantValidationError(
            "Rebuy positions must be unique and contiguous from 1."
        )

    if not spec.prize_rules:
        raise TournamentVariantValidationError("Variant must contain prize rules.")
    places = sorted(rule.place for rule in spec.prize_rules)
    if places != list(range(1, len(spec.prize_rules) + 1)):
        raise TournamentVariantValidationError("Prize places must be unique and contiguous from 1.")
    for rule in spec.prize_rules:
        if rule.coefficient < 0:
            raise TournamentVariantValidationError("Prize coefficient cannot be negative.")
        if rule.multiplier < 0:
            raise TournamentVariantValidationError("Prize multiplier cannot be negative.")

    prize_places = set(places)
    reward_places: set[int] = set()
    for rule in spec.reward_rules:
        if rule.place not in prize_places:
            raise TournamentVariantValidationError(
                "Reward place must be one of the variant prize places."
            )
        if rule.place in reward_places:
            raise TournamentVariantValidationError("Reward places must be unique.")
        if rule.chips_amount <= 0:
            raise TournamentVariantValidationError("Reward chips amount must be positive.")
        if rule.validity_days <= 0:
            raise TournamentVariantValidationError("Reward validity days must be positive.")
        reward_places.add(rule.place)

    _validate_optional_points(
        enabled=spec.knockout_enabled,
        value=spec.knockout_points,
        label="KO",
    )
    _validate_optional_points(
        enabled=spec.big_knockout_enabled,
        value=spec.big_knockout_points,
        label="BKO",
    )


def canonical_variant_data(spec: TournamentVariantSpec) -> dict[str, Any]:
    validate_tournament_variant(spec)
    if spec.is_legacy_unknown:
        return {"legacy_unknown": True}

    operations = sorted(
        spec.operations,
        key=lambda item: (_operation_kind_order(item.operation.kind), item.position),
    )
    prize_rules = sorted(spec.prize_rules, key=lambda rule: rule.place)
    reward_rules = sorted(spec.reward_rules, key=lambda rule: rule.place)
    return {
        "bonus_points_enabled": spec.supports_bonus_points,
        "economy": {
            "addon": _canonical_single_operation(operations, EconomyOperationKind.ADDON),
            "entry": _canonical_single_operation(operations, EconomyOperationKind.ENTRY),
            "rebuys": [
                {
                    "chips": item.operation.chips,
                    "fee_rub": item.operation.fee_rub,
                    "position": item.position,
                }
                for item in operations
                if item.operation.kind is EconomyOperationKind.REBUY
            ],
        },
        "knockouts": {
            "big": {
                "enabled": spec.big_knockout_enabled,
                "points": (
                    _canonical_decimal(spec.big_knockout_points)
                    if spec.big_knockout_enabled
                    else None
                ),
            },
            "regular": {
                "enabled": spec.knockout_enabled,
                "points": (
                    _canonical_decimal(spec.knockout_points) if spec.knockout_enabled else None
                ),
            },
        },
        "prize_points": {
            "common_multiplier": _canonical_decimal(spec.common_prize_multiplier),
            "places": [
                {
                    "coefficient": _canonical_decimal(rule.coefficient),
                    "multiplier": _canonical_decimal(rule.multiplier),
                    "place": rule.place,
                }
                for rule in prize_rules
            ],
        },
        "rewards": [
            {
                "chips_amount": rule.chips_amount,
                "place": rule.place,
                "validity_days": rule.validity_days,
            }
            for rule in reward_rules
        ],
    }


def canonical_variant_json(spec: TournamentVariantSpec) -> str:
    return json.dumps(
        canonical_variant_data(spec),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def tournament_variant_fingerprint(spec: TournamentVariantSpec) -> str:
    canonical_json = canonical_variant_json(spec)
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()


def _validate_operation(item: VariantOperationSpec) -> None:
    if item.position <= 0:
        raise TournamentVariantValidationError("Operation position must be positive.")
    if item.operation.fee_rub < 0:
        raise TournamentVariantValidationError("Operation fee cannot be negative.")
    if item.operation.chips <= 0:
        raise TournamentVariantValidationError("Operation chips must be positive.")


def _validate_optional_points(*, enabled: bool, value: Decimal | None, label: str) -> None:
    if value is not None and value < 0:
        raise TournamentVariantValidationError(f"{label} points cannot be negative.")
    if enabled and value is None:
        raise TournamentVariantValidationError(f"Enabled {label} requires points.")


def _canonical_decimal(value: Decimal | None) -> str | None:
    if value is None:
        return None
    normalized = value.normalize()
    if normalized == 0:
        normalized = Decimal("0")
    return format(normalized, "f")


def _canonical_single_operation(
    operations: list[VariantOperationSpec],
    kind: EconomyOperationKind,
) -> dict[str, int] | None:
    item = next((item for item in operations if item.operation.kind is kind), None)
    if item is None:
        return None
    return {
        "chips": item.operation.chips,
        "fee_rub": item.operation.fee_rub,
    }


def _operation_kind_order(kind: EconomyOperationKind) -> int:
    return {
        EconomyOperationKind.ENTRY: 0,
        EconomyOperationKind.REBUY: 1,
        EconomyOperationKind.ADDON: 2,
    }[kind]
