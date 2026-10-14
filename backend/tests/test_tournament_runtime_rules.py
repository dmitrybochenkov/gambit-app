from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.common.clock import FixedClock
from app.db.base import Base
from app.db.models import (
    ConstructorTournamentType,
    EconomyOperation,
    PlayerReward,
    ScoringConfig,
    Season,
    Tournament,
    TournamentPhoto,
    TournamentResult,
    TournamentType,
    TournamentVariant,
    User,
    VariantOperation,
    VariantPrizeRule,
    VariantRewardRule,
)
from app.db.models.enums import (
    TournamentResultSource,
    TournamentStatus,
    UserRole,
    UserStatus,
)
from app.domain.tournament_constructor import (
    EconomyOperationKind,
    EconomyOperationSpec,
    TournamentVariantSpec,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    VariantRewardRuleSpec,
    tournament_variant_fingerprint,
)
from app.services.result_errors import ResultInvalidTournamentTypeRuleError
from app.services.result_service import ResultService
from app.services.tournament_runtime_rules import (
    RuntimePrizeRule,
    TournamentRuntimeRules,
    calculate_knockout_points_from_rules,
    calculate_tournament_points_from_rules,
    tournament_runtime_rules_resolver,
)


def test_variant_calculation_supports_independent_rules_and_more_than_five_places() -> None:
    rules = TournamentRuntimeRules(
        source="variant",
        variant_id=7,
        prize_rules=tuple(
            RuntimePrizeRule(
                place,
                Decimal("0.20"),
                Decimal("1.50") if place == 6 else Decimal("1"),
            )
            for place in range(1, 7)
        ),
        common_prize_multiplier=Decimal("2"),
        knockout_enabled=False,
        knockout_points=None,
        big_knockout_enabled=True,
        big_knockout_points=Decimal("100"),
        supports_bonus_points=True,
        economy_operations=(),
        reward_rules=(),
    )

    assert sum(rule.coefficient for rule in rules.prize_rules) == Decimal("1.20")
    assert calculate_tournament_points_from_rules(Decimal("1000"), 6, rules) == Decimal("600.00")
    assert calculate_knockout_points_from_rules(9, 2, rules) == Decimal("200.00")


