# ruff: noqa: E402

import os

os.environ.update(
    {
        "CLUB_TIMEZONE": "Europe/Moscow",
        "TOURNAMENT_DAY_START_HOUR": "11",
        "REWARD_REMINDER_RUN_HOUR": "12",
        "TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS": "86400",
    }
)

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.db.factories import create_user
from app.db.models import (
    AchievementType,
    ConstructorTournamentType,
    EconomyOperation,
    ScoringConfig,
    TournamentEconomyConfig,
    TournamentRebuyConfig,
    TournamentType,
    TournamentTypeRule,
    TournamentVariant,
    User,
    VariantOperation,
    VariantPrizeRule,
    WeeklyTournamentTemplate,
)
from app.db.models.enums import HallOfFameAchievementKind, KnockoutMode
from app.domain.prize_multiplier_places import parse_prize_multiplier_places
from app.domain.tournament_constructor import (
    EconomyOperationKind,
    EconomyOperationSpec,
    TournamentVariantSpec,
    VariantOperationSpec,
    VariantPrizeRuleSpec,
    tournament_variant_fingerprint,
)

ACHIEVEMENT_TYPES = {
    HallOfFameAchievementKind.RATING_WINNER: (
        "Победитель Season Rating",
        "🏆",
    ),
    HallOfFameAchievementKind.KO_RATING_WINNER: (
        "Победитель KO Season Rating",
        "💥",
    ),
    HallOfFameAchievementKind.GRAND_SEASON: ("Победитель Grand Season", "💍"),
    HallOfFameAchievementKind.GRAND_MONTH: ("Победитель Grand Month", "🏅"),
    HallOfFameAchievementKind.GRAND_KNOCKOUT: ("Победитель Grand Knockout", "🥊"),
}

TOURNAMENT_TYPE_IDS = {
    "bounty": 1,
    "classic": 2,
    "freezeout": 3,
    "double_double": 4,
    "mystery_bounty": 5,
    "boss_bounty": 6,
    "bounty_v2": 8,
    "classic_v2": 9,
    "freezeout_v2": 10,
    "deep_stack": 11,
    "white_party": 12,
    "bounty_v3": 13,
    "freeroll": 14,
    "deep_stack_v2": 15,
    "main_ko": 16,
    "slow_blinds": 17,
    "satellite": 18,
    "black_party": 19,
    "month_main": 20,
    "satellite_v2": 21,
    "mystery_quest": 22,
    "classic_v3": 23,
}

TOURNAMENT_TYPE_NAMES = {
    "bounty": "Баунти турнир",
    "classic": "Классика",
    "freezeout": "Фризаут",
    "double_double": "Double Double",
    "mystery_bounty": "Mystery Bounty",
    "boss_bounty": "Boss Bounty",
    "bounty_v2": "Bounty",
    "classic_v2": "Classic",
    "freezeout_v2": "Freezeout",
    "deep_stack": "Deep Stack",
    "white_party": "White Party Tournament",
    "bounty_v3": "Bounty",
    "freeroll": "Freeroll",
    "deep_stack_v2": "Deep Stack",
    "main_ko": "MAIN KO",
    "slow_blinds": "Slow Blinds",
    "satellite": "Satellite",
    "black_party": "Black Party",
    "month_main": "Month Main Tournament",
    "satellite_v2": "Satellite",
    "mystery_quest": "Mystery Quest",
    "classic_v3": "Классика 3",
}

