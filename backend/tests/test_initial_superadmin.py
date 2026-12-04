import asyncio
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.cli import create_initial_superadmin as bootstrap_cli
from app.db.base import Base
from app.db.factories import create_user
from app.db.models import User
from app.db.models.enums import UserRole, UserStatus
from app.services.dto.users import InitialSuperadminBootstrapResult, UserView
from app.services.initial_superadmin_service import (
    InitialSuperadminInvalidTelegramIdError,
    InitialSuperadminService,
    InitialSuperadminStateConflictError,
)
from app.services.player_search import InvalidDisplayNameError
from app.services.user_access_service import UserAccessService


async def _service(tmp_path: Path, name: str = "bootstrap.db"):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / name}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    return InitialSuperadminService(factory), factory, engine


@pytest.mark.asyncio
async def test_bootstrap_creates_active_superadmin_and_grants_access(tmp_path: Path) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        result = await service.bootstrap(telegram_id=101, display_name="Root Admin")

        assert result.created is True
        assert result.user.telegram_id == 101
        assert result.user.display_name == "Root Admin"
        assert result.user.role == UserRole.SUPERADMIN
        assert result.user.status == UserStatus.ACTIVE
        authorized = await UserAccessService(factory).require_superadmin(101)
        assert authorized.id == result.user.id
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_identical_bootstrap_is_idempotent(tmp_path: Path) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        first = await service.bootstrap(telegram_id=101, display_name="Root Admin")
        second = await service.bootstrap(telegram_id=101, display_name="Root Admin")

        assert first.created is True
        assert second.created is False
        assert second.user == first.user
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(User)) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("telegram_id", "display_name"),
    [(202, "Root Admin"), (101, "Other Admin")],
)
async def test_bootstrap_refuses_mismatched_identity(
    tmp_path: Path,
    telegram_id: int,
    display_name: str,
) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        original = await service.bootstrap(telegram_id=101, display_name="Root Admin")
        with pytest.raises(InitialSuperadminStateConflictError):
            await service.bootstrap(telegram_id=telegram_id, display_name=display_name)

        async with factory() as session:
            users = list((await session.scalars(select(User))).all())
        assert len(users) == 1
        assert users[0].id == original.user.id
        assert users[0].telegram_id == 101
        assert users[0].display_name == "Root Admin"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("existing_telegram_id", "existing_name", "role", "status"),
    [
        (101, "Root Admin", UserRole.PLAYER, UserStatus.ACTIVE),
        (999, "Other Admin", UserRole.SUPERADMIN, UserStatus.ACTIVE),
        (101, "Root Admin", UserRole.SUPERADMIN, UserStatus.BLOCKED),
    ],
)
async def test_bootstrap_refuses_any_preexisting_nonmatching_user(
    tmp_path: Path,
    existing_telegram_id: int,
    existing_name: str,
    role: UserRole,
    status: UserStatus,
) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        async with factory() as session:
            session.add(
                create_user(
                    telegram_id=existing_telegram_id,
                    display_name=existing_name,
                    role=role,
                    status=status,
                )
            )
            await session.commit()

        with pytest.raises(InitialSuperadminStateConflictError):
            await service.bootstrap(telegram_id=101, display_name="Root Admin")

        async with factory() as session:
            users = list((await session.scalars(select(User))).all())
        assert len(users) == 1
        assert users[0].telegram_id == existing_telegram_id
        assert users[0].display_name == existing_name
        assert users[0].role == role
        assert users[0].status == status
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("telegram_id", [0, -1, 2**63])
async def test_bootstrap_rejects_invalid_telegram_id(
    tmp_path: Path,
    telegram_id: int,
) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        with pytest.raises(InitialSuperadminInvalidTelegramIdError):
            await service.bootstrap(telegram_id=telegram_id, display_name="Root Admin")
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(User)) == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("display_name", ["", "   ", "x" * 256])
async def test_bootstrap_rejects_invalid_display_name(
    tmp_path: Path,
    display_name: str,
) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        with pytest.raises(InvalidDisplayNameError):
            await service.bootstrap(telegram_id=101, display_name=display_name)
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(User)) == 0
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_concurrent_bootstrap_creates_exactly_one_user(tmp_path: Path) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        first, second = await asyncio.gather(
            service.bootstrap(telegram_id=101, display_name="Root Admin"),
            service.bootstrap(telegram_id=101, display_name="Root Admin"),
        )

        assert sorted((first.created, second.created)) == [False, True]
        assert first.user.id == second.user.id
        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(User)) == 1
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_bootstrap_rolls_back_insert_failure(tmp_path: Path) -> None:
    service, factory, engine = await _service(tmp_path)
    try:
        async with engine.begin() as connection:
            await connection.execute(
                text(
                    "CREATE TRIGGER reject_initial_superadmin BEFORE INSERT ON users "
                    "BEGIN SELECT RAISE(FAIL, 'synthetic failure'); END"
                )
            )

        with pytest.raises(IntegrityError, match="synthetic failure"):
            await service.bootstrap(telegram_id=101, display_name="Root Admin")

        async with factory() as session:
            assert await session.scalar(select(func.count()).select_from(User)) == 0
    finally:
        await engine.dispose()


class _StubBootstrapService:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error

    async def bootstrap(
        self,
        *,
        telegram_id: int,
        display_name: str,
    ) -> InitialSuperadminBootstrapResult:
        if self.error is not None:
            raise self.error
        return InitialSuperadminBootstrapResult(
            user=UserView(
                id=1,
                telegram_id=telegram_id,
                display_name=display_name,
                status=UserStatus.ACTIVE,
                role=UserRole.SUPERADMIN,
            ),
            created=True,
        )


def test_cli_returns_zero_for_success(monkeypatch: pytest.MonkeyPatch, capsys) -> None:
    monkeypatch.setattr(bootstrap_cli, "initial_superadmin_service", _StubBootstrapService())

    exit_code = bootstrap_cli.main(["--telegram-id", "101", "--display-name", "Root Admin"])

    assert exit_code == 0
    assert "Initial SUPERADMIN created" in capsys.readouterr().out


def test_cli_returns_nonzero_for_controlled_refusal(
    monkeypatch: pytest.MonkeyPatch,
    capsys,
) -> None:
    monkeypatch.setattr(
        bootstrap_cli,
        "initial_superadmin_service",
        _StubBootstrapService(error=InitialSuperadminStateConflictError("database is not empty")),
    )

    exit_code = bootstrap_cli.main(["--telegram-id", "101", "--display-name", "Root Admin"])

    assert exit_code == 1
    assert "bootstrap refused" in capsys.readouterr().err


def test_cli_argument_error_uses_nonzero_exit_code() -> None:
    with pytest.raises(SystemExit) as exc_info:
        bootstrap_cli.main(["--telegram-id", "101"])

    assert exc_info.value.code == 2
