from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from conftest import build_player
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.common.clock import FixedClock
from app.db.base import Base
from app.db.models import (
    PlayerReward,
    ScoringConfig,
    Season,
    Tournament,
    TournamentPhoto,
    TournamentRegistration,
    TournamentResult,
)
from app.db.models.enums import TournamentStatus, UserGender, UserRole
from app.db.repositories.tournament_variant_repository import TournamentVariantRepository
from app.domain.tournament_constructor import (
    EconomyOperationKind,
    EconomyOperationSpec,
    TournamentTypeSpec,
    TournamentVariantSpec,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    VariantRewardRuleSpec,
    tournament_variant_fingerprint,
)
from app.services.dto.check_in import CheckInGenderDecision
from app.services.result_fields import ResultField
from app.services.result_rules import validate_game_results
from app.services.result_service import ResultService, ResultValidationError
from app.services.tournament_check_in_service import TournamentCheckInService
from app.services.tournament_participant_service import TournamentParticipantService
from app.services.user_statistics_service import UserStatisticsService

TOURNAMENT_DAY = date(2026, 10, 16)
CLOCK = FixedClock(datetime(2026, 10, 16, 18, tzinfo=ZoneInfo("Europe/Moscow")))


def _b1_spec() -> TournamentVariantSpec:
    return TournamentVariantSpec(
        operations=(
            VariantOperationSpec(
                EconomyOperationSpec(EconomyOperationKind.ENTRY, 600, 20_000),
                1,
            ),
        ),
        prize_rules=(
            VariantPrizeRuleSpec(1, Decimal("0.40"), Decimal("1")),
            VariantPrizeRuleSpec(2, Decimal("0.30"), Decimal("1")),
            VariantPrizeRuleSpec(3, Decimal("0.20"), Decimal("1")),
            VariantPrizeRuleSpec(4, Decimal("0.10"), Decimal("1")),
            VariantPrizeRuleSpec(5, Decimal("0.05"), Decimal("1")),
        ),
        reward_rules=(
            VariantRewardRuleSpec(1, 40_000, 7),
            VariantRewardRuleSpec(2, 30_000, 7),
            VariantRewardRuleSpec(3, 20_000, 7),
        ),
    )