TOURNAMENT_TYPE_SHORT_NAMES = {
    "bounty": "Bounty",
    "classic": "Classic",
    "freezeout": "Freezeout",
    "double_double": "Double",
    "mystery_bounty": "Mystery",
    "boss_bounty": "Boss",
    "bounty_v2": "Bounty",
    "classic_v2": "Classic",
    "freezeout_v2": "Freezeout",
    "deep_stack": "Deep Stack",
    "white_party": "White Party",
    "bounty_v3": "Bounty",
    "freeroll": "Freeroll",
    "deep_stack_v2": "Deep Stack",
    "main_ko": "MAIN KO",
    "slow_blinds": "Slow Blinds",
    "satellite": "Satellite",
    "black_party": "Black Party",
    "month_main": "Month Main Tournament",
    "satellite_v2": "Satellite",
    "mystery_quest": "Mystery Quest",
    "classic_v3": "Классика 3",
}
TOURNAMENT_TYPE_CALENDAR_CODES = {
    "bounty": "B",
    "classic": "C",
    "freezeout": "F",
    "double_double": "DD",
    "mystery_bounty": "MB",
    "boss_bounty": "BB",
    "legacy_unknown": "?",
    "bounty_v2": "B2",
    "classic_v2": "C2",
    "freezeout_v2": "F2",
    "deep_stack": "D",
    "white_party": "WP",
    "bounty_v3": "B3",
    "freeroll": "FR",
    "deep_stack_v2": "D2",
    "main_ko": "MK",
    "slow_blinds": "SB",
    "satellite": "S1",
    "black_party": "BP",
    "month_main": "MM",
    "satellite_v2": "S2",
    "mystery_quest": "MQ",
    "classic_v3": "C3",
}
TOURNAMENT_TYPE_DESCRIPTIONS = {
    "bounty": (
        "Динамические нокауты: до финального стола малые КО, на финальном столе большие КО."
    ),
    "classic": (
        "Классический турнир. Комбо-бонусы выплачиваются фишками "
        "во время игры и не влияют на рейтинг."
    ),
    "freezeout": "Формат для скилловых игроков. Рейтинг за 1 и 2 место умножается на 1.5.",
    "double_double": "Удвоенный рейтинг и увеличенные стеки.",
    "mystery_bounty": "Воскресный bounty-формат с mystery-наградами.",
    "boss_bounty": "Воскресный bounty-формат: обычные КО малые, КО босса большие.",
    "bounty_v2": (
        "Динамические нокауты: до финального стола малые КО, на финальном столе большие КО."
    ),
    "classic_v2": (
        "Классический турнир. Комбо-бонусы выплачиваются фишками "
        "во время игры и не влияют на рейтинг."
    ),
    "freezeout_v2": (
        "Формат для скилловых игроков. Рейтинг за 1 и 2 место умножается на 1.5.\n"
        "На этот турнир не действуют привилегии клуба."
    ),
    "deep_stack": "Гарантированный фонд турнира — 2500 очков.",
    "white_party": (
        "Приди в белом — получи фишки к стеку.\nПриди в тёмных очках — получи фишки к стеку."
    ),
    "bounty_v3": (
        "Динамические нокауты: до финального стола малые КО, на финальном столе большие КО."
    ),
    "freeroll": (
        "Классический турнир. Комбо-бонусы выплачиваются фишками "
        "во время игры и не влияют на рейтинг."
    ),
    "deep_stack_v2": "Гарантированный фонд турнира — 2500 очков.",
    "main_ko": "MAIN KO: увеличенные нокауты до финального стола и на финальном столе.",
    "slow_blinds": "Плавная структура блайндов.",
    "satellite": (
        "Игроки, занявшие 1 и 2 место, отправляются на межклубный турнир.\n"
        "Плавная структура блайндов."
    ),
    "black_party": "Тематическая вечеринка.\nВсе как в White Party.",
    "month_main": None,
    "satellite_v2": (
        "Игроки, занявшие 1 и 2 место, отправляются на межклубный турнир.\n"
        "Плавная структура блайндов."
    ),
    "mystery_quest": None,
    "classic_v3": (
        "Классический турнир. Комбо-бонусы выплачиваются фишками "
        "во время игры и не влияют на рейтинг."
    ),
}
CREATABLE_TOURNAMENT_TYPE_CODES = {
    "freezeout_v2",
    "bounty_v3",
    "freeroll",
    "deep_stack_v2",
    "white_party",
    "slow_blinds",
    "satellite_v2",
    "mystery_quest",
    "classic_v3",
    "black_party",
    "month_main",
    "mystery_bounty",
    "boss_bounty",
    "main_ko",
}
STANDARD_REBUYS = [
    (1, 600, 30_000),
    (2, 800, 50_000),
    (3, 800, 70_000),
    (4, 800, 90_000),
    (5, 1000, 100_000),
    (6, 1000, 100_000),
]
DOUBLE_DOUBLE_REBUYS = [
    (1, 800, 60_000),
    (2, 800, 80_000),
    (3, 800, 80_000),
    (4, 1000, 100_000),
    (5, 1000, 100_000),
]
WHITE_PARTY_REBUYS = [
    (1, 800, 40_000),
    (2, 800, 50_000),
    (3, 1000, 80_000),
    (4, 1000, 100_000),
]
TOURNAMENT_TYPE_RULES = {
    "bounty": ("1.00", "1.00", None, KnockoutMode.SMALL_BIG, False),
    "classic": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "freezeout": ("1.00", "1.50", "[1,2]", KnockoutMode.NONE, False),
    "double_double": ("2.00", "1.00", None, KnockoutMode.NONE, False),
    "mystery_bounty": ("1.00", "1.00", None, KnockoutMode.SMALL, True),
    "boss_bounty": ("1.00", "1.00", None, KnockoutMode.SMALL_BIG, False),
    "bounty_v2": ("1.00", "1.00", None, KnockoutMode.SMALL_BIG, False),
    "classic_v2": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "freezeout_v2": ("1.00", "1.50", "[1,2]", KnockoutMode.NONE, False),
    "deep_stack": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "white_party": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "bounty_v3": ("1.00", "1.00", None, KnockoutMode.SMALL_BIG, False),
    "freeroll": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "deep_stack_v2": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "main_ko": ("1.00", "1.00", None, KnockoutMode.MAIN_KO, False),
    "slow_blinds": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "satellite": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "black_party": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "month_main": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "satellite_v2": ("1.00", "1.00", None, KnockoutMode.NONE, False),
    "mystery_quest": ("1.00", "1.00", None, KnockoutMode.NONE, True),
    "classic_v3": ("1.00", "1.00", None, KnockoutMode.NONE, False),
}


