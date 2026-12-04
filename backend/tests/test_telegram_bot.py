import asyncio
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage
from aiogram.types import (
    Chat,
    Message,
)
from conftest import (
    ACHIEVEMENT_TYPES,
    build_player,
    seed_tournament_types_async,
    tournament_type_id,
)
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from app.api import telegram_webhook as webhook_module
from app.bot.telegram import notifications, runtime
from app.bot.telegram.formatters import check_in as check_in_fmt
from app.bot.telegram.formatters import common as fmt_common
from app.bot.telegram.formatters import hall_of_fame as hall_management_fmt
from app.bot.telegram.formatters import publications as publication_fmt
from app.bot.telegram.formatters import results as result_fmt
from app.bot.telegram.formatters import seasons as season_fmt
from app.bot.telegram.formatters import tournaments as tournament_fmt
from app.bot.telegram.handlers import admin as admin_handlers
from app.bot.telegram.handlers import superadmin as superadmin_handlers
from app.bot.telegram.handlers import user as user_handlers
from app.bot.telegram.handlers.admin import check_in as admin_check_in_handlers
from app.bot.telegram.handlers.admin import panel as admin_panel_handlers
from app.bot.telegram.handlers.admin import results as admin_result_handlers
from app.bot.telegram.handlers.admin import schedule as admin_schedule_handlers
from app.bot.telegram.handlers.admin import shared as admin_shared_handlers
from app.bot.telegram.handlers.superadmin import administrators as superadmin_administrator_handlers
from app.bot.telegram.handlers.superadmin import hall_of_fame as superadmin_hall_of_fame_handlers
from app.bot.telegram.handlers.superadmin import navigation as superadmin_navigation
from app.bot.telegram.handlers.superadmin import panel as superadmin_panel_handlers
from app.bot.telegram.handlers.superadmin import registrations as superadmin_registration_handlers
from app.bot.telegram.handlers.superadmin import seasons as superadmin_season_handlers
from app.bot.telegram.handlers.superadmin import tournament_close as superadmin_close_handlers
from app.bot.telegram.handlers.superadmin import tournaments as superadmin_tournament_handlers
from app.bot.telegram.handlers.superadmin import users as superadmin_user_handlers
from app.bot.telegram.handlers.user import hall_of_fame as user_hall_of_fame_handlers
from app.bot.telegram.handlers.user import history as user_history_handlers
from app.bot.telegram.handlers.user import profile as user_profile_handlers
from app.bot.telegram.handlers.user import rating as user_rating_handlers
from app.bot.telegram.handlers.user import registration as user_registration_handlers
from app.bot.telegram.handlers.user import shared as user_shared_handlers
from app.bot.telegram.handlers.user import start as user_start_handlers
from app.bot.telegram.handlers.user import tournaments as user_tournament_handlers
from app.bot.telegram.keyboards import labels
from app.bot.telegram.keyboards.admin import check_in as admin_check_in_kb
from app.bot.telegram.keyboards.admin import results as admin_results_kb
from app.bot.telegram.keyboards.superadmin import administrators as superadmin_administrators_kb
from app.bot.telegram.keyboards.superadmin import hall_of_fame as superadmin_hall_of_fame_kb
from app.bot.telegram.keyboards.superadmin import registrations as superadmin_registrations_kb
from app.bot.telegram.keyboards.superadmin import seasons as superadmin_seasons_kb
from app.bot.telegram.keyboards.superadmin import tournament_close as superadmin_tournament_close_kb
from app.bot.telegram.keyboards.superadmin import tournaments as superadmin_tournaments_kb
from app.bot.telegram.keyboards.superadmin import users as superadmin_users_kb
from app.bot.telegram.keyboards.user import profile as user_profile_kb
from app.bot.telegram.keyboards.user import rating as user_rating_kb
from app.bot.telegram.keyboards.user import tournaments as user_tournaments_kb
from app.bot.telegram.registration_review_notifications import (
    TelegramRegistrationReviewNotificationDelivery,
)
from app.bot.telegram.states import AdminResultStates, HallOfFameStates, UserRenameStates
from app.bot.telegram.texts.admin import results as admin_result_text
from app.bot.telegram.texts.superadmin import tournaments as superadmin_tournament_texts
from app.bot.telegram.texts.user import registration as registration_text
from app.bot.telegram.texts.user import tournaments as tournament_text
from app.common.clock import FixedClock, club_clock
from app.db.base import Base
from app.db.factories import create_user
from app.db.models import (
    ScoringConfig,
    Season,
    Tournament,
    TournamentPhoto,
    TournamentPublication,
    TournamentRegistration,
    TournamentResult,
    User,
)
from app.db.models.enums import (
    HallOfFameAchievementKind,
    TournamentResultSource,
    TournamentStatus,
    UserGender,
    UserRole,
    UserStatus,
)
from app.db.repositories.tournament_photo_repository import TournamentPhotoRepository
from app.domain.hall_of_fame import ACHIEVEMENT_KIND_ORDER
from app.services.access_policy import AdminAccessDeniedError
from app.services.dto.achievements import AchievementTypeView
from app.services.dto.check_in import CheckInCandidateView, CheckInGenderDecision
from app.services.dto.hall_of_fame import (
    HallOfFameAchievementManagementView,
    HallOfFameCandidateView,
    HallOfFameEntryView,
    HallOfFameSeasonListItemView,
)
from app.services.dto.registrations import (
    AdminPanelView,
    RegistrationCandidateView,
    RegistrationNotificationView,
    RegistrationRequestView,
    RegistrationReviewDecision,
    RegistrationReviewOutcomeView,
    RegistrationReviewView,
    RegistrationsOverviewView,
    TournamentRegistrationCountView,
    TournamentRegistrationPlayerView,
    TournamentRegistrationsDetailView,
)
from app.services.dto.results import (
    ClosedTournamentCorrectionDraftView,
    OpenTournamentPlayerDeletePreviewView,
    TournamentCloseReadinessView,
    TournamentCombinationsView,
    TournamentCombinationView,
    TournamentPublicationDestinationView,
    TournamentPublicationPlaceView,
    TournamentResultPlayerView,
    TournamentResultPublicationView,
    TournamentResultSnapshotItemView,
    TournamentResultsView,
)
from app.services.dto.rewards import (
    PlayerRewardExpirationReminderGroupView,
    PlayerRewardExpirationReminderItemView,
    PlayerRewardNotificationView,
    PlayerRewardView,
)
from app.services.dto.schedules import TournamentRebuyView
from app.services.dto.seasons import (
    ScoringConfigView,
    SeasonCreationPreviewView,
    SeasonLifecycleStateView,
    SeasonOptionView,
    SeasonTimelineView,
    SeasonView,
)
from app.services.dto.statistics.hall_of_fame import (
    HallOfFameAchievementView,
    HallOfFamePhotoView,
    HallOfFameSeasonView,
)
from app.services.dto.statistics.history import (
    HistoricalTournamentResultRowView,
    HistoricalTournamentResultView,
    HistoricalTournamentView,
    HistoryMonthView,
    HistoryYearView,
)
from app.services.dto.statistics.profile import (
    PlayerPrizeTournamentView,
    PlayerProfileHonourView,
    PlayerProfileView,
)
from app.services.dto.statistics.rating import (
    PointsRatingView,
    RatingAchievementView,
    RatingResultView,
)
from app.services.dto.tournaments import (
    SuperadminOpenTournamentListItemView,
    SuperadminTournamentHubView,
    TournamentCalendarAutofillPreviewView,
    TournamentCalendarCreatePreviewView,
    TournamentCalendarDayView,
    TournamentCalendarDraftCommand,
    TournamentCalendarFormatDetailView,
    TournamentCalendarMonthTypeView,
    TournamentCalendarMonthView,
    TournamentCalendarTypeOptionView,
    TournamentCalendarWeekView,
    TournamentEconomyView,
    TournamentFormatAvailabilityResultView,
    TournamentFormatView,
    TournamentRulesView,
    TournamentScheduleDetailsView,
    TournamentView,
    WeeklyTemplateDayView,
    WeeklyTemplateTypeView,
    WeeklyTemplateView,
)
from app.services.dto.users import UserStartStatusView, UserStartView, UserView
from app.services.pagination import Page, pagination_service
from app.services.profile_service import ProfileKind
from app.services.rating_service import RatingKind
from app.services.result_service import (
    FutureTournamentCannotBeClosedError,
    ResultService,
    ResultUserNotFoundError,
)
from app.services.tournament_check_in_service import CheckInResultView, TournamentCheckInService
from app.services.tournament_photo_service import TournamentPhotoService
from app.services.tournament_planning_service import (
    CalendarTournamentTypeNotFoundError,
    WeeklyTemplateInvalidError,
)
from app.services.tournament_publication_service import TournamentPublicationService
from app.services.tournament_service import TournamentRegistrationAlreadyCheckedInError
from app.services.user_access_service import UserAccessService


@pytest.fixture(autouse=True)
def resolve_migrated_telegram_actor(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        user_shared_handlers.user_access_service,
        "require_active_user",
        AsyncMock(return_value=SimpleNamespace(id=42)),
    )
    for module in (
        admin_check_in_handlers,
        admin_result_handlers,
        admin_schedule_handlers,
        superadmin_administrator_handlers,
        superadmin_close_handlers,
        superadmin_hall_of_fame_handlers,
        superadmin_registration_handlers,
        superadmin_season_handlers,
        superadmin_tournament_handlers,
        superadmin_user_handlers,
    ):
        monkeypatch.setattr(
            module,
            "resolve_admin_actor_user_id",
            AsyncMock(return_value=1),
        )


async def test_migrated_telegram_actor_resolves_internal_user_id() -> None:
    actor_user_id = await user_shared_handlers.resolve_actor_user_id(123, ValueError)

    assert actor_user_id == 42
    user_shared_handlers.user_access_service.require_active_user.assert_awaited_once_with(123)


async def test_migrated_telegram_admin_actor_resolves_internal_user_id() -> None:
    actor_user_id = await admin_shared_handlers.resolve_admin_actor_user_id(123)

    assert actor_user_id == 42
    admin_shared_handlers.user_access_service.require_active_user.assert_awaited_once_with(123)


def achievement_type_view(kind: HallOfFameAchievementKind) -> AchievementTypeView:
    title, emoji = ACHIEVEMENT_TYPES[kind]
    return AchievementTypeView(kind=kind.value, title=title, emoji=emoji)


ACHIEVEMENT_TYPE_VIEWS = tuple(achievement_type_view(kind) for kind in ACHIEVEMENT_KIND_ORDER)


def public_achievement(**values: object) -> HallOfFameAchievementView:
    kind = values["kind"]
    assert isinstance(kind, HallOfFameAchievementKind)
    title, emoji = ACHIEVEMENT_TYPES[kind]
    return HallOfFameAchievementView(**values, title=title, emoji=emoji)


def management_achievement(**values: object) -> HallOfFameAchievementManagementView:
    kind = values["kind"]
    assert isinstance(kind, HallOfFameAchievementKind)
    title, emoji = ACHIEVEMENT_TYPES[kind]
    return HallOfFameAchievementManagementView(**values, title=title, emoji=emoji)


class RecordingBot(Bot):
    def __init__(self) -> None:
        super().__init__("123456:TEST")
        self.calls: list[object] = []

    async def __call__(self, method: object, request_timeout: int | None = None) -> object:
        self.calls.append(method)
        if method.__class__.__name__ in {"SendMessage", "SendPhoto"}:
            return Message(
                message_id=len(self.calls) + 100,
                date=datetime(2026, 7, 29, 12, 0),
                chat=Chat(id=method.chat_id, type="private"),
                text=getattr(method, "text", None),
                caption=getattr(method, "caption", None),
            )
        if method.__class__.__name__ == "SendMediaGroup":
            return [
                Message(
                    message_id=len(self.calls) + 100 + index,
                    date=datetime(2026, 7, 29, 12, 0),
                    chat=Chat(id=method.chat_id, type="private"),
                )
                for index, _media in enumerate(method.media)
            ]
        return True


async def _build_photo_collection_service(
    database_path: Path,
    *,
    telegram_id: int,
    role: UserRole,
) -> tuple[ResultService, AsyncEngine, int]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{database_path}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        config = ScoringConfig()
        session.add(config)
        await session.flush()
        await seed_tournament_types_async(session)
        season = Season(
            name="Test season",
            scoring_config_id=config.id,
            starts_at=date(2026, 7, 1),
            ends_at=None,
        )
        admin = build_player(
            telegram_id=telegram_id,
            display_name="Photo Admin",
            status=UserStatus.ACTIVE,
            role=role,
        )
        session.add_all([season, admin])
        await session.flush()
        tournament = Tournament(
            season_id=season.id,
            scoring_config_id=season.scoring_config_id,
            tournament_type_id=tournament_type_id("classic"),
            date=date(2026, 7, 9),
            status=TournamentStatus.ACTIVE,
        )
        session.add(tournament)
        await session.flush()
        tournament_id = tournament.id
        await session.commit()

    return (
        ResultService(
            session_factory,
            clock=FixedClock(datetime(2026, 7, 9, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
        ),
        engine,
        tournament_id,
    )


def _photo_callback_update(update_id: int, *, user_id: int, data: str) -> dict[str, object]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"photo-callback-{update_id}",
            "from": {"id": user_id, "is_bot": False, "first_name": "Admin"},
            "message": {
                "message_id": update_id + 1000,
                "date": 1783598400,
                "chat": {"id": user_id, "type": "private"},
                "text": "Фото",
            },
            "chat_instance": "chat-instance",
            "data": data,
        },
    }


def _photo_message_update(
    update_id: int,
    *,
    user_id: int,
    file_id: str,
    unique_id: str,
    media_group_id: str | None = None,
) -> dict[str, object]:
    message: dict[str, object] = {
        "message_id": update_id + 1000,
        "date": 1783598400,
        "chat": {"id": user_id, "type": "private"},
        "from": {"id": user_id, "is_bot": False, "first_name": "Admin"},
        "photo": [
            {
                "file_id": file_id,
                "file_unique_id": unique_id,
                "width": 1,
                "height": 1,
            }
        ],
    }
    if media_group_id is not None:
        message["media_group_id"] = media_group_id
    return {"update_id": update_id, "message": message}


def active_player() -> UserView:
    return UserView(
        id=1,
        telegram_id=123,
        display_name="Игрок Первый",
        status=UserStatus.ACTIVE,
        role=UserRole.PLAYER,
    )


def scoring_config_view(config_id: int = 1) -> ScoringConfigView:
    return ScoringConfigView(
        id=config_id,
        place_1_coefficient=Decimal("0.45"),
        place_2_coefficient=Decimal("0.25"),
        place_3_coefficient=Decimal("0.15"),
        place_4_coefficient=Decimal("0.10"),
        place_5_coefficient=Decimal("0.05"),
        knockout_small_points=15,
        knockout_big_points=60,
        knockout_main_points=None,
        knockout_main_final_points=None,
    )


def season_view(season_id: int = 1) -> SeasonView:
    return SeasonView(
        id=season_id,
        name="Осень 2026",
        starts_at=date(2026, 9, 1),
        ends_at=None,
        lifecycle_state=SeasonLifecycleStateView.CURRENT,
        scoring_config_id=1,
    )


def season_creation_preview_view() -> SeasonCreationPreviewView:
    return SeasonCreationPreviewView(
        name="Лето 2026",
        starts_at=date(2026, 7, 28),
        scoring_config_id=1,
    )


def season_timeline_view() -> SeasonTimelineView:
    return SeasonTimelineView(
        completed_seasons=[],
        current_season=SeasonView(
            id=1,
            name="Лето 2026",
            starts_at=date(2026, 6, 1),
            ends_at=None,
            lifecycle_state=SeasonLifecycleStateView.CURRENT,
            scoring_config_id=1,
        ),
        future_seasons=[],
        suggested_start=None,
    )


def tournament_calendar_month_view() -> TournamentCalendarMonthView:
    return TournamentCalendarMonthView(
        year=2026,
        month=8,
        weeks=(
            TournamentCalendarWeekView(
                row_number=1,
                days=(
                    TournamentCalendarDayView(
                        date=date(2026, 8, 1),
                        in_month=True,
                        tournament=None,
                    ),
                    TournamentCalendarDayView(
                        date=date(2026, 8, 2),
                        in_month=True,
                        tournament=None,
                    ),
                ),
            ),
            TournamentCalendarWeekView(
                row_number=2,
                days=(
                    TournamentCalendarDayView(
                        date=date(2026, 8, 3),
                        in_month=True,
                        tournament=None,
                    ),
                ),
            ),
        ),
    )


def test_superadmin_calendar_month_uses_codes_without_registration_counts() -> None:
    view = TournamentCalendarMonthView(
        year=2026,
        month=8,
        weeks=(
            TournamentCalendarWeekView(
                row_number=1,
                days=(
                    TournamentCalendarDayView(
                        date=date(2026, 8, 1),
                        in_month=True,
                        tournament=TournamentView(
                            id=1,
                            date=date(2026, 8, 1),
                            tournament_type_id=1,
                            tournament_type_name="Баунти турнир",
                            tournament_type_code="bounty",
                            tournament_type_calendar_code="B",
                        ),
                        registrations_count=12,
                    ),
                    TournamentCalendarDayView(
                        date=date(2026, 8, 2),
                        in_month=True,
                        tournament=TournamentView(
                            id=2,
                            date=date(2026, 8, 2),
                            tournament_type_id=7,
                            tournament_type_name="Неопределенный турнир",
                            tournament_type_code="legacy_unknown",
                            tournament_type_calendar_code="?",
                        ),
                        registrations_count=7,
                    ),
                    TournamentCalendarDayView(
                        date=date(2026, 8, 3),
                        in_month=True,
                        tournament=TournamentView(
                            id=3,
                            date=date(2026, 8, 3),
                            tournament_type_id=8,
                            tournament_type_name="Bounty",
                            tournament_type_code="bounty_v2",
                            tournament_type_calendar_code="B2",
                        ),
                    ),
                    TournamentCalendarDayView(
                        date=date(2026, 8, 4),
                        in_month=True,
                        tournament=TournamentView(
                            id=4,
                            date=date(2026, 8, 4),
                            tournament_type_id=9,
                            tournament_type_name="Classic",
                            tournament_type_code="classic_v2",
                            tournament_type_calendar_code="C2",
                        ),
                    ),
                    TournamentCalendarDayView(
                        date=date(2026, 8, 5),
                        in_month=True,
                        tournament=TournamentView(
                            id=5,
                            date=date(2026, 8, 5),
                            tournament_type_id=10,
                            tournament_type_name="Freezeout",
                            tournament_type_code="freezeout_v2",
                            tournament_type_calendar_code="F2",
                        ),
                    ),
                    TournamentCalendarDayView(
                        date=date(2026, 8, 6),
                        in_month=True,
                        tournament=TournamentView(
                            id=6,
                            date=date(2026, 8, 6),
                            tournament_type_id=11,
                            tournament_type_name="Deep Stack",
                            tournament_type_code="deep_stack",
                            tournament_type_calendar_code="D",
                        ),
                    ),
                    TournamentCalendarDayView(
                        date=date(2026, 8, 7),
                        in_month=True,
                        tournament=TournamentView(
                            id=7,
                            date=date(2026, 8, 7),
                            tournament_type_id=12,
                            tournament_type_name="White Party Tournament",
                            tournament_type_code="white_party",
                            tournament_type_calendar_code="WP",
                        ),
                    ),
                ),
            ),
        ),
        tournament_types=(
            TournamentCalendarMonthTypeView(
                variant_id=1, name="Баунти турнир", short_name="Баунти", calendar_code="B"
            ),
            TournamentCalendarMonthTypeView(
                variant_id=7,
                name="Неопределенный турнир",
                short_name="Турнир",
                calendar_code="?",
            ),
            TournamentCalendarMonthTypeView(
                variant_id=8, name="Bounty", short_name="Bounty", calendar_code="B2"
            ),
            TournamentCalendarMonthTypeView(
                variant_id=9, name="Classic", short_name="Classic", calendar_code="C2"
            ),
            TournamentCalendarMonthTypeView(
                variant_id=10, name="Freezeout", short_name="Freezeout", calendar_code="F2"
            ),
            TournamentCalendarMonthTypeView(
                variant_id=11, name="Deep Stack", short_name="Deep Stack", calendar_code="D"
            ),
            TournamentCalendarMonthTypeView(
                variant_id=12,
                name="White Party Tournament",
                short_name="White Party",
                calendar_code="WP",
            ),
        ),
    )

    rendered = tournament_fmt.superadmin_calendar_month(view)

    assert "B" in rendered
    assert "B2" in rendered
    assert "C2" in rendered
    assert "F2" in rendered
    assert " D " in rendered
    assert "WP" in rendered
    assert "?" in rendered
    assert "12" not in rendered
    assert "7)" not in rendered
    assert rendered.endswith(
        "\n".join(
            [
                "B — Баунти турнир",
                "? — тип не определён",
                "B2 — Bounty",
                "C2 — Classic",
                "F2 — Freezeout",
                "D — Deep Stack",
                "WP — White Party Tournament",
            ]
        )
    )
    assert "C — Classic" not in rendered
    assert "DD — Double Double" not in rendered
    assert "MB — Mystery Bounty" not in rendered
    assert "BB — Boss Bounty" not in rendered


def test_superadmin_calendar_month_aligns_header_dates_and_codes_for_cross_month_week() -> None:
    codes = (None, "D", "B3", "S1", "MQ", None, None)
    dates = (
        date(2026, 8, 31),
        date(2026, 9, 1),
        date(2026, 9, 2),
        date(2026, 9, 3),
        date(2026, 9, 4),
        date(2026, 9, 5),
        date(2026, 9, 6),
    )
    view = SimpleNamespace(
        year=2026,
        month=9,
        weeks=(
            SimpleNamespace(
                row_number=1,
                days=tuple(
                    SimpleNamespace(
                        date=value,
                        in_month=value.month == 9,
                        tournament=(
                            None
                            if code is None
                            else SimpleNamespace(tournament_type_calendar_code=code)
                        ),
                    )
                    for value, code in zip(dates, codes, strict=True)
                ),
            ),
        ),
        tournament_types=(),
    )

    assert tournament_fmt.superadmin_calendar_month(view) == "\n".join(
        [
            "📅 Календарь",
            "",
            "```",
            "               СЕНТЯБРЬ 2026",
            "",
            "    Пн   Вт   Ср   Чт   Пт   Сб   Вс",
            "1        01   02   03   04   05   06",
            "         D    B3   S1   MQ",
            "```",
        ]
    )


def test_superadmin_calendar_month_uses_identical_columns_when_month_starts_monday() -> None:
    codes = ("D", "B3", "S1", "MQ", None, None, None)
    view = SimpleNamespace(
        year=2026,
        month=6,
        weeks=(
            SimpleNamespace(
                row_number=1,
                days=tuple(
                    SimpleNamespace(
                        date=date(2026, 6, day),
                        in_month=True,
                        tournament=(
                            None
                            if code is None
                            else SimpleNamespace(tournament_type_calendar_code=code)
                        ),
                    )
                    for day, code in zip(range(1, 8), codes, strict=True)
                ),
            ),
        ),
        tournament_types=(),
    )

    rendered = tournament_fmt.superadmin_calendar_month(view)
    assert rendered == "\n".join(
        [
            "📅 Календарь",
            "",
            "```",
            "                 ИЮНЬ 2026",
            "",
            "    Пн   Вт   Ср   Чт   Пт   Сб   Вс",
            "1   01   02   03   04   05   06   07",
            "    D    B3   S1   MQ",
            "```",
        ]
    )
    header, dates_row, codes_row = rendered.split("\n")[5:8]
    assert [header.index(label) for label in tournament_fmt.WEEKDAY_SHORT_NAMES] == [
        dates_row.index(f"{day:02d}") for day in range(1, 8)
    ]
    assert [codes_row.index(code) for code in codes[:4]] == [
        dates_row.index(f"{day:02d}") for day in range(1, 5)
    ]


def test_superadmin_calendar_month_uses_nominative_month_names() -> None:
    expected = {
        1: "ЯНВАРЬ 2026",
        2: "ФЕВРАЛЬ 2026",
        3: "МАРТ 2026",
        4: "АПРЕЛЬ 2026",
        5: "МАЙ 2026",
        6: "ИЮНЬ 2026",
        7: "ИЮЛЬ 2026",
        8: "АВГУСТ 2026",
        9: "СЕНТЯБРЬ 2026",
        10: "ОКТЯБРЬ 2026",
        11: "НОЯБРЬ 2026",
        12: "ДЕКАБРЬ 2026",
    }
    for month, title in expected.items():
        view = TournamentCalendarMonthView(year=2026, month=month, weeks=())

        assert title in tournament_fmt.superadmin_calendar_month(view)


def test_superadmin_calendar_month_keyboard_has_format_help_above_back() -> None:
    view = replace(
        tournament_calendar_month_view(),
        tournament_types=(
            TournamentCalendarMonthTypeView(
                variant_id=1,
                name="Классика",
                short_name="Классика",
                calendar_code="C",
            ),
        ),
    )
    keyboard = superadmin_tournaments_kb.calendar_month_keyboard(view)

    rows = [[button.text for button in row] for row in keyboard.inline_keyboard]

    assert rows[-2] == [superadmin_tournaments_kb.CALENDAR_FORMAT_HELP_LABEL]
    assert rows[-1] == ["⬅️ Назад"]


def test_superadmin_calendar_month_keyboard_hides_format_help_for_empty_month() -> None:
    keyboard = superadmin_tournaments_kb.calendar_month_keyboard(tournament_calendar_month_view())

    assert superadmin_tournaments_kb.CALENDAR_FORMAT_HELP_LABEL not in inline_keyboard_texts(
        keyboard
    )


def test_superadmin_calendar_week_formats_cross_month_range() -> None:
    rendered = tournament_fmt.superadmin_calendar_week(
        SimpleNamespace(
            week_start=date(2026, 9, 28),
            week_end=date(2026, 10, 4),
            is_empty=False,
        )
    )

    assert "📅 28 сентября — 4 октября" in rendered


def test_superadmin_calendar_format_help_keyboard_is_paged_with_codes_and_short_names() -> None:
    view = TournamentCalendarMonthView(
        year=2026,
        month=9,
        weeks=(),
        tournament_types=tuple(
            TournamentCalendarMonthTypeView(
                variant_id=index,
                name=name,
                short_name=name,
                calendar_code=code,
            )
            for index, (name, code) in enumerate(
                [
                    ("Bounty v2", "B2"),
                    ("Bounty v3", "B3"),
                    ("Classic v2", "C2"),
                    ("Classic v3", "C3"),
                    ("Deep Stack", "D"),
                    ("Deep Stack v2", "D2"),
                    ("Freezeout v2", "F2"),
                    ("MAIN KO", "MK"),
                    ("White Party", "WP"),
                ],
                start=1,
            )
        ),
    )

    first_page = superadmin_tournaments_kb.calendar_format_help_keyboard(view, page=0)
    second_page = superadmin_tournaments_kb.calendar_format_help_keyboard(view, page=1)

    assert [[button.text for button in row] for row in first_page.inline_keyboard] == [
        ["B2 — Bounty v2"],
        ["B3 — Bounty v3"],
        ["C2 — Classic v2"],
        ["C3 — Classic v3"],
        ["D — Deep Stack"],
        ["◀️", "1/2", "▶️"],
        [superadmin_tournaments_kb.CALENDAR_FORMAT_BACK_LABEL],
    ]
    assert [[button.text for button in row] for row in second_page.inline_keyboard] == [
        ["D2 — Deep Stack v2"],
        ["F2 — Freezeout v2"],
        ["MK — MAIN KO"],
        ["WP — White Party"],
        ["◀️", "2/2", "▶️"],
        [superadmin_tournaments_kb.CALENDAR_FORMAT_BACK_LABEL],
    ]


def test_calendar_format_help_distinguishes_types_with_same_short_name() -> None:
    view = TournamentCalendarMonthView(
        year=2026,
        month=9,
        weeks=(),
        tournament_types=(
            TournamentCalendarMonthTypeView(
                variant_id=1,
                name="Классика 2025",
                short_name="Классика",
                calendar_code="C",
            ),
            TournamentCalendarMonthTypeView(
                variant_id=2,
                name="Классика 2026",
                short_name="Классика",
                calendar_code="C2",
            ),
        ),
    )

    keyboard = superadmin_tournaments_kb.calendar_format_help_keyboard(view)

    assert [row[0].text for row in keyboard.inline_keyboard[:2]] == [
        "C — Классика",
        "C2 — Классика",
    ]
    assert (
        keyboard.inline_keyboard[0][0].callback_data != keyboard.inline_keyboard[1][0].callback_data
    )


def test_user_schedule_button_does_not_gain_calendar_code() -> None:
    tournament = TournamentView(
        id=1,
        date=date(2026, 9, 23),
        tournament_type_id=2,
        tournament_type_name="Классика",
        tournament_type_calendar_code="C2",
    )

    keyboard = user_tournaments_kb.tournament_schedule_keyboard([tournament])

    assert keyboard.inline_keyboard[0][0].text == "Среда, 23 сентября — Классика"
    assert "C2" not in keyboard.inline_keyboard[0][0].text


def test_superadmin_calendar_format_help_keyboard_clamps_out_of_range_pages() -> None:
    view = TournamentCalendarMonthView(
        year=2026,
        month=9,
        weeks=(),
        tournament_types=tuple(
            TournamentCalendarMonthTypeView(
                variant_id=index,
                name=f"Type {index}",
                short_name=f"Type {index}",
                calendar_code="T",
            )
            for index in range(1, 8)
        ),
    )

    negative_page = superadmin_tournaments_kb.calendar_format_help_keyboard(view, page=-1)
    oversized_page = superadmin_tournaments_kb.calendar_format_help_keyboard(view, page=99)

    assert [[button.text for button in row] for row in negative_page.inline_keyboard] == [
        ["T — Type 1"],
        ["T — Type 2"],
        ["T — Type 3"],
        ["T — Type 4"],
        ["T — Type 5"],
        ["◀️", "1/2", "▶️"],
        [superadmin_tournaments_kb.CALENDAR_FORMAT_BACK_LABEL],
    ]
    assert [[button.text for button in row] for row in oversized_page.inline_keyboard] == [
        ["T — Type 6"],
        ["T — Type 7"],
        ["◀️", "2/2", "▶️"],
        [superadmin_tournaments_kb.CALENDAR_FORMAT_BACK_LABEL],
    ]


def test_superadmin_calendar_format_help_keyboard_omits_pagination_for_single_page() -> None:
    view = TournamentCalendarMonthView(
        year=2026,
        month=9,
        weeks=(),
        tournament_types=(
            TournamentCalendarMonthTypeView(
                variant_id=1, name="Bounty", short_name="Bounty", calendar_code="B"
            ),
            TournamentCalendarMonthTypeView(
                variant_id=2, name="Classic", short_name="Classic", calendar_code="C"
            ),
        ),
    )

    keyboard = superadmin_tournaments_kb.calendar_format_help_keyboard(view, page=0)

    assert [[button.text for button in row] for row in keyboard.inline_keyboard] == [
        ["B — Bounty"],
        ["C — Classic"],
        [superadmin_tournaments_kb.CALENDAR_FORMAT_BACK_LABEL],
    ]


def test_superadmin_calendar_format_detail_is_db_driven() -> None:
    detail = TournamentCalendarFormatDetailView(
        variant_id=1,
        code="main_ko",
        name="MAIN KO",
        calendar_code="MK",
        is_creatable=True,
        description="Описание из базы",
        economy=TournamentEconomyView(
            entry_fee=800,
            entry_stack=30_000,
            addon_fee=1000,
            addon_stack=150_000,
            rebuys=[TournamentRebuyView(fee=1000, stack=40_000)],
        ),
        rules=TournamentRulesView(
            points_multiplier=Decimal("1.00"),
            prize_place_multiplier=Decimal("1.00"),
            prize_place_multiplier_places=None,
            knockout_mode="main_ko",
            supports_bonus_points=False,
        ),
    )

    rendered = tournament_fmt.superadmin_calendar_format_detail(detail)

    assert "<b>MAIN KO</b>" in rendered
    assert "Описание из базы" in rendered
    assert "💵 800 ₽ — 30 000 фишек" in rendered
    assert "1️⃣ 1 000 ₽ — 40 000 фишек" in rendered
    assert "<b>Аддон:</b>" in rendered
    assert "🟢 Код формата: MK" in rendered
    assert "🟢 Нокауты: KO и BKO" in rendered


async def test_superadmin_calendar_format_help_changes_markup_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    view = TournamentCalendarMonthView(
        year=2026,
        month=10,
        weeks=(),
        tournament_types=(
            TournamentCalendarMonthTypeView(
                variant_id=1, name="Bounty", short_name="Bounty", calendar_code="B"
            ),
        ),
    )
    planning_service = SimpleNamespace(get_calendar_month=AsyncMock(return_value=view))
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    message = SimpleNamespace(edit_reply_markup=AsyncMock(), edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_calendar_format_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarFormatCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarFormatAction.LIST,
            year=2026,
            month=10,
        ),
        MutableState(),
    )

    planning_service.get_calendar_month.assert_awaited_once_with(1, year=2026, month=10)
    message.edit_reply_markup.assert_awaited_once()
    message.edit_text.assert_not_awaited()
    assert inline_keyboard_texts(message.edit_reply_markup.await_args.kwargs["reply_markup"]) == [
        "B — Bounty",
        superadmin_tournaments_kb.CALENDAR_FORMAT_BACK_LABEL,
    ]


async def test_superadmin_calendar_format_detail_and_back_keep_source_month(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    month_view = TournamentCalendarMonthView(year=2026, month=10, weeks=())
    detail = TournamentCalendarFormatDetailView(
        variant_id=16,
        code="main_ko",
        name="MAIN KO",
        calendar_code="MK",
        is_creatable=True,
        description="Описание из базы",
        economy=None,
        rules=None,
    )
    planning_service = SimpleNamespace(
        get_calendar_format_detail=AsyncMock(return_value=detail),
        get_calendar_month=AsyncMock(return_value=month_view),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    message = SimpleNamespace(edit_text=AsyncMock(), edit_reply_markup=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_tournament_handlers.select_tournament_calendar_format_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarFormatCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarFormatAction.DETAIL,
            year=2026,
            month=10,
            page=1,
            variant_id=16,
        ),
        state,
    )
    await superadmin_tournament_handlers.select_tournament_calendar_format_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarFormatCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarFormatAction.BACK_CALENDAR,
            year=2026,
            month=10,
        ),
        state,
    )

    planning_service.get_calendar_format_detail.assert_awaited_once_with(
        1,
        year=2026,
        month=10,
        variant_id=16,
        tournament_type_id=0,
    )
    planning_service.get_calendar_month.assert_awaited_once_with(1, year=2026, month=10)
    assert "<b>MAIN KO</b>\n\nОписание из базы" in message.edit_text.await_args_list[0].args[0]
    assert "ОКТЯБРЬ 2026" in message.edit_text.await_args_list[1].args[0]


async def test_superadmin_calendar_format_list_back_restores_calendar_keyboard_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    month_view = TournamentCalendarMonthView(
        year=2026,
        month=10,
        weeks=(),
        tournament_types=(
            TournamentCalendarMonthTypeView(
                variant_id=1,
                name="Классика",
                short_name="Классика",
                calendar_code="C",
            ),
        ),
    )
    planning_service = SimpleNamespace(get_calendar_month=AsyncMock(return_value=month_view))
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    message = SimpleNamespace(edit_reply_markup=AsyncMock(), edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_calendar_format_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarFormatCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarFormatAction.BACK_LIST,
            year=2026,
            month=10,
        ),
        MutableState(),
    )

    planning_service.get_calendar_month.assert_awaited_once_with(1, year=2026, month=10)
    message.edit_reply_markup.assert_awaited_once()
    message.edit_text.assert_not_awaited()
    assert superadmin_tournaments_kb.CALENDAR_FORMAT_HELP_LABEL in inline_keyboard_texts(
        message.edit_reply_markup.await_args.kwargs["reply_markup"]
    )


def test_superadmin_calendar_type_picker_uses_service_version_labels() -> None:
    keyboard = superadmin_tournaments_kb.calendar_type_keyboard(
        options=[
            TournamentCalendarTypeOptionView(variant_id=8, code="bounty_v2", name="Bounty"),
            TournamentCalendarTypeOptionView(variant_id=2, code="classic", name="Классика"),
            TournamentCalendarTypeOptionView(variant_id=9, code="classic_v2", name="Classic"),
            TournamentCalendarTypeOptionView(variant_id=23, code="classic_v3", name="Классика 3"),
            TournamentCalendarTypeOptionView(variant_id=10, code="freezeout_v2", name="Freezeout"),
            TournamentCalendarTypeOptionView(variant_id=11, code="deep_stack", name="Deep Stack"),
            TournamentCalendarTypeOptionView(
                variant_id=12,
                code="white_party",
                name="White Party Tournament",
            ),
        ],
        action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.CREATE_TYPE,
        year=2026,
        month=9,
        row=1,
        day="2026-09-02",
    )

    labels_by_row = [[button.text for button in row] for row in keyboard.inline_keyboard]

    assert labels_by_row[:6] == [
        ["Bounty v2"],
        ["Классика"],
        ["Классика 2"],
        ["Классика 3"],
        ["Freezeout v2"],
        ["Deep Stack"],
    ]
    assert all("_v2" not in label for row in labels_by_row for label in row)


def test_calendar_type_picker_paginates_without_overlap_and_clamps_pages() -> None:
    options = [
        TournamentCalendarTypeOptionView(
            variant_id=index,
            code=f"type_{index}",
            name=f"Format {index:02d}",
            calendar_code=f"T{index}",
        )
        for index in range(1, 15)
    ]

    pages = [
        superadmin_tournaments_kb.calendar_type_keyboard(
            options=options,
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.CREATE_TYPE,
            year=2026,
            month=9,
            row=1,
            day="2026-09-02",
            page=page,
            show_management=True,
        )
        for page in (0, 1, 2, 99)
    ]
    page_labels = [inline_keyboard_texts(keyboard) for keyboard in pages]

    assert page_labels[0][:6] == [f"Format {index:02d}" for index in range(1, 7)]
    assert page_labels[1][:6] == [f"Format {index:02d}" for index in range(7, 13)]
    assert page_labels[2][:2] == ["Format 13", "Format 14"]
    assert page_labels[3] == page_labels[2]
    assert len(set(page_labels[0][:6] + page_labels[1][:6] + page_labels[2][:2])) == 14
    for labels_on_page in page_labels[:3]:
        assert "◀️" in labels_on_page
        assert "▶️" in labels_on_page
        assert superadmin_tournaments_kb.TOURNAMENT_LIST_MANAGEMENT_LABEL in labels_on_page
        assert labels_on_page[-2:] == ["⬅️ Назад", "❌ Отмена"]


def test_tournament_format_management_paginates_first_middle_and_last_pages() -> None:
    formats = [
        TournamentFormatView(
            id=index,
            code=f"type_{index}",
            name=f"Format {index:02d}",
            calendar_code=f"T{index}",
            is_creatable=index % 2 == 0,
        )
        for index in range(1, 15)
    ]

    labels_by_page = [
        inline_keyboard_texts(
            superadmin_tournaments_kb.tournament_format_list_keyboard(
                formats=formats,
                page=page,
            )
        )
        for page in (0, 1, 2)
    ]

    assert [label.split(" ", 1)[1] for label in labels_by_page[0][:6]] == [
        f"T{index} — Format {index:02d}" for index in range(1, 7)
    ]
    assert [label.split(" ", 1)[1] for label in labels_by_page[1][:6]] == [
        f"T{index} — Format {index:02d}" for index in range(7, 13)
    ]
    assert [label.split(" ", 1)[1] for label in labels_by_page[2][:2]] == [
        "T13 — Format 13",
        "T14 — Format 14",
    ]
    assert [next(label for label in labels if "/3" in label) for labels in labels_by_page] == [
        "1/3",
        "2/3",
        "3/3",
    ]


def test_tournament_format_management_uses_canonical_classic_labels_and_heading() -> None:
    formats = [
        TournamentFormatView(
            id=2,
            code="classic",
            name="Классика",
            calendar_code="C",
            is_creatable=False,
        ),
        TournamentFormatView(
            id=9,
            code="classic_v2",
            name="Classic",
            calendar_code="C2",
            is_creatable=False,
        ),
        TournamentFormatView(
            id=23,
            code="classic_v3",
            name="Классика 3",
            calendar_code="C3",
            is_creatable=True,
        ),
    ]

    keyboard = superadmin_tournaments_kb.tournament_format_list_keyboard(
        formats=formats,
        page=0,
    )

    assert inline_keyboard_texts(keyboard)[:3] == [
        "⚪️ C — Классика",
        "⚪️ C2 — Классика 2",
        "🟢 C3 — Классика 3",
    ]
    assert tournament_fmt.tournament_format_list() == "⚙️ Список турниров\n\nВыберите турнир:"


def test_superadmin_calendar_week_buttons_show_full_name_and_registration_count() -> None:
    view = SimpleNamespace(
        year=2026,
        month=8,
        row_number=3,
        days=[
            TournamentCalendarDayView(
                date=date(2026, 8, 12),
                in_month=True,
                tournament=TournamentView(
                    id=1,
                    date=date(2026, 8, 12),
                    tournament_type_id=2,
                    tournament_type_name="Классика",
                    tournament_type_code="classic",
                ),
                registrations_count=4,
            )
        ],
        is_empty=False,
        has_unapproved_tournaments=False,
        has_tournaments=True,
    )

    assert inline_keyboard_texts(superadmin_tournaments_kb.calendar_week_keyboard(view)) == [
        "12 Ср — Классика (4)",
        "⚙️ Настроить шаблон",
        "📣 Опубликовать расписание",
        "⬅️ Назад",
        "❌ Отмена",
    ]


def test_calendar_week_template_editor_is_available_with_or_without_autofill() -> None:
    empty = SimpleNamespace(
        year=2026,
        month=9,
        row_number=5,
        days=[],
        is_empty=True,
        has_unapproved_tournaments=False,
        has_tournaments=False,
    )
    populated = SimpleNamespace(
        **{
            **vars(empty),
            "is_empty": False,
            "has_tournaments": True,
        }
    )

    empty_labels = inline_keyboard_texts(superadmin_tournaments_kb.calendar_week_keyboard(empty))
    populated_labels = inline_keyboard_texts(
        superadmin_tournaments_kb.calendar_week_keyboard(populated)
    )

    assert "✨ Заполнить по шаблону" in empty_labels
    assert "✨ Заполнить по шаблону" not in populated_labels
    assert "⚙️ Настроить шаблон" in empty_labels
    assert "⚙️ Настроить шаблон" in populated_labels


async def test_weekly_template_editor_draft_cancel_and_save_preserve_week_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixed = WeeklyTemplateTypeView(
        variant_id=10,
        code="freeroll",
        name="Freeroll",
        calendar_code="FR",
        is_creatable=True,
    )
    second = WeeklyTemplateTypeView(
        variant_id=11,
        code="bounty_v3",
        name="Bounty",
        calendar_code="B3",
        is_creatable=True,
    )
    template = WeeklyTemplateView(
        days=tuple(
            WeeklyTemplateDayView(
                weekday=weekday,
                tournament_types=(fixed, second) if weekday == 3 else (),
            )
            for weekday in range(7)
        )
    )
    week = SimpleNamespace(
        year=2026,
        month=9,
        row_number=5,
        week_start=date(2026, 9, 28),
        week_end=date(2026, 10, 4),
        days=(),
        is_empty=True,
        has_unapproved_tournaments=False,
        has_tournaments=False,
    )
    planning_service = SimpleNamespace(
        get_weekly_template=AsyncMock(return_value=template),
        list_weekly_template_add_options=AsyncMock(return_value=[fixed, second]),
        replace_weekly_template=AsyncMock(return_value=template),
        get_calendar_week=AsyncMock(return_value=week),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=superadmin_tournaments_kb.WeeklyTemplateAction.OPEN,
            year=2026,
            month=9,
            row=5,
        ),
        state,
    )
    assert state.data["weekly_template_draft"][3] == [10, 11]
    planning_service.replace_weekly_template.assert_not_awaited()

    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=superadmin_tournaments_kb.WeeklyTemplateAction.DOWN,
            weekday=3,
            index=0,
        ),
        state,
    )
    assert state.data["weekly_template_draft"][3] == [11, 10]
    planning_service.replace_weekly_template.assert_not_awaited()

    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=superadmin_tournaments_kb.WeeklyTemplateAction.REMOVE,
            weekday=3,
            index=1,
        ),
        state,
    )
    assert state.data["weekly_template_draft"][3] == [11]
    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=superadmin_tournaments_kb.WeeklyTemplateAction.CLEAR,
            weekday=3,
        ),
        state,
    )
    assert state.data["weekly_template_draft"][3] == []
    planning_service.replace_weekly_template.assert_not_awaited()

    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=superadmin_tournaments_kb.WeeklyTemplateAction.CANCEL,
        ),
        state,
    )
    planning_service.replace_weekly_template.assert_not_awaited()
    planning_service.get_calendar_week.assert_awaited_with(1, year=2026, month=9, row_number=5)

    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=superadmin_tournaments_kb.WeeklyTemplateAction.OPEN,
            year=2026,
            month=9,
            row=5,
        ),
        state,
    )
    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=superadmin_tournaments_kb.WeeklyTemplateAction.SAVE,
        ),
        state,
    )
    planning_service.replace_weekly_template.assert_awaited_once_with(
        1,
        variant_ids_by_weekday={
            weekday: ((10, 11) if weekday == 3 else ()) for weekday in range(7)
        },
    )
    assert state.data == {}


def test_weekly_template_root_uses_four_plus_three_weekday_rows() -> None:
    keyboard = superadmin_tournaments_kb.weekly_template_main_keyboard(
        year=2026,
        month=9,
        row=5,
    )

    assert [[button.text for button in row] for row in keyboard.inline_keyboard] == [
        ["Понедельник", "Вторник", "Среда", "Четверг"],
        ["Пятница", "Суббота", "Воскресенье"],
        [superadmin_tournaments_kb.TOURNAMENT_LIST_MANAGEMENT_LABEL],
        ["✅ Сохранить шаблон"],
        ["❌ Отмена"],
    ]


async def test_manual_create_format_management_returns_to_same_date_and_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    options = [
        TournamentCalendarTypeOptionView(
            variant_id=index,
            code=f"type_{index}",
            name=f"Format {index:02d}",
            calendar_code=f"T{index}",
        )
        for index in range(1, 9)
    ]
    formats = [
        TournamentFormatView(
            id=option.variant_id,
            code=option.code,
            name=option.name,
            calendar_code=option.calendar_code or "?",
            is_creatable=True,
        )
        for option in options
    ]
    planning_service = SimpleNamespace(
        list_tournament_formats=AsyncMock(return_value=formats),
        list_calendar_tournament_type_options=AsyncMock(return_value=options),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_calendar_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.MANAGE_FORMATS,
            year=2026,
            month=9,
            row=1,
            day="2026-09-02",
            page=1,
        ),
        state,
    )

    assert state.data["tournament_format_return"] == {
        "source": "calendar_create",
        "year": 2026,
        "month": 9,
        "row": 1,
        "day": "2026-09-02",
        "page": 1,
    }
    assert superadmin_tournaments_kb.TOURNAMENT_LIST_MANAGEMENT_LABEL not in inline_keyboard_texts(
        message.edit_text.await_args.kwargs["reply_markup"]
    )

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.BACK_TEMPLATE,
        ),
        state,
    )

    returned = message.edit_text.await_args
    assert returned.args[0] == "Выбери тип турнира:"
    returned_labels = inline_keyboard_texts(returned.kwargs["reply_markup"])
    assert returned_labels[:2] == ["Format 07", "Format 08"]
    assert superadmin_tournaments_kb.TOURNAMENT_LIST_MANAGEMENT_LABEL in returned_labels
    management_button = next(
        button
        for row in returned.kwargs["reply_markup"].inline_keyboard
        for button in row
        if button.text == superadmin_tournaments_kb.TOURNAMENT_LIST_MANAGEMENT_LABEL
    )
    assert management_button.callback_data is not None
    assert "2026-09-02" in management_button.callback_data
    assert ":1" in management_button.callback_data
    assert "tournament_format_return" not in state.data

    planning_service.list_calendar_tournament_type_options.return_value = options[:2]
    await superadmin_tournament_handlers.select_tournament_calendar_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.MANAGE_FORMATS,
            year=2026,
            month=9,
            row=1,
            day="2026-09-02",
            page=1,
        ),
        state,
    )
    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.BACK_TEMPLATE,
        ),
        state,
    )
    clamped_labels = inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"])
    assert clamped_labels[:2] == ["Format 01", "Format 02"]
    assert "2/2" not in clamped_labels


async def test_manual_format_management_ignores_stale_weekly_template_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament_format = TournamentFormatView(
        id=21,
        code="satellite_v2",
        name="Satellite",
        calendar_code="S2",
        is_creatable=True,
    )
    planning_service = SimpleNamespace(
        list_tournament_formats=AsyncMock(return_value=[tournament_format]),
        list_calendar_tournament_type_options=AsyncMock(return_value=[]),
        get_tournament_format=AsyncMock(
            return_value=TournamentFormatAvailabilityResultView(
                tournament_format=tournament_format,
                affected_weekdays=(),
            )
        ),
        set_tournament_format_creatable=AsyncMock(),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    stale_draft = {weekday: ([21] if weekday == 6 else []) for weekday in range(7)}
    state = MutableState()
    state.data.update(
        weekly_template_draft=stale_draft,
        weekly_template_context={"year": 2026, "month": 8, "row": 4},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_calendar_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.MANAGE_FORMATS,
            year=2026,
            month=9,
            row=1,
            day="2026-09-02",
            page=0,
        ),
        state,
    )
    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.DISABLE_PREVIEW,
            variant_id=21,
        ),
        state,
    )
    assert "Вс" not in callback.message.edit_text.await_args.args[0]

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.DISABLE_CONFIRM,
            variant_id=21,
        ),
        state,
    )
    assert state.data["weekly_template_draft"] == stale_draft

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.BACK_TEMPLATE,
        ),
        state,
    )
    assert "tournament_format_return" not in state.data
    assert state.data["weekly_template_draft"] == stale_draft


def test_calendar_type_pagination_uses_canonical_display_label_order() -> None:
    options = [
        TournamentCalendarTypeOptionView(
            variant_id=index, code=f"alpha_{index}", name=f"Alpha {index}"
        )
        for index in range(1, 6)
    ] + [
        TournamentCalendarTypeOptionView(variant_id=2, code="bounty_v3", name="Bounty"),
        TournamentCalendarTypeOptionView(variant_id=1, code="bounty_v2", name="Bounty"),
    ]

    first_page = superadmin_tournaments_kb.calendar_type_keyboard(
        options=options,
        action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.CREATE_TYPE,
        year=2026,
        month=9,
        row=1,
        day="2026-09-02",
        page=0,
    )
    second_page = superadmin_tournaments_kb.calendar_type_keyboard(
        options=options,
        action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.CREATE_TYPE,
        year=2026,
        month=9,
        row=1,
        day="2026-09-02",
        page=1,
    )

    assert inline_keyboard_texts(first_page)[5] == "Bounty"
    assert inline_keyboard_texts(second_page)[0] == "Bounty v2"


def test_classic_display_names_remain_adjacent_across_picker_page_boundary() -> None:
    options = [
        TournamentCalendarTypeOptionView(
            variant_id=index,
            code=f"earlier_{index}",
            name=name,
        )
        for index, name in enumerate(("Альфа", "Бета", "Вега", "Гамма", "Дельта"), start=20)
    ] + [
        TournamentCalendarTypeOptionView(variant_id=2, code="classic", name="Классика"),
        TournamentCalendarTypeOptionView(variant_id=9, code="classic_v2", name="Classic"),
        TournamentCalendarTypeOptionView(variant_id=23, code="classic_v3", name="Классика 3"),
    ]

    first_page = superadmin_tournaments_kb.calendar_type_keyboard(
        options=options,
        action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.CREATE_TYPE,
        year=2026,
        month=9,
        row=1,
        day="2026-09-02",
        page=0,
    )
    second_page = superadmin_tournaments_kb.calendar_type_keyboard(
        options=options,
        action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.CREATE_TYPE,
        year=2026,
        month=9,
        row=1,
        day="2026-09-02",
        page=1,
    )

    assert inline_keyboard_texts(first_page)[5] == "Классика"
    assert inline_keyboard_texts(second_page)[0] == "Классика 2"
    assert inline_keyboard_texts(second_page)[1] == "Классика 3"


async def test_calendar_day_renders_empty_state_or_existing_unified_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = TournamentView(
        id=91,
        date=date(2026, 9, 3),
        tournament_type_id=2,
        tournament_type_name="Классика",
        tournament_type_code="classic",
    )
    empty_day = TournamentCalendarDayView(
        date=date(2026, 9, 2),
        in_month=True,
        tournament=None,
    )
    occupied_day = TournamentCalendarDayView(
        date=date(2026, 9, 3),
        in_month=True,
        tournament=tournament,
        registrations_count=4,
        editable_future=True,
    )
    planning_service = SimpleNamespace(
        get_calendar_week=AsyncMock(
            side_effect=[
                SimpleNamespace(days=(empty_day,)),
                SimpleNamespace(days=(occupied_day,)),
            ]
        ),
        get_calendar_tournament_detail=AsyncMock(return_value=object()),
    )
    card = Mock(return_value="UNIFIED TOURNAMENT CARD")
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    monkeypatch.setattr(tournament_fmt, "superadmin_calendar_tournament_card", card)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_tournament_handlers.select_tournament_calendar_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.DAY,
            year=2026,
            month=9,
            row=1,
            day="2026-09-02",
        ),
        state,
    )
    empty_render = message.edit_text.await_args
    assert "На этот день турнир не назначен." in empty_render.args[0]
    assert inline_keyboard_texts(empty_render.kwargs["reply_markup"]) == [
        "➕ Создать турнир",
        "⬅️ Назад",
        "❌ Отмена",
    ]

    await superadmin_tournament_handlers.select_tournament_calendar_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.DAY,
            year=2026,
            month=9,
            row=1,
            day="2026-09-03",
        ),
        state,
    )
    occupied_render = message.edit_text.await_args
    assert occupied_render.args[0] == "UNIFIED TOURNAMENT CARD"
    card.assert_called_once_with(planning_service.get_calendar_tournament_detail.return_value, 4)
    assert inline_keyboard_texts(occupied_render.kwargs["reply_markup"]) == [
        "✏️ Изменить тип",
        "🗑 Удалить турнир",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_tournament_format_detail_action_opens_full_admin_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament_format = TournamentFormatView(
        id=21,
        code="satellite_v2",
        name="Satellite",
        calendar_code="S2",
        is_creatable=True,
        description="Описание формата",
        economy=TournamentEconomyView(
            entry_fee=800,
            entry_stack=30_000,
            addon_fee=1000,
            addon_stack=150_000,
            rebuys=[],
        ),
        rules=TournamentRulesView(
            points_multiplier=Decimal("1"),
            prize_place_multiplier=Decimal("1"),
            prize_place_multiplier_places=None,
            knockout_mode="none",
            supports_bonus_points=False,
        ),
    )
    planning_service = SimpleNamespace(
        get_tournament_format=AsyncMock(
            return_value=TournamentFormatAvailabilityResultView(
                tournament_format=tournament_format,
                affected_weekdays=(),
            )
        )
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    state.data.update(
        weekly_template_draft={weekday: [] for weekday in range(7)},
        weekly_template_context={"year": 2026, "month": 9, "row": 1},
    )
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.DETAIL,
            variant_id=21,
        ),
        state,
    )

    rendered = message.edit_text.await_args.args[0]
    assert "<b>SATELLITE</b>" in rendered
    assert "Описание формата" in rendered
    assert "💵 800 ₽ — 30 000 фишек" in rendered
    assert "🟢 Код формата: S2" in rendered
    assert message.edit_text.await_args.kwargs["parse_mode"] == "HTML"


async def test_tournament_format_navigation_preserves_draft_and_disable_updates_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament_format = TournamentFormatView(
        id=21,
        code="satellite_v2",
        name="Satellite",
        calendar_code="S2",
        is_creatable=True,
    )
    format_view = TournamentFormatAvailabilityResultView(
        tournament_format=tournament_format,
        affected_weekdays=(2,),
    )
    disabled_view = replace(
        format_view,
        tournament_format=replace(tournament_format, is_creatable=False),
    )
    template = WeeklyTemplateView(
        days=tuple(
            WeeklyTemplateDayView(
                weekday=weekday,
                tournament_types=(
                    WeeklyTemplateTypeView(
                        variant_id=10,
                        code="bounty_v3",
                        name="Bounty",
                        calendar_code="B3",
                        is_creatable=True,
                    ),
                )
                if weekday == 2
                else (),
            )
            for weekday in range(7)
        )
    )
    planning_service = SimpleNamespace(
        list_tournament_formats=AsyncMock(return_value=[tournament_format]),
        get_tournament_format=AsyncMock(return_value=format_view),
        set_tournament_format_creatable=AsyncMock(return_value=disabled_view),
        get_weekly_template=AsyncMock(return_value=template),
        list_weekly_template_add_options=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    draft = {
        weekday: ([21, 10] if weekday == 2 else ([21] if weekday == 6 else []))
        for weekday in range(7)
    }
    state.data.update(
        weekly_template_draft=draft,
        weekly_template_context={"year": 2026, "month": 9, "row": 5},
        tournament_format_return={"source": "weekly_template"},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.DISABLE_PREVIEW,
            variant_id=21,
        ),
        state,
    )
    preview_text = callback.message.edit_text.await_args.args[0]
    assert "• Ср" in preview_text
    assert "• Вс" in preview_text
    assert state.data["weekly_template_draft"] == draft

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.DISABLE_CONFIRM,
            variant_id=21,
        ),
        state,
    )
    assert state.data["weekly_template_draft"][2] == [10]
    assert state.data["weekly_template_draft"][6] == []
    assert state.data["weekly_template_context"] == {"year": 2026, "month": 9, "row": 5}

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.BACK_TEMPLATE,
        ),
        state,
    )
    assert state.data["weekly_template_draft"][2] == [10]
    assert "tournament_format_return" not in state.data


async def test_tournament_format_failed_disable_preserves_fsm_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        set_tournament_format_creatable=AsyncMock(side_effect=WeeklyTemplateInvalidError),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    draft = {weekday: ([21] if weekday == 2 else []) for weekday in range(7)}
    state = MutableState()
    state.data.update(
        weekly_template_draft=draft,
        weekly_template_context={"year": 2026, "month": 9, "row": 5},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=None,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.DISABLE_CONFIRM,
            variant_id=21,
        ),
        state,
    )

    assert state.data["weekly_template_draft"] == draft
    callback.answer.assert_awaited_once_with(
        superadmin_tournament_texts.TOURNAMENT_FORMAT_INVALID,
        show_alert=True,
    )


@pytest.mark.parametrize(
    "callback_data",
    [
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.PAGE,
            page=-1,
        ),
        superadmin_tournaments_kb.TournamentFormatCallback(
            action=superadmin_tournaments_kb.TournamentFormatAction.DISABLE_CONFIRM,
            variant_id=0,
        ),
    ],
)
async def test_tournament_format_invalid_callback_preserves_fsm_draft(
    callback_data: superadmin_tournaments_kb.TournamentFormatCallback,
) -> None:
    draft = {weekday: ([21] if weekday == 2 else []) for weekday in range(7)}
    state = MutableState()
    state.data.update(
        weekly_template_draft=draft,
        weekly_template_context={"year": 2026, "month": 9, "row": 5},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=None,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.manage_tournament_formats(
        callback,
        callback_data,
        state,
    )

    assert state.data["weekly_template_draft"] == draft
    callback.answer.assert_awaited_once_with(
        superadmin_tournament_texts.TOURNAMENT_FORMAT_INVALID,
        show_alert=True,
    )


async def test_weekly_autofill_initializes_and_edits_one_off_fsm_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bounty = TournamentCalendarTypeOptionView(
        variant_id=10, code="bounty_v3", name="Bounty", calendar_code="B3"
    )
    freeroll = TournamentCalendarTypeOptionView(
        variant_id=11, code="freeroll", name="Freeroll", calendar_code="FR"
    )
    month_main = TournamentCalendarTypeOptionView(
        variant_id=12,
        code="month_main",
        name="Month Main Tournament",
        calendar_code="MM",
    )
    preview = TournamentCalendarAutofillPreviewView(
        week_start=date(2026, 9, 28),
        week_end=date(2026, 10, 4),
        tournaments=(
            TournamentCalendarCreatePreviewView(date(2026, 9, 30), bounty),
            TournamentCalendarCreatePreviewView(date(2026, 10, 2), freeroll),
        ),
    )
    template = WeeklyTemplateView(
        days=tuple(
            WeeklyTemplateDayView(
                weekday=weekday,
                tournament_types=tuple(
                    item
                    for item in (
                        WeeklyTemplateTypeView(
                            variant_id=option.variant_id,
                            code=option.code,
                            name=option.name,
                            calendar_code=option.calendar_code or "?",
                            is_creatable=True,
                        )
                        for option in (bounty, freeroll, month_main)
                    )
                    if item.variant_id
                    in ({10} if weekday == 2 else {11} if weekday == 4 else set())
                ),
            )
            for weekday in range(7)
        )
    )
    planning_service = SimpleNamespace(
        get_calendar_autofill_preview=AsyncMock(return_value=preview),
        get_weekly_template=AsyncMock(return_value=template),
        list_weekly_template_add_options=AsyncMock(return_value=[month_main]),
        list_calendar_tournament_type_options=AsyncMock(
            return_value=[bounty, freeroll, month_main]
        ),
        create_calendar_autofill_draft=AsyncMock(),
        get_calendar_week=AsyncMock(
            return_value=SimpleNamespace(
                year=2026,
                month=9,
                row_number=5,
                week_start=date(2026, 9, 28),
                week_end=date(2026, 10, 4),
                days=(),
                is_empty=False,
                has_unapproved_tournaments=True,
                has_tournaments=True,
            )
        ),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_tournament_handlers.select_tournament_calendar_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentCalendarCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentCalendarAction.AUTOFILL_PREVIEW,
            year=2026,
            month=9,
            row=5,
        ),
        state,
    )

    assert state.data["weekly_autofill_context"] == {"year": 2026, "month": 9, "row": 5}
    assert state.data["weekly_autofill_draft"] == {
        "2026-09-28": None,
        "2026-09-29": None,
        "2026-09-30": 10,
        "2026-10-01": None,
        "2026-10-02": 11,
        "2026-10-03": None,
        "2026-10-04": None,
    }
    rendered = message.edit_text.await_args
    assert "Пн — —" in rendered.args[0]
    assert "Ср — B3" in rendered.args[0]
    assert [
        [button.text for button in row] for row in rendered.kwargs["reply_markup"].inline_keyboard
    ][:2] == [
        ["Пн", "Вт", "Ср", "Чт"],
        ["Пт", "Сб", "Вс"],
    ]

    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(
            action=superadmin_tournaments_kb.WeeklyAutofillAction.REMOVE,
            weekday=4,
        ),
        state,
    )
    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(
            action=superadmin_tournaments_kb.WeeklyAutofillAction.SELECT,
            weekday=5,
            variant_id=12,
        ),
        state,
    )
    assert state.data["weekly_autofill_draft"]["2026-10-02"] is None
    assert state.data["weekly_autofill_draft"]["2026-10-03"] == 12
    planning_service.create_calendar_autofill_draft.assert_not_awaited()

    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(
            action=superadmin_tournaments_kb.WeeklyAutofillAction.CONFIRM
        ),
        state,
    )
    command = planning_service.create_calendar_autofill_draft.await_args.args[1]
    assert isinstance(command, TournamentCalendarDraftCommand)
    assert [(item.tournament_date, item.variant_id) for item in command.tournaments] == [
        (date(2026, 9, 30), 10),
        (date(2026, 10, 3), 12),
    ]


@pytest.mark.parametrize(
    ("action", "fields"),
    [
        (superadmin_tournaments_kb.WeeklyAutofillAction.DAY, {"weekday": 9}),
        (superadmin_tournaments_kb.WeeklyAutofillAction.PICK_PAGE, {"weekday": 2, "page": -1}),
        (
            superadmin_tournaments_kb.WeeklyAutofillAction.SELECT,
            {"weekday": 2, "tournament_type_id": 999_999},
        ),
    ],
)
async def test_weekly_autofill_invalid_callback_preserves_fsm_draft(
    monkeypatch: pytest.MonkeyPatch,
    action: superadmin_tournaments_kb.WeeklyAutofillAction,
    fields: dict[str, int],
) -> None:
    planning_service = SimpleNamespace(
        list_calendar_tournament_type_options=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    draft = {
        (date(2026, 9, 28) + timedelta(days=offset)).isoformat(): (10 if offset == 2 else None)
        for offset in range(7)
    }
    state = MutableState()
    state.data.update(
        weekly_autofill_draft=dict(draft),
        weekly_autofill_context={"year": 2026, "month": 9, "row": 5},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=None,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(action=action, **fields),
        state,
    )

    assert state.data["weekly_autofill_draft"] == draft
    callback.answer.assert_awaited_once_with(
        superadmin_tournament_texts.WEEKLY_AUTOFILL_INVALID,
        show_alert=True,
    )


def test_weekly_autofill_type_picker_is_paginated_and_back_targets_draft() -> None:
    options = [
        TournamentCalendarTypeOptionView(
            variant_id=index,
            code=f"type_{index}",
            name=f"Type {index}",
            calendar_code=f"T{index}",
        )
        for index in range(1, 8)
    ]

    keyboard = superadmin_tournaments_kb.weekly_autofill_type_keyboard(
        weekday=5,
        options=options,
        page=1,
    )

    assert inline_keyboard_texts(keyboard) == [
        "T6 — Type 6",
        "T7 — Type 7",
        "◀️",
        "2/2",
        "▶️",
        "⬅️ Назад",
    ]
    back = keyboard.inline_keyboard[-1][0]
    assert back.callback_data is not None
    assert "back_main" in back.callback_data


async def test_weekly_autofill_empty_confirm_and_main_back_create_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        create_calendar_autofill_draft=AsyncMock(),
        get_calendar_week=AsyncMock(
            return_value=SimpleNamespace(
                year=2026,
                month=9,
                row_number=5,
                week_start=date(2026, 9, 28),
                week_end=date(2026, 10, 4),
                days=(),
                is_empty=True,
                has_unapproved_tournaments=False,
                has_tournaments=False,
            )
        ),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    state.data.update(
        weekly_autofill_draft={
            (date(2026, 9, 28) + timedelta(days=offset)).isoformat(): None for offset in range(7)
        },
        weekly_autofill_context={"year": 2026, "month": 9, "row": 5},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(
            action=superadmin_tournaments_kb.WeeklyAutofillAction.CONFIRM
        ),
        state,
    )
    planning_service.create_calendar_autofill_draft.assert_not_awaited()
    assert state.data["weekly_autofill_draft"]
    callback.answer.assert_awaited_with(
        superadmin_tournament_texts.WEEKLY_AUTOFILL_EMPTY,
        show_alert=True,
    )

    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(
            action=superadmin_tournaments_kb.WeeklyAutofillAction.BACK_WEEK
        ),
        state,
    )
    assert state.data == {}
    planning_service.create_calendar_autofill_draft.assert_not_awaited()


async def test_weekly_autofill_stale_confirm_preserves_fsm_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        create_calendar_autofill_draft=AsyncMock(side_effect=CalendarTournamentTypeNotFoundError),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    draft = {
        (date(2026, 9, 28) + timedelta(days=offset)).isoformat(): (10 if offset == 2 else None)
        for offset in range(7)
    }
    state = MutableState()
    state.data.update(
        weekly_autofill_draft=dict(draft),
        weekly_autofill_context={"year": 2026, "month": 9, "row": 5},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=None,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(
            action=superadmin_tournaments_kb.WeeklyAutofillAction.CONFIRM
        ),
        state,
    )

    assert state.data["weekly_autofill_draft"] == draft
    callback.answer.assert_awaited_once_with(
        superadmin_tournament_texts.WEEKLY_AUTOFILL_INVALID,
        show_alert=True,
    )


async def test_weekly_autofill_nested_back_and_cancel_preserve_then_clear_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    option = TournamentCalendarTypeOptionView(
        variant_id=10,
        code="freeroll",
        name="Freeroll",
        calendar_code="FR",
    )
    template_item = WeeklyTemplateTypeView(
        variant_id=10,
        code="freeroll",
        name="Freeroll",
        calendar_code="FR",
        is_creatable=True,
    )
    planning_service = SimpleNamespace(
        get_weekly_template=AsyncMock(
            return_value=WeeklyTemplateView(
                days=tuple(
                    WeeklyTemplateDayView(
                        weekday=weekday,
                        tournament_types=(template_item,) if weekday == 2 else (),
                    )
                    for weekday in range(7)
                )
            )
        ),
        list_weekly_template_add_options=AsyncMock(return_value=[]),
        list_calendar_tournament_type_options=AsyncMock(return_value=[option]),
    )
    panel = AsyncMock()
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    monkeypatch.setattr(superadmin_tournament_handlers, "send_superadmin_panel", panel)
    draft = {
        (date(2026, 9, 28) + timedelta(days=offset)).isoformat(): (10 if offset == 2 else None)
        for offset in range(7)
    }
    state = MutableState()
    state.data.update(
        weekly_autofill_draft=dict(draft),
        weekly_autofill_context={"year": 2026, "month": 9, "row": 5},
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    for action in (
        superadmin_tournaments_kb.WeeklyAutofillAction.DAY,
        superadmin_tournaments_kb.WeeklyAutofillAction.PICK,
        superadmin_tournaments_kb.WeeklyAutofillAction.BACK_MAIN,
    ):
        await superadmin_tournament_handlers.edit_weekly_autofill(
            callback,
            superadmin_tournaments_kb.WeeklyAutofillCallback(
                action=action,
                weekday=2,
            ),
            state,
        )
        assert state.data["weekly_autofill_draft"] == draft

    await superadmin_tournament_handlers.edit_weekly_autofill(
        callback,
        superadmin_tournaments_kb.WeeklyAutofillCallback(
            action=superadmin_tournaments_kb.WeeklyAutofillAction.CANCEL
        ),
        state,
    )
    assert state.data == {}
    panel.assert_awaited_once()


def test_weekly_template_add_options_are_paginated() -> None:
    options = [
        TournamentCalendarTypeOptionView(
            variant_id=index, code=f"type_{index}", name=f"Type {index}"
        )
        for index in range(1, 8)
    ]

    keyboard = superadmin_tournaments_kb.weekly_template_add_keyboard(
        weekday=2,
        options=options,
        page=1,
    )
    labels = inline_keyboard_texts(keyboard)

    assert labels[:2] == ["Type 6", "Type 7"]
    assert labels[2:5] == ["◀️", "2/2", "▶️"]
    assert labels[-1] == "⬅️ Назад"


@pytest.mark.parametrize(
    ("action", "callback_fields"),
    [
        (
            superadmin_tournaments_kb.WeeklyTemplateAction.ADD,
            {"weekday": 9, "variant_id": 10},
        ),
        (
            superadmin_tournaments_kb.WeeklyTemplateAction.CLEAR,
            {"weekday": -1},
        ),
        (
            superadmin_tournaments_kb.WeeklyTemplateAction.ITEM,
            {"weekday": 3, "index": 99},
        ),
        (
            superadmin_tournaments_kb.WeeklyTemplateAction.ADD,
            {"weekday": 3, "variant_id": 999_999},
        ),
    ],
)
async def test_weekly_template_invalid_callback_does_not_mutate_fsm_draft(
    monkeypatch: pytest.MonkeyPatch,
    action: superadmin_tournaments_kb.WeeklyTemplateAction,
    callback_fields: dict[str, int],
) -> None:
    option = TournamentCalendarTypeOptionView(variant_id=10, code="freeroll", name="Freeroll")
    planning_service = SimpleNamespace(
        list_weekly_template_add_options=AsyncMock(return_value=[option]),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    draft = {weekday: ([10] if weekday == 3 else []) for weekday in range(7)}
    state = MutableState()
    state.data.update(
        weekly_template_draft=draft,
        weekly_template_context={"year": 2026, "month": 9, "row": 5},
    )
    before = {weekday: list(type_ids) for weekday, type_ids in draft.items()}
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=None,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.edit_weekly_template(
        callback,
        superadmin_tournaments_kb.WeeklyTemplateCallback(
            action=action,
            **callback_fields,
        ),
        state,
    )

    assert state.data["weekly_template_draft"] == before
    callback.answer.assert_awaited_once_with(
        superadmin_tournament_texts.WEEKLY_TEMPLATE_INVALID,
        show_alert=True,
    )


def test_parse_result_manual_value() -> None:
    assert (
        admin_result_handlers.parse_result_manual_value(
            "17",
            field=admin_results_kb.AdminResultField.KNOCKOUTS,
        )
        == 17
    )
    assert (
        admin_result_handlers.parse_result_manual_value(
            "10",
            field=admin_results_kb.AdminResultField.BIG_KNOCKOUTS,
        )
        == 10
    )
    assert (
        admin_result_handlers.parse_result_manual_value(
            "5",
            field=admin_results_kb.AdminResultField.PLACE,
        )
        == 5
    )


def test_parse_result_manual_value_rejects_place_outside_top_five() -> None:
    with pytest.raises(ValueError):
        admin_result_handlers.parse_result_manual_value(
            "6",
            field=admin_results_kb.AdminResultField.PLACE,
        )


def first_code_block_lines(text: str) -> list[str]:
    return text.split("```", maxsplit=2)[1].strip("\n").splitlines()


def test_admin_result_players_hide_ids_and_empty_places() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Классика")
    players = [
        TournamentResultPlayerView(
            player_id=252,
            display_name="Тест Игрок",
            place=None,
            knockouts_count=0,
            big_knockouts_count=0,
        ),
        TournamentResultPlayerView(
            player_id=108,
            display_name="Илларионов Александр",
            place=2,
            knockouts_count=0,
            big_knockouts_count=0,
        ),
    ]
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=players,
        knockout_mode="none",
    )
    page = Page(items=players, page=0, page_size=6, total_items=2)

    text = result_fmt.players_table(results, page)
    assert text.startswith("Игроки турнира\nВоскресенье, 19 июля — Классика\n\nИгроки: 2")
    assert "В " + "работе" not in text
    table_lines = first_code_block_lines(text)
    assert table_lines[0] == "№ Игрок"
    assert "КО" not in text
    assert "БКО" not in text
    assert "Бонус" not in text
    assert "2 Илларионов" in text
    assert "Тест Игрок" not in text
    buttons = [
        button.text
        for row in admin_results_kb.admin_result_players_keyboard(results, page).inline_keyboard
        for button in row
    ]
    assert buttons == [
        "Тест Игрок",
        "Илларионов Александр: 2️⃣",
        "❌ Отмена",
    ]


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "0"),
        (1, "1"),
        (Decimal("1.4"), "1"),
        (Decimal("1.5"), "2"),
        (Decimal("2.5"), "3"),
        (Decimal("88.49"), "88"),
        (Decimal("88.50"), "89"),
        (Decimal("1347.5"), "1348"),
        (1.5, "2"),
    ],
)
def test_common_points_formatter_uses_half_up_rounding(
    value: object,
    expected: str,
) -> None:
    assert fmt_common.points(value) == expected


def test_admin_result_players_show_empty_state_without_entered_results() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Классика")
    players = [
        TournamentResultPlayerView(
            player_id=252,
            display_name="Тест Игрок",
            place=None,
            knockouts_count=0,
            big_knockouts_count=0,
        )
    ]
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=players,
        knockout_mode="none",
    )
    page = Page(items=players, page=0, page_size=6, total_items=1)

    text = result_fmt.players_table(results, page)
    assert "Игроки: 1" in text
    assert "В " + "работе" not in text
    assert first_code_block_lines(text)[0] == "№ Игрок"
    assert "Тест Игрок" not in text


def test_admin_result_player_buttons_show_entered_knockouts_and_place() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    players = [
        TournamentResultPlayerView(
            player_id=108,
            display_name="Илларионов Александр",
            place=2,
            knockouts_count=3,
            big_knockouts_count=1,
        ),
        TournamentResultPlayerView(
            player_id=252,
            display_name="Тест Игрок",
            place=None,
            knockouts_count=0,
            big_knockouts_count=0,
        ),
    ]
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=players,
        knockout_mode="small_big",
    )
    page = Page(items=players, page=0, page_size=6, total_items=2)

    buttons = [
        button.text
        for row in admin_results_kb.admin_result_players_keyboard(results, page).inline_keyboard
        for button in row
    ]

    assert buttons == [
        "Илларионов Александр: 2️⃣ | 👑🥊 х1 | 🥊 х3",
        "Тест Игрок",
        "❌ Отмена",
    ]


def test_admin_result_root_keyboard_has_data_photos_combinations_cancel_only() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[],
        knockout_mode="small_big",
        photo_count=2,
    )

    assert result_fmt.management_root(results).startswith("🏁 Внести результаты\n\n")
    assert inline_keyboard_texts(admin_results_kb.admin_result_root_keyboard(results)) == [
        "🏁 Внести данные",
        "📸 Фотографии",
        "🃏 Комбинации вечера",
        "❌ Отмена",
    ]


def test_admin_combinations_preview_preserves_four_of_a_kind_rank() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    view = TournamentCombinationsView(
        tournament=tournament,
        combinations=[
            TournamentCombinationView(
                id=1,
                tournament_id=tournament.id,
                player_id=108,
                display_name="Агафонов Павел",
                combination_type="four_of_a_kind",
                rank="K",
            )
        ],
        players=[],
    )

    assert "Агафонов Павел — Каре королей" in result_fmt.combinations_root(view)


def test_admin_result_data_keyboard_has_players_back_cancel_without_photo_actions() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Илларионов Александр",
                place=None,
                knockouts_count=0,
                big_knockouts_count=0,
            )
        ],
        knockout_mode="small_big",
        photo_count=2,
    )
    page = Page(items=results.players, page=0, page_size=6, total_items=1)

    buttons = inline_keyboard_texts(
        admin_results_kb.admin_result_players_keyboard(
            results,
            page,
            back_callback=admin_results_kb.AdminResultMenuCallback(
                action=admin_results_kb.AdminResultMenuAction.ROOT,
                tournament_id=results.tournament.id,
            ),
        )
    )

    assert buttons == ["Илларионов Александр", "⬅️ Назад", "❌ Отмена"]


def test_admin_result_photo_menu_buttons_for_empty_and_existing_photos() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    empty_results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[],
        knockout_mode="small_big",
        photo_count=0,
    )
    filled_results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[],
        knockout_mode="small_big",
        photo_count=2,
    )
    back_callback = admin_results_kb.AdminResultMenuCallback(
        action=admin_results_kb.AdminResultMenuAction.ROOT,
        tournament_id=tournament.id,
    )

    assert inline_keyboard_texts(
        admin_results_kb.admin_result_photo_menu_keyboard(
            empty_results,
            back_callback=back_callback,
        )
    ) == ["📸 Добавить фото", "⬅️ Назад", "❌ Отмена"]
    assert inline_keyboard_texts(
        admin_results_kb.admin_result_photo_menu_keyboard(
            filled_results,
            back_callback=back_callback,
        )
    ) == [
        "📸 Добавить фото",
        "🖼 Посмотреть фото (2)",
        "🗑 Удалить все фото",
        "⬅️ Назад",
        "❌ Отмена",
    ]


def test_admin_result_players_show_place_only_table_for_classic() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Классика")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=255,
                display_name="Тест Игрок 4",
                place=2,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=1,
                display_name="Дима Боченков",
                place=4,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=252,
                display_name="Тест Игрок 1",
                place=1,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=258,
                display_name="Тест Игрок 7",
                place=5,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=108,
                display_name="Илларионов Александр",
                place=None,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
        ],
        knockout_mode="none",
    )

    page = Page(items=results.players, page=0, page_size=6, total_items=5)
    text = result_fmt.players_table(results, page)

    table_lines = first_code_block_lines(text)
    assert table_lines[0] == "№ Игрок"
    assert "КО" not in text
    assert "БКО" not in text
    assert "Бонус" not in text
    assert "1 Тест Игрок 1" in text
    assert "2 Тест Игрок 4" in text
    assert "4 Дима Боченков" in text
    assert "5 Тест Игрок 7" in text
    assert "Илларионов Александр" not in text
    assert all(len(line) <= result_fmt.MAX_TABLE_WIDTH for line in table_lines)


def test_admin_result_players_show_required_place_slots() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Классика")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=1,
                display_name="Первый",
                place=1,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=2,
                display_name="Четвертый",
                place=4,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=3,
                display_name="Без результата",
                place=None,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=4,
                display_name="КО без места",
                place=None,
                knockouts_count=3,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=5,
                display_name="Пятый",
                place=5,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
        ],
        knockout_mode="small",
    )
    page = Page(items=results.players, page=0, page_size=6, total_items=5)

    text = result_fmt.players_table(results, page)

    assert "1 Первый" in text
    assert "2 НЕ ВВЕДЕНО" in text
    assert "3 НЕ ВВЕДЕНО" in text
    assert "4 Четвертый" in text
    assert "5 Пятый" in text
    assert "— КО без места" in text
    assert "Без результата" not in text


def test_admin_result_players_add_knockout_columns_for_bounty() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=1,
                display_name="Игрок КО",
                place=None,
                knockouts_count=4,
                big_knockouts_count=1,
            ),
            TournamentResultPlayerView(
                player_id=2,
                display_name="Игрок БКО",
                place=None,
                knockouts_count=1,
                big_knockouts_count=2,
            ),
            TournamentResultPlayerView(
                player_id=3,
                display_name="Игрок Место",
                place=3,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
            TournamentResultPlayerView(
                player_id=4,
                display_name="Игрок Много КО",
                place=None,
                knockouts_count=7,
                big_knockouts_count=1,
            ),
        ],
        knockout_mode="small_big",
    )

    page = Page(items=results.players, page=0, page_size=6, total_items=4)
    text = result_fmt.players_table(results, page)

    table_lines = first_code_block_lines(text)
    assert table_lines[0] == "№ Игрок          КО БКО"
    assert "🥊" not in table_lines[0]
    assert "👑" not in table_lines[0]
    assert "Бонус" not in text
    assert "3 Игрок Место" in text
    assert "— Игрок БКО" in text
    assert "Игрок КО" in text
    assert "Игрок Много КО" in text
    assert all(len(line) <= result_fmt.MAX_TABLE_WIDTH for line in table_lines)


def test_admin_result_players_add_bonus_only_when_supported() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Классика")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Илларионов Александр",
                place=None,
                knockouts_count=0,
                big_knockouts_count=0,
            )
        ],
        knockout_mode="small",
        supports_bonus_points=True,
    )
    page = Page(items=results.players, page=0, page_size=6, total_items=1)

    text = result_fmt.players_table(results, page)
    assert first_code_block_lines(text)[0] == "№ Игрок      КО Бонус"
    assert "КО" in text
    assert "Бонус" in text
    assert "БКО" not in text
    assert "Илларионов Александр" not in text


def test_result_table_uses_35_character_budget_and_21_character_name_cap() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    exact_cap_name = "ABCDEFGHIJKLMNOPQRSTU"
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name=exact_cap_name,
                place=1,
                knockouts_count=4,
                big_knockouts_count=1,
                tournament_points=Decimal("735"),
                knockout_points=Decimal("60"),
            )
        ],
        knockout_mode="small_big",
    )

    lines = first_code_block_lines(result_fmt.closed_tournament(results))

    assert result_fmt.MAX_TABLE_WIDTH == 35
    assert result_fmt.MAX_PLAYER_NAME_WIDTH == 21
    assert lines[0] == "№ Игрок                 КО БКО Очки"
    assert exact_cap_name in lines[1]
    assert all(len(line) <= result_fmt.MAX_TABLE_WIDTH for line in lines)


def test_result_table_shrinks_name_width_for_bonus_columns() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Mystery Bounty", "mystery_bounty")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Александр Очень Длинное Имя",
                place=1,
                knockouts_count=4,
                big_knockouts_count=0,
                bonus_points=7,
                tournament_points=Decimal("100"),
            )
        ],
        knockout_mode="small",
        supports_bonus_points=True,
    )

    lines = first_code_block_lines(result_fmt.closed_tournament(results))

    assert lines[0] == "№ Игрок               КО Бонус Очки"
    assert "Александр Очень Дл…" in lines[1]
    assert all(len(line) <= result_fmt.MAX_TABLE_WIDTH for line in lines)


def test_result_table_does_not_stretch_short_names_to_full_budget() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Сос",
                place=None,
                knockouts_count=2,
                big_knockouts_count=0,
                tournament_points=Decimal("30"),
            )
        ],
        knockout_mode="small_big",
    )

    lines = first_code_block_lines(result_fmt.closed_tournament(results))

    assert lines[0] == "№ Игрок КО БКО Очки"
    assert lines[1] == "— Сос    2   0   30"
    assert all(len(line) <= result_fmt.MAX_TABLE_WIDTH for line in lines)


def test_mystery_bounty_result_ui_uses_knockouts_and_bonus_without_big_knockouts() -> None:
    tournament = tournament_view(
        125,
        date(2026, 7, 19),
        5,
        "Mystery Bounty",
        "mystery_bounty",
    )
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=2200,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Илларионов Александр",
                place=1,
                knockouts_count=3,
                big_knockouts_count=2,
                bonus_points=7,
                tournament_points=Decimal("100"),
            ),
            TournamentResultPlayerView(
                player_id=109,
                display_name="Пустой",
                place=None,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
        ],
        knockout_mode="small",
        supports_bonus_points=True,
    )
    page = Page(items=results.players, page=0, page_size=6, total_items=2)

    text = result_fmt.players_table(results, page)
    field_buttons = inline_keyboard_texts(
        admin_results_kb.admin_result_player_fields_keyboard(
            results,
            results.players[0],
            page=0,
        )
    )
    close_preview = result_fmt.closed_tournament(results)

    assert "КО" in text
    assert "БКО" not in text
    assert "Бонус" in text
    assert "1 Илларионов" in text
    assert "2 НЕ ВВЕДЕНО" in text
    assert field_buttons == ["🥊 КО", "➕ Бонус", "🏁 Место", "❌ Отмена"]
    assert "КО" in close_preview
    assert "БКО" not in close_preview
    assert "Бонус" in close_preview
    assert "Очки" in close_preview


def test_admin_close_tournament_formatters_show_fund_and_game_tables() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Илларионов Александр",
                place=2,
                knockouts_count=3,
                big_knockouts_count=1,
                bonus_points=5,
                tournament_points=Decimal("1000.50"),
                knockout_points=Decimal("105"),
            ),
            TournamentResultPlayerView(
                player_id=252,
                display_name="Тест Игрок",
                place=None,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
        ],
        knockout_mode="small_big",
        supports_bonus_points=True,
    )

    card = result_fmt.close_tournament_card(results)
    confirmation = result_fmt.close_tournament_confirmation(results, 1800)
    closed = result_fmt.closed_tournament(results)

    assert result_fmt.tournament_fund_prompt() == "Введите фонд турнира."
    assert result_fmt.tournament_fund_error_prompt() == (
        "Фонд турнира должен быть положительным целым числом, кратным 10.\n\nВведите фонд турнира."
    )
    assert "Введите фонд турнира?" in card
    assert "№ Игрок                КО БКО Бонус" in card
    assert "Бонус" in card
    assert "🥊" not in first_code_block_lines(card)[0]
    assert "Фонд турнира: 1800" in confirmation
    assert "После подтверждения будут рассчитаны рейтинговые очки" in confirmation
    assert "✅ Турнир закрыт" in closed
    assert "№ Игрок           КО БКО Бонус Очки" in closed
    assert "Бонус" in closed
    assert "Очки" in closed
    assert "1111" in closed
    assert "1110.5" not in closed
    assert "Тест Игрок" not in card
    assert "Тест Игрок" not in confirmation
    assert "Тест Игрок" not in closed
    assert all(len(line) <= result_fmt.MAX_TABLE_WIDTH for line in first_code_block_lines(card))
    assert all(len(line) <= result_fmt.MAX_TABLE_WIDTH for line in first_code_block_lines(closed))


def test_admin_close_tournament_fund_input_keyboard_has_back_and_cancel() -> None:
    keyboard = superadmin_tournament_close_kb.admin_close_tournament_card_keyboard(
        tournament_id=125,
        page=0,
    )

    assert inline_keyboard_texts(keyboard) == ["⬅️ Назад", "❌ Отмена"]


def test_admin_close_tournament_nested_keyboards_show_back() -> None:
    keyboards = [
        superadmin_tournament_close_kb.admin_close_tournament_card_keyboard(
            tournament_id=125,
            page=0,
        ),
        superadmin_tournament_close_kb.admin_close_tournament_fund_error_keyboard(
            tournament_id=125,
            page=0,
        ),
        superadmin_tournament_close_kb.admin_close_tournament_confirmation_keyboard(
            tournament_id=125,
            page=0,
        ),
    ]

    for keyboard in keyboards:
        assert "⬅️ Назад" in inline_keyboard_texts(keyboard)
        assert "❌ Отмена" in inline_keyboard_texts(keyboard)


def test_closed_correction_keyboards_are_separate_from_publish_flow() -> None:
    tournament = tournament_view(125, date(2026, 8, 22), 1, "Double Double")
    page = Page(items=[tournament], page=0, page_size=6, total_items=1)
    root = superadmin_tournament_close_kb.admin_close_tournament_list_keyboard(
        Page(items=[], page=0, page_size=6, total_items=0),
    )
    listing = superadmin_tournament_close_kb.admin_closed_correction_tournament_list_keyboard(page)
    card = superadmin_tournament_close_kb.admin_closed_correction_card_keyboard(
        tournament_id=125,
        page=0,
    )

    assert "✏️ Править закрытый турнир" not in inline_keyboard_texts(root)
    assert inline_keyboard_texts(listing)[:1] == ["22.08 — Double Double"]
    assert inline_keyboard_texts(card) == [
        "👥 Игроки",
        "📊 Результаты",
        "💰 Фонд",
        "✅ Завершить исправление",
        "⬅️ Назад",
        "❌ Отмена",
    ]
    assert "📣 Опубликовать результаты" not in inline_keyboard_texts(card)


def test_closed_correction_player_replacement_keyboards() -> None:
    tournament = tournament_view(125, date(2026, 8, 22), 1, "Double Double")
    player = TournamentResultPlayerView(
        player_id=10,
        display_name="Старый игрок",
        place=1,
        knockouts_count=0,
        big_knockouts_count=0,
    )
    candidate = SimpleNamespace(id=20, display_name="Новый игрок")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1000,
        players=[player],
    )

    fields = superadmin_tournament_close_kb.admin_closed_result_player_fields_keyboard(
        results,
        player,
        page=0,
    )
    search = superadmin_tournament_close_kb.admin_closed_replacement_search_results_keyboard(
        tournament_id=125,
        page=0,
        current_player_id=10,
        players=[candidate],
    )
    confirmation = superadmin_tournament_close_kb.admin_closed_replacement_confirmation_keyboard(
        tournament_id=125,
        page=0,
        current_player_id=10,
        new_player_id=20,
    )

    assert "🔁 Заменить игрока" in inline_keyboard_texts(fields)
    assert inline_keyboard_texts(search) == ["Новый игрок", "⬅️ Назад", "❌ Отмена"]
    assert inline_keyboard_texts(confirmation) == ["✅ Заменить", "⬅️ Назад", "❌ Отмена"]


def _closed_bonus_draft(*, bonus_points: int = 200) -> ClosedTournamentCorrectionDraftView:
    original = (
        TournamentResultSnapshotItemView(
            player_id=10,
            display_name="Игрок 1",
            place=1,
            knockouts_count=2,
            big_knockouts_count=0,
            bonus_points=200,
            result_id=100,
        ),
        TournamentResultSnapshotItemView(
            player_id=20,
            display_name="Игрок 2",
            place=2,
            knockouts_count=1,
            big_knockouts_count=0,
            bonus_points=0,
            result_id=200,
        ),
    )
    proposed = (
        replace(original[0], bonus_points=bonus_points),
        replace(original[1], knockouts_count=3),
    )
    return ClosedTournamentCorrectionDraftView(
        tournament_id=125,
        original_tournament_fund=1000,
        proposed_tournament_fund=1200,
        original_results=original,
        proposed_results=proposed,
    )


def _closed_bonus_results(*, bonus_points: int = 200) -> TournamentResultsView:
    return TournamentResultsView(
        tournament=tournament_view(125, date(2026, 8, 22), 1, "Bounty"),
        tournament_fund=1200,
        players=[
            TournamentResultPlayerView(
                player_id=10,
                display_name="Игрок 1",
                place=1,
                knockouts_count=2,
                big_knockouts_count=0,
                bonus_points=bonus_points,
            ),
            TournamentResultPlayerView(
                player_id=20,
                display_name="Игрок 2",
                place=2,
                knockouts_count=3,
                big_knockouts_count=0,
            ),
        ],
        knockout_mode="small",
        supports_bonus_points=True,
    )


async def test_closed_correction_bonus_uses_manual_input_without_number_buttons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draft = _closed_bonus_draft()
    results = _closed_bonus_results()
    service = SimpleNamespace(
        get_closed_tournament_draft_results=AsyncMock(return_value=results),
    )
    monkeypatch.setattr(superadmin_close_handlers, "correction_service", service)
    state = MutableState()
    await state.update_data(
        closed_correction_draft_125=(
            superadmin_close_handlers.ClosedTournamentCorrectionService.correction_draft_to_payload(
                draft
            )
        )
    )
    message = SimpleNamespace(message_id=55, edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.select_closed_result_field(
        callback,
        superadmin_tournament_close_kb.AdminClosedResultFieldCallback(
            action=superadmin_tournament_close_kb.AdminClosedResultFieldAction.OPEN,
            tournament_id=125,
            page=2,
            player_id=10,
            field=superadmin_tournament_close_kb.AdminClosedResultField.BONUS,
        ),
        state,
    )

    assert state.state == AdminResultStates.entering_closed_result_bonus_value
    assert state.data["closed_bonus_tournament_id"] == 125
    assert state.data["closed_bonus_player_id"] == 10
    assert state.data["closed_bonus_page"] == 2
    assert state.data["closed_bonus_prompt_message_id"] == 55
    assert message.edit_text.await_args.args[0] == "Введи бонусные очки числом."
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "🧹 Очистить",
        "⬅️ Назад",
        "❌ Отмена",
    ]
    buttons = [
        button
        for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    clear_callback = superadmin_tournament_close_kb.AdminClosedResultValueCallback.unpack(
        buttons[0].callback_data or ""
    )
    back_callback = superadmin_tournament_close_kb.AdminClosedResultValueCallback.unpack(
        buttons[1].callback_data or ""
    )
    assert clear_callback.action == (
        superadmin_tournament_close_kb.AdminClosedResultValueAction.SET
    )
    assert clear_callback.value == 0
    assert back_callback.action == (
        superadmin_tournament_close_kb.AdminClosedResultValueAction.BACK
    )


def test_closed_correction_non_bonus_fields_keep_inline_value_keyboards() -> None:
    for field, expected_values in (
        (superadmin_tournament_close_kb.AdminClosedResultField.KNOCKOUTS, range(1, 16)),
        (superadmin_tournament_close_kb.AdminClosedResultField.BIG_KNOCKOUTS, range(1, 16)),
        (superadmin_tournament_close_kb.AdminClosedResultField.PLACE, range(1, 6)),
    ):
        keyboard = superadmin_tournament_close_kb.admin_closed_result_value_keyboard(
            tournament_id=125,
            page=0,
            player_id=10,
            field=field,
        )
        labels = inline_keyboard_texts(keyboard)
        assert labels[: len(expected_values)] == [str(value) for value in expected_values]


async def test_closed_correction_bonus_back_preserves_draft_and_exits_input_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    draft = _closed_bonus_draft()
    results = _closed_bonus_results()
    service = SimpleNamespace(
        get_closed_tournament_draft_results=AsyncMock(return_value=results),
    )
    monkeypatch.setattr(superadmin_close_handlers, "correction_service", service)
    state = MutableState()
    payload = (
        superadmin_close_handlers.ClosedTournamentCorrectionService.correction_draft_to_payload(
            draft
        )
    )
    await state.set_state(AdminResultStates.entering_closed_result_bonus_value)
    await state.update_data(closed_correction_draft_125=payload)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.select_closed_result_value(
        callback,
        superadmin_tournament_close_kb.AdminClosedResultValueCallback(
            action=superadmin_tournament_close_kb.AdminClosedResultValueAction.BACK,
            tournament_id=125,
            page=2,
            player_id=10,
            field=superadmin_tournament_close_kb.AdminClosedResultField.BONUS,
        ),
        state,
    )

    assert state.state is None
    assert state.data["closed_correction_draft_125"] == payload
    assert "Игрок 1" in message.edit_text.await_args.args[0]


@pytest.mark.parametrize("value", [0, 15, 16, 200, 275, 1000])
async def test_closed_correction_bonus_accepts_any_nonnegative_integer(
    monkeypatch: pytest.MonkeyPatch,
    value: int,
) -> None:
    draft = _closed_bonus_draft()
    updated = _closed_bonus_draft(bonus_points=value)
    results = _closed_bonus_results(bonus_points=value)
    service = SimpleNamespace(
        update_closed_tournament_draft_result_field=AsyncMock(return_value=updated),
        get_closed_tournament_draft_results=AsyncMock(return_value=results),
    )
    monkeypatch.setattr(superadmin_close_handlers, "correction_service", service)
    state = MutableState()
    await state.set_state(AdminResultStates.entering_closed_result_bonus_value)
    await state.update_data(
        closed_correction_draft_125=(
            superadmin_close_handlers.ClosedTournamentCorrectionService.correction_draft_to_payload(
                draft
            )
        ),
        closed_bonus_tournament_id=125,
        closed_bonus_player_id=10,
        closed_bonus_page=2,
        closed_bonus_label="Бонус",
        closed_bonus_prompt_message_id=55,
    )
    bot = SimpleNamespace(delete_message=AsyncMock())
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text=str(value),
        answer=AsyncMock(),
        bot=bot,
        chat=SimpleNamespace(id=100),
    )

    await superadmin_close_handlers.enter_closed_result_bonus_value(message, state)

    service.update_closed_tournament_draft_result_field.assert_awaited_once_with(
        1,
        draft,
        player_id=10,
        field=superadmin_close_handlers.ResultField.BONUS,
        value=value,
    )
    stored = (
        superadmin_close_handlers.ClosedTournamentCorrectionService.correction_draft_from_payload(
            state.data["closed_correction_draft_125"]
        )
    )
    assert stored == updated
    assert stored.proposed_tournament_fund == 1200
    assert stored.proposed_results[1].knockouts_count == 3
    assert state.state is None
    bot.delete_message.assert_awaited_once_with(chat_id=100, message_id=55)
    assert message.answer.await_args_list[0].args[0] == "Результат сохранен."
    assert "Бонус" in message.answer.await_args_list[1].args[0]


@pytest.mark.parametrize("value", ["-1", "1.5", "текст", ""])
async def test_closed_correction_invalid_bonus_keeps_draft_and_input_state(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    draft = _closed_bonus_draft()
    service = SimpleNamespace(
        update_closed_tournament_draft_result_field=AsyncMock(),
    )
    monkeypatch.setattr(superadmin_close_handlers, "correction_service", service)
    state = MutableState()
    payload = (
        superadmin_close_handlers.ClosedTournamentCorrectionService.correction_draft_to_payload(
            draft
        )
    )
    await state.set_state(AdminResultStates.entering_closed_result_bonus_value)
    await state.update_data(
        closed_correction_draft_125=payload,
        closed_bonus_tournament_id=125,
        closed_bonus_player_id=10,
        closed_bonus_page=2,
        closed_bonus_label="Бонус",
    )
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text=value or None,
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.enter_closed_result_bonus_value(message, state)

    service.update_closed_tournament_draft_result_field.assert_not_awaited()
    assert state.data["closed_correction_draft_125"] == payload
    assert state.state == AdminResultStates.entering_closed_result_bonus_value
    assert message.answer.await_args.args[0] == "Бонус должен быть неотрицательным числом."
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "🧹 Очистить",
        "⬅️ Назад",
        "❌ Отмена",
    ]


def test_close_tournament_tables_hide_disabled_columns_for_classic() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Классика")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Илларионов Александр",
                place=1,
                knockouts_count=3,
                big_knockouts_count=1,
                tournament_points=Decimal("900"),
            )
        ],
        knockout_mode="none",
        supports_bonus_points=False,
    )

    card = result_fmt.close_tournament_card(results)
    closed = result_fmt.closed_tournament(results)

    assert first_code_block_lines(card)[0] == "№ Игрок"
    assert "КО" not in card
    assert "БКО" not in card
    assert "Бонус" not in card
    closed_header = closed.split("```")[1].splitlines()[1]
    assert "№" in closed_header
    assert "Игрок" in closed_header
    assert "Очки" in closed_header
    assert "КО" not in closed
    assert "БКО" not in closed
    assert "Бонус" not in closed


def test_admin_result_player_field_and_value_keyboards() -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 6, "Boss Bounty")
    player = TournamentResultPlayerView(
        player_id=108,
        display_name="Илларионов Александр",
        place=None,
        knockouts_count=0,
        big_knockouts_count=0,
    )
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[player],
        knockout_mode="small_big",
    )

    field_buttons = [
        button.text
        for row in admin_results_kb.admin_result_player_fields_keyboard(
            results,
            player,
            page=0,
        ).inline_keyboard
        for button in row
    ]
    assert field_buttons == [
        "🥊 КО",
        "👑🥊 Босс КО",
        "🏁 Место",
        "❌ Отмена",
    ]
    assert (
        admin_result_handlers.result_field_name(admin_results_kb.AdminResultField.BIG_KNOCKOUTS)
        == "Босс КО"
    )
    assert result_fmt.field_prompt(player, "Босс КО") == "Илларионов Александр\n\nВыбери Босс КО:"
    assert admin_result_text.ADMIN_RESULTS_MANUAL_VALUE_PROMPTS["big"] == (
        "Введи количество Босс КО числом."
    )
    assert admin_result_text.ADMIN_RESULTS_INVALID_MANUAL_VALUE["big"] == (
        "Босс КО должно быть неотрицательным числом."
    )

    value_rows = admin_results_kb.admin_result_value_keyboard(
        tournament_id=125,
        page=0,
        player_id=108,
        field=admin_results_kb.AdminResultField.KNOCKOUTS,
    ).inline_keyboard
    assert [[button.text for button in row] for row in value_rows] == [
        ["1", "2", "3", "4", "5"],
        ["6", "7", "8", "9", "10"],
        ["11", "12", "13", "14", "15"],
        ["⌨️ Ввести руками"],
        ["⬅️ Назад"],
        ["❌ Отмена"],
    ]

    place_rows = admin_results_kb.admin_result_value_keyboard(
        tournament_id=125,
        page=0,
        player_id=108,
        field=admin_results_kb.AdminResultField.PLACE,
        occupied_places={2, 5},
    ).inline_keyboard
    assert [[button.text for button in row] for row in place_rows] == [
        ["1", "✔️ 2", "3", "4", "✔️ 5"],
        ["⬅️ Назад"],
        ["❌ Отмена"],
    ]


def test_tournament_label_fallback_is_unknown_tournament() -> None:
    known = tournament_view(125, date(2026, 7, 19), 2, "Weekly Deep Stack")
    unknown = tournament_view(126, date(2026, 7, 20), 999, None)

    assert tournament_fmt.label(known) == "Воскресенье, 19 июля — Weekly Deep Stack"
    assert tournament_fmt.label(unknown) == "Понедельник, 20 июля — Неопределённый турнир"


def test_check_in_summary_empty_tournament() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_count=0,
        registered_checked_in_count=0,
        walk_in_count=0,
        checked_in_count=0,
    )

    assert check_in_fmt.summary(view) == (
        "✅ Чек-ин на турнир\n"
        "Воскресенье, 9 августа — Баунти турнир\n\n"
        "Зарегистрировано: 0\n"
        "Из них пришло: 0\n\n"
        "Пришло без регистрации: 0\n\n"
        "Всего в турнире: 0\n\n"
        "Выбери тип игрока:"
    )


def test_check_in_summary_mixed_sources() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_count=3,
        registered_checked_in_count=2,
        walk_in_count=1,
        checked_in_count=3,
    )

    rendered = check_in_fmt.summary(view)

    assert "Зарегистрировано: 3" in rendered
    assert "Из них пришло: 2" in rendered
    assert "Пришло без регистрации: 1" in rendered
    assert "Всего в турнире: 3" in rendered
    assert "Ещё не отмечены" not in rendered


def test_check_in_summary_shows_superadmin_late_override_hint() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_count=1,
        registered_checked_in_count=0,
        walk_in_count=0,
        checked_in_count=0,
        is_superadmin_late_override=True,
    )

    rendered = check_in_fmt.summary(view)

    assert "Обычное окно чекина закрыто." in rendered
    assert "Для суперадмина доступен ручной чекин до закрытия турнира." in rendered


def test_checked_in_players_empty_state() -> None:
    view = SimpleNamespace(players=[], total_count=0)

    assert check_in_fmt.checked_in_players(view) == (
        "✅ Уже отметились\n\nПока никто не прошёл check-in.\n\nВсего: 0"
    )


def test_checked_in_players_list_hides_internal_ids() -> None:
    view = SimpleNamespace(
        players=[
            SimpleNamespace(player_id=101, telegram_id=1001, display_name="Иван"),
            SimpleNamespace(player_id=102, telegram_id=None, display_name="Пётр"),
        ],
        total_count=2,
    )

    rendered = check_in_fmt.checked_in_players(view)

    assert rendered == "✅ Уже отметились\n\n1. Иван\n2. Пётр\n\nВсего: 2"
    assert "101" not in rendered
    assert "1001" not in rendered


def test_check_in_success_message_is_shared_and_hides_internal_ids() -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    user = SimpleNamespace(
        id=108,
        telegram_id=1001,
        display_name="Черепаха",
    )

    rendered = check_in_fmt.admin_success(tournament, user)

    assert rendered == (
        "✅ Игрок добавлен в турнир\n\nЧерепаха\nВоскресенье, 9 августа — Баунти турнир"
    )
    assert "108" not in rendered
    assert "1001" not in rendered


def test_check_in_tournament_picker_message_hides_listing_and_ids() -> None:
    page = Page(
        items=[
            tournament_view(139, date(2026, 8, 26), 1, "Классика"),
            tournament_view(155, date(2026, 8, 25), 2, "Mystery Bounty"),
        ],
        page=0,
        page_size=6,
        total_items=2,
    )

    rendered = check_in_fmt.tournament_list(page)

    assert rendered == "Выбери турнир:"
    assert "139" not in rendered
    assert "155" not in rendered
    assert "Классика" not in rendered
    assert "Mystery Bounty" not in rendered


def test_check_in_tournament_picker_buttons_use_date_and_type_not_id() -> None:
    page = Page(
        items=[
            tournament_view(139, date(2026, 8, 26), 1, "Классика"),
            tournament_view(155, date(2026, 8, 25), 2, "Mystery Bounty"),
        ],
        page=0,
        page_size=6,
        total_items=2,
    )

    keyboard = admin_check_in_kb.admin_check_in_tournament_list_keyboard(page)

    assert inline_keyboard_texts(keyboard) == [
        "26.08 — Классика",
        "25.08 — Mystery Bounty",
        "❌ Отмена",
    ]
    assert [len(row) for row in keyboard.inline_keyboard] == [1, 1, 1]
    first_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[0][0].callback_data or ""
    )
    assert first_callback.action == admin_check_in_kb.AdminCheckInAction.OPEN_TOURNAMENT
    assert first_callback.tournament_id == 139


def test_check_in_tournament_picker_pagination_stays_functional() -> None:
    page = Page(
        items=[
            tournament_view(index, date(2026, 8, index), 1, f"Турнир {index}")
            for index in range(7, 13)
        ],
        page=1,
        page_size=6,
        total_items=12,
    )

    rendered = check_in_fmt.tournament_list(page)
    keyboard = admin_check_in_kb.admin_check_in_tournament_list_keyboard(page)

    assert rendered == "Выбери турнир:\n\n7-12 из 12"
    assert inline_keyboard_texts(keyboard)[-3:] == ["⬅️", "7-12 из 12", "❌ Отмена"]
    previous_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[-2][0].callback_data or ""
    )
    assert previous_callback.action == admin_check_in_kb.AdminCheckInAction.PAGE_TOURNAMENTS
    assert previous_callback.page == 0


def test_check_in_main_keyboard_labels_and_checked_in_count() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        checked_in_count=16,
    )

    keyboard = admin_check_in_kb.admin_check_in_keyboard(view)

    assert inline_keyboard_texts(keyboard) == [
        "✅ Зарегистрированный",
        "👤 Играл ранее",
        "🆕 Новый игрок",
        "👥 Уже отметились (16)",
        "❌ Отмена",
    ]
    checked_in_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[3][0].callback_data or ""
    )
    assert checked_in_callback.action == admin_check_in_kb.AdminCheckInAction.SHOW_CHECKED_IN


def test_check_in_main_keyboard_hides_unchecked_registered_players() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        checked_in_count=1,
        registered_candidates=[
            CheckInCandidateView(
                user_id=10,
                display_name="Анна",
                is_pre_registered=True,
                is_checked_in=False,
            ),
            CheckInCandidateView(
                user_id=11,
                display_name="Иван",
                is_pre_registered=True,
                is_checked_in=False,
            ),
        ],
    )

    keyboard = admin_check_in_kb.admin_check_in_keyboard(view)

    assert inline_keyboard_texts(keyboard) == [
        "✅ Зарегистрированный",
        "👤 Играл ранее",
        "🆕 Новый игрок",
        "👥 Уже отметились (1)",
        "❌ Отмена",
    ]
    assert "Анна" not in inline_keyboard_texts(keyboard)
    assert "Иван" not in inline_keyboard_texts(keyboard)


def test_check_in_registered_candidates_screen_shows_available_players() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_candidates=[
            CheckInCandidateView(
                user_id=10,
                display_name="Анна",
                is_pre_registered=True,
                is_checked_in=False,
            ),
            CheckInCandidateView(
                user_id=11,
                display_name="Иван",
                is_pre_registered=True,
                is_checked_in=False,
            ),
        ],
    )

    page = Page(items=view.registered_candidates, page=0, page_size=6, total_items=2)
    keyboard = admin_check_in_kb.admin_registered_candidates_keyboard(
        tournament_id=view.tournament.id,
        page=page,
    )

    assert check_in_fmt.registered_candidates(page) == "Выбери зарегистрированного игрока:"
    assert inline_keyboard_texts(keyboard) == [
        "🔎 Найти зарегистрированного",
        "Анна",
        "Иван",
        "↩️ Назад",
        "❌ Отмена",
    ]
    search_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[0][0].callback_data or ""
    )
    assert search_callback.action == admin_check_in_kb.AdminCheckInAction.SEARCH_REGISTERED
    first_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[1][0].callback_data or ""
    )
    assert first_callback.action == admin_check_in_kb.AdminCheckInAction.CONFIRM_REGISTERED
    assert first_callback.player_id == 10


def test_check_in_registered_candidates_search_button_is_first_on_each_page() -> None:
    candidates = [
        CheckInCandidateView(
            user_id=index,
            display_name=f"Игрок {index}",
            is_pre_registered=True,
            is_checked_in=False,
        )
        for index in range(1, 9)
    ]
    first_page = Page(items=candidates[:6], page=0, page_size=6, total_items=len(candidates))
    second_page = Page(items=candidates[6:], page=1, page_size=6, total_items=len(candidates))

    first_keyboard = admin_check_in_kb.admin_registered_candidates_keyboard(
        tournament_id=125,
        page=first_page,
    )
    second_keyboard = admin_check_in_kb.admin_registered_candidates_keyboard(
        tournament_id=125,
        page=second_page,
    )

    assert inline_keyboard_texts(first_keyboard)[0] == "🔎 Найти зарегистрированного"
    assert inline_keyboard_texts(second_keyboard)[0] == "🔎 Найти зарегистрированного"
    assert inline_keyboard_texts(first_keyboard)[-4:] == ["1-6 из 8", "➡️", "↩️ Назад", "❌ Отмена"]
    assert inline_keyboard_texts(second_keyboard)[-4:] == [
        "⬅️",
        "7-8 из 8",
        "↩️ Назад",
        "❌ Отмена",
    ]
    next_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        first_keyboard.inline_keyboard[-3][1].callback_data or ""
    )
    assert next_callback.action == admin_check_in_kb.AdminCheckInAction.PAGE_REGISTERED
    assert next_callback.page == 1


def test_check_in_registered_candidates_empty_state() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_candidates=[],
    )

    page = Page(items=[], page=0, page_size=6, total_items=0)
    keyboard = admin_check_in_kb.admin_registered_candidates_keyboard(
        tournament_id=view.tournament.id,
        page=page,
    )

    assert check_in_fmt.registered_candidates(page) == "Нет зарегистрированных игроков для чекина."
    assert inline_keyboard_texts(keyboard) == ["↩️ Назад", "❌ Отмена"]


def test_check_in_main_keyboard_shows_zero_checked_in_count() -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        checked_in_count=0,
    )

    keyboard = admin_check_in_kb.admin_check_in_keyboard(view)

    assert "👥 Уже отметились (0)" in inline_keyboard_texts(keyboard)


def test_check_in_input_prompt_keyboard_has_back_to_main() -> None:
    keyboard = admin_check_in_kb.admin_check_in_cancel_keyboard(tournament_id=125)

    assert inline_keyboard_texts(keyboard) == ["⬅️ Назад", "❌ Отмена"]
    back_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[0][0].callback_data or ""
    )
    assert back_callback.action == admin_check_in_kb.AdminCheckInAction.BACK_TO_TOURNAMENT


def test_check_in_registered_search_results_back_returns_to_input() -> None:
    keyboard = admin_check_in_kb.admin_check_in_search_results_keyboard(
        tournament_id=125,
        players=[],
        action=admin_check_in_kb.AdminCheckInAction.CONFIRM_REGISTERED,
        back_action=admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH,
    )

    assert inline_keyboard_texts(keyboard) == ["↩️ Назад", "❌ Отмена"]
    back_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[0][0].callback_data or ""
    )
    assert back_callback.action == admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH


def test_check_in_existing_search_results_back_returns_to_input() -> None:
    keyboard = admin_check_in_kb.admin_check_in_search_results_keyboard(
        tournament_id=125,
        players=[],
        action=admin_check_in_kb.AdminCheckInAction.CONFIRM_EXISTING,
        back_action=admin_check_in_kb.AdminCheckInAction.DATABASE_SEARCH,
    )

    back_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[0][0].callback_data or ""
    )
    assert back_callback.action == admin_check_in_kb.AdminCheckInAction.DATABASE_SEARCH


def test_check_in_empty_search_back_returns_to_input() -> None:
    keyboard = admin_check_in_kb.admin_check_in_empty_search_keyboard(
        tournament_id=125,
        search_action=admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH,
    )

    assert inline_keyboard_texts(keyboard) == ["🔍 Искать снова", "↩️ Назад", "❌ Отмена"]
    back_callback = admin_check_in_kb.AdminCheckInCallback.unpack(
        keyboard.inline_keyboard[1][0].callback_data or ""
    )
    assert back_callback.action == admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH


async def test_place_only_result_player_opens_place_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 7, 19), 2, "Классика")
    target_player = TournamentResultPlayerView(
        player_id=108,
        display_name="Илларионов Александр",
        place=None,
        knockouts_count=0,
        big_knockouts_count=0,
    )
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=1800,
        players=[
            target_player,
            TournamentResultPlayerView(
                player_id=252,
                display_name="Тест Игрок",
                place=2,
                knockouts_count=0,
                big_knockouts_count=0,
            ),
        ],
        knockout_mode="none",
    )
    service = SimpleNamespace(get_tournament_results=AsyncMock(return_value=results))
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock(), edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    state = SimpleNamespace(clear=AsyncMock())

    await admin_result_handlers.select_result_player(
        callback,
        admin_results_kb.AdminResultPlayerCallback(
            action=admin_results_kb.AdminResultPlayerAction.OPEN,
            tournament_id=125,
            page=0,
            player_id=108,
        ),
        state,
    )

    state.clear.assert_awaited_once()
    callback.answer.assert_awaited_once()
    message.delete.assert_awaited_once()
    message.edit_text.assert_not_awaited()
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "\n".join(
        [
            "Игрок: Илларионов Александр",
            "",
            "Место: —",
        ]
    )
    assert [
        button.text
        for row in message.answer.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ] == ["🏁 Место", "⬅️ Назад", "❌ Отмена"]


def admin_player(
    player_id: int,
    telegram_id: int,
    role: UserRole = UserRole.ADMIN,
) -> UserView:
    return UserView(
        id=player_id,
        telegram_id=telegram_id,
        display_name=f"Админ {player_id}",
        status=UserStatus.ACTIVE,
        role=role,
    )


def tournament_view(
    tournament_id: int,
    tournament_date: date,
    tournament_type_id: int,
    tournament_type_name: str | None = None,
    tournament_type_code: str | None = None,
) -> TournamentView:
    return TournamentView(
        id=tournament_id,
        date=tournament_date,
        tournament_type_id=tournament_type_id,
        tournament_type_name=tournament_type_name,
        tournament_type_code=tournament_type_code,
    )


def publication_preview(
    tournament: TournamentView,
    *,
    tournament_fund: int = 15000,
    photos: list[object] | None = None,
) -> TournamentResultPublicationView:
    return TournamentResultPublicationView(
        tournament=tournament,
        tournament_fund=tournament_fund,
        places=[
            TournamentPublicationPlaceView(
                place=1,
                display_name="Илларионов Александр",
                total_points=Decimal("42"),
            )
        ],
        top_knockouters=[],
        combinations=[],
        photos=[] if photos is None else photos,
        destinations=[
            TournamentPublicationDestinationView(
                destination_type="group",
                chat_id=300,
                already_published=False,
            )
        ],
        content_hash="test-content-hash",
    )


def keyboard_texts(reply_markup: object) -> list[str]:
    return [button.text for row in reply_markup.keyboard for button in row]


def keyboard_rows(reply_markup: object) -> list[list[str]]:
    return [[button.text for button in row] for row in reply_markup.keyboard]


def inline_keyboard_texts(reply_markup: object) -> list[str]:
    return [button.text for row in reply_markup.inline_keyboard for button in row]


class MutableState:
    def __init__(self) -> None:
        self.data: dict[str, object] = {}
        self.state: object | None = None
        self.clear = AsyncMock(side_effect=self._clear)
        self.set_state = AsyncMock(side_effect=self._set_state)
        self.set_data = AsyncMock(side_effect=self._set_data)
        self.update_data = AsyncMock(side_effect=self._update_data)
        self.get_data = AsyncMock(side_effect=self._get_data)
        self.get_state = AsyncMock(side_effect=self._get_state)

    async def _clear(self) -> None:
        self.data.clear()
        self.state = None

    async def _set_state(self, state: object) -> None:
        self.state = state

    async def _update_data(self, **kwargs: object) -> None:
        self.data.update(kwargs)

    async def _set_data(self, data: dict[str, object]) -> None:
        self.data = dict(data)

    async def _get_data(self) -> dict[str, object]:
        return dict(self.data)

    async def _get_state(self) -> object | None:
        return self.state


def registration_candidate(player_id: int, score: int) -> RegistrationCandidateView:
    return RegistrationCandidateView(
        user=UserView(
            id=player_id,
            telegram_id=None,
            display_name=f"Исторический {player_id}",
            status=UserStatus.ACTIVE,
            role=UserRole.PLAYER,
        ),
        score=score,
        reason=f"имя похоже на {score}%",
    )


def registration_review(player_id: int) -> RegistrationReviewView:
    return RegistrationReviewView(
        request=RegistrationRequestView(
            id=player_id,
            telegram_id=1000 + player_id,
            request_type="new_player",
            status="pending",
            requested_display_name=f"Игрок {player_id}",
            requested_link_name=None,
            candidate_user_id=None,
            created_at="27.07.2026 12:00",
        ),
        candidates=[],
    )


def registration_review_outcome(
    *,
    request: RegistrationRequestView,
    decision: RegistrationReviewDecision,
    user: UserView | None,
    reviewer: UserView,
    recipients: list[UserView],
) -> RegistrationReviewOutcomeView:
    pending_request = RegistrationRequestView(
        id=request.id,
        telegram_id=request.telegram_id,
        request_type=request.request_type,
        status="pending",
        requested_display_name=request.requested_display_name,
        requested_link_name=request.requested_link_name,
        candidate_user_id=request.candidate_user_id,
        created_at=request.created_at,
    )
    return RegistrationReviewOutcomeView(
        decision=decision,
        review=RegistrationReviewView(request=pending_request, candidates=[]),
        request=request,
        user=user,
        reviewer=reviewer,
        notification_recipients=recipients,
    )


def registrations_overview(
    *,
    registered_user_count: int = 0,
    pending_count: int = 0,
    tournament_count: int = 0,
) -> RegistrationsOverviewView:
    tournaments = []
    if tournament_count:
        tournaments.append(
            TournamentRegistrationCountView(
                tournament_id=1,
                date=date(2026, 8, 19),
                tournament_type_name="Баунти",
                registrations_count=tournament_count,
            )
        )
    return RegistrationsOverviewView(
        registered_user_count=registered_user_count,
        pending_user_registration_count=pending_count,
        active_tournament_registration_count=tournament_count,
        tournaments=tournaments,
    )


def tournament_registrations_detail(
    *,
    tournament_id: int = 1,
) -> TournamentRegistrationsDetailView:
    return TournamentRegistrationsDetailView(
        tournament_id=tournament_id,
        date=date(2026, 8, 22),
        tournament_type_name="Double Double",
        players=[
            TournamentRegistrationPlayerView(user_id=2, display_name="Иван Иванов"),
            TournamentRegistrationPlayerView(user_id=3, display_name="Пётр Петров"),
        ],
    )


async def test_admin_check_in_registered_user_flow_creates_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'telegram_check_in.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        config = ScoringConfig()
        session.add(config)
        await session.flush()
        await seed_tournament_types_async(session)
        season = Season(
            name="Test season",
            scoring_config_id=config.id,
            starts_at=date(2026, 7, 1),
            ends_at=None,
        )
        admin = build_player(
            telegram_id=100,
            display_name="Админ Первый",
            status=UserStatus.ACTIVE,
            role=UserRole.ADMIN,
        )
        registered_user = build_player(
            telegram_id=101,
            display_name="Игрок Админ",
            status=UserStatus.ACTIVE,
            role=UserRole.SUPERADMIN,
            gender=UserGender.MALE,
        )
        session.add_all([season, admin, registered_user])
        await session.flush()
        tournament = Tournament(
            season_id=season.id,
            scoring_config_id=season.scoring_config_id,
            tournament_type_id=tournament_type_id("classic"),
            date=date(2026, 7, 9),
            status=TournamentStatus.ACTIVE,
        )
        session.add(tournament)
        await session.flush()
        session.add(
            TournamentRegistration(
                tournament_id=tournament.id,
                player_id=registered_user.id,
            )
        )
        await session.commit()
        tournament_id = tournament.id
        registered_user_id = registered_user.id

    service = TournamentCheckInService(
        session_factory,
        clock=FixedClock(datetime(2026, 7, 9, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    try:
        open_message = SimpleNamespace(
            from_user=SimpleNamespace(id=100),
            answer=AsyncMock(),
        )

        await admin_check_in_handlers.show_admin_check_in(open_message)

        opened_text = open_message.answer.await_args.args[0]
        assert "Зарегистрировано: 1" in opened_text
        assert "Из них пришло: 0" in opened_text
        assert "Пришло без регистрации: 0" in opened_text
        assert "Всего в турнире: 0" in opened_text
        assert "Игрок Админ" not in inline_keyboard_texts(
            open_message.answer.await_args.kwargs["reply_markup"]
        )

        state = MutableState()
        search_prompt_message = SimpleNamespace(edit_text=AsyncMock())
        search_prompt_callback = SimpleNamespace(
            from_user=SimpleNamespace(id=100),
            message=search_prompt_message,
            answer=AsyncMock(),
        )
        await admin_check_in_handlers.select_check_in_action(
            search_prompt_callback,
            admin_check_in_kb.AdminCheckInCallback(
                action=admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH,
                tournament_id=tournament_id,
            ),
            state,
        )

        search_prompt_message.edit_text.assert_awaited_once()
        assert search_prompt_message.edit_text.await_args.args[0] == (
            "Выбери зарегистрированного игрока:"
        )
        assert inline_keyboard_texts(
            search_prompt_message.edit_text.await_args.kwargs["reply_markup"]
        )[:2] == ["🔎 Найти зарегистрированного", "Игрок Админ"]

        confirmation_message = SimpleNamespace(edit_text=AsyncMock())
        confirmation_callback = SimpleNamespace(
            from_user=SimpleNamespace(id=100),
            message=confirmation_message,
            answer=AsyncMock(),
        )
        await admin_check_in_handlers.select_check_in_action(
            confirmation_callback,
            admin_check_in_kb.AdminCheckInCallback(
                action=admin_check_in_kb.AdminCheckInAction.CONFIRM_REGISTERED,
                tournament_id=tournament_id,
                player_id=registered_user_id,
            ),
            state,
        )

        confirmation_message.edit_text.assert_awaited_once()
        assert (
            "Добавить Игрок Админ в сегодняшний турнир?"
            in (confirmation_message.edit_text.await_args.args[0])
        )
        assert inline_keyboard_texts(
            confirmation_message.edit_text.await_args.kwargs["reply_markup"]
        ) == ["✅ Подтвердить", "↩️ Назад", "❌ Отмена"]

        final_message = SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock())
        final_callback = SimpleNamespace(
            from_user=SimpleNamespace(id=100),
            message=final_message,
            answer=AsyncMock(),
            bot=SimpleNamespace(send_message=AsyncMock()),
        )
        await admin_check_in_handlers.select_check_in_action(
            final_callback,
            admin_check_in_kb.AdminCheckInCallback(
                action=admin_check_in_kb.AdminCheckInAction.ADD_REGISTERED,
                tournament_id=tournament_id,
                player_id=registered_user_id,
            ),
            state,
        )

        final_callback.answer.assert_awaited_once_with("Результат сохранен.")
        final_message.edit_text.assert_awaited_once()
        assert "✅ Игрок добавлен в турнир" in final_message.edit_text.await_args.args[0]
        assert "Игрок Админ" in final_message.edit_text.await_args.args[0]
        final_message.answer.assert_awaited_once()
        assert "Из них пришло: 1" in final_message.answer.await_args.args[0]
        assert "Всего в турнире: 1" in final_message.answer.await_args.args[0]
        async with session_factory() as session:
            results = list((await session.execute(select(TournamentResult))).scalars())
            registration = (
                await session.execute(
                    select(TournamentRegistration).where(
                        TournamentRegistration.tournament_id == tournament_id,
                        TournamentRegistration.player_id == registered_user_id,
                    )
                )
            ).scalar_one_or_none()
        assert len(results) == 1
        assert results[0].tournament_id == tournament_id
        assert results[0].player_id == registered_user_id
        assert results[0].source == TournamentResultSource.REGISTERED
        assert registration is not None
    finally:
        await engine.dispose()


async def test_check_in_database_search_clears_prompt_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(search_users=AsyncMock(return_value=[]))
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    await state.set_state(AdminResultStates.entering_database_check_in_search)
    await state.update_data(check_in_tournament_id=125, check_in_prompt_message_id=77)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Черепаха",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.enter_database_check_in_search(message, state)

    message.bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=100,
        message_id=77,
        reply_markup=None,
    )
    service.search_users.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
        query="Черепаха",
    )


async def test_check_in_new_player_clears_prompt_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    service = SimpleNamespace(
        find_new_player_candidates=AsyncMock(return_value=("черепаха", [], False)),
        get_new_user_check_in_confirmation=AsyncMock(return_value=(tournament, "Черепаха")),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    await state.set_state(AdminResultStates.entering_new_check_in_player)
    await state.update_data(check_in_tournament_id=125, check_in_prompt_message_id=77)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Черепаха",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.enter_new_check_in_player(message, state)

    message.bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=100,
        message_id=77,
        reply_markup=None,
    )
    assert state.state == AdminResultStates.confirming_new_check_in_player
    assert state.data["check_in_tournament_id"] == 125
    assert state.data["new_check_in_display_name"] == "Черепаха"
    assert message.answer.await_args.args[0] == check_in_fmt.unknown_gender(
        SimpleNamespace(display_name="Черепаха")
    )
    actions = [
        admin_check_in_kb.AdminCheckInCallback.unpack(button.callback_data).action
        for row in message.answer.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert actions == [
        admin_check_in_kb.AdminCheckInAction.SET_GENDER_FEMALE,
        admin_check_in_kb.AdminCheckInAction.SET_GENDER_MALE,
        admin_check_in_kb.AdminCheckInAction.SKIP_GENDER,
        admin_check_in_kb.AdminCheckInAction.CANCEL,
    ]
    assert all(action.value != "create_new" for action in actions)


@pytest.mark.parametrize(
    ("action", "expected_gender"),
    [
        (admin_check_in_kb.AdminCheckInAction.SKIP_GENDER, None),
        (admin_check_in_kb.AdminCheckInAction.SET_GENDER_FEMALE, UserGender.FEMALE),
    ],
)
async def test_check_in_no_candidate_name_flows_through_gender_to_correct_tournament(
    monkeypatch: pytest.MonkeyPatch,
    action: admin_check_in_kb.AdminCheckInAction,
    expected_gender: UserGender | None,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    user = UserView(10, None, "Новая Игрок", UserStatus.ACTIVE, UserRole.PLAYER, expected_gender)
    result = CheckInResultView(tournament=tournament, user=user, created=True)
    view = SimpleNamespace(
        tournament=tournament,
        registered_count=0,
        registered_checked_in_count=0,
        walk_in_count=1,
        checked_in_count=1,
    )
    service = SimpleNamespace(
        find_new_player_candidates=AsyncMock(return_value=("новая игрок", [], False)),
        get_new_user_check_in_confirmation=AsyncMock(return_value=(tournament, "Новая Игрок")),
        create_user_and_check_in=AsyncMock(return_value=result),
        get_check_in=AsyncMock(return_value=view),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    await state.update_data(check_in_tournament_id=125)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Новая Игрок",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.enter_new_check_in_player(message, state)

    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
        bot=SimpleNamespace(send_message=AsyncMock()),
    )
    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=action,
            tournament_id=125,
            player_id=0,
        ),
        state,
    )

    service.create_user_and_check_in.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
        display_name="Новая Игрок",
        gender=expected_gender,
    )
    service.get_check_in.assert_awaited_once_with(actor_user_id=1, tournament_id=125)
    assert state.state is None
    assert state.data == {}


async def test_check_in_similar_candidate_can_be_selected_and_checked_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    candidate = UserView(
        10,
        None,
        "Похожий Игрок",
        UserStatus.ACTIVE,
        UserRole.PLAYER,
        UserGender.MALE,
    )
    decision = SimpleNamespace(tournament=tournament, user=candidate, active_rewards=())
    result = CheckInResultView(tournament=tournament, user=candidate, created=True)
    view = SimpleNamespace(
        tournament=tournament,
        registered_count=0,
        registered_checked_in_count=0,
        walk_in_count=1,
        checked_in_count=1,
    )
    service = SimpleNamespace(
        find_new_player_candidates=AsyncMock(return_value=("похожий", [candidate], False)),
        get_new_user_check_in_confirmation=AsyncMock(return_value=(tournament, "Похожий")),
        get_existing_user_check_in_decision=AsyncMock(return_value=decision),
        complete_user_check_in=AsyncMock(return_value=result),
        get_check_in=AsyncMock(return_value=view),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    await state.update_data(check_in_tournament_id=125)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Похожий",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.enter_new_check_in_player(message, state)
    candidate_actions = [
        admin_check_in_kb.AdminCheckInCallback.unpack(button.callback_data)
        for row in message.answer.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert any(
        item.action == admin_check_in_kb.AdminCheckInAction.CONFIRM_EXISTING
        and item.player_id == 10
        and item.tournament_id == 125
        for item in candidate_actions
    )

    confirmation_message = SimpleNamespace(edit_text=AsyncMock())
    await admin_check_in_handlers.select_check_in_action(
        SimpleNamespace(
            from_user=SimpleNamespace(id=100),
            message=confirmation_message,
            answer=AsyncMock(),
        ),
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.CONFIRM_EXISTING,
            tournament_id=125,
            player_id=10,
        ),
        state,
    )
    final_callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
        bot=SimpleNamespace(send_message=AsyncMock()),
    )
    await admin_check_in_handlers.select_check_in_action(
        final_callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.ADD_EXISTING,
            tournament_id=125,
            player_id=10,
        ),
        state,
    )

    service.complete_user_check_in.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
        user_id=10,
        gender_decision=CheckInGenderDecision.KEEP,
    )


async def test_check_in_similar_candidate_confirm_new_opens_shared_gender_step(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    candidate = UserView(10, None, "Похожий Игрок", UserStatus.ACTIVE, UserRole.PLAYER)
    service = SimpleNamespace(
        find_new_player_candidates=AsyncMock(return_value=("новый", [candidate], False)),
        get_new_user_check_in_confirmation=AsyncMock(return_value=(tournament, "Новый Игрок")),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    await state.update_data(check_in_tournament_id=125)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Новый Игрок",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )
    await admin_check_in_handlers.enter_new_check_in_player(message, state)

    callback_message = SimpleNamespace(edit_text=AsyncMock())
    await admin_check_in_handlers.select_check_in_action(
        SimpleNamespace(
            from_user=SimpleNamespace(id=100),
            message=callback_message,
            answer=AsyncMock(),
        ),
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.CONFIRM_NEW,
            tournament_id=125,
        ),
        state,
    )

    actions = [
        admin_check_in_kb.AdminCheckInCallback.unpack(button.callback_data).action
        for row in callback_message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert actions == [
        admin_check_in_kb.AdminCheckInAction.SET_GENDER_FEMALE,
        admin_check_in_kb.AdminCheckInAction.SET_GENDER_MALE,
        admin_check_in_kb.AdminCheckInAction.SKIP_GENDER,
        admin_check_in_kb.AdminCheckInAction.CANCEL,
    ]
    assert state.data["check_in_tournament_id"] == 125
    assert state.data["new_check_in_display_name"] == "Новый Игрок"


async def test_check_in_unknown_gender_shown_before_registered_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    user = UserView(10, 101, "Анна", UserStatus.ACTIVE, UserRole.PLAYER)
    decision = SimpleNamespace(tournament=tournament, user=user, active_rewards=())
    service = SimpleNamespace(
        get_registered_check_in_decision=AsyncMock(return_value=decision),
        check_in_user=AsyncMock(),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.CONFIRM_REGISTERED,
            tournament_id=125,
            player_id=10,
        ),
        MutableState(),
    )

    service.check_in_user.assert_not_awaited()
    callback.message.edit_text.assert_awaited_once()
    assert callback.message.edit_text.await_args.args[0] == (
        "У игрока не указан пол.\n\nАнна\n\nВыбери:"
    )
    assert inline_keyboard_texts(callback.message.edit_text.await_args.kwargs["reply_markup"]) == [
        "👩 Женский",
        "👨 Мужской",
        "❓ Не указывать",
        "❌ Отмена",
    ]


async def test_check_in_gender_decision_uses_atomic_completion_contract(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    user = UserView(10, 101, "Анна", UserStatus.ACTIVE, UserRole.PLAYER, UserGender.FEMALE)
    result = CheckInResultView(tournament=tournament, user=user, created=True)
    view = SimpleNamespace(
        tournament=tournament,
        registered_count=1,
        registered_checked_in_count=1,
        walk_in_count=0,
        checked_in_count=1,
    )
    check_in_service = SimpleNamespace(
        complete_user_check_in=AsyncMock(return_value=result),
        get_check_in=AsyncMock(return_value=view),
        get_user_check_in_decision=AsyncMock(
            return_value=SimpleNamespace(
                tournament=tournament,
                user=user,
                active_rewards=(),
            )
        ),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", check_in_service)
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
        bot=SimpleNamespace(send_message=AsyncMock()),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.SET_GENDER_FEMALE,
            tournament_id=125,
            player_id=10,
        ),
        MutableState(),
    )

    check_in_service.complete_user_check_in.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
        user_id=10,
        gender_decision=CheckInGenderDecision.FEMALE,
    )
    callback.message.edit_text.assert_awaited_once()
    assert "✅ Игрок добавлен в турнир" in callback.message.edit_text.await_args.args[0]


async def test_check_in_new_user_created_after_gender_skip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    user = UserView(10, None, "Новая Игрок", UserStatus.ACTIVE, UserRole.PLAYER)
    result = CheckInResultView(tournament=tournament, user=user, created=True)
    view = SimpleNamespace(
        tournament=tournament,
        registered_count=0,
        registered_checked_in_count=0,
        walk_in_count=1,
        checked_in_count=1,
    )
    service = SimpleNamespace(
        create_user_and_check_in=AsyncMock(return_value=result),
        get_check_in=AsyncMock(return_value=view),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    await state.update_data(new_check_in_display_name="Новая Игрок")
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()),
        answer=AsyncMock(),
        bot=SimpleNamespace(send_message=AsyncMock()),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.SKIP_GENDER,
            tournament_id=125,
            player_id=0,
        ),
        state,
    )

    service.create_user_and_check_in.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
        display_name="Новая Игрок",
        gender=None,
    )
    assert state.state is None
    assert state.data == {}


async def test_check_in_input_back_returns_to_main_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_count=1,
        registered_checked_in_count=0,
        walk_in_count=0,
        checked_in_count=0,
    )
    service = SimpleNamespace(get_check_in=AsyncMock(return_value=view))
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = SimpleNamespace(clear=AsyncMock())
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.BACK_TO_TOURNAMENT,
            tournament_id=125,
        ),
        state,
    )

    state.clear.assert_awaited_once()
    service.get_check_in.assert_awaited_once_with(actor_user_id=1, tournament_id=125)
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0].startswith("✅ Чек-ин на турнир")


async def test_check_in_registered_list_callback_shows_search_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_candidates=[
            CheckInCandidateView(
                user_id=10,
                display_name="Анна",
                is_pre_registered=True,
                is_checked_in=False,
            )
        ],
    )
    service = SimpleNamespace(get_check_in=AsyncMock(return_value=view))
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH,
            tournament_id=125,
        ),
        state,
    )

    state.clear.assert_awaited_once()
    service.get_check_in.assert_awaited_once_with(actor_user_id=1, tournament_id=125)
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == "Выбери зарегистрированного игрока:"
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "🔎 Найти зарегистрированного",
        "Анна",
        "↩️ Назад",
        "❌ Отмена",
    ]


async def test_check_in_registered_search_callback_opens_text_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_candidates=[
            CheckInCandidateView(
                user_id=10,
                display_name="Анна",
                is_pre_registered=True,
                is_checked_in=False,
            )
        ],
    )
    service = SimpleNamespace(get_check_in=AsyncMock(return_value=view))
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    message = SimpleNamespace(
        delete=AsyncMock(),
        answer=AsyncMock(return_value=SimpleNamespace(message_id=77)),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.SEARCH_REGISTERED,
            tournament_id=125,
        ),
        state,
    )

    state.set_state.assert_awaited_once_with(AdminResultStates.entering_registered_check_in_search)
    message.delete.assert_awaited_once()
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Введи имя зарегистрированного игрока."
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_check_in_registered_candidates_callback_shows_empty_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_candidates=[],
    )
    service = SimpleNamespace(get_check_in=AsyncMock(return_value=view))
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH,
            tournament_id=125,
        ),
        state,
    )

    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == "Нет зарегистрированных игроков для чекина."
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "↩️ Назад",
        "❌ Отмена",
    ]


async def test_checked_in_players_screen_opens_from_check_in(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked_in_view = SimpleNamespace(
        players=[
            SimpleNamespace(display_name="Иван"),
            SimpleNamespace(display_name="Пётр"),
        ],
        total_count=2,
    )
    service = SimpleNamespace(get_checked_in_players=AsyncMock(return_value=checked_in_view))
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = SimpleNamespace()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.SHOW_CHECKED_IN,
            tournament_id=125,
        ),
        state,
    )

    service.get_checked_in_players.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
    )
    callback.answer.assert_awaited_once_with()
    message.edit_text.assert_awaited_once()
    assert (
        message.edit_text.await_args.args[0] == "✅ Уже отметились\n\n1. Иван\n2. Пётр\n\nВсего: 2"
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_checked_in_players_back_refreshes_main_screen(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_count=3,
        registered_checked_in_count=2,
        walk_in_count=1,
        checked_in_count=3,
    )
    service = SimpleNamespace(get_check_in=AsyncMock(return_value=view))
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    state = SimpleNamespace(clear=AsyncMock())
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await admin_check_in_handlers.select_check_in_action(
        callback,
        admin_check_in_kb.AdminCheckInCallback(
            action=admin_check_in_kb.AdminCheckInAction.BACK_TO_TOURNAMENT,
            tournament_id=125,
        ),
        state,
    )

    service.get_check_in.assert_awaited_once_with(actor_user_id=1, tournament_id=125)
    message.edit_text.assert_awaited_once()
    assert "👥 Уже отметились (3)" in inline_keyboard_texts(
        message.edit_text.await_args.kwargs["reply_markup"]
    )


async def test_checked_in_players_dispatcher_open_and_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked_in_view = SimpleNamespace(
        players=[SimpleNamespace(display_name="Иван")],
        total_count=1,
    )
    main_view = SimpleNamespace(
        tournament=tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир"),
        registered_count=1,
        registered_checked_in_count=1,
        walk_in_count=0,
        checked_in_count=1,
    )
    service = SimpleNamespace(
        get_checked_in_players=AsyncMock(return_value=checked_in_view),
        get_check_in=AsyncMock(return_value=main_view),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    bot = RecordingBot()

    def callback_update(update_id: int, data: str, text: str) -> dict[str, object]:
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"check-in-callback-{update_id}",
                "from": {"id": 100, "is_bot": False, "first_name": "Админ"},
                "message": {
                    "message_id": 10,
                    "date": 1783598400,
                    "chat": {"id": 100, "type": "private"},
                    "text": text,
                },
                "chat_instance": "chat-instance",
                "data": data,
            },
        }

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                1,
                admin_check_in_kb.AdminCheckInCallback(
                    action=admin_check_in_kb.AdminCheckInAction.SHOW_CHECKED_IN,
                    tournament_id=125,
                ).pack(),
                "✅ Чек-ин на турнир",
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                2,
                admin_check_in_kb.AdminCheckInCallback(
                    action=admin_check_in_kb.AdminCheckInAction.BACK_TO_TOURNAMENT,
                    tournament_id=125,
                ).pack(),
                "✅ Уже отметились",
            ),
        )

        edited_texts = [
            call.text for call in bot.calls if call.__class__.__name__ == "EditMessageText"
        ]
        assert edited_texts == [
            "✅ Уже отметились\n\n1. Иван\n\nВсего: 1",
            check_in_fmt.summary(main_view),
        ]
    finally:
        await bot.session.close()


async def test_admin_check_in_registered_user_dispatcher_flow_creates_result(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'telegram_check_in_dispatcher.db'}"
    )
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        config = ScoringConfig()
        session.add(config)
        await session.flush()
        await seed_tournament_types_async(session)
        season = Season(
            name="Test season",
            scoring_config_id=config.id,
            starts_at=date(2026, 7, 1),
            ends_at=None,
        )
        admin = build_player(
            telegram_id=100,
            display_name="Админ Первый",
            status=UserStatus.ACTIVE,
            role=UserRole.ADMIN,
        )
        player = build_player(
            telegram_id=101,
            display_name="Игрок Первый",
            status=UserStatus.ACTIVE,
            gender=UserGender.MALE,
        )
        session.add_all([season, admin, player])
        await session.flush()
        tournament = Tournament(
            season_id=season.id,
            scoring_config_id=season.scoring_config_id,
            tournament_type_id=tournament_type_id("classic"),
            date=date(2026, 7, 9),
            status=TournamentStatus.ACTIVE,
        )
        session.add(tournament)
        await session.flush()
        session.add(TournamentRegistration(tournament_id=tournament.id, player_id=player.id))
        await session.commit()
        tournament_id = tournament.id
        player_id = player.id

    service = TournamentCheckInService(
        session_factory,
        clock=FixedClock(datetime(2026, 7, 9, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    monkeypatch.setattr(admin_check_in_handlers, "tournament_check_in_service", service)
    bot = RecordingBot()

    def callback_update(update_id: int, data: str, message_id: int = 10) -> dict[str, object]:
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"callback-{update_id}",
                "from": {"id": 100, "is_bot": False, "first_name": "Админ"},
                "message": {
                    "message_id": message_id,
                    "date": 1783598400,
                    "chat": {"id": 100, "type": "private"},
                    "text": "check-in",
                },
                "chat_instance": "chat-instance",
                "data": data,
            },
        }

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                1,
                admin_check_in_kb.AdminCheckInCallback(
                    action=admin_check_in_kb.AdminCheckInAction.REGISTERED_SEARCH,
                    tournament_id=tournament_id,
                ).pack(),
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                2,
                admin_check_in_kb.AdminCheckInCallback(
                    action=admin_check_in_kb.AdminCheckInAction.CONFIRM_REGISTERED,
                    tournament_id=tournament_id,
                    player_id=player_id,
                ).pack(),
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                3,
                admin_check_in_kb.AdminCheckInCallback(
                    action=admin_check_in_kb.AdminCheckInAction.ADD_REGISTERED,
                    tournament_id=tournament_id,
                    player_id=player_id,
                ).pack(),
            ),
        )

        method_names = [call.__class__.__name__ for call in bot.calls]
        assert "EditMessageText" in method_names
        edited_texts = [
            call.text for call in bot.calls if call.__class__.__name__ == "EditMessageText"
        ]
        edited_keyboards = [
            call.reply_markup for call in bot.calls if call.__class__.__name__ == "EditMessageText"
        ]
        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        assert "Выбери зарегистрированного игрока:" in edited_texts
        assert any(
            "Игрок Первый" in inline_keyboard_texts(keyboard)
            for keyboard in edited_keyboards
            if keyboard is not None
        )
        assert any("Добавить Игрок Первый в сегодняшний турнир?" in text for text in edited_texts)
        assert any("✅ Игрок добавлен в турнир" in text for text in edited_texts)
        assert any("Игрок Первый" in text for text in edited_texts)
        assert any("Четверг, 9 июля — Классика" in text for text in edited_texts)
        assert any("Из них пришло: 1" in text for text in sent_texts)
        assert any("Всего в турнире: 1" in text for text in sent_texts)
        async with session_factory() as session:
            results = list((await session.execute(select(TournamentResult))).scalars())
            registration = (
                await session.execute(
                    select(TournamentRegistration).where(
                        TournamentRegistration.tournament_id == tournament_id,
                        TournamentRegistration.player_id == player_id,
                    )
                )
            ).scalar_one_or_none()
        assert len(results) == 1
        assert results[0].tournament_id == tournament_id
        assert results[0].player_id == player_id
        assert results[0].source == TournamentResultSource.REGISTERED
        assert registration is not None
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_admin_result_dispatcher_flow_reassigns_occupied_place(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'telegram_results.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        config = ScoringConfig()
        session.add(config)
        await session.flush()
        await seed_tournament_types_async(session)
        season = Season(
            name="Test season",
            scoring_config_id=config.id,
            starts_at=date(2026, 7, 1),
            ends_at=None,
        )
        admin = build_player(
            telegram_id=200,
            display_name="Админ Результатов",
            status=UserStatus.ACTIVE,
            role=UserRole.ADMIN,
        )
        occupied_player = build_player(
            telegram_id=202,
            display_name="Игрок С Местом",
            status=UserStatus.ACTIVE,
        )
        player = build_player(
            telegram_id=201,
            display_name="Игрок Результатов",
            status=UserStatus.ACTIVE,
        )
        session.add_all([season, admin, occupied_player, player])
        await session.flush()
        tournament = Tournament(
            season_id=season.id,
            scoring_config_id=season.scoring_config_id,
            tournament_type_id=tournament_type_id("classic"),
            date=date(2026, 7, 9),
            status=TournamentStatus.ACTIVE,
        )
        session.add(tournament)
        await session.flush()
        session.add_all(
            [
                TournamentResult(
                    tournament_id=tournament.id,
                    player_id=occupied_player.id,
                    source=TournamentResultSource.REGISTERED,
                    checked_in_by_user_id=admin.id,
                    place=1,
                ),
                TournamentResult(
                    tournament_id=tournament.id,
                    player_id=player.id,
                    source=TournamentResultSource.REGISTERED,
                    checked_in_by_user_id=admin.id,
                ),
            ]
        )
        await session.commit()
        tournament_id = tournament.id
        occupied_player_id = occupied_player.id
        player_id = player.id

    service = ResultService(
        session_factory,
        clock=FixedClock(datetime(2026, 7, 9, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    bot = RecordingBot()

    def message_update(update_id: int, text: str) -> dict[str, object]:
        return {
            "update_id": update_id,
            "message": {
                "message_id": update_id + 100,
                "date": 1783598400,
                "chat": {"id": 200, "type": "private"},
                "from": {"id": 200, "is_bot": False, "first_name": "Админ"},
                "text": text,
            },
        }

    def callback_update(update_id: int, data: str, message_id: int = 300) -> dict[str, object]:
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"result-callback-{update_id}",
                "from": {"id": 200, "is_bot": False, "first_name": "Админ"},
                "message": {
                    "message_id": message_id,
                    "date": 1783598400,
                    "chat": {"id": 200, "type": "private"},
                    "text": "results",
                },
                "chat_instance": "chat-instance",
                "data": data,
            },
        }

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            message_update(1, labels.ADMIN_PANEL_RESULTS),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                2,
                admin_results_kb.AdminResultMenuCallback(
                    action=admin_results_kb.AdminResultMenuAction.DATA,
                    tournament_id=tournament_id,
                ).pack(),
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                3,
                admin_results_kb.AdminResultPlayerCallback(
                    action=admin_results_kb.AdminResultPlayerAction.OPEN,
                    tournament_id=tournament_id,
                    page=0,
                    player_id=player_id,
                ).pack(),
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                4,
                admin_results_kb.AdminResultValueCallback(
                    action=admin_results_kb.AdminResultValueAction.SET,
                    tournament_id=tournament_id,
                    page=0,
                    player_id=player_id,
                    field=admin_results_kb.AdminResultField.PLACE,
                    value=1,
                ).pack(),
            ),
        )

        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        edited_texts = [
            call.text for call in bot.calls if call.__class__.__name__ == "EditMessageText"
        ]
        assert sent_texts
        assert "🏁 Внести результаты" in sent_texts[0]
        assert "Четверг, 9 июля — Классика" in sent_texts[0]
        assert "Выбери турнир для внесения " + "результатов" not in sent_texts[0]
        assert "В " + "работе" not in sent_texts[0]
        all_rendered_texts = [*sent_texts, *edited_texts]
        assert any("Игроки турнира" in text for text in all_rendered_texts)
        assert any("Игрок: Игрок Результатов\n\nМесто: —" in text for text in all_rendered_texts)
        assert any("Игрок: Игрок Результатов\n\nМесто: 1" in text for text in all_rendered_texts)
        async with session_factory() as session:
            reassigned = (
                await session.execute(
                    select(TournamentResult).where(
                        TournamentResult.tournament_id == tournament_id,
                        TournamentResult.player_id == player_id,
                    )
                )
            ).scalar_one()
            old_place = (
                await session.execute(
                    select(TournamentResult).where(
                        TournamentResult.tournament_id == tournament_id,
                        TournamentResult.player_id == occupied_player_id,
                    )
                )
            ).scalar_one()
        assert reassigned.place == 1
        assert old_place.place is None
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_superadmin_close_tournament_dispatcher_sends_short_success_after_close(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'telegram_close.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        config = ScoringConfig()
        session.add(config)
        await session.flush()
        await seed_tournament_types_async(session)
        season = Season(
            name="Test season",
            scoring_config_id=config.id,
            starts_at=date(2026, 7, 1),
            ends_at=None,
        )
        superadmin = build_player(
            telegram_id=300,
            display_name="Суперадмин Закрытия",
            status=UserStatus.ACTIVE,
            role=UserRole.SUPERADMIN,
        )
        players = [
            build_player(
                telegram_id=301 + index,
                display_name=f"Игрок Закрытия {index + 1}",
                status=UserStatus.ACTIVE,
            )
            for index in range(5)
        ]
        session.add_all([season, superadmin, *players])
        await session.flush()
        tournament = Tournament(
            season_id=season.id,
            scoring_config_id=season.scoring_config_id,
            tournament_type_id=tournament_type_id("classic"),
            date=date(2026, 7, 9),
            status=TournamentStatus.ACTIVE,
        )
        session.add(tournament)
        await session.flush()
        session.add_all(
            [
                TournamentResult(
                    tournament_id=tournament.id,
                    player_id=player.id,
                    source=TournamentResultSource.REGISTERED,
                    checked_in_by_user_id=superadmin.id,
                    place=index + 1,
                )
                for index, player in enumerate(players)
            ]
        )
        session.add(
            TournamentPhoto(
                tournament_id=tournament.id,
                telegram_file_id="close-file-1",
                telegram_file_unique_id="close-unique-1",
                uploaded_by_user_id=superadmin.id,
                position=0,
            )
        )
        await session.commit()
        tournament_id = tournament.id

    service = ResultService(
        session_factory,
        clock=FixedClock(datetime(2026, 7, 9, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    publication_service = TournamentPublicationService(
        session_factory,
        clock=FixedClock(datetime(2026, 7, 9, 12, tzinfo=ZoneInfo("Europe/Moscow"))),
    )
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    monkeypatch.setattr(
        superadmin_close_handlers,
        "tournament_publication_service",
        publication_service,
    )
    bot = RecordingBot()

    def message_update(update_id: int, text: str) -> dict[str, object]:
        return {
            "update_id": update_id,
            "message": {
                "message_id": update_id + 100,
                "date": 1783598400,
                "chat": {"id": 300, "type": "private"},
                "from": {"id": 300, "is_bot": False, "first_name": "Суперадмин"},
                "text": text,
            },
        }

    def callback_update(update_id: int, data: str, message_id: int = 500) -> dict[str, object]:
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"close-callback-{update_id}",
                "from": {"id": 300, "is_bot": False, "first_name": "Суперадмин"},
                "message": {
                    "message_id": message_id,
                    "date": 1783598400,
                    "chat": {"id": 300, "type": "private"},
                    "text": "Подтвердите закрытие турнира.",
                },
                "chat_instance": "chat-instance",
                "data": data,
            },
        }

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            message_update(1, labels.ADMIN_PANEL_CLOSE_TOURNAMENT),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                2,
                superadmin_tournament_close_kb.AdminCloseTournamentCallback(
                    action=superadmin_tournament_close_kb.AdminCloseTournamentAction.OPEN,
                    tournament_id=tournament_id,
                    page=0,
                ).pack(),
                message_id=101,
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(bot, message_update(3, "10000"))
        async with session_factory() as session:
            tournament_before_change = await session.get(Tournament, tournament_id)
            assert tournament_before_change is not None
            assert tournament_before_change.status == TournamentStatus.ACTIVE
            assert tournament_before_change.tournament_fund is None

        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                4,
                superadmin_tournament_close_kb.AdminCloseTournamentCallback(
                    action=superadmin_tournament_close_kb.AdminCloseTournamentAction.CHANGE_FUND,
                    tournament_id=tournament_id,
                    page=0,
                ).pack(),
            ),
        )
        async with session_factory() as session:
            tournament_after_change = await session.get(Tournament, tournament_id)
            assert tournament_after_change is not None
            assert tournament_after_change.status == TournamentStatus.ACTIVE
            assert tournament_after_change.tournament_fund is None

        await runtime.telegram_dispatcher.feed_raw_update(bot, message_update(5, "15000"))
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                6,
                superadmin_tournament_close_kb.AdminCloseTournamentCallback(
                    action=superadmin_tournament_close_kb.AdminCloseTournamentAction.CONFIRM,
                    tournament_id=tournament_id,
                    page=0,
                ).pack(),
            ),
        )

        method_names = [call.__class__.__name__ for call in bot.calls]
        assert method_names.count("DeleteMessage") >= 2
        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        photo_calls = [call for call in bot.calls if call.__class__.__name__ == "SendPhoto"]
        reward_calls = [
            call
            for call in bot.calls
            if call.__class__.__name__ == "SendMessage"
            and call.text.startswith("🎁 Ты получил бонус!")
        ]
        duplicate_preview_controls = [
            call
            for call in bot.calls
            if call.__class__.__name__ == "SendMessage" and call.text == "Турнир закрыт ✅"
        ]
        separate_success_calls = [
            call
            for call in bot.calls
            if call.__class__.__name__ == "SendMessage" and call.text == "✅ Турнир закрыт."
        ]
        edit_calls = [call for call in bot.calls if call.__class__.__name__ == "EditMessageText"]
        edited_texts = [call.text for call in edit_calls]
        confirmation_calls = [
            call
            for call in bot.calls
            if call.__class__.__name__ == "SendMessage"
            and "Выше — сообщение для игроков. Ниже — результаты, которые пойдут в базу."
            in call.text
        ]
        success_edits = [
            call
            for call in edit_calls
            if call.text == superadmin_close_handlers.text.TOURNAMENT_CLOSED_SUCCESS
        ]
        assert "🔒 Закрыть турнир" in sent_texts[0]
        assert any("Введите фонд турнира для 09.07 — Классика" in text for text in edited_texts)
        assert any("Введите фонд турнира для 09.07 — Классика" in text for text in sent_texts)
        assert len(confirmation_calls) == 2
        assert all(
            "✅ Закрыть турнир" in inline_keyboard_texts(call.reply_markup)
            for call in confirmation_calls
        )
        assert any(
            "Фонд турнира составил 10 000 очков!" in (call.caption or "") for call in photo_calls
        )
        assert any(
            "Фонд турнира составил 15 000 очков!" in (call.caption or "") for call in photo_calls
        )
        assert len(photo_calls) == 2
        assert all(call.chat_id == 300 for call in photo_calls)
        assert any(call.photo == "close-file-1" for call in photo_calls)
        assert duplicate_preview_controls == []
        assert separate_success_calls == []
        assert len(success_edits) == 1
        assert inline_keyboard_texts(success_edits[0].reply_markup) == [
            "📣 Опубликовать результаты"
        ]
        assert "✅ Закрыть турнир" not in inline_keyboard_texts(success_edits[0].reply_markup)
        assert "↩️ Назад" not in inline_keyboard_texts(success_edits[0].reply_markup)
        assert "❌ Отмена" not in inline_keyboard_texts(success_edits[0].reply_markup)
        assert "К турнирам" not in inline_keyboard_texts(success_edits[0].reply_markup)
        assert bot.calls.index(photo_calls[-1]) < bot.calls.index(success_edits[0])
        assert [call.chat_id for call in reward_calls] == [301, 302, 303]
        assert "+40 000 фишек к первому стеку." in reward_calls[0].text
        assert "+30 000 фишек к первому стеку." in reward_calls[1].text
        assert "+20 000 фишек к первому стеку." in reward_calls[2].text
        assert "Классика" in reward_calls[0].text
        assert "16 июля 2026 включительно" in reward_calls[0].text

        async with session_factory() as session:
            closed_tournament = await session.get(Tournament, tournament_id)
            assert closed_tournament is not None
            assert closed_tournament.status == TournamentStatus.CLOSED
            assert closed_tournament.tournament_fund == 15000
            publications = (await session.execute(select(TournamentPublication))).scalars().all()
            assert publications == []
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_publication_media_album_uses_public_caption_contract() -> None:
    bot = RecordingBot()
    photos = [
        SimpleNamespace(telegram_file_id="album-file-1"),
        SimpleNamespace(telegram_file_id="album-file-2"),
    ]

    try:
        message_id = await superadmin_close_handlers._send_publication_media(
            bot,
            chat_id=300,
            photos=photos,
            report="ЕЖЕДНЕВНЫЙ ОТЧЁТ 🏆",
        )

        assert message_id == 101
        assert [call.__class__.__name__ for call in bot.calls] == ["SendMediaGroup"]
        assert bot.calls[0].chat_id == 300
        assert bot.calls[0].media[0].caption == "ЕЖЕДНЕВНЫЙ ОТЧЁТ 🏆"
        assert bot.calls[0].media[1].caption is None
    finally:
        await bot.session.close()


async def test_publication_media_caption_overflow_sends_full_report_message() -> None:
    bot = RecordingBot()
    photos = [SimpleNamespace(telegram_file_id="photo-file")]
    report = "x" * (publication_fmt.CAPTION_LIMIT + 1)

    try:
        message_id = await superadmin_close_handlers._send_publication_media(
            bot,
            chat_id=300,
            photos=photos,
            report=report,
        )

        assert message_id == 102
        assert [call.__class__.__name__ for call in bot.calls] == ["SendPhoto", "SendMessage"]
        assert bot.calls[0].caption is None
        assert bot.calls[1].text == report
    finally:
        await bot.session.close()


async def test_publish_button_shows_confirmation_without_second_full_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preview = SimpleNamespace(
        destinations=[
            SimpleNamespace(destination_type="group", already_published=False),
            SimpleNamespace(destination_type="channel", already_published=True),
        ]
    )
    service = SimpleNamespace(
        get_result_publication_preview=AsyncMock(return_value=preview),
    )
    monkeypatch.setattr(superadmin_close_handlers, "tournament_publication_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_close_handlers.select_close_tournament_action(
        callback,
        superadmin_tournament_close_kb.AdminCloseTournamentCallback(
            action=superadmin_tournament_close_kb.AdminCloseTournamentAction.PUBLISH_PREVIEW,
            tournament_id=125,
        ),
        state,
    )

    service.get_result_publication_preview.assert_awaited_once_with(1, 125)
    text = message.edit_text.await_args.args[0]
    assert text == ("Опубликовать результаты?\n\nГруппа: будет отправлено\nКанал: уже опубликовано")
    assert "ЕЖЕДНЕВНЫЙ ОТЧЁТ" not in text
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "✅ Опубликовать",
        "❌ Отмена",
    ]


async def test_future_tournament_close_callback_shows_domain_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_close_readiness=AsyncMock(side_effect=FutureTournamentCannotBeClosedError)
    )
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_close_handlers.select_close_tournament_action(
        callback,
        superadmin_tournament_close_kb.AdminCloseTournamentCallback(
            action=superadmin_tournament_close_kb.AdminCloseTournamentAction.OPEN,
            tournament_id=7,
            page=0,
        ),
        state,
    )

    assert callback.answer.await_args_list[-1].args == ("Будущий турнир нельзя закрыть.",)
    assert callback.answer.await_args_list[-1].kwargs == {"show_alert": True}
    callback.message.edit_text.assert_not_awaited()


async def test_close_tournament_single_ready_tournament_root_shows_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=None,
        players=[
            TournamentResultPlayerView(
                player_id=1,
                display_name="Игрок",
                place=1,
                knockouts_count=0,
                big_knockouts_count=0,
            )
        ],
        photo_count=1,
    )
    readiness = TournamentCloseReadinessView(
        tournament=tournament,
        is_ready=True,
        photo_count=1,
        has_photos=True,
        has_checkins=True,
        validation_errors=[],
        reasons=[],
    )
    service = SimpleNamespace(
        list_unclosed_tournaments_for_superadmin=AsyncMock(return_value=[readiness]),
        get_closeable_tournament_results=AsyncMock(return_value=results),
        get_close_readiness=AsyncMock(return_value=readiness),
    )
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    state = MutableState()
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )
    sent_message = SimpleNamespace(chat=SimpleNamespace(id=100), message_id=700)
    message.answer.return_value = sent_message

    await superadmin_close_handlers.show_close_tournament_flow(message, state)

    service.list_unclosed_tournaments_for_superadmin.assert_awaited_once_with(1)
    service.get_closeable_tournament_results.assert_not_awaited()
    service.get_close_readiness.assert_not_awaited()
    assert state.state is None
    message.answer.assert_awaited_once()
    assert "🔒 Закрыть турнир" in message.answer.await_args.args[0]
    assert "Баунти турнир" in message.answer.await_args.args[0]
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "✅ 09.08 — Баунти турнир",
        "❌ Отмена",
    ]


async def test_close_tournament_fund_back_returns_to_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    readiness = TournamentCloseReadinessView(
        tournament=tournament,
        is_ready=True,
        photo_count=1,
        has_photos=True,
        has_checkins=True,
        validation_errors=[],
        reasons=[],
    )
    service = SimpleNamespace(
        list_unclosed_tournaments_for_superadmin=AsyncMock(return_value=[readiness])
    )
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    state = MutableState()
    await state.set_state(AdminResultStates.entering_tournament_fund)
    await state.update_data(close_tournament_id=125, close_tournament_page=0)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.select_close_tournament_action(
        callback,
        superadmin_tournament_close_kb.AdminCloseTournamentCallback(
            action=superadmin_tournament_close_kb.AdminCloseTournamentAction.BACK,
            tournament_id=125,
            page=0,
        ),
        state,
    )

    service.list_unclosed_tournaments_for_superadmin.assert_awaited_once_with(1)
    callback.answer.assert_awaited_once_with()
    assert state.state is None
    assert "🔒 Закрыть турнир" in message.edit_text.await_args.args[0]
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "✅ 09.08 — Баунти турнир",
        "❌ Отмена",
    ]


async def test_close_tournament_confirmation_back_returns_to_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    readiness = TournamentCloseReadinessView(
        tournament=tournament,
        is_ready=True,
        photo_count=1,
        has_photos=True,
        has_checkins=True,
        validation_errors=[],
        reasons=[],
    )
    service = SimpleNamespace(
        list_unclosed_tournaments_for_superadmin=AsyncMock(return_value=[readiness])
    )
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    state = MutableState()
    await state.update_data(
        close_tournament_id=125,
        close_tournament_page=0,
        tournament_fund=15000,
        close_publication_preview_message_ids=[701, 702],
    )
    message = SimpleNamespace(
        chat=SimpleNamespace(id=100),
        message_id=700,
        bot=SimpleNamespace(delete_message=AsyncMock()),
        edit_text=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.select_close_tournament_action(
        callback,
        superadmin_tournament_close_kb.AdminCloseTournamentCallback(
            action=superadmin_tournament_close_kb.AdminCloseTournamentAction.BACK,
            tournament_id=125,
            page=0,
        ),
        state,
    )

    callback.answer.assert_awaited_once_with()
    assert state.state is None
    assert state.data == {}
    assert message.bot.delete_message.await_count == 2
    assert "🔒 Закрыть турнир" in message.edit_text.await_args.args[0]
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "✅ 09.08 — Баунти турнир",
        "❌ Отмена",
    ]


async def test_close_tournament_change_fund_deletes_preview_and_waits_for_new_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    readiness = TournamentCloseReadinessView(
        tournament=tournament,
        is_ready=True,
        photo_count=1,
        has_photos=True,
        has_checkins=True,
        validation_errors=[],
        reasons=[],
    )
    service = SimpleNamespace(get_close_readiness=AsyncMock(return_value=readiness))
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    state = MutableState()
    await state.update_data(
        close_tournament_id=125,
        close_tournament_page=0,
        tournament_fund=10000,
        close_publication_preview_message_ids=[701, 702],
    )
    prompt_message = SimpleNamespace(
        chat=SimpleNamespace(id=100),
        message_id=800,
    )
    message = SimpleNamespace(
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(delete_message=AsyncMock()),
        answer=AsyncMock(return_value=prompt_message),
        delete=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.select_close_tournament_action(
        callback,
        superadmin_tournament_close_kb.AdminCloseTournamentCallback(
            action=superadmin_tournament_close_kb.AdminCloseTournamentAction.CHANGE_FUND,
            tournament_id=125,
            page=0,
        ),
        state,
    )

    service.get_close_readiness.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
    )
    callback.answer.assert_awaited_once_with()
    assert message.bot.delete_message.await_count == 2
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Введите фонд турнира для 09.08 — Баунти турнир"
    message.delete.assert_awaited_once_with()
    assert state.state == AdminResultStates.entering_tournament_fund
    assert state.data == {
        "close_tournament_id": 125,
        "close_tournament_page": 0,
        "close_tournament_prompt_chat_id": 100,
        "close_tournament_prompt_message_id": 800,
    }


async def test_close_tournament_invalid_fund_stays_in_input_flow() -> None:
    state = MutableState()
    await state.set_state(AdminResultStates.entering_tournament_fund)
    await state.update_data(close_tournament_id=125, close_tournament_page=0)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="101",
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.enter_tournament_fund(message, state)

    assert state.state == AdminResultStates.entering_tournament_fund
    assert state.data == {"close_tournament_id": 125, "close_tournament_page": 0}
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == (
        "Фонд турнира должен быть положительным целым числом, кратным 10.\n\nВведите фонд турнира."
    )
    assert "Закрытие турнира" not in message.answer.await_args.args[0]


async def test_close_tournament_valid_fund_replaces_root_preview_with_prompt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(125, date(2026, 8, 9), 1, "Баунти турнир")
    results = TournamentResultsView(
        tournament=tournament,
        tournament_fund=None,
        players=[
            TournamentResultPlayerView(
                player_id=108,
                display_name="Илларионов Александр",
                place=1,
                knockouts_count=0,
                big_knockouts_count=0,
            )
        ],
        knockout_mode="none",
    )
    service = SimpleNamespace(get_closeable_tournament_results=AsyncMock(return_value=results))
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    publication_service = SimpleNamespace(
        get_pre_close_result_publication_preview=AsyncMock(
            return_value=publication_preview(tournament, tournament_fund=15000)
        )
    )
    monkeypatch.setattr(
        superadmin_close_handlers,
        "tournament_publication_service",
        publication_service,
    )
    state = MutableState()
    await state.set_state(AdminResultStates.entering_tournament_fund)
    await state.update_data(
        close_tournament_id=125,
        close_tournament_page=0,
        close_tournament_prompt_chat_id=100,
        close_tournament_prompt_message_id=700,
    )
    bot = RecordingBot()
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        chat=SimpleNamespace(id=100),
        text="15000",
        bot=bot,
        answer=AsyncMock(),
    )

    try:
        await superadmin_close_handlers.enter_tournament_fund(message, state)
    finally:
        await bot.session.close()

    publication_service.get_pre_close_result_publication_preview.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
        tournament_fund=15000,
    )
    service.get_closeable_tournament_results.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=125,
    )
    method_names = [call.__class__.__name__ for call in bot.calls]
    assert method_names == ["EditMessageReplyMarkup", "SendMessage"]
    assert bot.calls[0].chat_id == 100
    assert bot.calls[0].message_id == 700
    assert bot.calls[0].reply_markup is None
    assert "ЕЖЕДНЕВНЫЙ ОТЧЁТ" in bot.calls[1].text
    message.answer.assert_awaited_once()
    confirmation_text = message.answer.await_args.args[0]
    assert "Выше — сообщение для игроков." in confirmation_text
    assert "Илларионов Александр" in confirmation_text
    assert "Очки" not in confirmation_text
    assert state.state is None
    assert state.data["tournament_fund"] == 15000
    assert state.data["close_publication_preview_message_ids"] == [102]


async def test_admin_photo_collection_reissues_single_control_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, tournament_id = await _build_photo_collection_service(
        tmp_path / "admin_photo_collection.db",
        telegram_id=100,
        role=UserRole.ADMIN,
    )
    photo_service = TournamentPhotoService(service.session_factory, clock=service.clock)
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    monkeypatch.setattr(admin_result_handlers, "tournament_photo_service", photo_service)
    bot = RecordingBot()

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_callback_update(
                1,
                user_id=100,
                data=admin_results_kb.AdminResultPlayerCallback(
                    action=admin_results_kb.AdminResultPlayerAction.ADD_PHOTO,
                    tournament_id=tournament_id,
                    page=0,
                    player_id=0,
                ).pack(),
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_message_update(2, user_id=100, file_id="file-1", unique_id="unique-1"),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_message_update(3, user_id=100, file_id="file-2", unique_id="unique-2"),
        )

        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        method_names = [call.__class__.__name__ for call in bot.calls]
        assert "Загружено фото: 0" in sent_texts[0]
        assert "Загружено фото: 1" in sent_texts[1]
        assert "Загружено фото: 2" in sent_texts[2]
        assert all("Фото добавлено" not in text for text in sent_texts)
        assert method_names.count("DeleteMessage") >= 3
        async with service.session_factory() as session:
            photos = await TournamentPhotoRepository(session).list_for_tournament(tournament_id)
        assert len(photos) == 2
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_admin_photo_collection_album_refreshes_control_once(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, tournament_id = await _build_photo_collection_service(
        tmp_path / "admin_photo_album.db",
        telegram_id=100,
        role=UserRole.ADMIN,
    )
    photo_service = TournamentPhotoService(service.session_factory, clock=service.clock)
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    monkeypatch.setattr(admin_result_handlers, "tournament_photo_service", photo_service)
    bot = RecordingBot()

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_callback_update(
                10,
                user_id=100,
                data=admin_results_kb.AdminResultPlayerCallback(
                    action=admin_results_kb.AdminResultPlayerAction.ADD_PHOTO,
                    tournament_id=tournament_id,
                    page=0,
                    player_id=0,
                ).pack(),
            ),
        )
        await asyncio.gather(
            runtime.telegram_dispatcher.feed_raw_update(
                bot,
                _photo_message_update(
                    11,
                    user_id=100,
                    file_id="album-file-1",
                    unique_id="album-unique-1",
                    media_group_id="album-1",
                ),
            ),
            runtime.telegram_dispatcher.feed_raw_update(
                bot,
                _photo_message_update(
                    12,
                    user_id=100,
                    file_id="album-file-2",
                    unique_id="album-unique-2",
                    media_group_id="album-1",
                ),
            ),
            runtime.telegram_dispatcher.feed_raw_update(
                bot,
                _photo_message_update(
                    13,
                    user_id=100,
                    file_id="album-file-3",
                    unique_id="album-unique-3",
                    media_group_id="album-1",
                ),
            ),
        )
        await asyncio.sleep(0.5)

        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        control_texts = [text for text in sent_texts if "📸 Добавление фото" in text]
        assert len(control_texts) == 2
        assert "Загружено фото: 0" in control_texts[0]
        assert "Загружено фото: 3" in control_texts[1]
        assert all("Фото добавлено" not in text for text in sent_texts)
        async with service.session_factory() as session:
            photos = await TournamentPhotoRepository(session).list_for_tournament(tournament_id)
        assert len(photos) == 3
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_admin_photo_collection_duplicate_and_limit_use_control_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, tournament_id = await _build_photo_collection_service(
        tmp_path / "admin_photo_limit.db",
        telegram_id=100,
        role=UserRole.ADMIN,
    )
    photo_service = TournamentPhotoService(service.session_factory, clock=service.clock)
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    monkeypatch.setattr(admin_result_handlers, "tournament_photo_service", photo_service)
    bot = RecordingBot()

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_callback_update(
                20,
                user_id=100,
                data=admin_results_kb.AdminResultPlayerCallback(
                    action=admin_results_kb.AdminResultPlayerAction.ADD_PHOTO,
                    tournament_id=tournament_id,
                    page=0,
                    player_id=0,
                ).pack(),
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_message_update(21, user_id=100, file_id="file-1", unique_id="unique-1"),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_message_update(22, user_id=100, file_id="file-1", unique_id="unique-1"),
        )
        for index in range(2, 11):
            await runtime.telegram_dispatcher.feed_raw_update(
                bot,
                _photo_message_update(
                    30 + index,
                    user_id=100,
                    file_id=f"file-{index}",
                    unique_id=f"unique-{index}",
                ),
            )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_message_update(50, user_id=100, file_id="file-11", unique_id="unique-11"),
        )

        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        assert any("Загружено фото: 1" in text for text in sent_texts)
        assert any("Загружено фото: 10" in text for text in sent_texts)
        assert "⚠️ Можно добавить не больше 10 фотографий." in sent_texts[-1]
        assert all("Фото добавлено" not in text for text in sent_texts)
        async with service.session_factory() as session:
            photos = await TournamentPhotoRepository(session).list_for_tournament(tournament_id)
        assert len(photos) == 10
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_admin_view_single_photo_restores_control_after_photo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, tournament_id = await _build_photo_collection_service(
        tmp_path / "admin_view_single_photo.db",
        telegram_id=100,
        role=UserRole.ADMIN,
    )
    photo_service = TournamentPhotoService(service.session_factory, clock=service.clock)
    await photo_service.add_photo(
        actor_user_id=1,
        tournament_id=tournament_id,
        telegram_file_id="view-file-1",
        telegram_file_unique_id="view-unique-1",
    )
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    monkeypatch.setattr(admin_result_handlers, "tournament_photo_service", photo_service)
    bot = RecordingBot()

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_callback_update(
                70,
                user_id=100,
                data=admin_results_kb.AdminResultPlayerCallback(
                    action=admin_results_kb.AdminResultPlayerAction.VIEW_PHOTOS,
                    tournament_id=tournament_id,
                    page=0,
                    player_id=0,
                ).pack(),
            ),
        )

        method_names = [call.__class__.__name__ for call in bot.calls]
        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        assert method_names == ["AnswerCallbackQuery", "DeleteMessage", "SendPhoto", "SendMessage"]
        assert "📸 Фотографии" in sent_texts[-1]
        assert "Фотографий: 1" in sent_texts[-1]
        assert all("Фото добавлено" not in text for text in sent_texts)
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_admin_view_album_restores_one_control_after_album(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, engine, tournament_id = await _build_photo_collection_service(
        tmp_path / "admin_view_album.db",
        telegram_id=100,
        role=UserRole.ADMIN,
    )
    photo_service = TournamentPhotoService(service.session_factory, clock=service.clock)
    for index in range(2):
        await photo_service.add_photo(
            actor_user_id=1,
            tournament_id=tournament_id,
            telegram_file_id=f"view-album-file-{index}",
            telegram_file_unique_id=f"view-album-unique-{index}",
        )
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    monkeypatch.setattr(admin_result_handlers, "tournament_photo_service", photo_service)
    bot = RecordingBot()

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            _photo_callback_update(
                80,
                user_id=100,
                data=admin_results_kb.AdminResultPlayerCallback(
                    action=admin_results_kb.AdminResultPlayerAction.VIEW_PHOTOS,
                    tournament_id=tournament_id,
                    page=0,
                    player_id=0,
                ).pack(),
            ),
        )

        method_names = [call.__class__.__name__ for call in bot.calls]
        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        assert method_names == [
            "AnswerCallbackQuery",
            "DeleteMessage",
            "SendMediaGroup",
            "SendMessage",
        ]
        assert len([name for name in method_names if name == "SendMessage"]) == 1
        assert "📸 Фотографии" in sent_texts[-1]
        assert "Фотографий: 2" in sent_texts[-1]
        assert all("Фото добавлено" not in text for text in sent_texts)
    finally:
        await bot.session.close()
        await engine.dispose()


async def test_telegram_error_boundary_handles_unexpected_handler_error(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    service = SimpleNamespace(
        list_editable_tournaments=AsyncMock(side_effect=AttributeError("broken keyboard facade"))
    )
    monkeypatch.setattr(admin_result_handlers, "result_service", service)
    bot = RecordingBot()
    update = {
        "update_id": 9301,
        "message": {
            "message_id": 1001,
            "date": 1783598400,
            "chat": {"id": 444, "type": "private"},
            "from": {"id": 444, "is_bot": False, "first_name": "Админ"},
            "text": labels.ADMIN_PANEL_RESULTS,
        },
    }

    try:
        with caplog.at_level("ERROR", logger="app.bot.telegram.runtime"):
            await runtime.telegram_dispatcher.feed_raw_update(bot, update)

        sent_texts = [call.text for call in bot.calls if call.__class__.__name__ == "SendMessage"]
        assert sent_texts == ["Не удалось выполнить действие. Попробуйте ещё раз."]
        assert "traceback" not in sent_texts[0].lower()
        assert any("Unhandled Telegram update error" in record.message for record in caplog.records)
        assert any(getattr(record, "update_id", None) == 9301 for record in caplog.records)
        assert any(getattr(record, "telegram_user_id", None) == 444 for record in caplog.records)
    finally:
        await bot.session.close()


async def test_start_command_opens_registration(monkeypatch: pytest.MonkeyPatch) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(clear=AsyncMock(), set_state=AsyncMock(), update_data=AsyncMock())
    service = SimpleNamespace(
        get_start_view=AsyncMock(
            return_value=UserStartView(status=UserStartStatusView.NEEDS_REGISTRATION)
        ),
    )
    monkeypatch.setattr(user_start_handlers, "user_access_service", service)

    await user_start_handlers.start_command(message, state)

    state.clear.assert_awaited_once()
    service.get_start_view.assert_awaited_once_with(123)
    message.answer.assert_awaited_once()
    answer = message.answer.await_args
    assert answer.args[0] == registration_text.REGISTRATION_GREETING
    buttons = [
        button.text for row in answer.kwargs["reply_markup"].inline_keyboard for button in row
    ]
    assert buttons == ["🆕 Нет, я новый игрок", "🔗 Да, играл ранее"]


async def test_start_command_shows_admin_keyboard_for_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(clear=AsyncMock())
    service = SimpleNamespace(
        get_start_view=AsyncMock(
            return_value=UserStartView(
                status=UserStartStatusView.REGISTERED,
                user=admin_player(1, 123),
            )
        )
    )
    monkeypatch.setattr(user_start_handlers, "user_access_service", service)

    await user_start_handlers.start_command(message, state)

    state.clear.assert_awaited_once()
    service.get_start_view.assert_awaited_once_with(123)
    assert message.answer.await_count == 1
    reply_markup = message.answer.await_args.kwargs["reply_markup"]
    assert labels.MAIN_ADMIN in keyboard_texts(reply_markup)
    assert labels.MAIN_RATING in keyboard_texts(reply_markup)
    assert labels.MAIN_HISTORY in keyboard_texts(reply_markup)
    assert labels.MAIN_HALL_OF_FAME in keyboard_texts(reply_markup)
    assert "🏆 Рейтинг" not in keyboard_texts(reply_markup)


async def test_start_command_is_idempotent_for_imported_historical_user(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'start_user.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        user = create_user(
            telegram_id=123,
            display_name="Дима Боченков",
            role=UserRole.SUPERADMIN,
        )
        user.id = 1
        session.add(user)
        await session.commit()

    monkeypatch.setattr(
        user_start_handlers,
        "user_access_service",
        UserAccessService(session_factory),
    )
    state = SimpleNamespace(clear=AsyncMock())
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )

    try:
        await user_start_handlers.start_command(message, state)
        await user_start_handlers.start_command(message, state)

        async with session_factory() as session:
            users = list((await session.execute(select(User))).scalars())

        assert len(users) == 1
        assert users[0].id == 1
        assert users[0].telegram_id == 123
        assert users[0].display_name == "Дима Боченков"
        assert message.answer.await_count == 2
    finally:
        await engine.dispose()


async def test_historical_admin_can_open_schedule_after_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = admin_player(1, 123, role=UserRole.SUPERADMIN)
    user_service = SimpleNamespace(
        get_start_view=AsyncMock(
            return_value=UserStartView(
                status=UserStartStatusView.REGISTERED,
                user=user,
            )
        )
    )
    tournament = tournament_view(7, date(2026, 7, 8), 1, "Баунти турнир")
    tournament_service = SimpleNamespace(
        get_schedule_for_player=AsyncMock(return_value=[tournament])
    )
    monkeypatch.setattr(user_start_handlers, "user_access_service", user_service)
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    state = SimpleNamespace(clear=AsyncMock())
    start_message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    schedule_message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )

    await user_start_handlers.start_command(start_message, state)
    await user_tournament_handlers.show_tournament_schedule(schedule_message)

    user_service.get_start_view.assert_awaited_once_with(123)
    tournament_service.get_schedule_for_player.assert_awaited_once_with(42)
    assert start_message.answer.await_args.args[0] == "Админ 1, добро пожаловать!"
    assert schedule_message.answer.await_args.args[0] == (
        "Расписание турниров\n\n"
        "Нажми на кнопку турнира, про который хочешь узнать более подробную информацию."
    )
    reply_markup = schedule_message.answer.await_args.kwargs["reply_markup"]
    assert inline_keyboard_texts(reply_markup) == [
        "Среда, 8 июля — Баунти турнир",
        "❌ Выход",
    ]
    callback_data = user_tournaments_kb.TournamentScheduleCallback.unpack(
        reply_markup.inline_keyboard[0][0].callback_data or ""
    )
    assert callback_data.action == user_tournaments_kb.TournamentScheduleAction.DETAIL
    assert callback_data.tournament_id == 7


async def test_schedule_root_uses_inline_buttons_and_hides_body_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournaments = [
        tournament_view(8, date(2026, 7, 9), 2, "Классика"),
        tournament_view(7, date(2026, 7, 8), 1, "Баунти турнир"),
    ]
    tournament_service = SimpleNamespace(
        get_schedule_for_player=AsyncMock(
            return_value=sorted(tournaments, key=lambda item: item.date)
        )
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    message = SimpleNamespace(from_user=SimpleNamespace(id=123), answer=AsyncMock())

    await user_tournament_handlers.show_tournament_schedule(message)

    body = message.answer.await_args.args[0]
    reply_markup = message.answer.await_args.kwargs["reply_markup"]
    assert body == (
        "Расписание турниров\n\n"
        "Нажми на кнопку турнира, про который хочешь узнать более подробную информацию."
    )
    assert "Среда, 8 июля" not in body
    assert inline_keyboard_texts(reply_markup) == [
        "Среда, 8 июля — Баунти турнир",
        "Четверг, 9 июля — Классика",
        "❌ Выход",
    ]
    assert "⬅️ Назад" not in inline_keyboard_texts(reply_markup)


async def test_schedule_empty_root_has_exit_without_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament_service = SimpleNamespace(get_schedule_for_player=AsyncMock(return_value=[]))
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    message = SimpleNamespace(from_user=SimpleNamespace(id=123), answer=AsyncMock())

    await user_tournament_handlers.show_tournament_schedule(message)

    assert message.answer.await_args.args[0] == "Расписание турниров\n\nТурниров пока нет."
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == ["❌ Выход"]


async def test_schedule_still_requires_registered_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament_service = SimpleNamespace(
        get_schedule_for_player=AsyncMock(
            side_effect=user_tournament_handlers.TournamentScheduleNotAllowedError
        )
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=404),
        answer=AsyncMock(),
    )

    await user_tournament_handlers.show_tournament_schedule(message)

    tournament_service.get_schedule_for_player.assert_awaited_once_with(42)
    message.answer.assert_awaited_once_with(tournament_text.SCHEDULE_UNAVAILABLE)


async def test_schedule_tournament_button_opens_db_driven_detail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    details = TournamentScheduleDetailsView(
        id=7,
        date=date(2026, 8, 22),
        tournament_type_name="Тестовый DB-турнир",
        description="Уникальное описание из DTO",
        economy=TournamentEconomyView(
            entry_fee=1234,
            entry_stack=56_789,
            addon_fee=2345,
            addon_stack=67_890,
            rebuys=[TournamentRebuyView(fee=3456, stack=78_901)],
        ),
        rules=TournamentRulesView(
            points_multiplier=Decimal("1.25"),
            prize_place_multiplier=Decimal("1.50"),
            prize_place_multiplier_places="[1, 3]",
            knockout_mode="small_big",
            supports_bonus_points=True,
        ),
    )
    tournament_service = SimpleNamespace(
        get_schedule_tournament_details_for_player=AsyncMock(return_value=details)
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = user_tournaments_kb.TournamentScheduleCallback(
        action=user_tournaments_kb.TournamentScheduleAction.DETAIL,
        tournament_id=7,
    )

    await user_tournament_handlers.navigate_tournament_schedule(callback, callback_data)

    tournament_service.get_schedule_tournament_details_for_player.assert_awaited_once_with(42, 7)
    text = message.edit_text.await_args.args[0]
    assert "🗓 Суббота, 22 августа" in text
    assert "<b>ТЕСТОВЫЙ DB-ТУРНИР</b>" in text
    assert "Уникальное описание из DTO" in text
    assert "<b>Вход:</b>\n💵 1 234 ₽ — 56 789 фишек" in text
    assert "1️⃣ 3 456 ₽ — 78 901 фишек" in text
    assert "<b>Аддон:</b>\n➕ 2 345 ₽ — 67 890 фишек" in text
    assert "Множитель" not in text
    assert message.edit_text.await_args.kwargs["parse_mode"] == "HTML"
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Выход",
    ]


async def test_schedule_detail_hides_optional_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    details = TournamentScheduleDetailsView(
        id=7,
        date=date(2026, 8, 22),
        tournament_type_name="Тихий турнир",
        description=None,
        economy=None,
        rules=None,
    )
    tournament_service = SimpleNamespace(
        get_schedule_tournament_details_for_player=AsyncMock(return_value=details)
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_tournament_handlers.navigate_tournament_schedule(
        callback,
        user_tournaments_kb.TournamentScheduleCallback(
            action=user_tournaments_kb.TournamentScheduleAction.DETAIL,
            tournament_id=7,
        ),
    )

    detail_text = message.edit_text.await_args.args[0]
    assert "<b>ТИХИЙ ТУРНИР</b>" in detail_text
    assert "Условия участия" not in detail_text
    assert "Ребаи" not in detail_text
    assert "Аддон" not in detail_text
    assert "Правила" not in detail_text


async def test_schedule_detail_back_reloads_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(7, date(2026, 7, 8), 1, "Баунти турнир")
    tournament_service = SimpleNamespace(
        get_schedule_for_player=AsyncMock(return_value=[tournament])
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_tournament_handlers.navigate_tournament_schedule(
        callback,
        user_tournaments_kb.TournamentScheduleCallback(
            action=user_tournaments_kb.TournamentScheduleAction.BACK,
        ),
    )

    tournament_service.get_schedule_for_player.assert_awaited_once_with(42)
    assert message.edit_text.await_args.args[0] == (
        "Расписание турниров\n\n"
        "Нажми на кнопку турнира, про который хочешь узнать более подробную информацию."
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Среда, 8 июля — Баунти турнир",
        "❌ Выход",
    ]


async def test_schedule_stale_tournament_returns_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = tournament_view(8, date(2026, 7, 9), 2, "Классика")
    tournament_service = SimpleNamespace(
        get_schedule_tournament_details_for_player=AsyncMock(
            side_effect=user_tournament_handlers.TournamentUnavailableError
        ),
        get_schedule_for_player=AsyncMock(return_value=[tournament]),
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_tournament_handlers.navigate_tournament_schedule(
        callback,
        user_tournaments_kb.TournamentScheduleCallback(
            action=user_tournaments_kb.TournamentScheduleAction.DETAIL,
            tournament_id=7,
        ),
    )

    callback.answer.assert_any_await(tournament_text.SCHEDULE_STALE, show_alert=True)
    assert message.edit_text.await_args.args[0].startswith("Расписание турниров")
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Четверг, 9 июля — Классика",
        "❌ Выход",
    ]


async def test_schedule_exit_deletes_message_and_sends_close_notice() -> None:
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_tournament_handlers.navigate_tournament_schedule(
        callback,
        user_tournaments_kb.TournamentScheduleCallback(
            action=user_tournaments_kb.TournamentScheduleAction.EXIT,
        ),
    )

    callback.answer.assert_awaited_once_with(tournament_text.SCHEDULE_CLOSED)
    message.delete.assert_awaited_once_with()
    message.answer.assert_awaited_once_with(tournament_text.SCHEDULE_CLOSED)


async def test_registration_input_messages_are_deleted() -> None:
    bot = SimpleNamespace(delete_message=AsyncMock())
    message = SimpleNamespace(
        bot=bot,
        chat=SimpleNamespace(id=456),
        delete=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"prompt_message_id": 789}),
        update_data=AsyncMock(),
    )

    await user_registration_handlers._delete_prompt_and_input(message, state)

    bot.delete_message.assert_awaited_once_with(chat_id=456, message_id=789)
    message.delete.assert_awaited_once()
    state.update_data.assert_awaited_once_with(prompt_message_id=None)


async def test_club_address_is_sent_to_active_player(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(require_active_user=AsyncMock(return_value=active_player()))
    monkeypatch.setattr(user_start_handlers, "user_access_service", service)

    await user_start_handlers.show_club_address(message)

    service.require_active_user.assert_awaited_once_with(123)
    message.answer.assert_awaited_once_with(
        "📍 Орехово-Зуево, ул. Ленина, 105\n"
        "🏆 Играем исключительно на рейтинг и спортивный интерес."
    )


async def test_rating_button_shows_four_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(require_active_user=AsyncMock(return_value=active_player()))
    monkeypatch.setattr(user_rating_handlers, "user_access_service", service)

    await user_rating_handlers.show_rating_menu(message)

    answer = message.answer.await_args
    assert answer.args[0] == "Какой рейтинг ты хочешь посмотреть?"
    buttons = [
        button.text for row in answer.kwargs["reply_markup"].inline_keyboard for button in row
    ]
    assert buttons == [
        "🏅 Текущий сезон",
        "🏅❓ За выбранный сезон",
        "🏅⏳ За все время",
        "🥊 Текущий сезон",
        "🥊❓ За выбранный сезон",
        "🥊⏳ Нокауты за все время",
        "❌ Отмена",
    ]


async def test_history_button_shows_years(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(
        list_history_years=AsyncMock(
            return_value=[
                HistoryYearView(year=2026),
                HistoryYearView(year=2025),
            ]
        )
    )
    monkeypatch.setattr(user_history_handlers, "user_statistics_service", service)

    await user_history_handlers.show_history_years(message)

    service.list_history_years.assert_awaited_once_with(42)
    answer = message.answer.await_args
    assert answer.args[0] == "Выберите год"
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "2026",
        "2025",
        "❌ Отмена",
    ]


async def test_history_requires_active_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(
        list_history_years=AsyncMock(side_effect=user_history_handlers.HistoryNotAllowedError)
    )
    monkeypatch.setattr(user_history_handlers, "user_statistics_service", service)

    await user_history_handlers.show_history_years(message)

    message.answer.assert_awaited_once_with("История доступна только активным игрокам.")


async def test_history_callbacks_edit_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    service = SimpleNamespace(
        list_history_months=AsyncMock(
            return_value=[
                HistoryMonthView(year=2026, month=7, label="Июль"),
                HistoryMonthView(year=2026, month=6, label="Июнь"),
            ]
        )
    )
    monkeypatch.setattr(user_history_handlers, "user_statistics_service", service)

    await user_history_handlers.show_history_months(
        callback,
        SimpleNamespace(year=2026, page=0, years_page=0),
    )

    callback.answer.assert_awaited_once_with()
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == "Выберите месяц\n2026 год"
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Июль",
        "Июнь",
        "↩️ К годам",
        "❌ Отмена",
    ]


async def test_history_tournament_result_callback_formats_table(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    result = HistoricalTournamentResultView(
        tournament=HistoricalTournamentView(
            id=7,
            date=date(2026, 7, 17),
            display_name="Классика",
        ),
        rows=[
            HistoricalTournamentResultRowView(
                player_id=1,
                display_name="Игрок Первый",
                place=1,
                knockouts_count=3,
                big_knockouts_count=1,
                total_points=Decimal("42"),
            )
        ],
    )
    service = SimpleNamespace(get_historical_tournament_result=AsyncMock(return_value=result))
    monkeypatch.setattr(user_history_handlers, "user_statistics_service", service)

    await user_history_handlers.show_historical_tournament_result(
        callback,
        SimpleNamespace(
            tournament_id=7,
            year=2026,
            month=7,
            months_page=0,
            tournament_page=0,
            result_page=0,
        ),
    )

    message.edit_text.assert_awaited_once()
    assert "№ Игрок" in message.edit_text.await_args.args[0]
    assert "Очки" in message.edit_text.await_args.args[0]
    assert "42" in message.edit_text.await_args.args[0]
    assert "Игрок Первый" in message.edit_text.await_args.args[0]
    assert message.edit_text.await_args.kwargs["parse_mode"] == "Markdown"
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "↩️ К турнирам",
        "❌ Отмена",
    ]


async def test_hall_of_fame_button_shows_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(
        get_hall_of_fame=AsyncMock(
            return_value=[
                HallOfFameSeasonView(
                    season_id=1,
                    season_name="Сезон 2026",
                    starts_at=date(2026, 1, 1),
                    champion_player_id=1,
                    champion_display_name="Иван",
                    knockout_leader_player_id=2,
                    knockout_leader_display_name="Петр",
                    achievements=(
                        public_achievement(
                            id=1,
                            player_id=1,
                            display_name="Иван",
                            kind=HallOfFameAchievementKind.RATING_WINNER,
                            awarded_at=date(2026, 6, 30),
                        ),
                        public_achievement(
                            id=2,
                            player_id=2,
                            display_name="Петр",
                            kind=HallOfFameAchievementKind.KO_RATING_WINNER,
                            awarded_at=date(2026, 6, 30),
                        ),
                    ),
                )
            ]
        )
    )
    monkeypatch.setattr(user_hall_of_fame_handlers, "user_statistics_service", service)

    await user_hall_of_fame_handlers.show_hall_of_fame(message)

    service.get_hall_of_fame.assert_awaited_once_with(42)
    first_answer = message.answer.await_args_list[0]
    second_answer = message.answer.await_args_list[1]
    assert first_answer.args[0] == (
        "🏆 Зал славы\n\n🏆 - победитель Season Rating\n💥 - победитель KO Season Rating"
    )
    assert second_answer.args[0] == ("Сезон 2026\n🏆 Иван\n💥 Петр")
    assert "reply_markup" not in first_answer.kwargs
    assert "reply_markup" not in second_answer.kwargs
    assert first_answer.kwargs["parse_mode"] == "HTML"
    assert second_answer.kwargs["parse_mode"] == "HTML"


async def test_hall_of_fame_season_without_photos_is_text_card() -> None:
    message = SimpleNamespace(
        answer=AsyncMock(),
        answer_photo=AsyncMock(),
        answer_media_group=AsyncMock(),
    )
    season = HallOfFameSeasonView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        champion_player_id=1,
        champion_display_name="Иван",
        knockout_leader_player_id=2,
        knockout_leader_display_name="Петр",
        achievements=(
            public_achievement(
                id=1,
                player_id=1,
                display_name="Иван",
                kind=HallOfFameAchievementKind.RATING_WINNER,
                awarded_at=date(2026, 8, 31),
            ),
            public_achievement(
                id=2,
                player_id=2,
                display_name="Петр",
                kind=HallOfFameAchievementKind.KO_RATING_WINNER,
                awarded_at=date(2026, 8, 31),
            ),
        ),
    )

    await user_hall_of_fame_handlers._send_hall_of_fame_season(message, season)

    message.answer.assert_awaited_once_with(
        "Лето 2026\n🏆 Иван\n💥 Петр",
        parse_mode="HTML",
    )
    message.answer_photo.assert_not_awaited()
    message.answer_media_group.assert_not_awaited()


async def test_hall_of_fame_season_with_one_photo_uses_captioned_photo() -> None:
    message = SimpleNamespace(
        answer=AsyncMock(),
        answer_photo=AsyncMock(),
        answer_media_group=AsyncMock(),
    )
    season = HallOfFameSeasonView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        champion_player_id=1,
        champion_display_name="Иван",
        knockout_leader_player_id=2,
        knockout_leader_display_name="Петр",
        photos=(HallOfFamePhotoView(id=1, telegram_file_id="champion-photo", position=0),),
        achievements=(
            public_achievement(
                id=1,
                player_id=1,
                display_name="Иван",
                kind=HallOfFameAchievementKind.RATING_WINNER,
                awarded_at=date(2026, 8, 31),
            ),
            public_achievement(
                id=2,
                player_id=2,
                display_name="Петр",
                kind=HallOfFameAchievementKind.KO_RATING_WINNER,
                awarded_at=date(2026, 8, 31),
            ),
        ),
    )

    await user_hall_of_fame_handlers._send_hall_of_fame_season(message, season)

    message.answer.assert_not_awaited()
    message.answer_photo.assert_awaited_once_with(
        "champion-photo",
        caption="Лето 2026\n🏆 Иван\n💥 Петр",
        parse_mode="HTML",
    )
    message.answer_media_group.assert_not_awaited()


async def test_hall_of_fame_season_with_two_photos_uses_captioned_collage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        answer=AsyncMock(),
        answer_photo=AsyncMock(),
        answer_media_group=AsyncMock(),
        bot=SimpleNamespace(),
    )
    season = HallOfFameSeasonView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        champion_player_id=1,
        champion_display_name="Иван",
        knockout_leader_player_id=2,
        knockout_leader_display_name="Петр",
        photos=(
            HallOfFamePhotoView(id=1, telegram_file_id="champion-photo", position=0),
            HallOfFamePhotoView(id=2, telegram_file_id="knockout-photo", position=1),
        ),
        achievements=(
            public_achievement(
                id=1,
                player_id=1,
                display_name="Иван",
                kind=HallOfFameAchievementKind.RATING_WINNER,
                awarded_at=date(2026, 8, 31),
            ),
            public_achievement(
                id=2,
                player_id=2,
                display_name="Петр",
                kind=HallOfFameAchievementKind.KO_RATING_WINNER,
                awarded_at=date(2026, 8, 31),
            ),
        ),
    )

    collage = object()
    build_collage = AsyncMock(return_value=collage)
    monkeypatch.setattr(user_hall_of_fame_handlers, "build_photo_collage", build_collage)

    await user_hall_of_fame_handlers._send_hall_of_fame_season(message, season)

    build_collage.assert_awaited_once_with(message.bot, ["champion-photo", "knockout-photo"])
    message.answer.assert_not_awaited()
    message.answer_photo.assert_awaited_once_with(
        collage,
        caption="Лето 2026\n🏆 Иван\n💥 Петр",
        parse_mode="HTML",
    )
    message.answer_media_group.assert_not_awaited()


async def test_superadmin_hall_of_fame_lists_completed_seasons(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(
        list_seasons=AsyncMock(
            return_value=[
                HallOfFameSeasonListItemView(
                    season_id=1,
                    season_name="Лето 2026",
                    starts_at=date(2026, 6, 1),
                    ends_at=date(2026, 8, 31),
                )
            ]
        )
    )
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )
    state = MutableState()

    await superadmin_hall_of_fame_handlers.show_hall_of_fame_management(message, state)

    service.list_seasons.assert_awaited_once_with(1)
    answer = message.answer.await_args
    assert answer.args[0] == "🏆 Наполнение Зала славы\n\nВыбери сезон:"
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == ["Лето 2026", "❌ Отмена"]


def test_superadmin_hall_of_fame_season_list_paginates_after_five_items() -> None:
    seasons = [
        HallOfFameSeasonListItemView(
            season_id=index,
            season_name=f"Сезон {index}",
            starts_at=date(2026, index, 1),
            ends_at=None,
        )
        for index in range(1, 7)
    ]

    first = pagination_service.paginate(seasons, page=0, page_size=5)
    second = pagination_service.paginate(seasons, page=1, page_size=5)

    assert inline_keyboard_texts(superadmin_hall_of_fame_kb.seasons_keyboard(first)) == [
        "Сезон 1",
        "Сезон 2",
        "Сезон 3",
        "Сезон 4",
        "Сезон 5",
        "1/2",
        "➡️",
        "❌ Отмена",
    ]
    assert inline_keyboard_texts(superadmin_hall_of_fame_kb.seasons_keyboard(second)) == [
        "Сезон 6",
        "⬅️",
        "2/2",
        "❌ Отмена",
    ]


async def test_hall_of_fame_today_date_starts_existing_player_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = MutableState()
    await state.set_state(HallOfFameStates.entering_awarded_at)
    await state.update_data(
        hall_season_id=1,
        hall_field=superadmin_hall_of_fame_kb.HallOfFameField.GRAND_MONTH.value,
        hall_page=2,
    )
    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        message_id=99,
        answer=AsyncMock(),
        edit_text=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123), message=message, answer=AsyncMock()
    )
    entry = HallOfFameEntryView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        ends_at=date(2026, 8, 31),
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
    )
    service = SimpleNamespace(get_season_hall_of_fame=AsyncMock(return_value=entry))
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_date_action(
        callback,
        superadmin_hall_of_fame_kb.HallOfFameDateCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameDateAction.TODAY,
            season_id=1,
            field=superadmin_hall_of_fame_kb.HallOfFameField.GRAND_MONTH,
        ),
        state,
    )

    assert state.state == HallOfFameStates.entering_player_name
    assert state.data["hall_awarded_at"] == club_clock.today().isoformat()
    assert "Введи имя для 🏅 Победитель Grand Month" in message.edit_text.await_args.args[0]
    message.answer.assert_not_awaited()


async def test_hall_of_fame_delete_all_photos_requires_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = HallOfFameEntryView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        ends_at=date(2026, 8, 31),
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
    )
    service = SimpleNamespace(
        delete_all_photos=AsyncMock(),
        get_season_hall_of_fame=AsyncMock(return_value=entry),
    )
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123), message=message, answer=AsyncMock()
    )
    state = MutableState()

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_photo_action(
        callback,
        superadmin_hall_of_fame_kb.HallOfFamePhotoCallback(
            action=superadmin_hall_of_fame_kb.HallOfFamePhotoAction.DELETE_ALL,
            season_id=1,
        ),
        state,
    )
    service.delete_all_photos.assert_not_awaited()
    assert message.edit_text.await_args.args[0] == "Удалить все фотографии этого сезона?"

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_photo_action(
        callback,
        superadmin_hall_of_fame_kb.HallOfFamePhotoCallback(
            action=superadmin_hall_of_fame_kb.HallOfFamePhotoAction.CONFIRM_DELETE_ALL,
            season_id=1,
        ),
        state,
    )
    service.delete_all_photos.assert_awaited_once_with(1, 1)


async def test_hall_of_fame_inline_kind_back_cycles_edit_one_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = HallOfFameEntryView(
        season_id=1,
        season_name="Осень 2026",
        starts_at=date(2026, 9, 1),
        ends_at=None,
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
    )
    service = SimpleNamespace(get_season_hall_of_fame=AsyncMock(return_value=entry))
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )
    state = MutableState()
    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        message_id=50,
        edit_text=AsyncMock(),
        answer=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123), message=message, answer=AsyncMock()
    )

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_card_action(
        callback,
        superadmin_hall_of_fame_kb.HallOfFameCardCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameCardAction.ACHIEVEMENTS,
            season_id=1,
            page=0,
        ),
        state,
    )
    for field in (
        superadmin_hall_of_fame_kb.HallOfFameField.GRAND_KNOCKOUT,
        superadmin_hall_of_fame_kb.HallOfFameField.RATING_WINNER,
    ):
        await superadmin_hall_of_fame_handlers.select_hall_of_fame_card_action(
            callback,
            superadmin_hall_of_fame_kb.HallOfFameCardCallback(
                action=superadmin_hall_of_fame_kb.HallOfFameCardAction.SELECT_KIND,
                season_id=1,
                page=0,
                kind=field,
            ),
            state,
        )
        await superadmin_hall_of_fame_handlers.select_hall_of_fame_date_action(
            callback,
            superadmin_hall_of_fame_kb.HallOfFameDateCallback(
                action=superadmin_hall_of_fame_kb.HallOfFameDateAction.BACK,
                season_id=1,
                field=field,
            ),
            state,
        )

    assert message.edit_text.await_count == 5
    message.answer.assert_not_awaited()


async def test_hall_of_fame_manual_date_player_selection_and_save_deactivate_keyboards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player = UserView(
        id=10,
        telegram_id=None,
        display_name="Иван",
        status=UserStatus.ACTIVE,
        role=UserRole.PLAYER,
    )
    empty_entry = HallOfFameEntryView(
        season_id=1,
        season_name="Осень 2026",
        starts_at=date(2026, 9, 1),
        ends_at=None,
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
    )
    saved_entry = HallOfFameEntryView(
        season_id=1,
        season_name="Осень 2026",
        starts_at=date(2026, 9, 1),
        ends_at=None,
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
        achievements=(
            management_achievement(
                id=44,
                player=player,
                kind=HallOfFameAchievementKind.GRAND_KNOCKOUT,
                awarded_at=date(2026, 9, 24),
            ),
        ),
    )
    candidate = HallOfFameCandidateView(user=player, score=100, reason="")
    service = SimpleNamespace(
        get_season_hall_of_fame=AsyncMock(return_value=empty_entry),
        get_player=AsyncMock(return_value=candidate),
        search_players=AsyncMock(return_value=[candidate]),
        set_achievement=AsyncMock(return_value=saved_entry),
    )
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )
    state = MutableState()
    await state.set_state(HallOfFameStates.entering_awarded_at)
    await state.update_data(
        hall_season_id=1,
        hall_field=superadmin_hall_of_fame_kb.HallOfFameField.GRAND_KNOCKOUT.value,
        hall_page=1,
        hall_date_prompt_chat_id=123,
        hall_date_prompt_message_id=77,
    )
    player_prompt = SimpleNamespace(chat=SimpleNamespace(id=123), message_id=78)
    input_message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        text="24.09.2026",
        chat=SimpleNamespace(id=123),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(return_value=player_prompt),
    )

    await superadmin_hall_of_fame_handlers.enter_hall_of_fame_awarded_at(input_message, state)

    input_message.bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=123,
        message_id=77,
        reply_markup=None,
    )
    assert (
        "Введи имя для 🥊 Победитель Grand Knockout (24.09.2026)"
        in (input_message.answer.await_args.args[0])
    )

    search_message = SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock())
    search_callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=search_message,
        answer=AsyncMock(),
    )
    await state.update_data(hall_query="Иван")
    await state.set_state(HallOfFameStates.selecting_player)
    await superadmin_hall_of_fame_handlers.select_hall_of_fame_candidate(
        search_callback,
        superadmin_hall_of_fame_kb.HallOfFameSearchCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameSearchAction.OPEN,
            season_id=1,
            field=superadmin_hall_of_fame_kb.HallOfFameField.GRAND_KNOCKOUT,
            player_id=10,
        ),
        state,
    )
    assert "Подтверди назначение:" in search_message.edit_text.await_args.args[0]
    search_message.answer.assert_not_awaited()

    await superadmin_hall_of_fame_handlers.confirm_hall_of_fame_player(
        search_callback,
        superadmin_hall_of_fame_kb.HallOfFameConfirmCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameConfirmAction.BACK,
            season_id=1,
            field=superadmin_hall_of_fame_kb.HallOfFameField.GRAND_KNOCKOUT,
            player_id=10,
        ),
        state,
    )
    assert search_message.edit_text.await_args.args[0] == "Выбери игрока:"
    search_message.answer.assert_not_awaited()

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_candidate(
        search_callback,
        superadmin_hall_of_fame_kb.HallOfFameSearchCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameSearchAction.OPEN,
            season_id=1,
            field=superadmin_hall_of_fame_kb.HallOfFameField.GRAND_KNOCKOUT,
            player_id=10,
        ),
        state,
    )

    confirmation_message = SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock())
    confirmation_callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=confirmation_message,
        answer=AsyncMock(),
    )
    await superadmin_hall_of_fame_handlers.confirm_hall_of_fame_player(
        confirmation_callback,
        superadmin_hall_of_fame_kb.HallOfFameConfirmCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameConfirmAction.CONFIRM,
            season_id=1,
            field=superadmin_hall_of_fame_kb.HallOfFameField.GRAND_KNOCKOUT,
            player_id=10,
        ),
        state,
    )
    saved_text = confirmation_message.edit_text.await_args.args[0]
    assert saved_text.startswith("🏆 Награды\nОсень 2026")
    assert "🥊 Иван (24.09.2026)" in saved_text
    confirmation_message.answer.assert_not_awaited()


async def test_hall_of_fame_delete_flow_targets_exact_occurrence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player = UserView(
        id=10,
        telegram_id=None,
        display_name="Иван",
        status=UserStatus.ACTIVE,
        role=UserRole.PLAYER,
    )
    first = management_achievement(
        id=41,
        player=player,
        kind=HallOfFameAchievementKind.GRAND_MONTH,
        awarded_at=date(2026, 8, 15),
    )
    second = management_achievement(
        id=42,
        player=player,
        kind=HallOfFameAchievementKind.GRAND_MONTH,
        awarded_at=date(2026, 9, 20),
    )
    entry = HallOfFameEntryView(
        season_id=1,
        season_name="Осень 2026",
        starts_at=date(2026, 9, 1),
        ends_at=None,
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
        achievements=(second, first),
    )
    refreshed = HallOfFameEntryView(
        season_id=1,
        season_name="Осень 2026",
        starts_at=date(2026, 9, 1),
        ends_at=None,
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
        achievements=(first,),
    )
    service = SimpleNamespace(
        get_season_hall_of_fame=AsyncMock(return_value=entry),
        delete_achievement=AsyncMock(return_value=refreshed),
    )
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )
    state = MutableState()
    await state.set_state(HallOfFameStates.selecting_achievement_deletion)
    await state.update_data(hall_page=1)
    message = SimpleNamespace(
        edit_text=AsyncMock(), edit_reply_markup=AsyncMock(), answer=AsyncMock()
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123), message=message, answer=AsyncMock()
    )

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_delete_action(
        callback,
        superadmin_hall_of_fame_kb.HallOfFameDeleteCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameDeleteAction.OPEN,
            season_id=1,
            achievement_id=42,
        ),
        state,
    )
    service.delete_achievement.assert_not_awaited()
    assert "🏅 Победитель Grand Month (20.09.2026) — Иван" in message.edit_text.await_args.args[0]

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_delete_action(
        callback,
        superadmin_hall_of_fame_kb.HallOfFameDeleteCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameDeleteAction.CONFIRM,
            season_id=1,
            achievement_id=42,
        ),
        state,
    )

    service.delete_achievement.assert_awaited_once_with(1, 42)
    assert message.edit_text.await_args.args[0].startswith("🗑 Удалена награда")
    assert message.edit_text.await_args.kwargs["reply_markup"] is None
    assert "🏅 Иван (15.08.2026)" in message.answer.await_args.kwargs["text"]
    assert "20.09.2026" not in message.answer.await_args.kwargs["text"]


async def test_superadmin_hall_of_fame_opens_card_and_searches_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    champion = UserView(
        id=10,
        telegram_id=None,
        display_name="Иван",
        status=UserStatus.ACTIVE,
        role=UserRole.ADMIN,
    )
    entry = HallOfFameEntryView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        ends_at=date(2026, 8, 31),
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
    )
    service = SimpleNamespace(
        get_season_hall_of_fame=AsyncMock(return_value=entry),
        search_players=AsyncMock(
            return_value=[HallOfFameCandidateView(user=champion, score=300, reason="")]
        ),
    )
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_season(
        callback,
        superadmin_hall_of_fame_kb.HallOfFameSeasonCallback(
            action=superadmin_hall_of_fame_kb.HallOfFameSeasonAction.OPEN,
            page=0,
            season_id=1,
        ),
        state,
    )

    assert "🏆 Зал славы" in message.edit_text.await_args.args[0]
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "📸 Фото",
        "🏆 Награды",
        "⬅️ Назад",
        "❌ Отмена",
    ]

    search_message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        text="Иван",
        answer=AsyncMock(),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        chat=SimpleNamespace(id=123),
    )
    await state.set_state(HallOfFameStates.entering_player_name)
    await state.update_data(
        hall_season_id=1,
        hall_field=superadmin_hall_of_fame_kb.HallOfFameField.RATING_WINNER.value,
        hall_awarded_at=date(2026, 8, 31).isoformat(),
    )

    await superadmin_hall_of_fame_handlers.search_hall_of_fame_player(search_message, state)

    service.search_players.assert_awaited_once_with(1, "Иван")
    search_answer = search_message.answer.await_args
    assert search_answer.args[0] == "Выбери игрока:"
    assert inline_keyboard_texts(search_answer.kwargs["reply_markup"]) == [
        "Иван",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_hall_of_fame_photo_prompt_opens_and_collects_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entry = HallOfFameEntryView(
        season_id=1,
        season_name="Зима 2025",
        starts_at=date(2025, 1, 1),
        ends_at=date(2025, 3, 31),
        champion=UserView(
            id=10,
            telegram_id=None,
            display_name="Иван",
            status=UserStatus.ACTIVE,
            role=UserRole.PLAYER,
        ),
        knockout_leader=None,
    )
    service = SimpleNamespace(get_season_hall_of_fame=AsyncMock(return_value=entry))
    monkeypatch.setattr(
        superadmin_hall_of_fame_handlers,
        "hall_of_fame_management_service",
        service,
    )
    source_message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=source_message,
        answer=AsyncMock(),
    )
    state = MutableState()

    await superadmin_hall_of_fame_handlers.select_hall_of_fame_photo_action(
        callback,
        superadmin_hall_of_fame_kb.HallOfFamePhotoCallback(
            action=superadmin_hall_of_fame_kb.HallOfFamePhotoAction.OPEN_ADD,
            season_id=1,
        ),
        state,
    )

    assert state.state == HallOfFameStates.collecting_photo
    assert source_message.edit_text.await_args.args[0] == (
        "📸 Фото Зала славы\n\nПришли одну фотографию для сезона «Зима 2025»."
    )

    photo_message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        chat=SimpleNamespace(id=123),
        photo=[SimpleNamespace(file_id="small", file_unique_id="small-u")],
        answer_photo=AsyncMock(),
        answer=AsyncMock(),
    )

    await superadmin_hall_of_fame_handlers.collect_hall_of_fame_photo(photo_message, state)

    photo_message.answer_photo.assert_awaited_once_with("small")
    photo_message.answer.assert_awaited_once()
    assert photo_message.answer.await_args.args[0] == ("Добавить это фото для сезона «Зима 2025»?")
    assert state.data["hall_photo_file_id"] == "small"
    assert state.data["hall_photo_file_unique_id"] == "small-u"


def test_superadmin_hall_of_fame_card_and_submenus() -> None:
    champion = UserView(
        id=10,
        telegram_id=None,
        display_name="Иван",
        status=UserStatus.ACTIVE,
        role=UserRole.PLAYER,
    )
    champion_only = HallOfFameEntryView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        ends_at=date(2026, 8, 31),
        champion=champion,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
        achievements=(
            management_achievement(
                id=1,
                player=champion,
                kind=HallOfFameAchievementKind.RATING_WINNER,
                awarded_at=date(2026, 8, 31),
            ),
        ),
    )
    assert inline_keyboard_texts(
        superadmin_hall_of_fame_kb.season_card_keyboard(entry=champion_only, page=0)
    ) == [
        "📸 Фото",
        "🏆 Награды",
        "⬅️ Назад",
        "❌ Отмена",
    ]

    assert hall_management_fmt.season_card(champion_only) == (
        "🏆 Зал славы\nЛето 2026\n📸 Фото: 0\n🏆 Иван"
    )
    assert hall_management_fmt.achievements_menu(champion_only) == (
        "🏆 Награды\nЛето 2026\n🏆 Иван"
    )
    assert inline_keyboard_texts(
        superadmin_hall_of_fame_kb.achievements_keyboard(entry=champion_only, page=0)
    ) == [
        "💍 Победитель Grand Season",
        "🏆 Победитель Season Rating",
        "💥 Победитель KO Season Rating",
        "🏅 Победитель Grand Month",
        "🥊 Победитель Grand Knockout",
        "🗑 Удалить награду",
        "⬅️ Назад",
        "❌ Отмена",
    ]
    removal_entry = replace(
        champion_only,
        achievements=tuple(
            management_achievement(
                id=index,
                player=champion,
                kind=kind,
                awarded_at=date(2026, 8, 31),
            )
            for index, kind in enumerate(ACHIEVEMENT_KIND_ORDER, start=1)
        ),
    )
    assert inline_keyboard_texts(
        superadmin_hall_of_fame_kb.delete_achievements_keyboard(entry=removal_entry)
    )[:5] == [
        "💍 Иван",
        "🏆 Иван",
        "💥 Иван",
        "🏅 Иван — 31.08",
        "🥊 Иван — 31.08",
    ]
    assert inline_keyboard_texts(
        superadmin_hall_of_fame_kb.photo_menu_keyboard(season_id=1, page=0)
    ) == [
        "➕ Добавить фото",
        "🗑 Удалить все фото",
        "⬅️ Назад",
        "❌ Отмена",
    ]


def test_hall_of_fame_back_callbacks_preserve_one_level_navigation() -> None:
    entry = HallOfFameEntryView(
        season_id=1,
        season_name="Лето 2026",
        starts_at=date(2026, 6, 1),
        ends_at=None,
        champion=None,
        knockout_leader=None,
        achievement_types=ACHIEVEMENT_TYPE_VIEWS,
    )
    field = superadmin_hall_of_fame_kb.HallOfFameField.GRAND_MONTH
    assert "🗑 Удалить награду" not in inline_keyboard_texts(
        superadmin_hall_of_fame_kb.achievements_keyboard(entry=entry, page=2)
    )

    season_back = superadmin_hall_of_fame_kb.HallOfFameCardCallback.unpack(
        superadmin_hall_of_fame_kb.season_card_keyboard(entry=entry, page=2)
        .inline_keyboard[-2][0]
        .callback_data
    )
    menu_back = superadmin_hall_of_fame_kb.HallOfFameCardCallback.unpack(
        superadmin_hall_of_fame_kb.achievements_keyboard(entry=entry, page=2)
        .inline_keyboard[-2][0]
        .callback_data
    )
    date_back = superadmin_hall_of_fame_kb.HallOfFameDateCallback.unpack(
        superadmin_hall_of_fame_kb.date_prompt_keyboard(
            season_id=1, field=field, today_label="24.09.2026"
        )
        .inline_keyboard[-2][0]
        .callback_data
    )
    name_back = superadmin_hall_of_fame_kb.HallOfFameSearchCallback.unpack(
        superadmin_hall_of_fame_kb.search_prompt_keyboard(season_id=1, field=field)
        .inline_keyboard[-2][0]
        .callback_data
    )
    results_back = superadmin_hall_of_fame_kb.HallOfFameSearchCallback.unpack(
        superadmin_hall_of_fame_kb.search_results_keyboard(season_id=1, field=field, candidates=[])
        .inline_keyboard[-2][0]
        .callback_data
    )
    confirmation_back = superadmin_hall_of_fame_kb.HallOfFameConfirmCallback.unpack(
        superadmin_hall_of_fame_kb.confirmation_keyboard(season_id=1, field=field, player_id=10)
        .inline_keyboard[-2][0]
        .callback_data
    )

    assert season_back.action == superadmin_hall_of_fame_kb.HallOfFameCardAction.BACK
    assert menu_back.action == superadmin_hall_of_fame_kb.HallOfFameCardAction.BACK_HUB
    assert date_back.action == superadmin_hall_of_fame_kb.HallOfFameDateAction.BACK
    assert name_back.action == superadmin_hall_of_fame_kb.HallOfFameSearchAction.BACK_DATE
    assert results_back.action == superadmin_hall_of_fame_kb.HallOfFameSearchAction.BACK_NAME
    assert confirmation_back.action == superadmin_hall_of_fame_kb.HallOfFameConfirmAction.BACK


async def test_hall_of_fame_requires_active_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(
        get_hall_of_fame=AsyncMock(side_effect=user_hall_of_fame_handlers.HallOfFameNotAllowedError)
    )
    monkeypatch.setattr(user_hall_of_fame_handlers, "user_statistics_service", service)

    await user_hall_of_fame_handlers.show_hall_of_fame(message)

    message.answer.assert_awaited_once_with("Зал славы доступен только активным игрокам.")


async def test_history_cancel_deletes_message_and_sends_confirmation() -> None:
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(message=message, answer=AsyncMock())

    await user_history_handlers.cancel_history(callback)

    callback.answer.assert_awaited_once_with("История закрыта")
    message.delete.assert_awaited_once()
    message.answer.assert_awaited_once_with("История закрыта")


async def test_rating_callback_edits_selected_rating(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rating_service = SimpleNamespace(
        get_rating_for_player=AsyncMock(
            return_value=RatingResultView(
                title="Рейтинг — текущий сезон",
                rows=[
                    PointsRatingView(
                        player_id=1,
                        display_name="Игрок Первый",
                        total_points=Decimal("120"),
                        tournaments_count=3,
                        hall_of_fame_achievements=(
                            RatingAchievementView(
                                id=1,
                                kind=HallOfFameAchievementKind.GRAND_KNOCKOUT,
                                awarded_at=date(2026, 1, 1),
                                title="Победитель Grand Knockout",
                                emoji="🥊",
                                custom_emoji_id="5368324170671202286",
                            ),
                        ),
                    )
                ],
                current_player_id=1,
            )
        )
    )
    monkeypatch.setattr(user_rating_handlers, "rating_service", rating_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(kind=RatingKind.CURRENT_SEASON, page=0)

    await user_rating_handlers.show_rating(callback, callback_data)

    rating_service.get_rating_for_player.assert_awaited_once_with(
        actor_user_id=42,
        kind=RatingKind.CURRENT_SEASON,
        season_id=None,
    )
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == (
        "Рейтинг — текущий сезон\n🎲 - количество турниров\n"
        '<tg-emoji emoji-id="5368324170671202286">🥊</tg-emoji> - '
        "победитель Grand Knockout\n\n"
        '👉 1. <b>Игрок Первый</b> <tg-emoji emoji-id="5368324170671202286">'
        "🥊</tg-emoji> — 120 | 🎲 3"
    )
    assert message.edit_text.await_args.kwargs["parse_mode"] == "HTML"
    buttons = [
        button.text
        for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert buttons == ["1-1 из 1", "⬅️ Назад", "❌ Закрыть рейтинг"]


async def test_rating_callback_opens_current_player_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        PointsRatingView(
            player_id=player_id,
            display_name=f"Игрок {player_id}",
            total_points=Decimal(100 - player_id),
            tournaments_count=1,
        )
        for player_id in range(1, 13)
    ]
    rating_service = SimpleNamespace(
        get_rating_for_player=AsyncMock(
            return_value=RatingResultView(
                title="Рейтинг — текущий сезон",
                rows=rows,
                current_player_id=12,
            )
        )
    )
    monkeypatch.setattr(user_rating_handlers, "rating_service", rating_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(kind=RatingKind.CURRENT_SEASON, page=-1)

    await user_rating_handlers.show_rating(callback, callback_data)

    assert "11. Игрок 11" in message.edit_text.await_args.args[0]
    assert "<b>Игрок 12</b>" in message.edit_text.await_args.args[0]
    buttons = [
        button.text
        for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert buttons == ["⬅️", "11-12 из 12", "⬅️ Назад", "❌ Закрыть рейтинг"]


async def test_rating_selected_season_picker_and_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seasons = [
        SeasonOptionView(id=2, name="Лето 2026", starts_at=date(2026, 6, 1), ends_at=None),
        SeasonOptionView(
            id=1,
            name="Весна 2026",
            starts_at=date(2026, 3, 1),
            ends_at=date(2026, 5, 31),
        ),
    ]
    rating_service = SimpleNamespace(
        list_rating_seasons=AsyncMock(return_value=seasons),
        get_rating_for_player=AsyncMock(
            return_value=RatingResultView(
                title="Рейтинг — Весна 2026",
                rows=[
                    PointsRatingView(
                        player_id=1,
                        display_name="Игрок Первый",
                        total_points=Decimal("120"),
                        tournaments_count=3,
                    )
                ],
                current_player_id=1,
            )
        ),
    )
    monkeypatch.setattr(user_rating_handlers, "rating_service", rating_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_rating_handlers.show_rating_season_picker(
        callback,
        user_rating_kb.RatingSeasonPageCallback(kind=RatingKind.SELECTED_SEASON, page=0),
    )

    rating_service.list_rating_seasons.assert_awaited_once_with(42)
    assert message.edit_text.await_args.args[0] == "Выбери сезон."
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Лето 2026",
        "Весна 2026",
        "⬅️ Назад",
        "❌ Отмена",
    ]

    await user_rating_handlers.show_rating_for_selected_season(
        callback,
        user_rating_kb.RatingSeasonCallback(
            kind=RatingKind.SELECTED_SEASON,
            season_id=1,
            season_page=0,
        ),
    )

    rating_service.get_rating_for_player.assert_awaited_once_with(
        actor_user_id=42,
        kind=RatingKind.SELECTED_SEASON,
        season_id=1,
    )
    assert "Рейтинг — Весна 2026" in message.edit_text.await_args.args[0]


async def test_rating_menu_cancel_deletes_message() -> None:
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    callback_data = SimpleNamespace(action=user_rating_kb.RatingCancelAction.CANCEL)

    await user_rating_handlers.cancel_rating(callback, callback_data)

    callback.answer.assert_awaited_once_with("Отмена")
    message.delete.assert_awaited_once()
    message.answer.assert_awaited_once_with("Отмена")


async def test_rating_close_deletes_message() -> None:
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    callback_data = SimpleNamespace(action=user_rating_kb.RatingCancelAction.CLOSE)

    await user_rating_handlers.cancel_rating(callback, callback_data)

    callback.answer.assert_awaited_once_with("Рейтинг закрыт")
    message.delete.assert_awaited_once()
    message.answer.assert_awaited_once_with("Рейтинг закрыт")


async def test_rating_back_returns_root_menu() -> None:
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    callback_data = SimpleNamespace(action=user_rating_kb.RatingCancelAction.BACK)

    await user_rating_handlers.cancel_rating(callback, callback_data)

    callback.answer.assert_awaited_once_with()
    assert message.edit_text.await_args.args[0] == "Какой рейтинг ты хочешь посмотреть?"


async def test_profile_button_shows_two_filters(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    service = SimpleNamespace(require_active_user=AsyncMock(return_value=active_player()))
    monkeypatch.setattr(user_profile_handlers, "user_access_service", service)

    await user_profile_handlers.show_profile_menu(message)

    answer = message.answer.await_args
    assert answer.args[0] == "За какой период ты хочешь посмотреть свои достижения?"
    buttons = [
        button.text for row in answer.kwargs["reply_markup"].inline_keyboard for button in row
    ]
    assert buttons == [
        "🏆 Текущий сезон",
        "🏆❓ За выбранный сезон",
        "⏳ За все время",
        "❌ Отмена",
    ]


async def test_profile_callback_sends_selected_profile(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    profile_service = SimpleNamespace(
        get_profile_for_player=AsyncMock(return_value=("Твой профиль — текущий сезон", None)),
        list_prize_tournaments_for_player=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(user_profile_handlers, "profile_service", profile_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(kind=ProfileKind.CURRENT_SEASON)

    await user_profile_handlers.show_profile(callback, callback_data)

    profile_service.get_profile_for_player.assert_awaited_once_with(
        actor_user_id=42,
        kind=ProfileKind.CURRENT_SEASON,
        season_id=None,
    )
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == (
        "Твой профиль — текущий сезон\n\nПрофиль не найден. Нажми /start."
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Закрыть рейтинг",
    ]
    profile_service.list_prize_tournaments_for_player.assert_not_awaited()


async def test_profile_callback_shows_details_button_when_prizes_exist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stats = PlayerProfileView(
        display_name="Дима",
        total_points=Decimal("3250"),
        knockouts_count=14,
        big_knockouts_count=0,
        tournaments_count=27,
        first_places_count=1,
        second_places_count=0,
        third_places_count=0,
        fourth_places_count=0,
        fifth_places_count=0,
        rating_position=7,
        rating_participants_count=44,
        prize_percent=41,
    )
    prize = PlayerPrizeTournamentView(
        tournament_id=10,
        date=date(2026, 8, 15),
        display_name="Double",
        place=1,
    )
    profile_service = SimpleNamespace(
        get_profile_for_player=AsyncMock(return_value=("Твой профиль — текущий сезон", stats)),
        list_prize_tournaments_for_player=AsyncMock(return_value=[prize]),
    )
    monkeypatch.setattr(user_profile_handlers, "profile_service", profile_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_profile_handlers.show_profile(
        callback,
        user_profile_kb.ProfileCallback(kind=ProfileKind.CURRENT_SEASON),
    )

    assert (
        "⭐ 3250 (7 место из 44) | 🎯 41% | 🥊 14 | 🎲 27" in (message.edit_text.await_args.args[0])
    )
    assert "Под кнопкой «Подробнее»" not in message.edit_text.await_args.args[0]
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "🥇🥈🥉 Призовые места",
        "⬅️ Назад",
        "❌ Закрыть рейтинг",
    ]


async def test_profile_selected_season_picker_and_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seasons = [
        SeasonOptionView(id=2, name="Лето 2026", starts_at=date(2026, 6, 1), ends_at=None),
        SeasonOptionView(
            id=1,
            name="Весна 2026",
            starts_at=date(2026, 3, 1),
            ends_at=date(2026, 5, 31),
        ),
    ]
    profile_service = SimpleNamespace(
        list_profile_seasons=AsyncMock(return_value=seasons),
        get_profile_for_player=AsyncMock(return_value=("Твой профиль — Весна 2026", None)),
        list_prize_tournaments_for_player=AsyncMock(return_value=[]),
    )
    monkeypatch.setattr(user_profile_handlers, "profile_service", profile_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_profile_handlers.show_profile_season_picker(
        callback,
        user_profile_kb.ProfileSeasonPageCallback(page=0),
    )

    profile_service.list_profile_seasons.assert_awaited_once_with(42)
    assert message.edit_text.await_args.args[0] == "Выбери сезон."
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Лето 2026",
        "Весна 2026",
        "⬅️ Назад",
        "❌ Отмена",
    ]

    await user_profile_handlers.show_profile_for_selected_season(
        callback,
        user_profile_kb.ProfileSeasonCallback(season_id=1, season_page=0),
    )

    profile_service.get_profile_for_player.assert_awaited_once_with(
        actor_user_id=42,
        kind=ProfileKind.SELECTED_SEASON,
        season_id=1,
    )
    assert message.edit_text.await_args.args[0] == (
        "Твой профиль — Весна 2026\n\nПрофиль не найден. Нажми /start."
    )


async def test_profile_details_list_and_tournament_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prizes = [
        PlayerPrizeTournamentView(
            tournament_id=index,
            date=date(2026, 8, 20 - index),
            display_name=f"Type {index}",
            place=(index % 5) + 1,
        )
        for index in range(1, 7)
    ]
    profile_service = SimpleNamespace(
        list_prize_tournaments_for_player=AsyncMock(return_value=prizes),
    )
    history_result = HistoricalTournamentResultView(
        tournament=HistoricalTournamentView(
            id=2,
            date=date(2026, 8, 18),
            display_name="Type 2",
        ),
        rows=[
            HistoricalTournamentResultRowView(
                player_id=1,
                display_name="Дима",
                place=1,
                knockouts_count=0,
                big_knockouts_count=0,
                bonus_points=0,
                total_points=Decimal("42"),
            )
        ],
    )
    statistics_service = SimpleNamespace(
        get_historical_tournament_result=AsyncMock(return_value=history_result),
    )
    monkeypatch.setattr(user_profile_handlers, "profile_service", profile_service)
    monkeypatch.setattr(user_profile_handlers, "user_statistics_service", statistics_service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )

    await user_profile_handlers.show_profile_prize_tournaments(
        callback,
        user_profile_kb.ProfileDetailsPageCallback(
            kind=ProfileKind.ALL_TIME,
            page=0,
        ),
    )

    assert message.edit_text.await_args.args[0].startswith("История призовых мест")
    buttons = inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"])
    assert buttons[:5] == [
        "🥈 19.08.26 — Type 1",
        "🥉 18.08.26 — Type 2",
        "4️⃣ 17.08.26 — Type 3",
        "5️⃣ 16.08.26 — Type 4",
        "🥇 15.08.26 — Type 5",
    ]
    assert "1 из 2" in buttons
    assert "➡️" in buttons
    assert "⬅️ Назад" in buttons
    assert "❌ Закрыть рейтинг" in buttons

    await user_profile_handlers.show_profile_prize_tournament_result(
        callback,
        user_profile_kb.ProfilePrizeTournamentCallback(
            tournament_id=2,
            kind=ProfileKind.ALL_TIME,
            list_page=0,
        ),
    )

    statistics_service.get_historical_tournament_result.assert_awaited_once_with(
        actor_user_id=42,
        tournament_id=2,
    )
    assert "⏳ История" in message.edit_text.await_args.args[0]
    assert "Type 2" in message.edit_text.await_args.args[0]
    assert "Очки" in message.edit_text.await_args.args[0]
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Закрыть рейтинг",
    ]


async def test_profile_blocks_edit_one_message_and_restore_base(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stats = PlayerProfileView(
        display_name="Дима",
        total_points=Decimal("100"),
        knockouts_count=2,
        big_knockouts_count=0,
        tournaments_count=3,
        first_places_count=1,
        second_places_count=0,
        third_places_count=0,
        fourth_places_count=0,
        fifth_places_count=0,
        rating_position=1,
        rating_participants_count=3,
        prize_percent=33,
        royal_flush_count=1,
        straight_flush_count=2,
        four_of_a_kind_count=4,
        honours=(
            PlayerProfileHonourView(
                achievement_id=1,
                season_id=1,
                season_name="Лето 2026",
                season_starts_at=date(2026, 6, 1),
                kind="grand_month",
                awarded_at=date(2026, 8, 20),
                title=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_MONTH][0],
                emoji=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_MONTH][1],
            ),
            PlayerProfileHonourView(
                achievement_id=2,
                season_id=2,
                season_name="Осень 2026",
                season_starts_at=date(2026, 9, 1),
                kind="grand_knockout",
                awarded_at=date(2026, 9, 13),
                title=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_KNOCKOUT][0],
                emoji=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_KNOCKOUT][1],
            ),
        ),
        active_rewards=(
            PlayerRewardView(
                reward_id=1,
                player_id=1,
                chips_amount=40_000,
                source_place=1,
                source_tournament_id=1,
                source_tournament_date=date(2026, 9, 20),
                source_tournament_name="Grand Month",
                valid_through=date(2026, 9, 27),
            ),
        ),
    )
    service = SimpleNamespace(
        get_profile_for_player=AsyncMock(return_value=("Твой профиль — текущий сезон", stats))
    )
    monkeypatch.setattr(user_profile_handlers, "profile_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123), message=message, answer=AsyncMock()
    )

    await user_profile_handlers.show_profile_block(
        callback,
        user_profile_kb.ProfileBlockCallback(block="achievements", kind=ProfileKind.CURRENT_SEASON),
    )
    achievement_text = message.edit_text.await_args.args[0]
    assert "Награды — Осень 2026" in achievement_text
    assert "🥊 Победитель Grand Knockout (13.09.2026)" in achievement_text
    assert "У тебя есть активные бонусы" not in achievement_text
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️",
        "Осень 2026",
        "⬅️ Закрыть достижения",
        "❌ Закрыть рейтинг",
    ]

    await user_profile_handlers.show_profile_block(
        callback,
        user_profile_kb.ProfileBlockCallback(block="base", kind=ProfileKind.CURRENT_SEASON),
    )
    base_text = message.edit_text.await_args.args[0]
    assert "У тебя есть активные бонусы" in base_text
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"])[:3] == [
        "🏆 Исторические достижения",
        "🎁 Активные бонусы",
        "🥇🥈🥉 Призовые места",
    ]
    assert not hasattr(message, "answer")

    await user_profile_handlers.show_profile_block(
        callback,
        user_profile_kb.ProfileBlockCallback(block="combinations", kind=ProfileKind.CURRENT_SEASON),
    )
    combinations_text = message.edit_text.await_args.args[0]
    assert "👑 Роял-флеш — 1" in combinations_text
    assert "⚡ Стрит-флеш — 2" in combinations_text
    assert "4️⃣ Каре — 4" in combinations_text
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Закрыть комбинации",
        "❌ Закрыть рейтинг",
    ]

    await user_profile_handlers.show_profile_block(
        callback,
        user_profile_kb.ProfileBlockCallback(block="base", kind=ProfileKind.CURRENT_SEASON),
    )
    assert "🃏 Покерные комбинации" not in message.edit_text.await_args.args[0]
    assert "🃏 Покерные комбинации" in inline_keyboard_texts(
        message.edit_text.await_args.kwargs["reply_markup"]
    )


def test_profile_combinations_button_is_hidden_when_all_counts_are_zero() -> None:
    stats = PlayerProfileView(
        display_name="Дима",
        total_points=Decimal("0"),
        knockouts_count=0,
        big_knockouts_count=0,
        tournaments_count=0,
        first_places_count=0,
        second_places_count=0,
        third_places_count=0,
        fourth_places_count=0,
        fifth_places_count=0,
        rating_position=None,
        rating_participants_count=0,
        prize_percent=None,
    )

    assert "🃏 Покерные комбинации" not in inline_keyboard_texts(
        user_profile_kb.profile_result_keyboard(kind=ProfileKind.ALL_TIME, stats=stats)
    )


def test_profile_single_achievement_season_hides_redundant_navigation_row() -> None:
    stats = PlayerProfileView(
        display_name="Дима",
        total_points=Decimal("0"),
        knockouts_count=0,
        big_knockouts_count=0,
        tournaments_count=0,
        first_places_count=0,
        second_places_count=0,
        third_places_count=0,
        fourth_places_count=0,
        fifth_places_count=0,
        rating_position=None,
        rating_participants_count=0,
        prize_percent=None,
        honours=(
            PlayerProfileHonourView(
                achievement_id=1,
                season_id=2,
                season_name="Осень 2026",
                season_starts_at=date(2026, 9, 1),
                kind="grand_month",
                awarded_at=date(2026, 9, 24),
                title=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_MONTH][0],
                emoji=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_MONTH][1],
            ),
        ),
    )

    keyboard = user_profile_kb.profile_achievements_keyboard(
        stats,
        kind=ProfileKind.ALL_TIME,
        season_id=0,
        season_page=0,
        achievement_season_id=2,
    )

    assert inline_keyboard_texts(keyboard) == [
        "⬅️ Закрыть достижения",
        "❌ Закрыть рейтинг",
    ]


async def test_profile_achievement_stale_season_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stats = PlayerProfileView(
        display_name="Дима",
        total_points=Decimal("0"),
        knockouts_count=0,
        big_knockouts_count=0,
        tournaments_count=0,
        first_places_count=0,
        second_places_count=0,
        third_places_count=0,
        fourth_places_count=0,
        fifth_places_count=0,
        rating_position=None,
        rating_participants_count=0,
        prize_percent=None,
        honours=(
            PlayerProfileHonourView(
                achievement_id=1,
                season_id=1,
                season_name="Лето 2026",
                season_starts_at=date(2026, 6, 1),
                kind="grand_month",
                awarded_at=date(2026, 8, 20),
                title=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_MONTH][0],
                emoji=ACHIEVEMENT_TYPES[HallOfFameAchievementKind.GRAND_MONTH][1],
            ),
        ),
    )
    monkeypatch.setattr(
        user_profile_handlers,
        "profile_service",
        SimpleNamespace(get_profile_for_player=AsyncMock(return_value=("Профиль", stats))),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )
    await user_profile_handlers.show_profile_block(
        callback,
        user_profile_kb.ProfileBlockCallback(
            block="achievements", kind=ProfileKind.ALL_TIME, achievement_season_id=999
        ),
    )
    callback.answer.assert_awaited_once_with("Сезон наград недоступен.", show_alert=True)
    callback.message.edit_text.assert_not_awaited()


async def test_profile_cancel_deletes_message_and_sends_confirmation() -> None:
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(message=message, answer=AsyncMock())

    await user_profile_handlers.cancel_profile(callback)

    callback.answer.assert_awaited_once_with("Отмена")
    message.delete.assert_awaited_once()
    message.answer.assert_awaited_once_with("Отмена")


async def test_registration_button_shows_upcoming_tournaments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    tournament = tournament_view(7, date(2026, 7, 8), 1)
    tournament_service = SimpleNamespace(
        get_registration_options_for_player=AsyncMock(return_value=[tournament]),
        get_player_upcoming_registrations=AsyncMock(return_value=[]),
    )
    state = SimpleNamespace(update_data=AsyncMock())
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)

    await user_tournament_handlers.show_tournaments_for_registration(message, state)

    answer = message.answer.await_args
    assert answer.args[0] == "Выбери турниры, на которые хочешь записаться."
    button = answer.kwargs["reply_markup"].inline_keyboard[0][0]
    assert button.text == "Среда, 8 июля — Неопределённый турнир"
    assert button.callback_data == "tournament_register:select:0:7"
    controls = answer.kwargs["reply_markup"].inline_keyboard[1]
    assert [button.text for button in controls] == ["✅ Подтвердить", "❌ Отмена"]
    state.update_data.assert_awaited_once_with(tournament_registration_selection=[])


async def test_registration_button_marks_existing_registrations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    tournaments = [
        tournament_view(7, date(2026, 7, 8), 1, "Баунти турнир"),
        tournament_view(8, date(2026, 7, 9), 2, "Классика"),
    ]
    tournament_service = SimpleNamespace(
        get_registration_options_for_player=AsyncMock(return_value=tournaments),
        get_player_upcoming_registrations=AsyncMock(return_value=[tournaments[1]]),
    )
    state = SimpleNamespace(update_data=AsyncMock())
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)

    await user_tournament_handlers.show_tournaments_for_registration(message, state)

    rows = message.answer.await_args.kwargs["reply_markup"].inline_keyboard
    assert rows[0][0].text == "Среда, 8 июля — Баунти турнир"
    assert rows[1][0].text == "✔️ Четверг, 9 июля — Классика"
    state.update_data.assert_awaited_once_with(tournament_registration_selection=[8])


async def test_tournament_registration_list_is_paginated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    tournaments = [
        tournament_view(tournament_id, date(2026, 7, tournament_id), 1)
        for tournament_id in range(1, 8)
    ]
    tournament_service = SimpleNamespace(
        get_registration_options_for_player=AsyncMock(return_value=tournaments),
        get_player_upcoming_registrations=AsyncMock(return_value=[]),
    )
    state = SimpleNamespace(update_data=AsyncMock())
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", tournament_service)

    await user_tournament_handlers.show_tournaments_for_registration(message, state)

    rows = message.answer.await_args.kwargs["reply_markup"].inline_keyboard
    assert len(rows[:6]) == 6
    assert [button.text for button in rows[6]] == ["1-6 из 7", "➡️"]
    assert rows[6][1].callback_data == "tournament_register:page:1:0"
    assert [button.text for button in rows[7]] == ["✅ Подтвердить", "❌ Отмена"]


async def test_tournament_registration_page_callback_keeps_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournaments = [
        tournament_view(tournament_id, date(2026, 7, tournament_id), 1)
        for tournament_id in range(1, 8)
    ]
    service = SimpleNamespace(
        get_registration_options_for_player=AsyncMock(return_value=tournaments)
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", service)
    message = SimpleNamespace(edit_reply_markup=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=user_tournaments_kb.TournamentListAction.PAGE,
        page=1,
        tournament_id=0,
    )
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"tournament_registration_selection": [1]}),
        update_data=AsyncMock(),
    )

    await user_tournament_handlers.register_for_tournament(callback, callback_data, state)

    state.update_data.assert_awaited_once_with(tournament_registration_selection=[1])
    callback.answer.assert_awaited_once_with()
    rows = message.edit_reply_markup.await_args.kwargs["reply_markup"].inline_keyboard
    assert rows[0][0].text == "Вторник, 7 июля — Неопределённый турнир"
    assert [button.text for button in rows[1]] == ["⬅️", "7-7 из 7"]


async def test_multiple_tournament_registration_sends_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournaments = [
        tournament_view(7, date(2026, 7, 8), 1, "Баунти турнир"),
        tournament_view(8, date(2026, 7, 9), 2, "Классика"),
    ]
    service = SimpleNamespace(register_player_for_tournaments=AsyncMock(return_value=tournaments))
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", service)
    message = SimpleNamespace(
        delete=AsyncMock(),
        answer=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"tournament_registration_selection": [7, 8]}),
        update_data=AsyncMock(),
    )

    await user_tournament_handlers.confirm_tournament_registration(callback, state)

    service.register_player_for_tournaments.assert_awaited_once_with(
        actor_user_id=42,
        tournament_ids=[7, 8],
    )
    message.delete.assert_awaited_once_with()
    confirmation = message.answer.await_args.args[0]
    assert "Ты записан на турниры:" in confirmation
    assert "Среда, 8 июля — Баунти турнир" in confirmation
    assert "Четверг, 9 июля — Классика" in confirmation
    assert "• Среда, 8 июля — Баунти турнир" not in confirmation
    assert "• Четверг, 9 июля — Классика" not in confirmation
    assert "ты отменишь запись заранее" in confirmation


async def test_tournament_registration_selection_can_be_cancelled() -> None:
    message = SimpleNamespace(
        delete=AsyncMock(),
        answer=AsyncMock(),
    )
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    state = SimpleNamespace(update_data=AsyncMock())

    await user_tournament_handlers.cancel_tournament_registration_selection(callback, state)

    state.update_data.assert_awaited_once_with(tournament_registration_selection=[])
    callback.answer.assert_awaited_once_with("Отмена")
    message.delete.assert_awaited_once_with()
    message.answer.assert_awaited_once_with("Отмена")


async def test_cancellation_button_reports_when_player_has_no_registrations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(get_player_upcoming_registrations=AsyncMock(return_value=[]))
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(update_data=AsyncMock())

    await user_tournament_handlers.show_tournaments_for_cancellation(message, state)

    message.answer.assert_awaited_once_with("Ты не записан ни на один турнир.")
    state.update_data.assert_not_awaited()


async def test_multiple_tournament_cancellation_sends_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournaments = [
        tournament_view(7, date(2026, 7, 8), 1, "Баунти турнир"),
        tournament_view(8, date(2026, 7, 9), 2, "Классика"),
    ]
    service = SimpleNamespace(
        cancel_player_tournament_registrations=AsyncMock(return_value=tournaments)
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", service)
    message = SimpleNamespace(
        delete=AsyncMock(),
        answer=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=message,
        answer=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"tournament_cancellation_selection": [7, 8]}),
        update_data=AsyncMock(),
    )

    await user_tournament_handlers.confirm_tournament_cancellation(callback, state)

    service.cancel_player_tournament_registrations.assert_awaited_once_with(
        actor_user_id=42,
        tournament_ids=[7, 8],
    )
    message.delete.assert_awaited_once_with()
    confirmation = message.answer.await_args.args[0]
    assert "Ты отменил запись на турниры:" in confirmation
    assert "Среда, 8 июля — Баунти турнир" in confirmation
    assert "Четверг, 9 июля — Классика" in confirmation
    assert "• Среда, 8 июля — Баунти турнир" not in confirmation
    assert "• Четверг, 9 июля — Классика" not in confirmation


async def test_tournament_cancellation_after_check_in_shows_alert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        cancel_player_tournament_registrations=AsyncMock(
            side_effect=TournamentRegistrationAlreadyCheckedInError
        )
    )
    monkeypatch.setattr(user_tournament_handlers, "tournament_service", service)
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"tournament_cancellation_selection": [7]}),
        update_data=AsyncMock(),
    )

    await user_tournament_handlers.confirm_tournament_cancellation(callback, state)

    callback.answer.assert_awaited_once_with(
        "Вы уже прошли check-in на этот турнир.\nОтменить запись после check-in нельзя.",
        show_alert=True,
    )
    state.update_data.assert_not_awaited()


async def test_tournament_cancellation_selection_can_be_cancelled() -> None:
    message = SimpleNamespace(
        delete=AsyncMock(),
        answer=AsyncMock(),
    )
    callback = SimpleNamespace(message=message, answer=AsyncMock())
    state = SimpleNamespace(update_data=AsyncMock())

    await user_tournament_handlers.cancel_tournament_cancellation_selection(callback, state)

    state.update_data.assert_awaited_once_with(tournament_cancellation_selection=[])
    callback.answer.assert_awaited_once_with("Отмена")
    message.delete.assert_awaited_once_with()
    message.answer.assert_awaited_once_with("Отмена")


async def test_pending_registration_notifies_admins(monkeypatch: pytest.MonkeyPatch) -> None:
    bot = SimpleNamespace(send_message=AsyncMock())
    request = RegistrationRequestView(
        id=10,
        telegram_id=200,
        request_type="new_player",
        status="pending",
        requested_display_name="Игрок Второй",
        requested_link_name=None,
        candidate_user_id=None,
        created_at="27.07.2026 12:00",
    )
    superadmins = [
        UserView(
            id=1,
            telegram_id=100,
            display_name="Админ Первый",
            status=UserStatus.ACTIVE,
            role=UserRole.SUPERADMIN,
        ),
    ]
    service = SimpleNamespace(
        get_registration_notification=AsyncMock(
            return_value=RegistrationNotificationView(
                request=request,
                admins=superadmins,
                candidates=[],
            )
        ),
    )
    monkeypatch.setattr(notifications, "registration_review_service", service)

    await notifications.notify_admins_about_registration(bot, request.id)

    service.get_registration_notification.assert_awaited_once_with(10)
    assert bot.send_message.await_count == 1
    assert bot.send_message.await_args_list[0].kwargs["chat_id"] == 100
    assert "Telegram ID" not in bot.send_message.await_args_list[0].kwargs["text"]


async def test_prize_stack_bonus_notification_filters_recipients_and_formats_text() -> None:
    bot = SimpleNamespace(send_message=AsyncMock())
    rewards = (
        PlayerRewardNotificationView(
            reward_id=1,
            player_id=10,
            telegram_id=100,
            chips_amount=40_000,
            source_place=1,
            source_tournament_id=20,
            source_tournament_date=date(2026, 8, 22),
            source_tournament_name="Double Double",
            valid_through=date(2026, 8, 30),
        ),
        PlayerRewardNotificationView(
            reward_id=2,
            player_id=11,
            telegram_id=None,
            chips_amount=30_000,
            source_place=2,
            source_tournament_id=20,
            source_tournament_date=date(2026, 8, 22),
            source_tournament_name="Double Double",
            valid_through=date(2026, 8, 30),
        ),
        PlayerRewardNotificationView(
            reward_id=3,
            player_id=12,
            telegram_id=-12,
            chips_amount=20_000,
            source_place=3,
            source_tournament_id=20,
            source_tournament_date=date(2026, 8, 22),
            source_tournament_name="Double Double",
            valid_through=date(2026, 8, 30),
        ),
    )

    await notifications.notify_players_about_prize_stack_bonuses(bot, rewards)

    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.kwargs["chat_id"] == 100
    assert bot.send_message.await_args.kwargs["text"] == (
        "🎁 Ты получил бонус!\n\n"
        "За 1 место в турнире Double Double 22 августа 2026 тебе начислено\n"
        "+40 000 фишек к первому стеку.\n\n"
        "Бонус можно использовать на любом турнире до 30 августа 2026 включительно.\n\n"
        "Если не хочешь использовать его сразу — можешь сохранить на другой день."
    )


async def test_prize_stack_bonus_notification_failure_does_not_block_others() -> None:
    bot = SimpleNamespace(
        send_message=AsyncMock(
            side_effect=[
                TelegramBadRequest(
                    method=SendMessage(chat_id=100, text="x"),
                    message="blocked",
                ),
                None,
            ]
        )
    )
    rewards = (
        PlayerRewardNotificationView(
            reward_id=1,
            player_id=10,
            telegram_id=100,
            chips_amount=40_000,
            source_place=1,
            source_tournament_id=20,
            source_tournament_date=date(2026, 8, 22),
            source_tournament_name="Double Double",
            valid_through=date(2026, 8, 30),
        ),
        PlayerRewardNotificationView(
            reward_id=2,
            player_id=11,
            telegram_id=101,
            chips_amount=30_000,
            source_place=2,
            source_tournament_id=20,
            source_tournament_date=date(2026, 8, 22),
            source_tournament_name="Double Double",
            valid_through=date(2026, 8, 30),
        ),
    )

    await notifications.notify_players_about_prize_stack_bonuses(bot, rewards)

    assert bot.send_message.await_count == 2
    assert [call.kwargs["chat_id"] for call in bot.send_message.await_args_list] == [100, 101]


async def test_reward_expiration_reminder_singular_text_and_mark(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = PlayerRewardExpirationReminderGroupView(
        player_id=10,
        telegram_id=100,
        rewards=(
            PlayerRewardExpirationReminderItemView(
                reward_id=1,
                chips_amount=40_000,
                valid_through=date(2026, 9, 2),
            ),
        ),
    )
    service = SimpleNamespace(
        list_due_expiration_reminder_groups=AsyncMock(return_value=(group,)),
        get_due_expiration_reminder_group=AsyncMock(return_value=group),
        mark_expiration_reminders_sent=AsyncMock(return_value=1),
    )
    monkeypatch.setattr(notifications, "player_reward_service", service)
    bot = SimpleNamespace(send_message=AsyncMock())

    await notifications.process_due_reward_expiration_reminders(
        bot,
        business_date=date(2026, 8, 29),
    )

    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.kwargs["chat_id"] == 100
    assert bot.send_message.await_args.kwargs["text"] == (
        "🎁 Не забудь про бонус!\n\n"
        "У тебя есть бонус +40 000 фишек к первому стеку.\n\n"
        "До окончания действия осталось 4 дня.\n"
        "Бонус можно использовать до среды, 2 сентября включительно.\n\n"
        "Если не хочешь использовать его сразу — можешь сохранить на другой день."
    )
    service.mark_expiration_reminders_sent.assert_awaited_once_with(
        reward_ids=(1,),
        business_date=date(2026, 8, 29),
    )


@pytest.mark.parametrize(
    ("business_date", "expected"),
    [
        (date(2026, 8, 30), "До окончания действия осталось 3 дня."),
        (date(2026, 9, 1), "До окончания действия остался 1 день."),
        (date(2026, 9, 2), "Сегодня последний день действия бонуса."),
    ],
)
async def test_reward_expiration_reminder_days_left_text(
    monkeypatch: pytest.MonkeyPatch,
    business_date: date,
    expected: str,
) -> None:
    group = PlayerRewardExpirationReminderGroupView(
        player_id=10,
        telegram_id=100,
        rewards=(
            PlayerRewardExpirationReminderItemView(
                reward_id=1,
                chips_amount=40_000,
                valid_through=date(2026, 9, 2),
            ),
        ),
    )
    service = SimpleNamespace(
        list_due_expiration_reminder_groups=AsyncMock(return_value=(group,)),
        get_due_expiration_reminder_group=AsyncMock(return_value=group),
        mark_expiration_reminders_sent=AsyncMock(return_value=1),
    )
    monkeypatch.setattr(notifications, "player_reward_service", service)
    bot = SimpleNamespace(send_message=AsyncMock())

    await notifications.process_due_reward_expiration_reminders(
        bot,
        business_date=business_date,
    )

    assert expected in bot.send_message.await_args.kwargs["text"]


async def test_reward_expiration_reminder_groups_multiple_rewards(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = PlayerRewardExpirationReminderGroupView(
        player_id=10,
        telegram_id=100,
        rewards=(
            PlayerRewardExpirationReminderItemView(
                reward_id=1,
                chips_amount=40_000,
                valid_through=date(2026, 9, 2),
            ),
            PlayerRewardExpirationReminderItemView(
                reward_id=2,
                chips_amount=20_000,
                valid_through=date(2026, 9, 3),
            ),
        ),
    )
    service = SimpleNamespace(
        list_due_expiration_reminder_groups=AsyncMock(return_value=(group,)),
        get_due_expiration_reminder_group=AsyncMock(return_value=group),
        mark_expiration_reminders_sent=AsyncMock(return_value=2),
    )
    monkeypatch.setattr(notifications, "player_reward_service", service)
    bot = SimpleNamespace(send_message=AsyncMock())

    await notifications.process_due_reward_expiration_reminders(
        bot,
        business_date=date(2026, 8, 30),
    )

    text = bot.send_message.await_args.kwargs["text"]
    assert "🎁 Не забудь про бонусы!" in text
    assert "• +40 000 фишек — до среды, 2 сентября включительно" in text
    assert "• +20 000 фишек — до четверга, 3 сентября включительно" in text
    assert "За один игровой день можно использовать только один бонус." in text
    service.mark_expiration_reminders_sent.assert_awaited_once_with(
        reward_ids=(1, 2),
        business_date=date(2026, 8, 30),
    )


async def test_reward_expiration_reminder_failure_keeps_unsent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    group = PlayerRewardExpirationReminderGroupView(
        player_id=10,
        telegram_id=100,
        rewards=(
            PlayerRewardExpirationReminderItemView(
                reward_id=1,
                chips_amount=40_000,
                valid_through=date(2026, 9, 2),
            ),
        ),
    )
    service = SimpleNamespace(
        list_due_expiration_reminder_groups=AsyncMock(return_value=(group,)),
        get_due_expiration_reminder_group=AsyncMock(return_value=group),
        mark_expiration_reminders_sent=AsyncMock(),
    )
    monkeypatch.setattr(notifications, "player_reward_service", service)
    bot = SimpleNamespace(
        send_message=AsyncMock(
            side_effect=TelegramBadRequest(
                method=SendMessage(chat_id=100, text="x"),
                message="temporary failure",
            )
        )
    )

    await notifications.process_due_reward_expiration_reminders(
        bot,
        business_date=date(2026, 8, 29),
    )

    service.mark_expiration_reminders_sent.assert_not_awaited()


async def test_new_player_name_input_shows_confirmation_without_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        validate_new_player_display_name=AsyncMock(),
        submit_new_player_registration=AsyncMock(),
    )
    monkeypatch.setattr(user_registration_handlers, "registration_service", service)
    state = MutableState()
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="  Antony   Easy ",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(delete_message=AsyncMock()),
        delete=AsyncMock(),
        answer=AsyncMock(),
    )

    await user_registration_handlers.enter_new_display_name(message, state)

    service.validate_new_player_display_name.assert_awaited_once_with("Antony Easy")
    service.submit_new_player_registration.assert_not_awaited()
    assert state.state == user_registration_handlers.RegistrationStates.confirming_new_display_name
    assert state.data["new_player_display_name"] == "Antony Easy"
    answer = message.answer.await_args
    assert answer.args[0] == registration_text.new_player_confirmation("Antony Easy")
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "✅ Подтвердить",
        "✏️ Изменить",
        "❌ Отмена",
    ]


async def test_new_player_confirmation_creates_request_and_notifies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = RegistrationRequestView(
        id=10,
        telegram_id=100,
        request_type="new_player",
        status="pending",
        requested_display_name="Antony Easy",
        requested_link_name=None,
        candidate_user_id=None,
        created_at="01.01.2026 12:00",
    )
    service = SimpleNamespace(submit_new_player_registration=AsyncMock(return_value=request))
    notify = AsyncMock()
    monkeypatch.setattr(user_registration_handlers, "registration_service", service)
    monkeypatch.setattr(user_registration_handlers, "notify_admins_about_registration", notify)
    state = MutableState()
    await state.update_data(new_player_display_name="Antony Easy")
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        bot=SimpleNamespace(),
        answer=AsyncMock(),
    )

    await user_registration_handlers.confirm_new_player_registration(callback, state)

    service.submit_new_player_registration.assert_awaited_once_with(100, "Antony Easy")
    notify.assert_awaited_once_with(callback.bot, 10)
    message.delete.assert_awaited_once_with()
    message.answer.assert_awaited_once_with(registration_text.REGISTRATION_SUBMITTED)
    assert state.data == {}


async def test_admin_panel_entry_sends_admin_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        get_admin_panel_for_admin=AsyncMock(return_value=AdminPanelView(admin=admin, reviews=[]))
    )
    monkeypatch.setattr(admin_panel_handlers, "user_access_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await admin_panel_handlers.open_admin_panel(message)

    service.get_admin_panel_for_admin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once()
    answer = message.answer.await_args
    assert answer.args[0] == "Добро пожаловать в админ-панель."
    assert keyboard_texts(answer.kwargs["reply_markup"]) == [
        "✅ Чек-ин",
        "🏁 Внести результат",
        "👑 Суперадмин",
        "⬅️ Выход",
    ]


async def test_admin_panel_entry_hides_superadmin_button_for_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.ADMIN)
    service = SimpleNamespace(
        get_admin_panel_for_admin=AsyncMock(return_value=AdminPanelView(admin=admin, reviews=[]))
    )
    monkeypatch.setattr(admin_panel_handlers, "user_access_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await admin_panel_handlers.open_admin_panel(message)

    assert keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "✅ Чек-ин",
        "🏁 Внести результат",
        "⬅️ Выход",
    ]


async def test_superadmin_panel_denies_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(side_effect=AdminAccessDeniedError)
    )
    monkeypatch.setattr(superadmin_panel_handlers, "user_access_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await superadmin_panel_handlers.open_superadmin_panel(message)

    service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once_with("Недостаточно прав.")


async def test_superadmin_panel_button_opens_superadmin_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(admin=admin, reviews=[])
        )
    )
    monkeypatch.setattr(superadmin_panel_handlers, "user_access_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await superadmin_panel_handlers.open_superadmin_panel(message)

    service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    assert message.answer.await_args.args[0] == "Суперадмин."
    reply_markup = message.answer.await_args.kwargs["reply_markup"]
    assert keyboard_rows(reply_markup) == [
        ["📝 Регистрации", "✏️ Изменить пользователя"],
        ["🏆 Турниры", "➕ Добавить администратора"],
        ["🍂 Сезоны", "🔧 Наполнить зал славы"],
        ["⬅️ Админка"],
    ]
    assert "📝 Регистрации" in keyboard_texts(reply_markup)
    assert "🏆 Турниры" in keyboard_texts(reply_markup)
    assert "🍂 Сезоны" in keyboard_texts(reply_markup)
    assert "🗓 Календарь" not in keyboard_texts(reply_markup)
    assert "🔒 Закрыть турнир" not in keyboard_texts(reply_markup)
    assert "📝 Заявки на регистрацию" not in keyboard_texts(reply_markup)
    assert "🛠 Админка" not in keyboard_texts(reply_markup)
    assert "⬅️ Выход" not in keyboard_texts(reply_markup)


async def test_superadmin_tournaments_button_opens_tournament_hub(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        get_superadmin_tournament_hub=AsyncMock(
            return_value=SuperadminTournamentHubView(open_tournaments_count=3)
        )
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.open_tournament_hub(message)

    planning_service.get_superadmin_tournament_hub.assert_awaited_once_with(1)
    assert message.answer.await_args.args[0] == "🏆 Турниры"
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "📅 Календарь",
        "⚙️ Конструктор",
        "🔑 Открытые (3)",
        "🔒 Закрытые",
        "⬅️ Назад",
    ]


async def test_superadmin_tournament_hub_back_returns_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    panel_service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(admin=admin, reviews=[])
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", panel_service)
    state = MutableState()
    message = SimpleNamespace(answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_hub_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentHubCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentHubAction.BACK
        ),
        state,
    )

    callback.answer.assert_awaited_once_with()
    panel_service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    assert message.answer.await_args.args[0] == "Суперадмин."
    assert "🏆 Турниры" in keyboard_texts(message.answer.await_args.kwargs["reply_markup"])


async def test_superadmin_tournament_hub_calendar_opens_month(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        get_superadmin_tournament_hub=AsyncMock(
            return_value=SuperadminTournamentHubView(open_tournaments_count=0)
        ),
        get_calendar_month=AsyncMock(return_value=tournament_calendar_month_view()),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_hub_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentHubCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentHubAction.CALENDAR
        ),
        state,
    )

    planning_service.get_superadmin_tournament_hub.assert_awaited_once_with(1)
    planning_service.get_calendar_month.assert_awaited_once_with(1, year=None, month=None)
    assert message.edit_text.await_args.args[0].startswith("📅 Календарь")
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "1",
        "2",
        "⬅️ Месяц",
        "Месяц ➡️",
        "⬅️ Назад",
    ]


async def test_superadmin_tournament_hub_open_shows_empty_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        get_superadmin_tournament_hub=AsyncMock(
            return_value=SuperadminTournamentHubView(open_tournaments_count=0)
        ),
        list_open_tournaments_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=0, page_size=6, total_items=0)
        ),
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_hub_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentHubCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentHubAction.OPEN
        ),
        state,
    )

    planning_service.get_superadmin_tournament_hub.assert_awaited_once_with(1)
    planning_service.list_open_tournaments_for_superadmin.assert_awaited_once_with(1, page=0)
    assert message.edit_text.await_args.args[0] == ("🔑 Открытые турниры\n\nОткрытых турниров нет.")
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
    ]


async def test_superadmin_open_tournaments_list_is_paginated(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    items = [
        SuperadminOpenTournamentListItemView(
            tournament=TournamentView(
                id=12,
                date=date(2026, 8, 26),
                tournament_type_id=5,
                tournament_type_name="Mystery Bounty",
                tournament_type_code="mystery_bounty",
            )
        )
    ]
    planning_service = SimpleNamespace(
        list_open_tournaments_for_superadmin=AsyncMock(
            return_value=Page(items=items, page=1, page_size=1, total_items=3)
        )
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.PAGE,
            page=1,
        ),
        state,
    )

    planning_service.list_open_tournaments_for_superadmin.assert_awaited_once_with(1, page=1)
    assert message.edit_text.await_args.args[0] == "🔑 Открытые турниры\n\n2-2 из 3"
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "26.08 — Mystery Bounty",
        "⬅️",
        "2/3",
        "➡️",
        "⬅️ Назад",
    ]


async def test_superadmin_open_tournament_card_shows_readiness(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    readiness = TournamentCloseReadinessView(
        tournament=TournamentView(
            id=12,
            date=date(2026, 8, 26),
            tournament_type_id=5,
            tournament_type_name="Mystery Bounty",
            tournament_type_code="mystery_bounty",
        ),
        is_ready=False,
        photo_count=0,
        has_photos=False,
        has_checkins=True,
        validation_errors=[],
        reasons=["Фото не добавлены."],
        players_count=7,
    )
    service = SimpleNamespace(get_close_readiness=AsyncMock(return_value=readiness))
    monkeypatch.setattr(superadmin_tournament_handlers, "result_service", service)
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.OPEN,
            page=1,
            tournament_id=12,
        ),
        state,
    )

    service.get_close_readiness.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=12,
    )
    assert message.edit_text.await_args.args[0] == (
        "Среда, 26 августа — Mystery Bounty\n\n"
        "Игроков: 7\n\n"
        "Статус готовности к закрытию:\n"
        "• Фото не добавлены.\n\n"
        "Результаты, фото и комбинации редактируются в меню администратора."
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "🗑 Удалить игрока",
        "🔒 Закрыть турнир",
        "⬅️ Назад",
    ]


async def test_superadmin_open_tournament_card_back_returns_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        list_open_tournaments_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=1, page_size=6, total_items=0)
        )
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.BACK_TO_LIST,
            page=1,
            tournament_id=12,
        ),
        state,
    )

    planning_service.list_open_tournaments_for_superadmin.assert_awaited_once_with(1, page=1)
    assert message.edit_text.await_args.args[0] == ("🔑 Открытые турниры\n\nОткрытых турниров нет.")


async def test_superadmin_open_tournament_delete_player_lists_players(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    readiness = TournamentCloseReadinessView(
        tournament=TournamentView(
            id=12,
            date=date(2026, 8, 26),
            tournament_type_id=5,
            tournament_type_name="Mystery Bounty",
        ),
        is_ready=True,
        photo_count=1,
        has_photos=True,
        has_checkins=True,
        validation_errors=[],
        reasons=[],
        players_count=7,
    )
    players = Page(
        items=[
            TournamentResultPlayerView(
                player_id=7,
                display_name="Игрок турнира",
                place=1,
                knockouts_count=2,
                big_knockouts_count=1,
            )
        ],
        page=0,
        page_size=1000,
        total_items=1,
    )
    service = SimpleNamespace(
        get_close_readiness=AsyncMock(return_value=readiness),
    )
    participant_service = SimpleNamespace(
        list_open_tournament_players_for_delete=AsyncMock(return_value=players),
    )
    monkeypatch.setattr(superadmin_tournament_handlers, "result_service", service)
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_participant_service",
        participant_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.DELETE_PLAYER_LIST,
            page=0,
            tournament_id=12,
        ),
        state,
    )

    service.get_close_readiness.assert_awaited_once()
    participant_service.list_open_tournament_players_for_delete.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=12,
        page=0,
        page_size=1000,
    )
    assert message.edit_text.await_args.args[0] == (
        "🗑 Удалить игрока\n\nСреда, 26 августа — Mystery Bounty"
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Игрок турнира",
        "⬅️ Назад",
    ]


async def test_superadmin_open_tournament_delete_player_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preview = OpenTournamentPlayerDeletePreviewView(
        tournament=TournamentView(
            id=12,
            date=date(2026, 8, 26),
            tournament_type_id=5,
            tournament_type_name="Mystery Bounty",
        ),
        player=TournamentResultPlayerView(
            player_id=7,
            display_name="Игрок турнира",
            place=1,
            knockouts_count=2,
            big_knockouts_count=1,
            bonus_points=5,
        ),
        combinations_count=1,
    )
    participant_service = SimpleNamespace(
        get_open_tournament_player_delete_preview=AsyncMock(return_value=preview)
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_participant_service",
        participant_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.DELETE_PLAYER_PREVIEW,
            page=0,
            tournament_id=12,
            player_id=7,
        ),
        state,
    )

    participant_service.get_open_tournament_player_delete_preview.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=12,
        player_id=7,
    )
    assert message.edit_text.await_args.args[0] == (
        "Удалить игрока из турнира?\n\n"
        "Среда, 26 августа — Mystery Bounty\n"
        "Игрок: Игрок турнира\n\n"
        "Место: 1\n"
        "KO: 2\n"
        "BKO: 1\n"
        "Бонус: 5\n"
        "Комбинации: 1\n\n"
        "Будут удалены данные игрока только из этого турнира."
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "🗑 Да, удалить",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_superadmin_open_tournament_delete_player_confirm_refreshes_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    refreshed = TournamentCloseReadinessView(
        tournament=TournamentView(
            id=12,
            date=date(2026, 8, 26),
            tournament_type_id=5,
            tournament_type_name="Mystery Bounty",
        ),
        is_ready=False,
        photo_count=1,
        has_photos=True,
        has_checkins=True,
        validation_errors=[],
        reasons=["Не введены призовые места."],
        players_count=6,
    )
    service = SimpleNamespace(
        get_close_readiness=AsyncMock(return_value=refreshed),
    )
    participant_service = SimpleNamespace(delete_player_from_open_tournament=AsyncMock())
    monkeypatch.setattr(superadmin_tournament_handlers, "result_service", service)
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_participant_service",
        participant_service,
    )
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.DELETE_PLAYER_CONFIRM,
            page=0,
            tournament_id=12,
            player_id=7,
        ),
        state,
    )

    participant_service.delete_player_from_open_tournament.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=12,
        player_id=7,
    )
    callback.answer.assert_awaited_once_with("Игрок удалён из турнира.")
    assert "Игроков: 6" in message.edit_text.await_args.args[0]


async def test_superadmin_open_tournament_stale_player_callback_is_alert(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    participant_service = SimpleNamespace(
        get_open_tournament_player_delete_preview=AsyncMock(side_effect=ResultUserNotFoundError)
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_participant_service",
        participant_service,
    )
    state = MutableState()
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.DELETE_PLAYER_PREVIEW,
            page=0,
            tournament_id=12,
            player_id=7,
        ),
        state,
    )

    callback.answer.assert_awaited_once_with(
        "Игрок уже не найден в этом турнире.",
        show_alert=True,
    )


async def test_superadmin_open_tournament_delete_cancel_returns_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    panel_service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(admin=admin, reviews=[])
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", panel_service)
    state = MutableState()
    await state.update_data(delete_context="x")
    message = SimpleNamespace(answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.CANCEL,
            page=0,
            tournament_id=12,
        ),
        state,
    )

    assert state.data == {}
    panel_service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    assert message.answer.await_args.args[0] == "Суперадмин."


async def test_superadmin_tournament_hub_closed_shows_closed_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tournament = TournamentView(
        id=12,
        date=date(2026, 8, 26),
        tournament_type_id=5,
        tournament_type_name="Mystery Bounty",
    )
    planning_service = SimpleNamespace(
        get_superadmin_tournament_hub=AsyncMock(
            return_value=SuperadminTournamentHubView(open_tournaments_count=2)
        )
    )
    correction_service_mock = SimpleNamespace(
        list_closed_tournaments_for_superadmin=AsyncMock(return_value=[tournament])
    )
    monkeypatch.setattr(
        superadmin_tournament_handlers,
        "tournament_planning_service",
        planning_service,
    )
    monkeypatch.setattr(superadmin_close_handlers, "correction_service", correction_service_mock)
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_tournament_hub_action(
        callback,
        superadmin_tournaments_kb.SuperadminTournamentHubCallback(
            action=superadmin_tournaments_kb.SuperadminTournamentHubAction.CLOSED
        ),
        state,
    )

    planning_service.get_superadmin_tournament_hub.assert_awaited_once_with(1)
    correction_service_mock.list_closed_tournaments_for_superadmin.assert_awaited_once_with(1)
    assert message.edit_text.await_args.args[0] == (
        "🔒 Закрытые турниры\n\nСреда, 26 августа — Mystery Bounty"
    )


async def test_superadmin_open_tournament_close_uses_existing_close_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    readiness = TournamentCloseReadinessView(
        tournament=TournamentView(
            id=12,
            date=date(2026, 8, 26),
            tournament_type_id=5,
            tournament_type_name="Mystery Bounty",
        ),
        is_ready=True,
        photo_count=1,
        has_photos=True,
        has_checkins=True,
        validation_errors=[],
        reasons=[],
        players_count=7,
    )
    service = SimpleNamespace(get_close_readiness=AsyncMock(return_value=readiness))
    monkeypatch.setattr(superadmin_close_handlers, "result_service", service)
    state = MutableState()
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_tournament_handlers.select_open_tournament_action(
        callback,
        superadmin_tournaments_kb.SuperadminOpenTournamentCallback(
            action=superadmin_tournaments_kb.SuperadminOpenTournamentAction.CLOSE,
            page=2,
            tournament_id=12,
        ),
        state,
    )

    service.get_close_readiness.assert_awaited_once_with(
        actor_user_id=1,
        tournament_id=12,
    )
    assert message.edit_text.await_args.args[0] == (
        "Введите фонд турнира для 26.08 — Mystery Bounty"
    )
    assert state.data["close_tournament_id"] == 12
    assert state.data["close_tournament_page"] == 2
    assert state.data["close_return_context"] == "superadmin_open_tournaments"
    assert state.data["close_return_page"] == 2


async def test_close_flow_back_with_open_context_returns_open_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planning_service = SimpleNamespace(
        list_open_tournaments_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=2, page_size=6, total_items=0)
        )
    )
    monkeypatch.setattr(
        superadmin_close_handlers,
        "tournament_planning_service",
        planning_service,
    )
    state = MutableState()
    await state.update_data(
        close_return_context="superadmin_open_tournaments",
        close_return_page=2,
    )
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_close_handlers.select_close_tournament_action(
        callback,
        superadmin_tournament_close_kb.AdminCloseTournamentCallback(
            action=superadmin_tournament_close_kb.AdminCloseTournamentAction.BACK,
            page=0,
            tournament_id=12,
        ),
        state,
    )

    planning_service.list_open_tournaments_for_superadmin.assert_awaited_once_with(1, page=2)
    assert state.data == {}
    assert message.edit_text.await_args.args[0] == ("🔑 Открытые турниры\n\nОткрытых турниров нет.")


async def test_superadmin_panel_back_returns_admin_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        get_admin_panel_for_admin=AsyncMock(return_value=AdminPanelView(admin=admin, reviews=[]))
    )
    monkeypatch.setattr(admin_panel_handlers, "user_access_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await admin_panel_handlers.back_to_admin_panel(message)

    service.get_admin_panel_for_admin.assert_awaited_once_with(100)
    assert admin.role == UserRole.SUPERADMIN
    assert admin.status == UserStatus.ACTIVE
    assert message.answer.await_args.args[0] == "Добро пожаловать в админ-панель."
    assert keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "✅ Чек-ин",
        "🏁 Внести результат",
        "👑 Суперадмин",
        "⬅️ Выход",
    ]


async def test_superadmin_rename_button_prompts_for_user_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(require_rename_access=AsyncMock())
    monkeypatch.setattr(superadmin_user_handlers, "user_rename_service", service)
    state = MutableState()
    prompt = SimpleNamespace(message_id=77)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(return_value=prompt),
    )

    await superadmin_user_handlers.prompt_user_rename_search(message, state)

    service.require_rename_access.assert_awaited_once_with(1)
    assert state.state == UserRenameStates.entering_current_name
    assert state.data == {"user_rename_prompt_message_id": 77}
    answer = message.answer.await_args
    assert answer.args[0] == "✏️ Изменить пользователя\n\nВведи имя пользователя."
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == ["❌ Отмена"]


async def test_superadmin_rename_search_shows_multiple_users_without_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidates = [
        UserView(1, None, "Иван Иванов", UserStatus.ACTIVE, UserRole.PLAYER),
        UserView(2, 200, "Иван Админ", UserStatus.ACTIVE, UserRole.ADMIN),
    ]
    service = SimpleNamespace(search_users_for_rename=AsyncMock(return_value=candidates))
    monkeypatch.setattr(superadmin_user_handlers, "user_rename_service", service)
    state = MutableState()
    await state.update_data(user_rename_prompt_message_id=77)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Иван",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_user_handlers.search_user_to_rename(message, state)

    service.search_users_for_rename.assert_awaited_once_with(1, "Иван")
    assert message.bot.edit_message_reply_markup.await_count == 1
    answer = message.answer.await_args
    assert answer.args[0] == "Выбери пользователя:"
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "Иван Иванов",
        "Иван Админ",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_superadmin_user_single_search_opens_edit_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = UserView(10, None, "Анна", UserStatus.ACTIVE, UserRole.PLAYER, UserGender.FEMALE)
    service = SimpleNamespace(
        search_users_for_rename=AsyncMock(return_value=[user]),
        get_target_for_rename=AsyncMock(return_value=user),
    )
    monkeypatch.setattr(superadmin_user_handlers, "user_rename_service", service)
    state = MutableState()
    await state.update_data(user_rename_prompt_message_id=77)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Анна",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_user_handlers.search_user_to_rename(message, state)

    service.get_target_for_rename.assert_awaited_once_with(1, 10)
    assert message.answer.await_args.args[0] == "👤 Анна\n\nИмя: Анна\nПол: Женский"
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "✏️ Изменить имя",
        "⚧ Изменить пол",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_superadmin_user_gender_update_returns_to_card(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    updated = UserView(10, None, "Анна", UserStatus.ACTIVE, UserRole.PLAYER, UserGender.MALE)
    service = SimpleNamespace(set_user_gender_by_superadmin=AsyncMock(return_value=updated))
    monkeypatch.setattr(superadmin_user_handlers, "user_rename_service", service)
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(edit_text=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_user_handlers.select_user_gender(
        callback,
        superadmin_users_kb.UserGenderCallback(
            action=superadmin_users_kb.UserGenderAction.MALE,
            user_id=10,
        ),
        MutableState(),
    )

    service.set_user_gender_by_superadmin.assert_awaited_once_with(1, 10, UserGender.MALE)
    callback.answer.assert_awaited_once_with("Пол обновлён.")
    callback.message.edit_text.assert_awaited_once()
    assert callback.message.edit_text.await_args.args[0] == "👤 Анна\n\nИмя: Анна\nПол: Мужской"


async def test_superadmin_rename_new_name_confirmation_does_not_mutate_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(validate_new_display_name=AsyncMock(return_value="иван петров"))
    monkeypatch.setattr(superadmin_user_handlers, "user_rename_service", service)
    state = MutableState()
    await state.update_data(target_user_id=10, old_display_name="Иван Иванов")
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="  Иван   Петров ",
        answer=AsyncMock(),
    )

    await superadmin_user_handlers.enter_new_user_display_name(message, state)

    service.validate_new_display_name.assert_awaited_once_with(1, 10, "Иван Петров")
    assert state.state == UserRenameStates.confirming_user_rename
    assert state.data["new_display_name"] == "Иван Петров"
    answer = message.answer.await_args
    assert "Иван Иванов" in answer.args[0]
    assert "Иван Петров?" in answer.args[0]
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "✅ Переименовать",
        "⬅️ Назад",
        "❌ Отмена",
    ]
    assert not hasattr(service, "rename_user")


async def test_superadmin_rename_cancel_clears_state_and_returns_menu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = MutableState()
    await state.update_data(target_user_id=10, old_display_name="Иван Иванов")
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    panel_service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(admin=admin, reviews=[])
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", panel_service)
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        answer=AsyncMock(),
        from_user=SimpleNamespace(id=100),
        message=message,
    )

    await superadmin_user_handlers._cancel_user_rename(callback, state)

    callback.answer.assert_awaited_once_with("Отмена.")
    message.delete.assert_awaited_once_with()
    panel_service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    answer = message.answer.await_args
    assert answer.args[0] == "Отмена."
    assert "✏️ Изменить пользователя" in keyboard_texts(answer.kwargs["reply_markup"])
    assert state.data == {}
    assert state.state is None


async def test_superadmin_rename_stale_confirmation_does_not_mutate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(rename_user=AsyncMock())
    monkeypatch.setattr(superadmin_user_handlers, "user_rename_service", service)
    state = MutableState()
    callback = SimpleNamespace(
        answer=AsyncMock(),
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(delete=AsyncMock(), answer=AsyncMock()),
    )

    await superadmin_user_handlers.confirm_user_rename(
        callback,
        superadmin_users_kb.UserRenameConfirmCallback(
            action=superadmin_users_kb.UserRenameConfirmAction.CONFIRM,
            user_id=10,
        ),
        state,
    )

    callback.answer.assert_awaited_once_with(
        "Данные устарели. Открой переименование заново.",
        show_alert=True,
    )
    service.rename_user.assert_not_awaited()


async def test_superadmin_rename_confirm_updates_and_does_not_notify_target(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    renamed = UserView(10, 555, "Иван Петров", UserStatus.ACTIVE, UserRole.PLAYER)
    service = SimpleNamespace(rename_user=AsyncMock(return_value=renamed))
    monkeypatch.setattr(superadmin_user_handlers, "user_rename_service", service)
    panel_service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(
                admin=admin_player(1, 100, UserRole.SUPERADMIN),
                reviews=[],
            )
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", panel_service)
    state = MutableState()
    await state.update_data(
        target_user_id=10,
        old_display_name="Иван Иванов",
        new_display_name="Иван Петров",
    )
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    bot = SimpleNamespace(send_message=AsyncMock())
    callback = SimpleNamespace(
        answer=AsyncMock(),
        from_user=SimpleNamespace(id=100),
        message=message,
        bot=bot,
    )

    await superadmin_user_handlers.confirm_user_rename(
        callback,
        superadmin_users_kb.UserRenameConfirmCallback(
            action=superadmin_users_kb.UserRenameConfirmAction.CONFIRM,
            user_id=10,
        ),
        state,
    )

    service.rename_user.assert_awaited_once_with(1, 10, "Иван Петров", "Иван Иванов")
    bot.send_message.assert_not_called()
    callback.answer.assert_awaited_once_with(
        "✅ Пользователь переименован\n\nИван Иванов → Иван Петров"
    )
    message.delete.assert_awaited_once_with()
    panel_service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    answer = message.answer.await_args
    assert answer.args[0] == "✅ Пользователь переименован\n\nИван Иванов → Иван Петров"
    assert state.data == {}
    assert state.state is None


async def test_add_admin_button_shows_candidates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(require_add_admin_access=AsyncMock())
    monkeypatch.setattr(superadmin_administrator_handlers, "admin_management_service", service)
    state = MutableState()
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(return_value=SimpleNamespace(message_id=55)),
    )

    await superadmin_administrator_handlers.prompt_admin_candidate_search(message, state)

    service.require_add_admin_access.assert_awaited_once_with(1)
    assert state.state == superadmin_administrator_handlers.AdminAddStates.entering_candidate_name
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Введи ник игрока"
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == ["❌ Отмена"]
    assert state.data["admin_candidate_prompt_message_id"] == 55


async def test_add_admin_button_denies_regular_admin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        require_add_admin_access=AsyncMock(side_effect=AdminAccessDeniedError)
    )
    monkeypatch.setattr(superadmin_administrator_handlers, "admin_management_service", service)
    state = MutableState()
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await superadmin_administrator_handlers.prompt_admin_candidate_search(message, state)

    message.answer.assert_awaited_once_with("Недостаточно прав.")


async def test_add_admin_search_with_one_candidate_shows_confirmation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidate = active_player()
    service = SimpleNamespace(
        search_admin_candidates_for_superadmin=AsyncMock(return_value=[candidate])
    )
    monkeypatch.setattr(superadmin_administrator_handlers, "admin_management_service", service)
    state = MutableState()
    await state.update_data(admin_candidate_prompt_message_id=77)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Игрок",
        chat=SimpleNamespace(id=100),
        bot=SimpleNamespace(edit_message_reply_markup=AsyncMock()),
        answer=AsyncMock(),
    )

    await superadmin_administrator_handlers.search_admin_candidate(message, state)

    service.search_admin_candidates_for_superadmin.assert_awaited_once_with(1, "Игрок")
    message.bot.edit_message_reply_markup.assert_awaited_once_with(
        chat_id=100,
        message_id=77,
        reply_markup=None,
    )
    answer = message.answer.await_args
    assert answer.args[0] == "Назначить администратором:\n\nИгрок Первый?"
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "✅ Назначить",
        "↩️ Назад",
        "❌ Отмена",
    ]


async def test_add_admin_search_with_multiple_candidates_shows_names_without_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    candidates = [
        active_player(),
        UserView(
            id=2,
            telegram_id=124,
            display_name="Игрок Второй",
            status=UserStatus.ACTIVE,
            role=UserRole.PLAYER,
        ),
    ]
    service = SimpleNamespace(
        search_admin_candidates_for_superadmin=AsyncMock(return_value=candidates)
    )
    monkeypatch.setattr(superadmin_administrator_handlers, "admin_management_service", service)
    state = MutableState()
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Игрок",
        answer=AsyncMock(),
    )

    await superadmin_administrator_handlers.search_admin_candidate(message, state)

    answer = message.answer.await_args
    assert answer.args[0] == "Выбери игрока:"
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "Игрок Первый",
        "Игрок Второй",
        "🔎 Искать снова",
        "❌ Отмена",
    ]


async def test_add_admin_search_not_found_keeps_search_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(search_admin_candidates_for_superadmin=AsyncMock(return_value=[]))
    monkeypatch.setattr(superadmin_administrator_handlers, "admin_management_service", service)
    state = MutableState()
    await state.set_state(superadmin_administrator_handlers.AdminAddStates.entering_candidate_name)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Нет такого",
        answer=AsyncMock(),
    )

    await superadmin_administrator_handlers.search_admin_candidate(message, state)

    assert state.state == superadmin_administrator_handlers.AdminAddStates.entering_candidate_name
    answer = message.answer.await_args
    assert answer.args[0] == "Игроки не найдены.\n\nПопробуй ввести другое имя."
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "🔎 Искать снова",
        "❌ Отмена",
    ]


async def test_add_admin_prompt_cancel_clears_state_without_mutation() -> None:
    state = MutableState()
    await state.set_state(superadmin_administrator_handlers.AdminAddStates.entering_candidate_name)
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_administrator_handlers.select_admin_candidate(
        callback,
        superadmin_administrators_kb.AdminCandidateCallback(
            action=superadmin_administrators_kb.AdminCandidateAction.CANCEL,
            player_id=0,
        ),
        state,
    )

    callback.answer.assert_awaited_once_with("Отмена.")
    message.delete.assert_awaited_once_with()
    message.answer.assert_awaited_once_with("Отмена.")
    assert state.state is None
    assert state.data == {}


async def test_confirm_add_admin_promotes_player_and_notifies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    promoted = admin_player(2, 200, UserRole.ADMIN)

    class UserAccessServiceContractFake:
        def __init__(self) -> None:
            self.calls: list[dict[str, int]] = []

        async def add_admin(self, *, actor_user_id: int, user_id: int) -> UserView:
            self.calls.append(
                {
                    "actor_user_id": actor_user_id,
                    "user_id": user_id,
                }
            )
            return promoted

    service = UserAccessServiceContractFake()
    monkeypatch.setattr(superadmin_administrator_handlers, "admin_management_service", service)
    panel_service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(
                admin=admin_player(1, 100, UserRole.SUPERADMIN),
                reviews=[],
            )
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", panel_service)
    state = MutableState()
    bot = SimpleNamespace(send_message=AsyncMock())
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
        bot=bot,
    )
    callback_data = SimpleNamespace(
        action=superadmin_administrators_kb.AdminAddAction.CONFIRM,
        player_id=2,
    )

    await superadmin_administrator_handlers.confirm_add_admin(callback, callback_data, state)

    assert service.calls == [{"actor_user_id": 1, "user_id": 2}]
    callback.answer.assert_awaited_once_with("✅ Админ 2 назначен администратором.")
    message.delete.assert_awaited_once_with()
    panel_service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "✅ Админ 2 назначен администратором."
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.kwargs["chat_id"] == 200
    assert bot.send_message.await_args.kwargs["text"] == "Тебе назначена роль админа."
    assert "🛠 Админ-панель" in keyboard_texts(bot.send_message.await_args.kwargs["reply_markup"])


def test_season_creation_preview_shows_active_season_transition_from_dto() -> None:
    preview = SeasonCreationPreviewView(
        name="Осень 2026",
        starts_at=date(2026, 8, 10),
        scoring_config_id=1,
        active_season_ends_at=date(2026, 8, 9),
    )

    assert season_fmt.proposal(preview) == (
        "🏆 Новый сезон\n\n"
        "Название: Осень 2026\n"
        "Дата начала: 10 августа 2026\n\n"
        "Текущий сезон завершится: 9.08.2026\n"
        "Новый сезон начнётся: 10.08.2026"
    )


async def test_enter_season_name_prompts_for_start_date(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user_service = SimpleNamespace(require_superadmin=AsyncMock(return_value=admin_player(1, 100)))
    season_service = SimpleNamespace(
        get_creation_preview=AsyncMock(side_effect=superadmin_season_handlers.SeasonStartDateError)
    )
    monkeypatch.setattr(superadmin_season_handlers, "user_access_service", user_service)
    monkeypatch.setattr(superadmin_season_handlers, "season_service", season_service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="Осень 2026",
        answer=AsyncMock(),
    )
    state = SimpleNamespace(update_data=AsyncMock(), set_state=AsyncMock(), clear=AsyncMock())

    await superadmin_season_handlers.enter_season_name(message, state)

    state.update_data.assert_awaited_once_with(season_name="Осень 2026")
    state.set_state.assert_awaited_once_with(
        superadmin_season_handlers.CalendarSeasonCreationStates.entering_starts_at
    )
    message.answer.assert_awaited_once()


async def test_enter_season_start_date_returns_preview(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    preview = SeasonCreationPreviewView(
        name="Осень 2026",
        starts_at=date(2026, 9, 1),
        scoring_config_id=1,
    )
    season_service = SimpleNamespace(get_creation_preview=AsyncMock(return_value=preview))
    monkeypatch.setattr(superadmin_season_handlers, "season_service", season_service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        text="1.09.2026",
        answer=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(return_value={"season_name": "Осень 2026"}),
        update_data=AsyncMock(),
        set_state=AsyncMock(),
        clear=AsyncMock(),
    )

    await superadmin_season_handlers.enter_season_starts_at(message, state)

    season_service.get_creation_preview.assert_awaited_once_with(
        1,
        name="Осень 2026",
        starts_at=date(2026, 9, 1),
    )
    state.update_data.assert_awaited_once_with(season_starts_at="2026-09-01")
    state.set_state.assert_awaited_once_with(None)
    assert message.answer.await_args.args[0] == (
        "🏆 Новый сезон\n\nНазвание: Осень 2026\nДата начала: 1 сентября 2026"
    )


async def test_confirm_season_creation_calls_public_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    season_service = SimpleNamespace(create_next_season=AsyncMock(return_value=season_view()))
    monkeypatch.setattr(superadmin_season_handlers, "season_service", season_service)
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    state = SimpleNamespace(
        get_data=AsyncMock(
            return_value={"season_name": "Осень 2026", "season_starts_at": "2026-09-01"}
        ),
        clear=AsyncMock(),
    )

    await superadmin_season_handlers.select_season_open_action(
        callback,
        SimpleNamespace(action=superadmin_seasons_kb.SeasonOpenAction.CONFIRM),
        state,
    )

    season_service.create_next_season.assert_awaited_once_with(
        actor_user_id=1,
        name="Осень 2026",
        starts_at=date(2026, 9, 1),
    )
    state.clear.assert_awaited_once()
    callback.answer.assert_awaited_once_with("Сезон создан.")
    message.delete.assert_awaited_once_with()


async def test_delete_future_season_reference_conflict_is_controlled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        delete_future_season=AsyncMock(
            side_effect=superadmin_season_handlers.SeasonFutureHasTournamentsError
        )
    )
    monkeypatch.setattr(superadmin_season_handlers, "season_service", service)
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(clear=AsyncMock())

    await superadmin_season_handlers.select_future_season_delete_action(
        callback,
        SimpleNamespace(
            action=superadmin_seasons_kb.SeasonDeleteFutureAction.CONFIRM,
            season_id=2,
        ),
        state,
    )

    service.delete_future_season.assert_awaited_once_with(
        actor_user_id=1,
        expected_season_id=2,
    )
    callback.answer.assert_awaited_once_with(
        "Не удалось открыть сезон. Попробуй ещё раз.",
        show_alert=True,
    )
    state.clear.assert_not_awaited()


async def test_delete_future_season_stale_callback_is_already_handled(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        delete_future_season=AsyncMock(
            side_effect=superadmin_season_handlers.SeasonFutureStaleError
        )
    )
    monkeypatch.setattr(superadmin_season_handlers, "season_service", service)
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(),
        answer=AsyncMock(),
    )
    state = SimpleNamespace(clear=AsyncMock())

    await superadmin_season_handlers.select_future_season_delete_action(
        callback,
        SimpleNamespace(
            action=superadmin_seasons_kb.SeasonDeleteFutureAction.CONFIRM,
            season_id=2,
        ),
        state,
    )

    callback.answer.assert_awaited_once_with(
        "Сценарий открытия сезона уже завершён.",
        show_alert=True,
    )
    state.clear.assert_not_awaited()


async def test_admin_panel_registration_requests_button_shows_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(),
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=0, page_size=5, total_items=0)
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.show_pending_registrations(message)

    service.get_registrations_overview_for_superadmin.assert_awaited_once_with(1)
    service.list_pending_reviews_page_for_superadmin.assert_not_awaited()
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Регистрации"
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "📝 Регистрации пользователей (0)",
        "🎲 Регистрации на турниры (0)",
        "❌ Отмена",
    ]


async def test_admin_panel_registration_requests_button_shows_hub_with_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reviews = [registration_review(player_id) for player_id in range(10, 15)]
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(pending_count=6),
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(items=reviews, page=0, page_size=5, total_items=6)
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.show_pending_registrations(message)

    service.get_registrations_overview_for_superadmin.assert_awaited_once_with(1)
    service.list_pending_reviews_page_for_superadmin.assert_not_awaited()
    message.answer.assert_awaited_once()
    answer = message.answer.await_args
    assert answer.args[0] == "Регистрации"
    assert inline_keyboard_texts(answer.kwargs["reply_markup"]) == [
        "📝 Регистрации пользователей (6)",
        "🎲 Регистрации на турниры (0)",
        "❌ Отмена",
    ]


async def test_registrations_button_shows_hub_when_both_registration_types_exist(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(pending_count=2, tournament_count=3),
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(from_user=SimpleNamespace(id=100), answer=AsyncMock())

    await superadmin_registration_handlers.show_pending_registrations(message)

    service.get_registrations_overview_for_superadmin.assert_awaited_once_with(1)
    service.list_pending_reviews_page_for_superadmin.assert_not_awaited()
    assert message.answer.await_args.args[0] == "Регистрации"
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "📝 Регистрации пользователей (2)",
        "🎲 Регистрации на турниры (3)",
        "❌ Отмена",
    ]


async def test_registrations_button_shows_hub_when_user_requests_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(tournament_count=14),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(from_user=SimpleNamespace(id=100), answer=AsyncMock())

    await superadmin_registration_handlers.show_pending_registrations(message)

    assert message.answer.await_args.args[0] == "Регистрации"
    reply_markup = message.answer.await_args.kwargs["reply_markup"]
    assert inline_keyboard_texts(reply_markup) == [
        "📝 Регистрации пользователей (0)",
        "🎲 Регистрации на турниры (14)",
        "❌ Отмена",
    ]


async def test_registrations_button_shows_hub_when_tournament_registrations_absent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(pending_count=4),
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(from_user=SimpleNamespace(id=100), answer=AsyncMock())

    await superadmin_registration_handlers.show_pending_registrations(message)

    service.get_registrations_overview_for_superadmin.assert_awaited_once_with(1)
    service.list_pending_reviews_page_for_superadmin.assert_not_awaited()
    assert message.answer.await_args.args[0] == "Регистрации"
    assert inline_keyboard_texts(message.answer.await_args.kwargs["reply_markup"]) == [
        "📝 Регистрации пользователей (4)",
        "🎲 Регистрации на турниры (0)",
        "❌ Отмена",
    ]


async def test_registrations_hub_empty_user_branch_shows_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=0, page_size=5, total_items=0),
        ),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.registrations_hub(
        callback,
        superadmin_registrations_kb.RegistrationsHubCallback(
            action=superadmin_registrations_kb.RegistrationsHubAction.USER_REQUESTS,
        ),
    )

    service.list_pending_reviews_page_for_superadmin.assert_awaited_once_with(
        1,
        page=0,
        page_size=5,
    )
    assert message.edit_text.await_args.args[0] == (
        "📝 Регистрации пользователей\n"
        "Всего зарегистрировано 183 пользователей.\n\n"
        "Регистраций нет."
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_registrations_hub_empty_tournament_branch_shows_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.registrations_hub(
        callback,
        superadmin_registrations_kb.RegistrationsHubCallback(
            action=superadmin_registrations_kb.RegistrationsHubAction.TOURNAMENTS,
        ),
    )

    service.get_registrations_overview_for_superadmin.assert_awaited_once_with(1)
    assert message.edit_text.await_args.args[0] == ("🎲 Регистрации на турниры\n\nРегистраций нет.")
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_registrations_hub_back_rereads_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(pending_count=3, tournament_count=7),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.registrations_hub(
        callback,
        superadmin_registrations_kb.RegistrationsHubCallback(
            action=superadmin_registrations_kb.RegistrationsHubAction.BACK,
        ),
    )

    service.get_registrations_overview_for_superadmin.assert_awaited_once_with(1)
    assert message.edit_text.await_args.args[0] == "Регистрации"
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "📝 Регистрации пользователей (3)",
        "🎲 Регистрации на турниры (7)",
        "❌ Отмена",
    ]


async def test_registrations_hub_opens_tournament_counts_with_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(pending_count=2, tournament_count=9),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.registrations_hub(
        callback,
        superadmin_registrations_kb.RegistrationsHubCallback(
            action=superadmin_registrations_kb.RegistrationsHubAction.TOURNAMENTS,
        ),
    )

    callback.answer.assert_awaited_once_with()
    assert message.edit_text.await_args.args[0] == "🎲 Регистрации на турниры"
    reply_markup = message.edit_text.await_args.kwargs["reply_markup"]
    assert inline_keyboard_texts(reply_markup) == [
        "Среда, 19 августа — Баунти (9)",
        "⬅️ Назад",
        "❌ Отмена",
    ]
    assert "tournament_registrations:open:1" in reply_markup.inline_keyboard[0][0].callback_data


async def test_tournament_registrations_detail_shows_players_and_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_tournament_registrations_detail_for_superadmin=AsyncMock(
            return_value=tournament_registrations_detail(),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.tournament_registrations(
        callback,
        superadmin_registrations_kb.TournamentRegistrationsCallback(
            action=superadmin_registrations_kb.TournamentRegistrationsAction.OPEN,
            tournament_id=1,
        ),
    )

    callback.answer.assert_awaited_once_with()
    service.get_tournament_registrations_detail_for_superadmin.assert_awaited_once_with(1, 1)
    assert message.edit_text.await_args.args[0] == (
        "🎲 Регистрации на турнир\n\n"
        "Суббота, 22 августа — Double Double\n\n"
        "Зарегистрировано: 2\n\n"
        "1. Иван Иванов\n"
        "2. Пётр Петров"
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Выход",
    ]


async def test_tournament_registrations_detail_back_rereads_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(pending_count=2, tournament_count=9),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.tournament_registrations(
        callback,
        superadmin_registrations_kb.TournamentRegistrationsCallback(
            action=superadmin_registrations_kb.TournamentRegistrationsAction.BACK,
            tournament_id=0,
        ),
    )

    callback.answer.assert_awaited_once_with()
    service.get_registrations_overview_for_superadmin.assert_awaited_once_with(1)
    assert message.edit_text.await_args.args[0] == "🎲 Регистрации на турниры"
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Среда, 19 августа — Баунти (9)",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_tournament_registrations_stale_callback_alerts_and_refreshes_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_tournament_registrations_detail_for_superadmin=AsyncMock(
            side_effect=superadmin_registration_handlers.TournamentRegistrationsUnavailableError,
        ),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )

    await superadmin_registration_handlers.tournament_registrations(
        callback,
        superadmin_registrations_kb.TournamentRegistrationsCallback(
            action=superadmin_registrations_kb.TournamentRegistrationsAction.OPEN,
            tournament_id=1,
        ),
    )

    callback.answer.assert_awaited_once_with(
        "Регистрации на этот турнир больше недоступны.",
        show_alert=True,
    )
    assert message.edit_text.await_args.args[0] == ("🎲 Регистрации на турниры\n\nРегистраций нет.")
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "⬅️ Назад",
        "❌ Отмена",
    ]


def test_registration_list_keyboard_hides_pagination_for_one_pending() -> None:
    page = Page(items=[registration_review(10)], page=0, page_size=5, total_items=1)

    keyboard = superadmin_registrations_kb.registration_list_keyboard(page)

    assert inline_keyboard_texts(keyboard) == ["Игрок 10", "⬅️ Назад", "❌ Отмена"]


def test_registration_list_keyboard_hides_pagination_for_five_pending() -> None:
    page = Page(
        items=[registration_review(player_id) for player_id in range(10, 15)],
        page=0,
        page_size=5,
        total_items=5,
    )

    keyboard = superadmin_registrations_kb.registration_list_keyboard(page)

    assert inline_keyboard_texts(keyboard) == [
        "Игрок 10",
        "Игрок 11",
        "Игрок 12",
        "Игрок 13",
        "Игрок 14",
        "⬅️ Назад",
        "❌ Отмена",
    ]


def test_registration_list_keyboard_shows_pagination_for_six_pending() -> None:
    page = Page(
        items=[registration_review(player_id) for player_id in range(10, 15)],
        page=0,
        page_size=5,
        total_items=6,
    )

    keyboard = superadmin_registrations_kb.registration_list_keyboard(page)

    assert inline_keyboard_texts(keyboard) == [
        "Игрок 10",
        "Игрок 11",
        "Игрок 12",
        "Игрок 13",
        "Игрок 14",
        "1/2",
        "➡️",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_admin_registration_list_page_callback_edits_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reviews = [registration_review(15)]
    service = SimpleNamespace(
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(items=reviews, page=1, page_size=5, total_items=6)
        ),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationListAction.PAGE,
        page=1,
        request_id=0,
    )

    await superadmin_registration_handlers.review_registration_list(callback, callback_data)

    service.list_pending_reviews_page_for_superadmin.assert_awaited_once_with(
        1,
        page=1,
        page_size=5,
    )
    callback.answer.assert_awaited_once_with()
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == (
        "📝 Регистрации пользователей\nВсего зарегистрировано 183 пользователей."
    )
    buttons = [
        button.text
        for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert buttons == ["Игрок 15", "⬅️", "2/2", "⬅️ Назад", "❌ Отмена"]


async def test_admin_registration_list_cancel_returns_superadmin_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(admin=admin, reviews=[])
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", service)
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationListAction.CANCEL,
        page=0,
        request_id=0,
    )

    await superadmin_registration_handlers.review_registration_list(callback, callback_data)

    callback.answer.assert_awaited_once_with("Заявка скрыта")
    message.delete.assert_awaited_once()
    service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Суперадмин."
    assert keyboard_rows(message.answer.await_args.kwargs["reply_markup"])[0][0] == "📝 Регистрации"


async def test_result_cancel_return_to_superadmin_panel_uses_current_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(admin=admin, reviews=[])
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", service)
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
    )

    await admin_result_handlers._return_from_result_cancel(
        callback,
        "Отменено.",
        return_to_superadmin=True,
    )

    message.delete.assert_awaited_once()
    service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once()
    assert message.answer.await_args.args[0] == "Отменено."
    assert keyboard_rows(message.answer.await_args.kwargs["reply_markup"])[0][0] == "📝 Регистрации"


async def test_admin_registration_list_open_edits_message_to_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    review = registration_review(10)
    service = SimpleNamespace(get_registration_review_for_admin=AsyncMock(return_value=review))
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationListAction.OPEN,
        page=0,
        request_id=10,
    )

    await superadmin_registration_handlers.review_registration_list(callback, callback_data)

    service.get_registration_review_for_admin.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
    )
    callback.answer.assert_awaited_once_with()
    message.edit_text.assert_awaited_once()
    assert "Новая заявка на регистрацию" in message.edit_text.await_args.args[0]
    buttons = [
        button.text
        for row in message.edit_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert buttons == ["✅ Одобрить", "🚫 Отклонить", "↩️ Назад", "❌ Отмена"]


async def test_admin_registration_list_open_suppresses_not_modified_edit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    review = registration_review(10)
    service = SimpleNamespace(get_registration_review_for_admin=AsyncMock(return_value=review))
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(
        text="Регистрации",
        reply_markup=None,
        edit_text=AsyncMock(
            side_effect=TelegramBadRequest(
                method=SendMessage(chat_id=1, text="test"),
                message="Bad Request: message is not modified",
            )
        ),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationListAction.OPEN,
        page=0,
        request_id=10,
    )

    await superadmin_registration_handlers.review_registration_list(callback, callback_data)

    service.get_registration_review_for_admin.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
    )
    callback.answer.assert_awaited_once_with()
    message.edit_text.assert_awaited_once()


async def test_registration_review_back_returns_to_source_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = Page(items=[registration_review(15)], page=1, page_size=5, total_items=6)
    service = SimpleNamespace(
        list_pending_reviews_page_for_superadmin=AsyncMock(return_value=page),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationReviewAction.BACK,
        request_id=10,
        page=1,
    )

    await superadmin_registration_handlers.review_registration(callback, callback_data)

    service.list_pending_reviews_page_for_superadmin.assert_awaited_once_with(
        1,
        page=1,
        page_size=5,
    )
    assert message.edit_text.await_args.args[0] == (
        "📝 Регистрации пользователей\nВсего зарегистрировано 183 пользователей."
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Игрок 15",
        "⬅️",
        "2/2",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_registration_review_dispatcher_card_back_returns_to_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    review = registration_review(10)
    page = Page(items=[review], page=0, page_size=5, total_items=1)
    service = SimpleNamespace(
        get_registration_review_for_admin=AsyncMock(return_value=review),
        list_pending_reviews_page_for_superadmin=AsyncMock(return_value=page),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    bot = RecordingBot()

    def callback_update(update_id: int, data: str, text: str) -> dict[str, object]:
        return {
            "update_id": update_id,
            "callback_query": {
                "id": f"registration-callback-{update_id}",
                "from": {"id": 100, "is_bot": False, "first_name": "Админ"},
                "message": {
                    "message_id": 10,
                    "date": 1783598400,
                    "chat": {"id": 100, "type": "private"},
                    "text": text,
                },
                "chat_instance": "chat-instance",
                "data": data,
            },
        }

    try:
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                1,
                superadmin_registrations_kb.RegistrationListCallback(
                    action=superadmin_registrations_kb.RegistrationListAction.OPEN,
                    page=0,
                    request_id=10,
                ).pack(),
                "Регистрации",
            ),
        )
        await runtime.telegram_dispatcher.feed_raw_update(
            bot,
            callback_update(
                2,
                superadmin_registrations_kb.RegistrationReviewCallback(
                    action=superadmin_registrations_kb.RegistrationReviewAction.BACK,
                    page=0,
                    request_id=10,
                ).pack(),
                "Новая заявка на регистрацию",
            ),
        )

        edited_texts = [
            call.text for call in bot.calls if call.__class__.__name__ == "EditMessageText"
        ]
        assert len(edited_texts) == 2
        assert "Новая заявка на регистрацию" in edited_texts[0]
        assert edited_texts[1] == (
            "📝 Регистрации пользователей\nВсего зарегистрировано 183 пользователей."
        )
        last_edit = [call for call in bot.calls if call.__class__.__name__ == "EditMessageText"][-1]
        assert inline_keyboard_texts(last_edit.reply_markup) == [
            "Игрок 10",
            "⬅️ Назад",
            "❌ Отмена",
        ]
    finally:
        await bot.session.close()


def test_registration_review_back_callback_returns_to_list() -> None:
    keyboard = superadmin_registrations_kb.registration_review_keyboard(request_id=10, page=1)
    back_button = next(
        button for row in keyboard.inline_keyboard for button in row if button.text == "↩️ Назад"
    )

    callback_data = superadmin_registrations_kb.RegistrationReviewCallback.unpack(
        back_button.callback_data or ""
    )

    assert callback_data.action == superadmin_registrations_kb.RegistrationReviewAction.BACK
    assert callback_data.request_id == 10
    assert callback_data.page == 1


def test_registration_candidate_selection_back_callback_returns_to_card() -> None:
    review = registration_review(10)
    keyboard = superadmin_registrations_kb.registration_candidate_selection_keyboard(
        request_id=10,
        candidates=review.candidates,
        page=1,
    )
    back_button = next(
        button for row in keyboard.inline_keyboard for button in row if button.text == "↩️ Назад"
    )

    callback_data = superadmin_registrations_kb.RegistrationListCallback.unpack(
        back_button.callback_data or ""
    )

    assert callback_data.action == superadmin_registrations_kb.RegistrationListAction.OPEN
    assert callback_data.request_id == 10
    assert callback_data.page == 1


async def test_admin_panel_exit_returns_main_keyboard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        get_admin_panel_for_admin=AsyncMock(return_value=AdminPanelView(admin=admin, reviews=[]))
    )
    monkeypatch.setattr(admin_panel_handlers, "user_access_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await admin_panel_handlers.exit_admin_panel(message)

    service.get_admin_panel_for_admin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once()
    answer = message.answer.await_args
    assert answer.args[0] == "Главное меню."
    assert labels.MAIN_ADMIN in keyboard_texts(answer.kwargs["reply_markup"])


async def test_admin_panel_denies_regular_player(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        get_admin_panel_for_admin=AsyncMock(side_effect=AdminAccessDeniedError)
    )
    monkeypatch.setattr(admin_panel_handlers, "user_access_service", service)
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=100),
        answer=AsyncMock(),
    )

    await admin_panel_handlers.open_admin_panel(message)

    service.get_admin_panel_for_admin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once_with("У тебя нет доступа в админ-панель!")


async def test_registration_review_keyboard_with_history_has_action_labels() -> None:
    keyboard = superadmin_registrations_kb.registration_review_keyboard(
        request_id=10,
        can_select_candidate=True,
        can_approve=False,
    )

    buttons = [button.text for row in keyboard.inline_keyboard for button in row]
    assert buttons == [
        "👤 Выбрать игрока",
        "🚫 Отклонить",
        "↩️ Назад",
        "❌ Отмена",
    ]
    assert [len(row) for row in keyboard.inline_keyboard] == [1, 1, 1, 1]


def test_link_registration_review_with_one_candidate_is_user_friendly() -> None:
    review = RegistrationReviewView(
        request=RegistrationRequestView(
            id=10,
            telegram_id=200,
            request_type="link_existing_player",
            status="pending",
            requested_display_name=None,
            requested_link_name="Лиза Савинкова",
            candidate_user_id=None,
            created_at="08.08.2026 14:19",
        ),
        candidates=[registration_candidate(20, 100)],
    )

    rendered = notifications.format_registration_review(review)
    keyboard = superadmin_registrations_kb.registration_review_keyboard_for_review(review)

    assert rendered == (
        "Новая заявка на регистрацию\n\n"
        "Тип: привязка к истории\n"
        "Искали: Лиза Савинкова\n"
        "Создана: 08.08.2026 14:19\n\n"
        "Найден игрок:\n"
        "Исторический 20"
    )
    assert "id 20" not in rendered
    assert "1." not in rendered
    assert "имя" not in rendered
    assert inline_keyboard_texts(keyboard) == [
        "✅ Привязать",
        "🚫 Отклонить",
        "↩️ Назад",
        "❌ Отмена",
    ]


def test_link_registration_review_with_multiple_candidates_requires_selection() -> None:
    review = RegistrationReviewView(
        request=RegistrationRequestView(
            id=10,
            telegram_id=200,
            request_type="link_existing_player",
            status="pending",
            requested_display_name=None,
            requested_link_name="Лиза Савинкова",
            candidate_user_id=None,
            created_at="08.08.2026 14:19",
        ),
        candidates=[registration_candidate(20, 100), registration_candidate(21, 92)],
    )

    rendered = notifications.format_registration_review(review)
    keyboard = superadmin_registrations_kb.registration_review_keyboard_for_review(review)

    assert "Найдено несколько похожих игроков." in rendered
    assert "Исторический 20" not in rendered
    assert "100%" not in rendered
    assert inline_keyboard_texts(keyboard) == [
        "👤 Выбрать игрока",
        "🚫 Отклонить",
        "↩️ Назад",
        "❌ Отмена",
    ]


def test_link_registration_review_without_candidates_has_safe_fallback() -> None:
    review = RegistrationReviewView(
        request=RegistrationRequestView(
            id=10,
            telegram_id=200,
            request_type="link_existing_player",
            status="pending",
            requested_display_name=None,
            requested_link_name="Лиза Савинкова",
            candidate_user_id=None,
            created_at="08.08.2026 14:19",
        ),
        candidates=[],
    )

    rendered = notifications.format_registration_review(review)
    keyboard = superadmin_registrations_kb.registration_review_keyboard_for_review(review)

    assert "Подходящий игрок больше не найден." in rendered
    assert inline_keyboard_texts(keyboard) == ["🚫 Отклонить", "↩️ Назад", "❌ Отмена"]


async def test_registration_review_cancel_deletes_message_without_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service = SimpleNamespace(
        approve_registration=AsyncMock(),
        reject_registration=AsyncMock(),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    admin = admin_player(1, 100, UserRole.SUPERADMIN)
    panel_service = SimpleNamespace(
        get_superadmin_panel_for_superadmin=AsyncMock(
            return_value=AdminPanelView(admin=admin, reviews=[])
        )
    )
    monkeypatch.setattr(superadmin_navigation, "user_access_service", panel_service)
    message = SimpleNamespace(delete=AsyncMock(), answer=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Админ 1"),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationReviewAction.CANCEL,
        request_id=10,
        page=0,
    )

    await superadmin_registration_handlers.review_registration(callback, callback_data)

    callback.answer.assert_awaited_once_with("Заявка скрыта")
    message.delete.assert_awaited_once()
    panel_service.get_superadmin_panel_for_superadmin.assert_awaited_once_with(100)
    message.answer.assert_awaited_once()
    service.approve_registration.assert_not_awaited()
    service.reject_registration.assert_not_awaited()


async def test_registration_review_reject_deletes_pending_and_notifies_superadmins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = RegistrationRequestView(
        id=10,
        telegram_id=200,
        request_type="new_player",
        status="rejected",
        requested_display_name="Игрок Второй",
        requested_link_name=None,
        candidate_user_id=None,
        created_at="27.07.2026 12:00",
    )
    reviewer = admin_player(1, 100, UserRole.SUPERADMIN)
    other_superadmin = admin_player(2, 101, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        reject_registration=AsyncMock(
            return_value=registration_review_outcome(
                decision=RegistrationReviewDecision.REJECTED,
                user=None,
                request=request,
                reviewer=reviewer,
                recipients=[other_superadmin],
            )
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=0, page_size=5, total_items=0)
        ),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(
        text="STALE CALLBACK MESSAGE",
        edit_text=AsyncMock(),
        answer=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Telegram Alias"),
        message=message,
        bot=bot,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationReviewAction.REJECT,
        request_id=10,
        page=0,
    )

    await superadmin_registration_handlers.review_registration(callback, callback_data)

    service.reject_registration.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
    )
    service.list_pending_reviews_page_for_superadmin.assert_awaited_once_with(
        1,
        page=0,
        page_size=5,
    )
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == (
        "📝 Регистрации пользователей\n"
        "Всего зарегистрировано 183 пользователей.\n\n"
        "Регистраций нет."
    )
    assert callback.answer.await_args.args[0] == "Заявка отклонена"
    assert bot.send_message.await_count == 2
    admin_call, player_call = bot.send_message.await_args_list
    assert admin_call.kwargs["chat_id"] == 101
    assert "Заявка отклонена: Админ 1" in admin_call.kwargs["text"]
    assert "STALE CALLBACK MESSAGE" not in admin_call.kwargs["text"]
    assert "Telegram Alias" not in admin_call.kwargs["text"]
    assert player_call.kwargs["chat_id"] == 200
    assert player_call.kwargs["text"] == registration_text.REGISTRATION_REJECTED


async def test_registration_review_result_moves_empty_last_page_to_previous_page(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = RegistrationRequestView(
        id=15,
        telegram_id=200,
        request_type="new_player",
        status="approved",
        requested_display_name="Игрок 15",
        requested_link_name=None,
        candidate_user_id=None,
        created_at="27.07.2026 12:00",
    )
    service = SimpleNamespace(
        approve_registration=AsyncMock(
            return_value=registration_review_outcome(
                decision=RegistrationReviewDecision.APPROVED,
                user=active_player(),
                request=request,
                reviewer=admin_player(1, 100, UserRole.SUPERADMIN),
                recipients=[],
            )
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(
                items=[registration_review(14)],
                page=0,
                page_size=5,
                total_items=1,
            )
        ),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(text="review", edit_text=AsyncMock())
    bot = SimpleNamespace(send_message=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Админ 1"),
        message=message,
        bot=bot,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationReviewAction.APPROVE,
        request_id=15,
        page=1,
    )

    await superadmin_registration_handlers.review_registration(callback, callback_data)

    service.list_pending_reviews_page_for_superadmin.assert_awaited_once_with(
        1,
        page=1,
        page_size=5,
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Игрок 14",
        "⬅️ Назад",
        "❌ Отмена",
    ]


async def test_registration_review_with_multiple_matches_shows_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    matches = [registration_candidate(20, 100), registration_candidate(21, 92)]
    request = RegistrationRequestView(
        id=10,
        telegram_id=200,
        request_type="link_existing_player",
        status="pending",
        requested_display_name=None,
        requested_link_name="Исторический",
        candidate_user_id=None,
        created_at="27.07.2026 12:00",
    )
    review = RegistrationReviewView(
        request=request,
        candidates=matches,
    )
    service = SimpleNamespace(
        get_registration_review_for_admin=AsyncMock(return_value=review),
        approve_registration=AsyncMock(),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(
        text="Новая заявка на регистрацию\n\nФамилия и имя: Игрок Второй",
        edit_text=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Админ 1"),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationReviewAction.SELECT_CANDIDATE,
        request_id=10,
        page=1,
    )

    await superadmin_registration_handlers.review_registration(callback, callback_data)

    service.get_registration_review_for_admin.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
    )
    service.approve_registration.assert_not_awaited()
    callback.answer.assert_awaited_once_with()
    message.edit_text.assert_awaited_once()
    selection_keyboard = message.edit_text.await_args.kwargs["reply_markup"]
    buttons = [button.text for row in selection_keyboard.inline_keyboard for button in row]
    assert buttons == [
        "Исторический 20",
        "Исторический 21",
        "↩️ Назад",
        "❌ Отмена",
    ]


async def test_selected_registration_candidate_shows_confirmation_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    review = RegistrationReviewView(
        request=RegistrationRequestView(
            id=10,
            telegram_id=200,
            request_type="link_existing_player",
            status="pending",
            requested_display_name=None,
            requested_link_name="Исторический",
            candidate_user_id=21,
            created_at="27.07.2026 12:00",
        ),
        candidates=[registration_candidate(21, 100)],
        selected_candidate=registration_candidate(21, 100),
    )
    service = SimpleNamespace(select_registration_candidate=AsyncMock(return_value=review))
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(
        text="Новая заявка на регистрацию\n\nФамилия и имя: Игрок Второй",
        edit_text=AsyncMock(),
    )
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Админ 1"),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(request_id=10, user_id=21, page=1)

    await superadmin_registration_handlers.select_registration_candidate(callback, callback_data)

    service.select_registration_candidate.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
        user_id=21,
    )
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == (
        "Привязать Telegram-пользователя к игроку:\n\nИсторический 21?"
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "✅ Привязать",
        "↩️ Назад",
        "❌ Отмена",
    ]
    callback.answer.assert_awaited_once_with("Игрок выбран.")


async def test_confirm_selected_registration_candidate_links_user(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player = UserView(
        id=21,
        telegram_id=200,
        display_name="Исторический 21",
        status=UserStatus.ACTIVE,
        role=UserRole.PLAYER,
    )
    request = RegistrationRequestView(
        id=10,
        telegram_id=200,
        request_type="link_existing_player",
        status="approved",
        requested_display_name=None,
        requested_link_name="Исторический",
        candidate_user_id=None,
        created_at="27.07.2026 12:00",
    )
    service = SimpleNamespace(
        approve_registration=AsyncMock(
            return_value=registration_review_outcome(
                decision=RegistrationReviewDecision.APPROVED,
                user=player,
                request=request,
                reviewer=admin_player(1, 100, UserRole.SUPERADMIN),
                recipients=[],
            )
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=0, page_size=5, total_items=0)
        ),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(text="confirmation", edit_text=AsyncMock(), answer=AsyncMock())
    bot = SimpleNamespace(send_message=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Админ 1"),
        message=message,
        bot=bot,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationCandidateConfirmAction.CONFIRM,
        request_id=10,
        user_id=21,
        page=0,
    )

    await superadmin_registration_handlers.confirm_registration_candidate(
        callback,
        callback_data,
    )

    service.approve_registration.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
        candidate_user_id=21,
    )
    service.list_pending_reviews_page_for_superadmin.assert_awaited_once_with(
        1,
        page=0,
        page_size=5,
    )
    callback.answer.assert_awaited_once_with("Заявка одобрена")
    message.edit_text.assert_awaited_once()


async def test_registration_candidate_confirmation_back_returns_to_candidate_list(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    review = RegistrationReviewView(
        request=RegistrationRequestView(
            id=10,
            telegram_id=200,
            request_type="link_existing_player",
            status="pending",
            requested_display_name=None,
            requested_link_name="Исторический",
            candidate_user_id=None,
            created_at="27.07.2026 12:00",
        ),
        candidates=[registration_candidate(20, 100), registration_candidate(21, 92)],
    )
    service = SimpleNamespace(get_registration_review_for_admin=AsyncMock(return_value=review))
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(edit_text=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Админ 1"),
        message=message,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationCandidateConfirmAction.BACK,
        request_id=10,
        user_id=21,
        page=1,
    )

    await superadmin_registration_handlers.confirm_registration_candidate(
        callback,
        callback_data,
    )

    service.get_registration_review_for_admin.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
    )
    assert inline_keyboard_texts(message.edit_text.await_args.kwargs["reply_markup"]) == [
        "Исторический 20",
        "Исторический 21",
        "↩️ Назад",
        "❌ Отмена",
    ]


async def test_registration_review_result_is_sent_to_other_superadmins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    player = UserView(
        id=10,
        telegram_id=200,
        display_name="Игрок Второй",
        status=UserStatus.ACTIVE,
        role=UserRole.ADMIN,
    )
    reviewer = admin_player(1, 100, UserRole.SUPERADMIN)
    other_superadmin = admin_player(2, 101, UserRole.SUPERADMIN)
    service = SimpleNamespace(
        approve_registration=AsyncMock(
            return_value=registration_review_outcome(
                decision=RegistrationReviewDecision.APPROVED,
                user=player,
                request=RegistrationRequestView(
                    id=10,
                    telegram_id=200,
                    request_type="new_player",
                    status="approved",
                    requested_display_name="Игрок Второй",
                    requested_link_name=None,
                    candidate_user_id=None,
                    created_at="27.07.2026 12:00",
                ),
                reviewer=reviewer,
                recipients=[other_superadmin],
            )
        ),
        list_pending_reviews_page_for_superadmin=AsyncMock(
            return_value=Page(items=[], page=0, page_size=5, total_items=0)
        ),
        get_registrations_overview_for_superadmin=AsyncMock(
            return_value=registrations_overview(registered_user_count=183),
        ),
    )
    monkeypatch.setattr(superadmin_registration_handlers, "registration_review_service", service)
    message = SimpleNamespace(
        text="STALE CALLBACK MESSAGE",
        edit_text=AsyncMock(),
        answer=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())
    callback = SimpleNamespace(
        from_user=SimpleNamespace(id=100, full_name="Telegram Alias"),
        message=message,
        bot=bot,
        answer=AsyncMock(),
    )
    callback_data = SimpleNamespace(
        action=superadmin_registrations_kb.RegistrationReviewAction.APPROVE,
        request_id=10,
        page=0,
    )

    await superadmin_registration_handlers.review_registration(callback, callback_data)

    service.approve_registration.assert_awaited_once_with(
        actor_user_id=1,
        request_id=10,
    )
    service.list_pending_reviews_page_for_superadmin.assert_awaited_once_with(
        1,
        page=0,
        page_size=5,
    )
    message.edit_text.assert_awaited_once()
    assert message.edit_text.await_args.args[0] == (
        "📝 Регистрации пользователей\n"
        "Всего зарегистрировано 183 пользователей.\n\n"
        "Регистраций нет."
    )
    assert callback.answer.await_args.args[0] == "Заявка одобрена"
    assert bot.send_message.await_count == 2
    admin_call, player_call = bot.send_message.await_args_list
    assert admin_call.kwargs["chat_id"] == 101
    assert "Заявка одобрена: Админ 1" in admin_call.kwargs["text"]
    assert "STALE CALLBACK MESSAGE" not in admin_call.kwargs["text"]
    assert "Telegram Alias" not in admin_call.kwargs["text"]
    assert player_call.kwargs["chat_id"] == 200
    assert player_call.kwargs["text"] == "Ваша заявка одобрена."
    assert labels.MAIN_ADMIN not in keyboard_texts(player_call.kwargs["reply_markup"])


async def test_registration_review_notification_failure_does_not_skip_other_recipients() -> None:
    request = RegistrationRequestView(
        id=10,
        telegram_id=200,
        request_type="new_player",
        status="approved",
        requested_display_name="Игрок Второй",
        requested_link_name=None,
        candidate_user_id=None,
        created_at="27.07.2026 12:00",
    )
    outcome = registration_review_outcome(
        decision=RegistrationReviewDecision.APPROVED,
        user=active_player(),
        request=request,
        reviewer=admin_player(1, 100, UserRole.SUPERADMIN),
        recipients=[
            admin_player(2, 101, UserRole.SUPERADMIN),
            admin_player(3, 102, UserRole.SUPERADMIN),
        ],
    )
    failure = TelegramBadRequest(
        method=SendMessage(chat_id=101, text="notification"),
        message="bot was blocked",
    )
    bot = SimpleNamespace(send_message=AsyncMock(side_effect=[failure, None, None]))

    await TelegramRegistrationReviewNotificationDelivery(bot).deliver(outcome)

    assert [call.kwargs["chat_id"] for call in bot.send_message.await_args_list] == [101, 102, 200]


async def test_webhook_rejects_invalid_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhook_module, "telegram_bot", object())
    monkeypatch.setattr(webhook_module.settings, "telegram_webhook_secret", "secret")

    with pytest.raises(HTTPException) as error:
        await webhook_module.telegram_webhook(
            payload={"update_id": 1},
            x_telegram_bot_api_secret_token="wrong",
        )

    assert error.value.status_code == 403


async def test_webhook_rejects_missing_secret_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(webhook_module, "telegram_bot", object())
    monkeypatch.setattr(webhook_module.settings, "telegram_webhook_secret", "secret")

    with pytest.raises(HTTPException) as error:
        await webhook_module.telegram_webhook(
            payload={"update_id": 1},
            x_telegram_bot_api_secret_token=None,
        )

    assert error.value.status_code == 403


async def test_webhook_rejects_insecure_empty_configured_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(webhook_module, "telegram_bot", object())
    monkeypatch.setattr(webhook_module.settings, "telegram_webhook_secret", "")

    with pytest.raises(HTTPException) as error:
        await webhook_module.telegram_webhook(
            payload={"update_id": 1},
            x_telegram_bot_api_secret_token=None,
        )

    assert error.value.status_code == 403


async def test_webhook_feeds_update(monkeypatch: pytest.MonkeyPatch) -> None:
    bot = object()
    feed_raw_update = AsyncMock()
    monkeypatch.setattr(webhook_module, "telegram_bot", bot)
    monkeypatch.setattr(webhook_module.telegram_dispatcher, "feed_raw_update", feed_raw_update)
    monkeypatch.setattr(webhook_module.settings, "telegram_webhook_secret", "secret")

    response = await webhook_module.telegram_webhook(
        payload={"update_id": 1},
        x_telegram_bot_api_secret_token="secret",
    )

    assert response == {"ok": True}
    feed_raw_update.assert_awaited_once_with(bot, {"update_id": 1})


async def test_setup_webhook_requires_secret_in_public_mode(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot = SimpleNamespace(set_webhook=AsyncMock())
    monkeypatch.setattr(runtime, "telegram_bot", bot)
    monkeypatch.setattr(runtime.settings, "public_base_url", "https://gambit.example/")
    monkeypatch.setattr(runtime.settings, "telegram_webhook_secret", "")

    with pytest.raises(RuntimeError, match="TELEGRAM_WEBHOOK_SECRET"):
        await runtime.setup_telegram_webhook()

    bot.set_webhook.assert_not_called()


async def test_setup_webhook_uses_public_url(monkeypatch: pytest.MonkeyPatch) -> None:
    bot = SimpleNamespace(set_webhook=AsyncMock())
    monkeypatch.setattr(runtime, "telegram_bot", bot)
    monkeypatch.setattr(runtime.settings, "public_base_url", "https://gambit.example/")
    monkeypatch.setattr(runtime.settings, "telegram_webhook_secret", "secret")

    await runtime.setup_telegram_webhook()

    bot.set_webhook.assert_awaited_once_with(
        url="https://gambit.example/webhooks/tg",
        secret_token="secret",
        drop_pending_updates=True,
        allowed_updates=["callback_query", "channel_post", "message"],
    )


def test_telegram_allowed_updates_always_include_channel_post(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        runtime.telegram_dispatcher,
        "resolve_used_update_types",
        Mock(return_value=["message", "callback_query"]),
    )

    assert runtime.telegram_allowed_updates() == ["callback_query", "channel_post", "message"]


def test_telegram_runtime_uses_role_router_facades() -> None:
    assert user_handlers.router.name == "user"
    assert admin_handlers.router.name == "admin"
    assert superadmin_handlers.router.name == "superadmin"
    assert runtime.telegram_dispatcher.sub_routers == [
        superadmin_handlers.router,
        admin_handlers.router,
        user_handlers.router,
    ]
