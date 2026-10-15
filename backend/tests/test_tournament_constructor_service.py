import asyncio
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.bot.telegram.handlers.superadmin.tournament_constructor import _apply_value
from app.bot.telegram.keyboards.superadmin import tournament_constructor as constructor_kb
from app.common.clock import FixedClock
from app.db.base import Base
from app.db.models import (
    ConstructorTournamentType,
    EconomyOperation,
    ScoringConfig,
    Season,
    Tournament,
    TournamentVariant,
    User,
    VariantOperation,
    VariantPrizeRule,
    VariantRewardRule,
)
from app.db.models.enums import UserRole, UserStatus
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
from app.services.access_policy import AdminAccessDeniedError
from app.services.tournament_constructor_service import (
    ConstructorTypeDetailView,
    TournamentConstructorDuplicateTypeError,
    TournamentConstructorDuplicateVariantError,
    TournamentConstructorNotFoundError,
    TournamentConstructorService,
    TournamentConstructorUnchangedVariantError,
)
from app.services.tournament_planning_service import TournamentPlanningService
from app.services.tournament_service import build_tournament_schedule_details


def _spec(*, entry_fee: int = 600) -> TournamentVariantSpec:
    return TournamentVariantSpec(
        operations=(
            VariantOperationSpec(
                EconomyOperationSpec(EconomyOperationKind.ENTRY, entry_fee, 20_000), 1
            ),
            VariantOperationSpec(EconomyOperationSpec(EconomyOperationKind.REBUY, 800, 30_000), 1),
            VariantOperationSpec(EconomyOperationSpec(EconomyOperationKind.REBUY, 900, 40_000), 2),
            VariantOperationSpec(
                EconomyOperationSpec(EconomyOperationKind.ADDON, 1_000, 100_000), 1
            ),
        ),
        prize_rules=(
            VariantPrizeRuleSpec(1, Decimal("0.6"), Decimal("2")),
            VariantPrizeRuleSpec(2, Decimal("0.4"), Decimal("1.5")),
        ),
        reward_rules=(VariantRewardRuleSpec(1, 40_000, 7),),
        knockout_enabled=True,
        knockout_points=Decimal("30"),
        big_knockout_enabled=True,
        big_knockout_points=Decimal("60"),
        supports_bonus_points=True,
        common_prize_multiplier=Decimal("1.5"),
    )


@pytest.fixture
async def constructor_data(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'constructor-service.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add_all(
            [
                ScoringConfig(id=1),
                Season(
                    id=1,
                    name="Season",
                    scoring_config_id=1,
                    starts_at=date(2026, 1, 1),
                ),
                User(
                    id=1,
                    telegram_id=101,
                    display_name="Superadmin",
                    display_name_normalized="superadmin",
                    role=UserRole.SUPERADMIN,
                    status=UserStatus.ACTIVE,
                ),
                User(
                    id=2,
                    telegram_id=102,
                    display_name="Player",
                    display_name_normalized="player",
                    role=UserRole.PLAYER,
                    status=UserStatus.ACTIVE,
                ),
            ]
        )
        repository = TournamentVariantRepository(session)
        tournament_type = await repository.create_type(
            TournamentTypeSpec("Bounty", "Description", "B")
        )
        source = await repository.create_variant(
            tournament_type_id=tournament_type.id,
            variant_number=1,
            spec=_spec(),
            fingerprint=tournament_variant_fingerprint(_spec()),
        )
        await session.commit()
        type_id, source_id = tournament_type.id, source.id
    yield TournamentConstructorService(factory), factory, type_id, source_id
    await engine.dispose()


