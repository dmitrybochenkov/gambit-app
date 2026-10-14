from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.models import ConstructorTournamentType, TournamentVariant
from app.domain.tournament_constructor import (
    EconomyOperationKind,
    EconomyOperationSpec,
    TournamentTypeSpec,
    TournamentVariantSpec,
    TournamentVariantValidationError,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    VariantRewardRuleSpec,
    canonical_variant_json,
    tournament_variant_fingerprint,
    validate_tournament_variant,
)


def _operation(
    kind: EconomyOperationKind,
    fee_rub: int,
    chips: int,
    position: int = 1,
) -> VariantOperationSpec:
    return VariantOperationSpec(
        operation=EconomyOperationSpec(kind=kind, fee_rub=fee_rub, chips=chips),
        position=position,
    )


def _variant(**changes: object) -> TournamentVariantSpec:
    base = TournamentVariantSpec(
        operations=(
            _operation(EconomyOperationKind.ENTRY, 800, 30_000),
            _operation(EconomyOperationKind.REBUY, 1_000, 50_000, 1),
            _operation(EconomyOperationKind.REBUY, 1_000, 70_000, 2),
            _operation(EconomyOperationKind.ADDON, 1_000, 150_000),
        ),
        prize_rules=(
            VariantPrizeRuleSpec(1, Decimal("0.45")),
            VariantPrizeRuleSpec(2, Decimal("0.30")),
            VariantPrizeRuleSpec(3, Decimal("0.20")),
            VariantPrizeRuleSpec(4, Decimal("0.15")),
            VariantPrizeRuleSpec(5, Decimal("0.10")),
        ),
        reward_rules=(
            VariantRewardRuleSpec(1, 40_000, 7),
            VariantRewardRuleSpec(2, 30_000, 7),
            VariantRewardRuleSpec(3, 20_000, 7),
        ),
        knockout_enabled=True,
        knockout_points=Decimal("15"),
        big_knockout_enabled=True,
        big_knockout_points=Decimal("60"),
        common_prize_multiplier=Decimal("1"),
    )
    return replace(base, **changes)


def test_decimal_representations_have_the_same_canonical_json_and_fingerprint() -> None:
    first = _variant(common_prize_multiplier=Decimal("1"))
    second = _variant(common_prize_multiplier=Decimal("1.00"))
    second = replace(
        second,
        prize_rules=tuple(
            replace(rule, multiplier=Decimal("1.000")) for rule in second.prize_rules
        ),
    )

    assert canonical_variant_json(first) == canonical_variant_json(second)
    assert tournament_variant_fingerprint(first) == tournament_variant_fingerprint(second)


def test_rebuy_order_changes_fingerprint_but_repeated_operation_is_valid() -> None:
    repeated = _variant(
        operations=(
            _operation(EconomyOperationKind.ENTRY, 800, 30_000),
            _operation(EconomyOperationKind.REBUY, 1_000, 50_000, 1),
            _operation(EconomyOperationKind.REBUY, 1_000, 50_000, 2),
        )
    )
    reversed_values = replace(
        _variant(),
        operations=(
            _operation(EconomyOperationKind.ENTRY, 800, 30_000),
            _operation(EconomyOperationKind.REBUY, 1_000, 70_000, 1),
            _operation(EconomyOperationKind.REBUY, 1_000, 50_000, 2),
            _operation(EconomyOperationKind.ADDON, 1_000, 150_000),
        ),
    )

    validate_tournament_variant(repeated)
    assert tournament_variant_fingerprint(_variant()) != tournament_variant_fingerprint(
        reversed_values
    )


def test_ko_bko_and_prize_values_change_fingerprint() -> None:
    base = _variant()
    changed_ko = replace(base, knockout_points=Decimal("20"))
    changed_bko = replace(base, big_knockout_points=Decimal("80"))
    changed_prize = replace(
        base,
        prize_rules=(replace(base.prize_rules[0], coefficient=Decimal("0.50")),)
        + base.prize_rules[1:],
    )

    fingerprints = {
        tournament_variant_fingerprint(item)
        for item in (base, changed_ko, changed_bko, changed_prize)
    }
    assert len(fingerprints) == 4


def test_reward_rules_are_validated_and_change_fingerprint_deterministically() -> None:
    base = _variant()
    reversed_rules = replace(base, reward_rules=tuple(reversed(base.reward_rules)))
    changed_place = replace(
        base,
        reward_rules=(VariantRewardRuleSpec(4, 40_000, 7),) + base.reward_rules[1:],
    )
    changed_chips = replace(
        base,
        reward_rules=(replace(base.reward_rules[0], chips_amount=50_000),) + base.reward_rules[1:],
    )
    changed_validity = replace(
        base,
        reward_rules=(replace(base.reward_rules[0], validity_days=14),) + base.reward_rules[1:],
    )

    assert tournament_variant_fingerprint(base) == tournament_variant_fingerprint(reversed_rules)
    assert (
        len(
            {
                tournament_variant_fingerprint(item)
                for item in (base, changed_place, changed_chips, changed_validity)
            }
        )
        == 4
    )

    for invalid in (
        replace(base, reward_rules=(VariantRewardRuleSpec(6, 10_000, 7),)),
        replace(
            base,
            reward_rules=(
                VariantRewardRuleSpec(1, 10_000, 7),
                VariantRewardRuleSpec(1, 20_000, 7),
            ),
        ),
        replace(base, reward_rules=(VariantRewardRuleSpec(1, 0, 7),)),
        replace(base, reward_rules=(VariantRewardRuleSpec(1, 10_000, 0),)),
    ):
        with pytest.raises(TournamentVariantValidationError):
            validate_tournament_variant(invalid)


