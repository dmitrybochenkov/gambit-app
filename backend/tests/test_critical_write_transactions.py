import asyncio
import inspect
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.session import set_sqlite_pragmas
from app.db.transactions import acquire_sqlite_write_lock
from app.services.closed_tournament_correction_service import ClosedTournamentCorrectionService
from app.services.player_reward_service import PlayerRewardService
from app.services.result_service import ResultService
from app.services.tournament_check_in_service import TournamentCheckInService
from app.services.tournament_participant_service import TournamentParticipantService


async def test_file_sqlite_critical_transactions_are_serialized_with_production_pragmas(
    tmp_path: Path,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'concurrency.db'}")
    event.listen(engine.sync_engine, "connect", set_sqlite_pragmas)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as first, session_factory() as second:
        await acquire_sqlite_write_lock(first)
        second_acquired = asyncio.Event()

        async def acquire_second() -> None:
            await acquire_sqlite_write_lock(second)
            second_acquired.set()

        second_task = asyncio.create_task(acquire_second())
        await asyncio.sleep(0.05)
        assert not second_acquired.is_set()

        await first.commit()
        await asyncio.wait_for(second_task, timeout=1)
        assert second_acquired.is_set()
        await second.rollback()

    await engine.dispose()


@pytest.mark.parametrize(
    ("service_type", "method_name"),
    [
        (ResultService, "update_player_result_field"),
        (ResultService, "close_tournament"),
        (ClosedTournamentCorrectionService, "apply_closed_tournament_correction"),
        (TournamentCheckInService, "complete_user_check_in"),
        (TournamentParticipantService, "delete_player_from_open_tournament"),
        (PlayerRewardService, "redeem_reward"),
    ],
)
def test_critical_read_then_write_use_cases_acquire_database_write_lock_before_policy_reads(
    service_type: type,
    method_name: str,
) -> None:
    source = inspect.getsource(getattr(service_type, method_name))

    lock_position = source.index("await acquire_sqlite_write_lock(session)")
    policy_position = source.index("await access_policy.")
    assert lock_position < policy_position


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ((ResultService, "update_player_result_field"), (ResultService, "close_tournament")),
        ((ResultService, "close_tournament"), (ResultService, "close_tournament")),
        (
            (ResultService, "update_player_result_field"),
            (ResultService, "update_player_result_field"),
        ),
        (
            (ClosedTournamentCorrectionService, "apply_closed_tournament_correction"),
            (ClosedTournamentCorrectionService, "apply_closed_tournament_correction"),
        ),
        (
            (TournamentCheckInService, "complete_user_check_in"),
            (ResultService, "close_tournament"),
        ),
        (
            (TournamentParticipantService, "delete_player_from_open_tournament"),
            (ResultService, "close_tournament"),
        ),
        ((PlayerRewardService, "redeem_reward"), (PlayerRewardService, "redeem_reward")),
        (
            (PlayerRewardService, "redeem_reward"),
            (ClosedTournamentCorrectionService, "apply_closed_tournament_correction"),
        ),
    ],
)
def test_audited_critical_operation_pairs_share_database_serialization_boundary(
    left: tuple[type, str],
    right: tuple[type, str],
) -> None:
    for service_type, method_name in (left, right):
        source = inspect.getsource(getattr(service_type, method_name))
        assert "await acquire_sqlite_write_lock(session)" in source