def tournament_type_id(code: str) -> int:
    return TOURNAMENT_TYPE_IDS[code]


def build_player(
    *,
    telegram_id: int,
    display_name: str,
    **kwargs: object,
) -> User:
    return create_user(
        telegram_id=telegram_id,
        display_name=display_name,
        **kwargs,
    )


def build_tournament_types() -> list[TournamentType]:
    return [
        TournamentType(
            id=tournament_type_id(code),
            code=code,
            name=name,
            short_name=TOURNAMENT_TYPE_SHORT_NAMES[code],
            calendar_code=TOURNAMENT_TYPE_CALENDAR_CODES[code],
            description=TOURNAMENT_TYPE_DESCRIPTIONS[code],
            is_creatable=code in CREATABLE_TOURNAMENT_TYPE_CODES,
        )
        for code, name in TOURNAMENT_TYPE_NAMES.items()
    ]


def build_weekly_templates() -> list[WeeklyTournamentTemplate]:
    return [
        WeeklyTournamentTemplate(
            weekday=2,
            tournament_type_id=tournament_type_id("bounty_v3"),
        ),
        WeeklyTournamentTemplate(
            weekday=3,
            tournament_type_id=tournament_type_id("freeroll"),
        ),
        WeeklyTournamentTemplate(
            weekday=4,
            tournament_type_id=tournament_type_id("freezeout_v2"),
        ),
        WeeklyTournamentTemplate(
            weekday=5,
            tournament_type_id=tournament_type_id("deep_stack_v2"),
        ),
        WeeklyTournamentTemplate(
            weekday=6,
            tournament_type_id=tournament_type_id("mystery_bounty"),
            rotation_order=1,
        ),
        WeeklyTournamentTemplate(
            weekday=6,
            tournament_type_id=tournament_type_id("boss_bounty"),
            rotation_order=2,
        ),
    ]


def build_tournament_economy_configs() -> list[TournamentEconomyConfig]:
    standard_codes = {
        "bounty",
        "classic",
        "bounty_v2",
        "classic_v2",
        "mystery_bounty",
        "boss_bounty",
    }
    configs = [
        TournamentEconomyConfig(
            tournament_type_id=tournament_type_id(code),
            entry_fee=600,
            entry_stack=20_000,
            addon_fee=800,
            addon_stack=125_000,
        )
        for code in standard_codes
    ]
    configs.extend(
        [
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("freezeout"),
                entry_fee=1000,
                entry_stack=50_000,
                addon_fee=1000,
                addon_stack=175_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("double_double"),
                entry_fee=800,
                entry_stack=40_000,
                addon_fee=800,
                addon_stack=200_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("deep_stack"),
                entry_fee=800,
                entry_stack=40_000,
                addon_fee=800,
                addon_stack=200_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("freezeout_v2"),
                entry_fee=1000,
                entry_stack=50_000,
                addon_fee=1000,
                addon_stack=175_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("white_party"),
                entry_fee=800,
                entry_stack=30_000,
                addon_fee=1000,
                addon_stack=150_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("bounty_v3"),
                entry_fee=600,
                entry_stack=20_000,
                addon_fee=800,
                addon_stack=125_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("freeroll"),
                entry_fee=0,
                entry_stack=15_000,
                addon_fee=800,
                addon_stack=125_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("classic_v3"),
                entry_fee=800,
                entry_stack=20_000,
                addon_fee=800,
                addon_stack=125_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("deep_stack_v2"),
                entry_fee=800,
                entry_stack=40_000,
                addon_fee=800,
                addon_stack=150_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("main_ko"),
                entry_fee=800,
                entry_stack=30_000,
                addon_fee=1000,
                addon_stack=150_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("slow_blinds"),
                entry_fee=800,
                entry_stack=30_000,
                addon_fee=800,
                addon_stack=60_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("satellite"),
                entry_fee=800,
                entry_stack=30_000,
                addon_fee=1000,
                addon_stack=150_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("black_party"),
                entry_fee=800,
                entry_stack=30_000,
                addon_fee=1000,
                addon_stack=150_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("month_main"),
                entry_fee=1000,
                entry_stack=30_000,
                addon_fee=1000,
                addon_stack=125_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("satellite_v2"),
                entry_fee=1000,
                entry_stack=30_000,
                addon_fee=1000,
                addon_stack=125_000,
            ),
            TournamentEconomyConfig(
                tournament_type_id=tournament_type_id("mystery_quest"),
                entry_fee=800,
                entry_stack=20_000,
                addon_fee=800,
                addon_stack=125_000,
            ),
        ]
    )
    return configs