@pytest.fixture
async def partial_attendance(tmp_path: Path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'partial-attendance.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async with factory() as session:
        scoring = ScoringConfig()
        session.add(scoring)
        await session.flush()
        season = Season(
            name="Season",
            scoring_config_id=scoring.id,
            starts_at=date(2026, 10, 1),
            ends_at=None,
        )
        superadmin = build_player(
            telegram_id=100,
            display_name="Superadmin",
            role=UserRole.SUPERADMIN,
            gender=UserGender.MALE,
        )
        players = [
            build_player(
                telegram_id=200 + index,
                display_name=f"Player {index}",
                gender=UserGender.MALE,
            )
            for index in range(1, 6)
        ]
        session.add_all([season, superadmin, *players])
        await session.flush()

        repository = TournamentVariantRepository(session)
        family = await repository.create_type(TournamentTypeSpec("Bounty", None, "B"))
        spec = _b1_spec()
        variant = await repository.create_variant(
            tournament_type_id=family.id,
            variant_number=1,
            spec=spec,
            fingerprint=tournament_variant_fingerprint(spec),
        )
        tournament = Tournament(
            season_id=season.id,
            scoring_config_id=scoring.id,
            variant_id=variant.id,
            tournament_type_id=None,
            date=TOURNAMENT_DAY,
            status=TournamentStatus.ACTIVE,
            registration_open=True,
        )
        session.add(tournament)
        await session.flush()
        session.add_all(
            TournamentRegistration(tournament_id=tournament.id, player_id=player.id)
            for player in players
        )
        session.add(
            TournamentPhoto(
                tournament_id=tournament.id,
                telegram_file_id="photo",
                telegram_file_unique_id="photo-unique",
                uploaded_by_user_id=superadmin.id,
                position=0,
            )
        )
        await session.commit()
        ids = {
            "actor": superadmin.id,
            "tournament": tournament.id,
            "players": tuple(player.id for player in players),
        }

    yield factory, ids
    await engine.dispose()


async def _check_in(
    factory: async_sessionmaker,
    ids: dict[str, object],
    count: int,
) -> None:
    service = TournamentCheckInService(factory, clock=CLOCK)
    for player_id in ids["players"][:count]:
        result = await service.complete_user_check_in(
            ids["actor"],
            ids["tournament"],
            player_id,
            gender_decision=CheckInGenderDecision.KEEP,
        )
        assert result.created is True


async def _set_places(
    service: ResultService,
    ids: dict[str, object],
    assignments: tuple[tuple[int, int], ...],
) -> None:
    players = ids["players"]
    for player_index, place in assignments:
        await service.update_player_result_field(
            ids["actor"],
            ids["tournament"],
            players[player_index],
            ResultField.PLACE,
            place,
        )


async def test_three_of_five_registered_players_can_close_with_three_places(
    partial_attendance,
) -> None:
    factory, ids = partial_attendance
    await _check_in(factory, ids, 3)
    service = ResultService(factory, clock=CLOCK)
    await _set_places(service, ids, ((0, 1), (1, 2), (2, 3)))

    results = await service.get_closeable_tournament_results(ids["actor"], ids["tournament"])
    readiness = await service.get_close_readiness(ids["actor"], ids["tournament"])

    assert len(results.players) == 3
    assert results.configured_prize_places == (1, 2, 3, 4, 5)
    assert results.required_places == (1, 2, 3)
    assert validate_game_results(results) == []
    assert readiness.is_ready is True

    closed = await service.close_tournament(ids["actor"], ids["tournament"], 1_000)
    points_by_place = {player.place: player.tournament_points for player in closed.players}
    assert points_by_place == {
        1: Decimal("400.00"),
        2: Decimal("300.00"),
        3: Decimal("200.00"),
    }
    issued_rewards = [
        (reward.source_place, reward.chips_amount) for reward in closed.newly_issued_rewards
    ]
    assert issued_rewards == [
        (1, 40_000),
        (2, 30_000),
        (3, 20_000),
    ]

    absent_ids = set(ids["players"][3:])
    async with factory() as session:
        stored_results = (await session.scalars(select(TournamentResult))).all()
        rewards = (await session.scalars(select(PlayerReward))).all()
        registrations = (await session.scalars(select(TournamentRegistration))).all()
    assert absent_ids.isdisjoint(result.player_id for result in stored_results)
    assert absent_ids.isdisjoint(reward.player_id for reward in rewards)
    assert len(registrations) == 5
    statistics = UserStatisticsService(factory, clock=CLOCK)
    for player_id in absent_ids:
        assert await statistics.list_player_history(player_id) == []


async def test_three_checked_in_players_with_missing_place_cannot_close(
    partial_attendance,
) -> None:
    factory, ids = partial_attendance
    await _check_in(factory, ids, 3)
    service = ResultService(factory, clock=CLOCK)
    await _set_places(service, ids, ((0, 1), (2, 3)))

    results = await service.get_closeable_tournament_results(ids["actor"], ids["tournament"])
    readiness = await service.get_close_readiness(ids["actor"], ids["tournament"])

    assert results.required_places == (1, 2, 3)
    assert validate_game_results(results) == ["Введи места: 2."]
    assert readiness.is_ready is False
    assert "Не введены призовые места." in readiness.reasons
    with pytest.raises(ResultValidationError):
        await service.close_tournament(ids["actor"], ids["tournament"], 1_000)

    async with factory() as session:
        tournament = await session.get(Tournament, ids["tournament"])
        assert tournament is not None
        assert tournament.status == TournamentStatus.ACTIVE
        assert not (await session.scalars(select(PlayerReward))).all()


async def test_erroneous_check_ins_can_be_removed_before_close(partial_attendance) -> None:
    factory, ids = partial_attendance
    await _check_in(factory, ids, 5)
    result_service = ResultService(factory, clock=CLOCK)
    await _set_places(result_service, ids, ((0, 1), (1, 2), (2, 3)))

    before = await result_service.get_closeable_tournament_results(ids["actor"], ids["tournament"])
    assert before.required_places == (1, 2, 3, 4, 5)
    assert validate_game_results(before) == ["Введи места: 4, 5."]

    participant_service = TournamentParticipantService(factory, clock=CLOCK)
    absent_ids = ids["players"][3:]
    for player_id in absent_ids:
        deleted = await participant_service.delete_player_from_open_tournament(
            ids["actor"], ids["tournament"], player_id
        )
        assert deleted.deleted_registration is True

    after = await result_service.get_closeable_tournament_results(ids["actor"], ids["tournament"])
    readiness = await result_service.get_close_readiness(ids["actor"], ids["tournament"])
    assert len(after.players) == 3
    assert after.required_places == (1, 2, 3)
    assert validate_game_results(after) == []
    assert readiness.is_ready is True

    closed = await result_service.close_tournament(ids["actor"], ids["tournament"], 1_000)
    assert len(closed.players) == 3
    async with factory() as session:
        assert set(
            await session.scalars(
                select(TournamentResult.player_id).where(
                    TournamentResult.tournament_id == ids["tournament"]
                )
            )
        ) == set(ids["players"][:3])
        assert set(
            await session.scalars(
                select(PlayerReward.player_id).where(
                    PlayerReward.source_tournament_id == ids["tournament"]
                )
            )
        ) == set(ids["players"][:3])