async def test_copy_creates_complete_immutable_variant(constructor_data) -> None:
    service, factory, type_id, source_id = constructor_data
    changed = replace(_spec(), common_prize_multiplier=Decimal("2"))

    created = await service.create_variant_from_copy(
        1,
        tournament_type_id=type_id,
        source_variant_id=source_id,
        spec=changed,
    )

    assert created.code == "B2"
    assert created.spec == changed
    async with factory() as session:
        repository = TournamentVariantRepository(session)
        assert await repository.get_spec(source_id) == _spec()
        assert await repository.get_spec(created.id) == changed
        assert await session.scalar(select(func.count(TournamentVariant.id))) == 2
        assert await session.scalar(select(func.count(VariantOperation.id))) == 8
        assert await session.scalar(select(func.count(VariantPrizeRule.id))) == 4
        assert await session.scalar(select(func.count(VariantRewardRule.id))) == 2
        assert await session.scalar(select(func.count(EconomyOperation.id))) == 4


async def test_copy_rejects_unchanged_duplicate_and_wrong_type(constructor_data) -> None:
    service, _, type_id, source_id = constructor_data
    with pytest.raises(TournamentConstructorUnchangedVariantError):
        await service.create_variant_from_copy(
            1,
            tournament_type_id=type_id,
            source_variant_id=source_id,
            spec=_spec(),
        )
    changed = replace(_spec(), supports_bonus_points=False)
    await service.create_variant_from_copy(
        1, tournament_type_id=type_id, source_variant_id=source_id, spec=changed
    )
    with pytest.raises(TournamentConstructorDuplicateVariantError):
        await service.create_variant_from_copy(
            1,
            tournament_type_id=type_id,
            source_variant_id=source_id,
            spec=changed,
        )