def build_tournament_rebuy_configs() -> list[TournamentRebuyConfig]:
    configs: list[TournamentRebuyConfig] = []
    for code in {"bounty", "classic", "mystery_bounty", "boss_bounty"}:
        configs.extend(
            TournamentRebuyConfig(
                tournament_type_id=tournament_type_id(code),
                rebuy_order=rebuy_order,
                fee=fee,
                stack=stack,
            )
            for rebuy_order, fee, stack in STANDARD_REBUYS
        )
    for code in {"bounty_v2", "classic_v2", "classic_v3"}:
        configs.extend(
            TournamentRebuyConfig(
                tournament_type_id=tournament_type_id(code),
                rebuy_order=rebuy_order,
                fee=800 if rebuy_order == 1 else fee,
                stack=stack,
            )
            for rebuy_order, fee, stack in STANDARD_REBUYS
        )
    for code in {"bounty_v3", "freeroll"}:
        configs.extend(
            TournamentRebuyConfig(
                tournament_type_id=tournament_type_id(code),
                rebuy_order=rebuy_order,
                fee=fee,
                stack=stack,
            )
            for rebuy_order, fee, stack in [
                (1, 800, 30_000),
                (2, 800, 50_000),
                (3, 800, 60_000),
                (4, 1000, 80_000),
                (5, 1000, 80_000),
            ]
        )
    configs.append(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("freezeout"),
            rebuy_order=1,
            fee=1000,
            stack=75_000,
        )
    )
    configs.append(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("freezeout_v2"),
            rebuy_order=1,
            fee=1000,
            stack=75_000,
        )
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("double_double"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in DOUBLE_DOUBLE_REBUYS
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("deep_stack"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in DOUBLE_DOUBLE_REBUYS
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("deep_stack_v2"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in [
            (1, 800, 50_000),
            (2, 800, 70_000),
            (3, 1000, 90_000),
            (4, 1000, 90_000),
            (5, 1000, 100_000),
        ]
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("main_ko"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in [
            (1, 1000, 40_000),
            (2, 1000, 60_000),
        ]
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("white_party"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in WHITE_PARTY_REBUYS
    )
    configs.append(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("slow_blinds"),
            rebuy_order=1,
            fee=800,
            stack=30_000,
        )
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("satellite"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in [
            (1, 1000, 50_000),
            (2, 1000, 70_000),
        ]
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("black_party"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in WHITE_PARTY_REBUYS
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("month_main"),
            rebuy_order=rebuy_order,
            fee=1000,
            stack=stack,
        )
        for rebuy_order, stack in ((1, 40_000), (2, 50_000), (3, 60_000))
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("satellite_v2"),
            rebuy_order=rebuy_order,
            fee=1000,
            stack=stack,
        )
        for rebuy_order, stack in ((1, 40_000), (2, 50_000), (3, 70_000))
    )
    configs.extend(
        TournamentRebuyConfig(
            tournament_type_id=tournament_type_id("mystery_quest"),
            rebuy_order=rebuy_order,
            fee=fee,
            stack=stack,
        )
        for rebuy_order, fee, stack in (
            (1, 800, 30_000),
            (2, 800, 50_000),
            (3, 800, 60_000),
            (4, 1000, 80_000),
            (5, 1000, 80_000),
        )
    )
    return configs


def build_tournament_type_rules() -> list[TournamentTypeRule]:
    return [
        TournamentTypeRule(
            tournament_type_id=tournament_type_id(code),
            points_multiplier=points_multiplier,
            prize_place_multiplier=prize_multiplier,
            prize_place_multiplier_places=places,
            knockout_mode=knockout_mode,
            supports_bonus_points=supports_bonus_points,
        )
        for (
            code,
            (
                points_multiplier,
                prize_multiplier,
                places,
                knockout_mode,
                supports_bonus_points,
            ),
        ) in TOURNAMENT_TYPE_RULES.items()
    ]


def seed_tournament_types(session: Session) -> None:
    session.add_all(build_tournament_types())
    session.flush()


async def seed_tournament_types_async(session: AsyncSession) -> None:
    old_types = build_tournament_types()
    session.add_all(old_types)
    await session.flush()
    for tournament_type in old_types:
        constructor_type = ConstructorTournamentType(
            id=tournament_type.id,
            name=tournament_type.name,
            description=tournament_type.description,
            calendar_prefix=tournament_type.calendar_code,
            is_archived=False,
        )
        session.add(constructor_type)
        await session.flush()
        session.add(
            TournamentVariant(
                id=tournament_type.id,
                tournament_type_id=constructor_type.id,
                legacy_tournament_type_id=tournament_type.id,
                variant_number=1,
                fingerprint=f"{tournament_type.id:064x}",
                is_archived=not tournament_type.is_creatable,
                is_legacy_unknown=tournament_type.code == "legacy_unknown",
            )
        )
    await session.flush()


async def seed_achievement_types_async(session: AsyncSession) -> None:
    session.add_all(
        AchievementType(kind=kind, title=title, emoji=emoji)
        for kind, (title, emoji) in ACHIEVEMENT_TYPES.items()
    )
    await session.flush()


async def seed_tournament_configs_async(session: AsyncSession) -> None:
    configs = build_tournament_economy_configs()
    rebuys = build_tournament_rebuy_configs()
    session.add_all(configs)
    session.add_all(rebuys)
    await session.flush()
    operations: dict[tuple[EconomyOperationKind, int, int], EconomyOperation] = {}

    async def operation(
        kind: EconomyOperationKind,
        fee_rub: int,
        chips: int,
    ) -> EconomyOperation:
        key = (kind, fee_rub, chips)
        if key not in operations:
            row = EconomyOperation(kind=kind, fee_rub=fee_rub, chips=chips)
            session.add(row)
            await session.flush()
            operations[key] = row
        return operations[key]

    for config in configs:
        variant_id = config.tournament_type_id
        entry = await operation(
            EconomyOperationKind.ENTRY,
            config.entry_fee,
            config.entry_stack,
        )
        addon = await operation(
            EconomyOperationKind.ADDON,
            config.addon_fee,
            config.addon_stack,
        )
        session.add_all(
            [
                VariantOperation(
                    variant_id=variant_id,
                    economy_operation_id=entry.id,
                    operation_kind=EconomyOperationKind.ENTRY,
                    position=1,
                ),
                VariantOperation(
                    variant_id=variant_id,
                    economy_operation_id=addon.id,
                    operation_kind=EconomyOperationKind.ADDON,
                    position=1,
                ),
            ]
        )
        for rebuy in sorted(
            (row for row in rebuys if row.tournament_type_id == variant_id),
            key=lambda row: row.rebuy_order,
        ):
            rebuy_operation = await operation(
                EconomyOperationKind.REBUY,
                rebuy.fee,
                rebuy.stack,
            )
            session.add(
                VariantOperation(
                    variant_id=variant_id,
                    economy_operation_id=rebuy_operation.id,
                    operation_kind=EconomyOperationKind.REBUY,
                    position=rebuy.rebuy_order,
                )
            )
    await session.flush()


async def seed_tournament_rules_async(session: AsyncSession) -> None:
    rules = build_tournament_type_rules()
    session.add_all(rules)
    await session.flush()
    scoring = (await session.scalars(select(ScoringConfig).limit(1))).one()
    for rule in rules:
        variant = await session.get(TournamentVariant, rule.tournament_type_id)
        assert variant is not None
        multiplier_places = set(
            parse_prize_multiplier_places(rule.prize_place_multiplier_places)
            if rule.prize_place_multiplier_places
            else ()
        )
        session.add_all(
            [
                VariantPrizeRule(
                    variant_id=variant.id,
                    place=place,
                    coefficient=getattr(scoring, f"place_{place}_coefficient"),
                    multiplier=(
                        Decimal(rule.prize_place_multiplier)
                        if place in multiplier_places
                        else Decimal("1")
                    ),
                )
                for place in range(1, 6)
            ]
        )
        variant.common_prize_multiplier = Decimal(rule.points_multiplier)
        variant.supports_bonus_points = rule.supports_bonus_points
        variant.knockout_enabled = rule.knockout_mode in {
            KnockoutMode.SMALL,
            KnockoutMode.SMALL_BIG,
            KnockoutMode.MAIN_KO,
        }
        variant.big_knockout_enabled = rule.knockout_mode in {
            KnockoutMode.SMALL_BIG,
            KnockoutMode.MAIN_KO,
        }
        variant.knockout_points = (
            (
                scoring.knockout_main_points or scoring.knockout_small_points
                if rule.knockout_mode is KnockoutMode.MAIN_KO
                else scoring.knockout_small_points
            )
            if variant.knockout_enabled
            else None
        )
        variant.big_knockout_points = (
            (
                scoring.knockout_main_final_points or scoring.knockout_big_points
                if rule.knockout_mode is KnockoutMode.MAIN_KO
                else scoring.knockout_big_points
            )
            if variant.big_knockout_enabled
            else None
        )
    await session.flush()
    variants = list((await session.scalars(select(TournamentVariant))).all())
    default_entry = (
        await session.scalars(
            select(EconomyOperation).where(
                EconomyOperation.kind == EconomyOperationKind.ENTRY,
                EconomyOperation.fee_rub == 0,
                EconomyOperation.chips == 1,
            )
        )
    ).one_or_none()
    if default_entry is None:
        default_entry = EconomyOperation(
            kind=EconomyOperationKind.ENTRY,
            fee_rub=0,
            chips=1,
        )
        session.add(default_entry)
        await session.flush()
    for variant in variants:
        if variant.is_legacy_unknown:
            variant.fingerprint = tournament_variant_fingerprint(
                TournamentVariantSpec(is_legacy_unknown=True)
            )
            continue
        operation_rows = list(
            (
                await session.execute(
                    select(VariantOperation, EconomyOperation)
                    .join(
                        EconomyOperation,
                        EconomyOperation.id == VariantOperation.economy_operation_id,
                    )
                    .where(VariantOperation.variant_id == variant.id)
                )
            ).all()
        )
        if not operation_rows:
            link = VariantOperation(
                variant_id=variant.id,
                economy_operation_id=default_entry.id,
                operation_kind=EconomyOperationKind.ENTRY,
                position=1,
            )
            session.add(link)
            await session.flush()
            operation_rows = [(link, default_entry)]
        prize_rows = list(
            (
                await session.scalars(
                    select(VariantPrizeRule)
                    .where(VariantPrizeRule.variant_id == variant.id)
                    .order_by(VariantPrizeRule.place)
                )
            ).all()
        )
        spec = TournamentVariantSpec(
            operations=tuple(
                VariantOperationSpec(
                    EconomyOperationSpec(
                        link.operation_kind,
                        operation_row.fee_rub,
                        operation_row.chips,
                    ),
                    link.position,
                )
                for link, operation_row in sorted(
                    operation_rows,
                    key=lambda row: (
                        {"entry": 0, "rebuy": 1, "addon": 2}[row[0].operation_kind.value],
                        row[0].position,
                    ),
                )
            ),
            prize_rules=tuple(
                VariantPrizeRuleSpec(row.place, row.coefficient, row.multiplier)
                for row in prize_rows
            ),
            knockout_enabled=variant.knockout_enabled,
            knockout_points=variant.knockout_points,
            big_knockout_enabled=variant.big_knockout_enabled,
            big_knockout_points=variant.big_knockout_points,
            supports_bonus_points=variant.supports_bonus_points,
            common_prize_multiplier=variant.common_prize_multiplier,
            is_archived=variant.is_archived,
        )
        variant.fingerprint = tournament_variant_fingerprint(spec)
    await session.flush()


async def seed_weekly_templates_async(session: AsyncSession) -> None:
    rows = build_weekly_templates()
    for row in rows:
        row.variant_id = row.tournament_type_id
    session.add_all(rows)
    await session.flush()