def test_empty_reward_rules_are_valid_and_part_of_variant_identity() -> None:
    configured = _variant()
    without_rewards = replace(configured, reward_rules=())

    validate_tournament_variant(without_rewards)
    assert tournament_variant_fingerprint(configured) != tournament_variant_fingerprint(
        without_rewards
    )


def test_inactive_ko_values_and_archiving_do_not_change_fingerprint() -> None:
    base = _variant(
        knockout_enabled=False,
        knockout_points=None,
        big_knockout_enabled=False,
        big_knockout_points=None,
    )
    inactive_values = replace(
        base,
        knockout_points=Decimal("15"),
        big_knockout_points=Decimal("100"),
        is_archived=True,
    )

    assert tournament_variant_fingerprint(base) == tournament_variant_fingerprint(inactive_values)


def test_type_presentation_is_outside_variant_fingerprint() -> None:
    first_type = TournamentTypeSpec("Classic", "First", "C")
    second_type = TournamentTypeSpec("Классика", "Second", "K", is_archived=True)

    assert first_type != second_type
    assert tournament_variant_fingerprint(_variant()) == tournament_variant_fingerprint(
        replace(_variant(), is_archived=True)
    )


def test_120_percent_prize_coefficients_and_free_entry_are_valid() -> None:
    free_entry = replace(
        _variant(),
        operations=(
            _operation(EconomyOperationKind.ENTRY, 0, 15_000),
            _operation(EconomyOperationKind.REBUY, 800, 30_000),
        ),
    )

    validate_tournament_variant(free_entry)
    assert sum(rule.coefficient for rule in free_entry.prize_rules) == Decimal("1.20")


def test_missing_prize_place_and_duplicate_entry_are_rejected() -> None:
    missing_place = replace(
        _variant(),
        prize_rules=(_variant().prize_rules[0], _variant().prize_rules[2]),
    )
    duplicate_entry = replace(
        _variant(),
        operations=_variant().operations + (_operation(EconomyOperationKind.ENTRY, 1_000, 40_000),),
    )

    with pytest.raises(TournamentVariantValidationError, match="Prize places"):
        validate_tournament_variant(missing_place)
    with pytest.raises(TournamentVariantValidationError, match="exactly one entry"):
        validate_tournament_variant(duplicate_entry)


def test_legacy_unknown_does_not_require_fabricated_rules() -> None:
    legacy = TournamentVariantSpec(is_legacy_unknown=True)

    validate_tournament_variant(legacy)
    assert canonical_variant_json(legacy) == '{"legacy_unknown":true}'


def test_schema_scopes_variant_fingerprint_to_type() -> None:
    engine = create_engine("sqlite://")
    event.listen(
        engine,
        "connect",
        lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"),
    )
    Base.metadata.create_all(engine)
    fingerprint = tournament_variant_fingerprint(_variant())

    with Session(engine) as session:
        first_type = ConstructorTournamentType(name="First", calendar_prefix="F")
        second_type = ConstructorTournamentType(name="Second", calendar_prefix="S")
        session.add_all([first_type, second_type])
        session.flush()
        session.add_all(
            [
                TournamentVariant(
                    tournament_type_id=first_type.id,
                    variant_number=1,
                    fingerprint=fingerprint,
                    knockout_enabled=True,
                    knockout_points=Decimal("15"),
                    big_knockout_enabled=True,
                    big_knockout_points=Decimal("60"),
                ),
                TournamentVariant(
                    tournament_type_id=second_type.id,
                    variant_number=1,
                    fingerprint=fingerprint,
                    knockout_enabled=True,
                    knockout_points=Decimal("15"),
                    big_knockout_enabled=True,
                    big_knockout_points=Decimal("60"),
                ),
            ]
        )
        session.commit()

        session.add(
            TournamentVariant(
                tournament_type_id=first_type.id,
                variant_number=2,
                fingerprint=fingerprint,
                knockout_enabled=True,
                knockout_points=Decimal("15"),
                big_knockout_enabled=True,
                big_knockout_points=Decimal("60"),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()

    engine.dispose()


def test_schema_registers_constructor_tables_and_constraints() -> None:
    expected_tables = {
        "constructor_tournament_types",
        "tournament_variants",
        "economy_operations",
        "variant_operations",
        "variant_prize_rules",
    }

    assert expected_tables <= set(Base.metadata.tables)
    assert any(
        constraint.name == "uq_tournament_variants_type_fingerprint"
        for constraint in TournamentVariant.__table__.constraints
    )