async def test_empty_type_can_copy_exact_external_variant_as_first(constructor_data) -> None:
    service, factory, source_type_id, source_id = constructor_data
    target = await service.create_type(1, name="New", description=None, calendar_prefix="N")

    sources = await service.list_copy_source_type_page(1, target_type_id=target.id, page=0)
    variants = await service.list_copy_source_variants(
        1, target_type_id=target.id, source_type_id=source_type_id
    )
    created = await service.create_initial_variant_from_copy(
        1,
        tournament_type_id=target.id,
        source_variant_id=source_id,
        spec=_spec(),
    )

    assert [item.id for item in sources.items] == [source_type_id]
    assert [item.id for item in variants] == [source_id]
    assert created.code == "N1"
    assert created.spec == _spec()
    async with factory() as session:
        source_spec = await TournamentVariantRepository(session).get_spec(source_id)
        created_spec = await TournamentVariantRepository(session).get_spec(created.id)
    assert source_spec == created_spec == _spec()
    assert created.id != source_id
    planning = TournamentPlanningService(
        factory,
        clock=FixedClock(datetime(2026, 8, 1, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    assert created.id in {
        option.variant_id for option in await planning.list_calendar_tournament_type_options(1)
    }
    tournament = await planning.create_calendar_tournament(
        1,
        tournament_date=date(2026, 8, 12),
        variant_id=created.id,
    )
    assert tournament.variant_id == created.id
    assert tournament.tournament_type_id is None
    async with factory() as session:
        persisted = await session.get(Tournament, tournament.id)
        assert persisted is not None
        assert persisted.variant_id == created.id
        assert persisted.tournament_type_id is None
        assert persisted.season_id == 1
        assert persisted.scoring_config_id == 1
        details = await build_tournament_schedule_details(session, persisted)
    assert details.economy is not None
    assert (details.economy.entry_fee, details.economy.entry_stack) == (600, 20_000)
    assert details.rules is not None
    assert details.rules.points_multiplier == Decimal("1.5")


async def test_empty_type_can_save_edited_external_snapshot(constructor_data) -> None:
    service, factory, _, source_id = constructor_data
    target = await service.create_type(1, name="Edited", description=None, calendar_prefix="E")
    source_spec = _spec()
    changed = _apply_value(source_spec, "reward", 1, "50000 14", False)

    created = await service.create_initial_variant_from_copy(
        1,
        tournament_type_id=target.id,
        source_variant_id=source_id,
        spec=changed,
    )

    assert created.code == "E1"
    assert created.spec.reward_rules == (VariantRewardRuleSpec(1, 50_000, 14),)
    assert created.spec.operations == source_spec.operations
    assert created.spec.prize_rules == source_spec.prize_rules
    async with factory() as session:
        repository = TournamentVariantRepository(session)
        assert await repository.get_spec(source_id) == source_spec
        assert await repository.get_spec(created.id) == changed


async def test_initial_copy_rejects_nonempty_target_and_repeat(constructor_data) -> None:
    service, factory, source_type_id, source_id = constructor_data
    target = await service.create_type(1, name="New", description=None, calendar_prefix="N")
    await service.create_initial_variant_from_copy(
        1, tournament_type_id=target.id, source_variant_id=source_id, spec=_spec()
    )
    with pytest.raises(TournamentConstructorNotFoundError):
        await service.create_initial_variant_from_copy(
            1, tournament_type_id=target.id, source_variant_id=source_id, spec=_spec()
        )
    with pytest.raises(TournamentConstructorNotFoundError):
        await service.create_initial_variant_from_copy(
            1,
            tournament_type_id=source_type_id,
            source_variant_id=source_id,
            spec=replace(_spec(), supports_bonus_points=False),
        )
    async with factory() as session:
        count = await session.scalar(
            select(func.count(TournamentVariant.id)).where(
                TournamentVariant.tournament_type_id == target.id
            )
        )
    assert count == 1


async def test_initial_copy_rejects_archived_and_legacy_sources(constructor_data) -> None:
    service, factory, source_type_id, source_id = constructor_data
    target = await service.create_type(1, name="Target", description=None, calendar_prefix="T")
    async with factory() as session:
        source = await session.get(TournamentVariant, source_id)
        assert source is not None
        source.is_archived = True
        await session.commit()

    assert not (
        await service.list_copy_source_variants(
            1, target_type_id=target.id, source_type_id=source_type_id
        )
    )
    with pytest.raises(TournamentConstructorNotFoundError):
        await service.create_initial_variant_from_copy(
            1, tournament_type_id=target.id, source_variant_id=source_id, spec=_spec()
        )

    async with factory() as session:
        source = await session.get(TournamentVariant, source_id)
        assert source is not None
        source.is_archived = False
        repository = TournamentVariantRepository(session)
        legacy_type = await repository.create_type(TournamentTypeSpec("Legacy", None, "L"))
        legacy_spec = TournamentVariantSpec(is_legacy_unknown=True)
        legacy = await repository.create_variant(
            tournament_type_id=legacy_type.id,
            variant_number=1,
            spec=legacy_spec,
            fingerprint=tournament_variant_fingerprint(legacy_spec),
        )
        await session.commit()
    with pytest.raises(TournamentConstructorNotFoundError):
        await service.create_initial_variant_from_copy(
            1, tournament_type_id=target.id, source_variant_id=legacy.id, spec=_spec()
        )

    async with factory() as session:
        source = await session.get(TournamentVariant, source_id)
        source_type = await session.get(ConstructorTournamentType, source_type_id)
        assert source is not None and source_type is not None
        source.is_legacy_unknown = False
        source_type.is_archived = True
        await session.commit()
    with pytest.raises(TournamentConstructorNotFoundError):
        await service.create_initial_variant_from_copy(
            1, tournament_type_id=target.id, source_variant_id=source_id, spec=_spec()
        )


async def test_concurrent_initial_copy_creates_only_one_variant(constructor_data) -> None:
    service, factory, _, source_id = constructor_data
    target = await service.create_type(1, name="New", description=None, calendar_prefix="N")

    results = await asyncio.gather(
        *(
            service.create_initial_variant_from_copy(
                1, tournament_type_id=target.id, source_variant_id=source_id, spec=_spec()
            )
            for _ in range(2)
        ),
        return_exceptions=True,
    )

    assert sum(not isinstance(result, Exception) for result in results) == 1
    async with factory() as session:
        count = await session.scalar(
            select(func.count(TournamentVariant.id)).where(
                TournamentVariant.tournament_type_id == target.id
            )
        )
    assert count == 1


async def test_type_pages_are_sorted_clamped_and_bounded(constructor_data) -> None:
    service, _, _, _ = constructor_data
    for index in range(8):
        await service.create_type(
            1, name=f"Type {index}", description=None, calendar_prefix=f"T{index}"
        )

    first = await service.list_type_page(1, page=0)
    second = await service.list_type_page(1, page=1)
    clamped = await service.list_type_page(1, page=99)

    assert len(first.items) == 8
    assert len(second.items) == 1
    assert second == clamped
    assert [item.name for item in first.items + second.items] == [
        "Bounty",
        *(f"Type {index}" for index in range(8)),
    ]


async def test_copy_source_type_pages_use_same_page_size(constructor_data) -> None:
    service, factory, _, _ = constructor_data
    target = await service.create_type(1, name="Target", description=None, calendar_prefix="T")
    async with factory() as session:
        repository = TournamentVariantRepository(session)
        for index in range(8):
            tournament_type = await repository.create_type(
                TournamentTypeSpec(f"Source {index}", None, f"S{index}")
            )
            await repository.create_variant(
                tournament_type_id=tournament_type.id,
                variant_number=1,
                spec=replace(_spec(), common_prize_multiplier=Decimal(index + 2)),
                fingerprint=tournament_variant_fingerprint(
                    replace(_spec(), common_prize_multiplier=Decimal(index + 2))
                ),
            )
        await session.commit()

    first = await service.list_copy_source_type_page(1, target_type_id=target.id, page=0)
    second = await service.list_copy_source_type_page(1, target_type_id=target.id, page=1)

    assert first.total_pages == second.total_pages == 2
    assert len(first.items) == 8
    assert len(second.items) == 1


@pytest.mark.parametrize("type_count", [0, 1, 8, 9, 16, 17])
async def test_type_pagination_boundaries(tmp_path, type_count: int) -> None:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / f'constructor-pages-{type_count}.db'}"
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with factory() as session:
            session.add(
                User(
                    id=1,
                    telegram_id=101,
                    display_name="Superadmin",
                    display_name_normalized="superadmin",
                    role=UserRole.SUPERADMIN,
                    status=UserStatus.ACTIVE,
                )
            )
            repository = TournamentVariantRepository(session)
            for index in reversed(range(type_count)):
                await repository.create_type(
                    TournamentTypeSpec(f"Family {index:02d}", None, f"F{index}")
                )
            await session.commit()

        service = TournamentConstructorService(factory)
        expected_pages = max(1, (type_count + 7) // 8)
        pages = [await service.list_type_page(1, page=page) for page in range(expected_pages)]
        flattened = [item for page in pages for item in page.items]

        assert all(page.total_pages == expected_pages for page in pages)
        assert [item.name for item in flattened] == [
            f"Family {index:02d}" for index in range(type_count)
        ]
        assert len({item.id for item in flattened}) == type_count
        assert (await service.list_type_page(1, page=-5)).page == 0
        assert (await service.list_type_page(1, page=999)).page == expected_pages - 1

        for page in pages:
            labels = [
                button.text
                for row in constructor_kb.type_list_keyboard(page).inline_keyboard
                for button in row
            ]
            assert ("◀️" in labels) is (page.page > 0)
            assert ("▶️" in labels) is (page.page + 1 < expected_pages)
            assert f"Страница {page.page + 1}/{expected_pages}" in labels

        if flattened:
            detail = ConstructorTypeDetailView(pages[-1].items[-1], ())
            back = constructor_kb.type_detail_keyboard(
                detail, page=expected_pages - 1
            ).inline_keyboard[-1][0]
            callback = constructor_kb.ConstructorCallback.unpack(back.callback_data)
            assert callback.action is constructor_kb.ConstructorAction.TYPE_PAGE
            assert callback.page == expected_pages - 1
    finally:
        await engine.dispose()


async def test_type_validation_uniqueness_and_authorization(constructor_data) -> None:
    service, factory, _, _ = constructor_data
    created = await service.create_type(1, name="Classic", description=None, calendar_prefix="c")
    assert created.calendar_prefix == "C"
    with pytest.raises(TournamentConstructorDuplicateTypeError):
        await service.create_type(1, name="classic", description="x", calendar_prefix="X")
    with pytest.raises(TournamentConstructorDuplicateTypeError):
        await service.create_type(1, name="Other", description=None, calendar_prefix="c")
    with pytest.raises(AdminAccessDeniedError):
        await service.create_type(2, name="Denied", description=None, calendar_prefix="D")
    async with factory() as session:
        assert await session.scalar(select(func.count(ConstructorTournamentType.id))) == 2


async def test_constructor_views_include_types_and_full_variant_snapshot(constructor_data) -> None:
    service, _, type_id, _ = constructor_data
    types = await service.list_types(1)
    detail = await service.get_type_detail(1, type_id)
    assert [item.name for item in types] == ["Bounty"]
    assert detail.variants[0].code == "B1"
    assert detail.variants[0].spec.reward_rules == (VariantRewardRuleSpec(1, 40_000, 7),)


async def test_type_update_preserves_immutable_variant_identity(constructor_data) -> None:
    service, factory, type_id, source_id = constructor_data
    before = await service.get_type_detail(1, type_id)

    updated = await service.update_type(
        1,
        type_id,
        name="Bounty New",
        description="Updated",
        calendar_prefix="BN",
    )

    after = await service.get_type_detail(1, type_id)
    assert updated.calendar_prefix == "BN"
    assert after.variants[0].id == source_id
    assert after.variants[0].number == before.variants[0].number
    assert after.variants[0].spec == before.variants[0].spec
    async with factory() as session:
        variant = await session.get(TournamentVariant, source_id)
        assert variant is not None
        assert variant.fingerprint == tournament_variant_fingerprint(_spec())


async def test_constructor_only_variant_drives_calendar_and_keeps_immutable_rules(
    constructor_data,
) -> None:
    constructor_service, factory, type_id, source_id = constructor_data
    planning_service = TournamentPlanningService(
        factory,
        clock=FixedClock(datetime(2026, 8, 1, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )

    options = await planning_service.list_calendar_tournament_type_options(1)
    assert [(item.variant_id, item.code) for item in options] == [(source_id, "B1")]

    created = await planning_service.create_calendar_tournament(
        1,
        tournament_date=date(2026, 8, 12),
        variant_id=source_id,
    )
    assert created.variant_id == source_id
    assert created.tournament_type_id is None

    async with factory() as session:
        tournament = await session.get(Tournament, created.id)
        assert tournament is not None
        assert tournament.variant_id == source_id
        assert tournament.tournament_type_id is None
        details = await build_tournament_schedule_details(session, tournament)
    assert details.economy is not None
    assert (details.economy.entry_fee, details.economy.entry_stack) == (600, 20_000)
    assert [(item.fee, item.stack) for item in details.economy.rebuys] == [
        (800, 30_000),
        (900, 40_000),
    ]

    await constructor_service.update_type(
        1,
        type_id,
        name="Bounty Renamed",
        description="Updated",
        calendar_prefix="BR",
    )
    detail = await planning_service.get_calendar_tournament_detail(1, created.id)
    assert detail.tournament.tournament_type_name == "Bounty Renamed"
    assert detail.tournament.tournament_type_code == "BR1"
    assert detail.economy == details.economy

    await planning_service.set_tournament_format_creatable(
        1,
        variant_id=source_id,
        is_creatable=False,
    )
    assert await planning_service.list_calendar_tournament_type_options(1) == []
    archived_detail = await planning_service.get_calendar_tournament_detail(1, created.id)
    assert archived_detail.economy == details.economy
    (ScoringConfig,)
    (Season,)
    (Tournament,)