@pytest.mark.asyncio
async def test_variant_bound_preview_uses_immutable_variant_not_season_scoring(
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'variant.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        scoring = ScoringConfig(place_1_coefficient=Decimal("0.01"), knockout_small_points=1)
        old_type = TournamentType(
            code="variant-test",
            name="Variant test",
            short_name="Variant test",
            calendar_code="VT",
            is_creatable=True,
        )
        constructor_type = ConstructorTournamentType(
            name="Variant test",
            calendar_prefix="VT",
        )
        actor = User(
            telegram_id=100,
            display_name="Actor",
            display_name_normalized="actor",
            role=UserRole.SUPERADMIN,
            status=UserStatus.ACTIVE,
        )
        player = User(
            telegram_id=101,
            display_name="Player",
            display_name_normalized="player",
            role=UserRole.PLAYER,
            status=UserStatus.ACTIVE,
        )
        session.add_all([scoring, old_type, constructor_type, actor, player])
        await session.flush()
        season = Season(
            name="Season",
            scoring_config_id=scoring.id,
            starts_at=date(2026, 1, 1),
        )
        variant_spec = TournamentVariantSpec(
            operations=(
                VariantOperationSpec(
                    EconomyOperationSpec(EconomyOperationKind.ENTRY, 800, 20_000),
                    1,
                ),
            ),
            prize_rules=(VariantPrizeRuleSpec(1, Decimal("0.50"), Decimal("1.50")),),
            reward_rules=(VariantRewardRuleSpec(1, 55_000, 11),),
            knockout_enabled=True,
            knockout_points=Decimal("30"),
            big_knockout_enabled=True,
            big_knockout_points=Decimal("100"),
            supports_bonus_points=True,
            common_prize_multiplier=Decimal("2"),
        )
        variant = TournamentVariant(
            tournament_type_id=constructor_type.id,
            variant_number=1,
            fingerprint=tournament_variant_fingerprint(variant_spec),
            knockout_enabled=True,
            knockout_points=Decimal("30"),
            big_knockout_enabled=True,
            big_knockout_points=Decimal("100"),
            supports_bonus_points=True,
            common_prize_multiplier=Decimal("2"),
        )
        session.add_all([season, variant])
        await session.flush()
        entry = EconomyOperation(kind=EconomyOperationKind.ENTRY, fee_rub=800, chips=20_000)
        session.add(entry)
        await session.flush()
        session.add_all(
            [
                VariantOperation(
                    variant_id=variant.id,
                    economy_operation_id=entry.id,
                    operation_kind=EconomyOperationKind.ENTRY,
                    position=1,
                ),
                VariantPrizeRule(
                    variant_id=variant.id,
                    place=1,
                    coefficient=Decimal("0.50"),
                    multiplier=Decimal("1.50"),
                ),
                VariantRewardRule(
                    variant_id=variant.id,
                    place=1,
                    chips_amount=55_000,
                    validity_days=11,
                ),
            ]
        )
        tournament = Tournament(
            season_id=season.id,
            tournament_type_id=None,
            scoring_config_id=scoring.id,
            variant_id=variant.id,
            date=date(2026, 8, 1),
            status=TournamentStatus.ACTIVE,
        )
        session.add(tournament)
        await session.flush()
        session.add_all(
            [
                TournamentResult(
                    tournament_id=tournament.id,
                    player_id=player.id,
                    source=TournamentResultSource.WALK_IN_EXISTING,
                    place=1,
                    knockouts_count=2,
                    big_knockouts_count=1,
                    checked_in_at=datetime(2026, 8, 1, tzinfo=ZoneInfo("Europe/Moscow")),
                ),
                TournamentPhoto(
                    tournament_id=tournament.id,
                    telegram_file_id="photo",
                    telegram_file_unique_id="unique",
                    position=1,
                ),
            ]
        )
        await session.commit()

    service = ResultService(
        session_factory,
        clock=FixedClock(datetime(2026, 8, 2, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    preview = await service.preview_tournament_close(actor.id, tournament.id, 1000)
    assert preview.players[0].tournament_points == Decimal("1500.00")
    assert preview.players[0].knockout_points == Decimal("160.00")
    assert preview.supports_bonus_points is True
    assert preview.configured_prize_places == (1,)
    async with session_factory() as session:
        stored_tournament = await session.get(Tournament, tournament.id)
        assert stored_tournament is not None
        rules = await tournament_runtime_rules_resolver.load(session, stored_tournament)
        assert [
            (rule.place, rule.chips_amount, rule.validity_days) for rule in rules.reward_rules
        ] == [(1, 55_000, 11)]
    closed = await service.close_tournament(actor.id, tournament.id, 1000)
    assert [
        (reward.source_place, reward.chips_amount) for reward in closed.newly_issued_rewards
    ] == [(1, 55_000)]
    async with session_factory() as session:
        reward = (await session.execute(select(PlayerReward))).scalar_one()
        assert reward.valid_through == date(2026, 8, 13)
    await engine.dispose()


@pytest.mark.asyncio
async def test_legacy_unknown_variant_is_readable_but_not_recalculable(tmp_path: Path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'legacy.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        scoring = ScoringConfig()
        old_type = TournamentType(
            code="legacy_unknown",
            name="Legacy",
            short_name="Legacy",
            calendar_code="?",
            is_creatable=False,
        )
        constructor_type = ConstructorTournamentType(name="Legacy", calendar_prefix="?")
        session.add_all([scoring, old_type, constructor_type])
        await session.flush()
        season = Season(name="Season", scoring_config_id=scoring.id, starts_at=date(2020, 1, 1))
        legacy_spec = TournamentVariantSpec(is_legacy_unknown=True)
        variant = TournamentVariant(
            tournament_type_id=constructor_type.id,
            variant_number=1,
            fingerprint=tournament_variant_fingerprint(legacy_spec),
            is_legacy_unknown=True,
        )
        session.add_all([season, variant])
        await session.flush()
        tournament = Tournament(
            season_id=season.id,
            tournament_type_id=old_type.id,
            scoring_config_id=scoring.id,
            variant_id=variant.id,
            date=date(2020, 1, 1),
            status=TournamentStatus.CLOSED,
            tournament_fund=None,
        )
        session.add(tournament)
        await session.commit()

        readable = await tournament_runtime_rules_resolver.load(session, tournament)
        assert readable.is_legacy_unknown is True
        with pytest.raises(ResultInvalidTournamentTypeRuleError):
            await tournament_runtime_rules_resolver.load(
                session,
                tournament,
                require_recalculable=True,
            )
    await engine.dispose()
