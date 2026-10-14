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
    TournamentResult,
    TournamentType,
    TournamentVariant,
    User,
    VariantOperation,
    VariantPrizeRule,
    VariantRewardRule,
)
from app.db.models.enums import TournamentResultSource, TournamentStatus
from app.domain.tournament_constructor import (
    EconomyOperationKind,
    EconomyOperationSpec,
    TournamentVariantSpec,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    VariantRewardRuleSpec,
    tournament_variant_fingerprint,
)
from app.services.dto.rewards import PrizeStackBonusSourceResultView
from app.services.player_reward_service import PlayerRewardService


@pytest.mark.asyncio
async def test_variants_of_one_type_issue_their_own_rewards_and_empty_means_none(
    tmp_path: Path,
) -> None:
    session_factory, engine, ids = await _reward_variant_database(tmp_path)
    service = PlayerRewardService(
        session_factory,
        clock=FixedClock(datetime(2026, 9, 2, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )

    async with session_factory() as session:
        first = await session.get(Tournament, ids["first_tournament"])
        second = await session.get(Tournament, ids["second_tournament"])
        empty = await session.get(Tournament, ids["empty_tournament"])
        assert first is not None and second is not None and empty is not None
        first_views = await service.issue_prize_stack_bonuses_for_closed_tournament(
            session, first, issued_date=date(2026, 9, 2)
        )
        second_views = await service.issue_prize_stack_bonuses_for_closed_tournament(
            session, second, issued_date=date(2026, 9, 2)
        )
        empty_views = await service.issue_prize_stack_bonuses_for_closed_tournament(
            session, empty, issued_date=date(2026, 9, 2)
        )
        await session.commit()

    assert [(item.source_place, item.chips_amount, item.valid_through) for item in first_views] == [
        (1, 50_000, date(2026, 9, 7)),
        (2, 25_000, date(2026, 9, 12)),
    ]
    assert [
        (item.source_place, item.chips_amount, item.valid_through) for item in second_views
    ] == [(1, 70_000, date(2026, 9, 16))]
    assert empty_views == ()

    async with session_factory() as session:
        first = await session.get(Tournament, ids["first_tournament"])
        assert first is not None
        repeated = await service.issue_prize_stack_bonuses_for_closed_tournament(
            session, first, issued_date=date(2026, 9, 2)
        )
        assert repeated == ()
        assert len((await session.execute(select(PlayerReward))).scalars().all()) == 3
    await engine.dispose()


@pytest.mark.asyncio
async def test_variant_reward_correction_uses_source_rules_and_preserves_used_warning(
    tmp_path: Path,
) -> None:
    session_factory, engine, ids = await _reward_variant_database(tmp_path)
    service = PlayerRewardService(
        session_factory,
        clock=FixedClock(datetime(2026, 9, 3, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    async with session_factory() as session:
        tournament = await session.get(Tournament, ids["first_tournament"])
        assert tournament is not None
        await service.issue_prize_stack_bonuses_for_closed_tournament(
            session, tournament, issued_date=date(2026, 9, 2)
        )
        await session.flush()
        used = (
            await session.execute(
                select(PlayerReward).where(
                    PlayerReward.source_tournament_id == tournament.id,
                    PlayerReward.source_place == 1,
                )
            )
        ).scalar_one()
        used.redeemed_at = datetime(2026, 9, 3, 12, tzinfo=ZoneInfo("Europe/Moscow"))
        used.redeemed_tournament_id = ids["empty_tournament"]
        used.redeemed_by_user_id = ids["first_player"]
        used.redeemed_tournament_day = date(2026, 9, 3)
        await session.commit()

    source_results = (
        PrizeStackBonusSourceResultView(ids["first_player"], "First", 101, 3),
        PrizeStackBonusSourceResultView(ids["second_player"], "Second", 102, 1),
    )
    async with session_factory() as session:
        tournament = await session.get(Tournament, ids["first_tournament"])
        assert tournament is not None
        preview = await service.preview_prize_stack_bonus_reconciliation_for_closed_tournament(
            session,
            tournament,
            source_results=source_results,
        )
        applied = await service.reconcile_prize_stack_bonuses_for_closed_tournament(
            session,
            tournament,
            source_results=source_results,
        )
        await session.commit()

    assert [(item.player_id, item.used) for item in preview.used_reward_warnings] == [
        (ids["first_player"], True)
    ]
    assert preview.reward_changes == applied.reward_changes
    async with session_factory() as session:
        rewards = list(
            (
                await session.execute(
                    select(PlayerReward)
                    .where(PlayerReward.source_tournament_id == ids["first_tournament"])
                    .order_by(PlayerReward.player_id)
                )
            ).scalars()
        )
    assert [(item.player_id, item.source_place, item.chips_amount) for item in rewards] == [
        (ids["second_player"], 1, 50_000)
    ]
    assert rewards[0].valid_through == date(2026, 9, 7)
    await engine.dispose()


async def _reward_variant_database(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'variant-rewards.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        scoring = ScoringConfig()
        legacy_type = TournamentType(
            code="variant-rewards",
            name="Variant rewards",
            short_name="Variant rewards",
            calendar_code="VR",
            is_creatable=True,
        )
        constructor_type = ConstructorTournamentType(name="Variant rewards", calendar_prefix="VR")
        players = [
            User(
                telegram_id=101 + index,
                display_name=name,
                display_name_normalized=name.casefold(),
            )
            for index, name in enumerate(("First", "Second", "Third"))
        ]
        session.add_all([scoring, legacy_type, constructor_type, *players])
        await session.flush()
        season = Season(name="Season", scoring_config_id=scoring.id, starts_at=date(2026, 1, 1))
        session.add(season)
        await session.flush()
        entry = EconomyOperation(kind=EconomyOperationKind.ENTRY, fee_rub=800, chips=20_000)
        session.add(entry)
        await session.flush()

        variants = []
        for number, reward_rules in enumerate(
            (
                (VariantRewardRuleSpec(1, 50_000, 5), VariantRewardRuleSpec(2, 25_000, 10)),
                (VariantRewardRuleSpec(1, 70_000, 14),),
                (),
            ),
            start=1,
        ):
            spec = TournamentVariantSpec(
                operations=(
                    VariantOperationSpec(
                        EconomyOperationSpec(EconomyOperationKind.ENTRY, 800, 20_000), 1
                    ),
                ),
                prize_rules=(
                    VariantPrizeRuleSpec(1, Decimal("0.5")),
                    VariantPrizeRuleSpec(2, Decimal("0.3")),
                    VariantPrizeRuleSpec(3, Decimal("0.2")),
                ),
                reward_rules=reward_rules,
            )
            variant = TournamentVariant(
                tournament_type_id=constructor_type.id,
                variant_number=number,
                fingerprint=tournament_variant_fingerprint(spec),
            )
            session.add(variant)
            await session.flush()
            session.add(
                VariantOperation(
                    variant_id=variant.id,
                    economy_operation_id=entry.id,
                    operation_kind=EconomyOperationKind.ENTRY,
                    position=1,
                )
            )
            session.add_all(
                [
                    VariantPrizeRule(
                        variant_id=variant.id,
                        place=rule.place,
                        coefficient=rule.coefficient,
                        multiplier=rule.multiplier,
                    )
                    for rule in spec.prize_rules
                ]
                + [
                    VariantRewardRule(
                        variant_id=variant.id,
                        place=rule.place,
                        chips_amount=rule.chips_amount,
                        validity_days=rule.validity_days,
                    )
                    for rule in reward_rules
                ]
            )
            variants.append(variant)

        tournaments = []
        for offset, variant in enumerate(variants):
            tournament = Tournament(
                season_id=season.id,
                tournament_type_id=None,
                scoring_config_id=scoring.id,
                variant_id=variant.id,
                date=date(2026, 9, 1 + offset),
                status=TournamentStatus.CLOSED,
                tournament_fund=1000,
            )
            session.add(tournament)
            await session.flush()
            session.add_all(
                [
                    TournamentResult(
                        tournament_id=tournament.id,
                        player_id=player.id,
                        source=TournamentResultSource.WALK_IN_EXISTING,
                        place=index,
                    )
                    for index, player in enumerate(players, start=1)
                ]
            )
            tournaments.append(tournament)
        await session.commit()
        ids = {
            "first_tournament": tournaments[0].id,
            "second_tournament": tournaments[1].id,
            "empty_tournament": tournaments[2].id,
            "first_player": players[0].id,
            "second_player": players[1].id,
        }
    return session_factory, engine, ids
