from dataclasses import replace
from datetime import date
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.common.clock import Clock, club_clock
from app.config import settings
from app.db.models import Tournament
from app.db.models.enums import (
    TournamentStatus,
    UserRole,
)
from app.db.repositories.tournament_repository import TournamentRepository
from app.db.repositories.tournament_result_repository import TournamentResultRepository
from app.db.session import SessionFactory
from app.db.transactions import acquire_sqlite_write_lock
from app.domain.open_tournament_edit_policy import can_edit_open_tournament_for_actor
from app.domain.tournament_close_policy import is_tournament_closeable
from app.domain.tournament_day import resolve_tournament_day
from app.services.access_policy import access_policy
from app.services.dto.results import (
    TournamentCloseReadinessView,
    TournamentResultPlayerView,
    TournamentResultsView,
)
from app.services.dto.tournaments import TournamentView
from app.services.player_reward_service import PlayerRewardService
from app.services.result_errors import (
    ClosedTournamentCorrectionStaleError,
    FutureTournamentCannotBeClosedError,
    ResultCombinationNotFoundError,
    ResultDuplicateNameError,
    ResultInvalidCombinationRankError,
    ResultInvalidFundError,
    ResultInvalidPlayerDataError,
    ResultInvalidTournamentTypeRuleError,
    ResultPlayerAlreadyAddedError,
    ResultPlayerRewardConflictError,
    ResultTournamentNotFoundError,
    ResultUserNotFoundError,
    ResultValidationError,
    TournamentResultsEditingUnavailableError,
)
from app.services.result_fields import ResultField
from app.services.result_rules import (
    result_field_is_allowed,
    validate_game_results,
    validate_tournament_fund,
)
from app.services.tournament_photo_service import TournamentPhotoService
from app.services.tournament_runtime_rules import (
    TournamentRuntimeRules,
    calculate_knockout_points_from_rules,
    calculate_tournament_points_from_rules,
    tournament_runtime_rules_resolver,
)
from app.services.tournament_service import tournament_view

__all__ = [
    "ClosedTournamentCorrectionStaleError",
    "FutureTournamentCannotBeClosedError",
    "ResultCombinationNotFoundError",
    "ResultDuplicateNameError",
    "ResultInvalidCombinationRankError",
    "ResultInvalidFundError",
    "ResultInvalidPlayerDataError",
    "ResultInvalidTournamentTypeRuleError",
    "ResultPlayerAlreadyAddedError",
    "ResultPlayerRewardConflictError",
    "ResultService",
    "ResultTournamentNotFoundError",
    "ResultUserNotFoundError",
    "ResultValidationError",
    "TournamentResultsEditingUnavailableError",
    "result_service",
]


class ResultService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock = club_clock,
        tournament_day_start_hour: int = settings.tournament_day_start_hour,
    ) -> None:
        self.session_factory = session_factory
        self.clock = clock
        self.tournament_day_start_hour = tournament_day_start_hour
        self._photo_service = TournamentPhotoService(
            session_factory,
            clock=clock,
            tournament_day_start_hour=tournament_day_start_hour,
        )

    async def list_editable_tournaments(
        self,
        actor_user_id: int,
    ) -> list[TournamentView]:
        async with self.session_factory() as session:
            actor = await access_policy.require_admin(session, actor_user_id)
            business_date = self._tournament_day()
            repository = TournamentRepository(session)
            if actor.role == UserRole.SUPERADMIN:
                tournaments = await repository.list_active_on_or_before(business_date)
            else:
                tournaments = await repository.list_active_on_date(business_date)
            return [tournament_view(tournament) for tournament in tournaments]

    async def list_unclosed_tournaments_for_superadmin(
        self,
        actor_user_id: int,
    ) -> list[TournamentCloseReadinessView]:
        async with self.session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            business_date = self._tournament_day()
            tournaments = await TournamentRepository(session).list_active_on_or_before(
                business_date
            )
            return [await self._readiness_view(session, tournament) for tournament in tournaments]

    async def get_tournament_results(
        self,
        actor_user_id: int,
        tournament_id: int,
    ) -> TournamentResultsView:
        async with self.session_factory() as session:
            actor = await access_policy.require_admin(session, actor_user_id)
            tournament = await self._require_editable_tournament_for_actor(
                session,
                tournament_id,
                actor_role=actor.role,
            )
            return await self._results_view(session, tournament.id)

    async def update_player_result_field(
        self,
        actor_user_id: int,
        tournament_id: int,
        player_id: int,
        field: ResultField,
        value: int,
    ) -> TournamentResultsView:
        async with self.session_factory() as session:
            await acquire_sqlite_write_lock(session)
            actor = await access_policy.require_admin(session, actor_user_id)
            tournament = await self._require_editable_tournament_for_actor(
                session,
                tournament_id,
                actor_role=actor.role,
            )
            await self._update_result_field(
                session=session,
                tournament=tournament,
                player_id=player_id,
                field=field,
                value=value,
            )
            await session.commit()
            return await self._results_view(session, tournament.id)

    async def preview_tournament_close(
        self,
        actor_user_id: int,
        tournament_id: int,
        tournament_fund: int | Decimal,
    ) -> TournamentResultsView:
        fund = validate_tournament_fund(tournament_fund)

        async with self.session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            tournament = await self._require_closeable_tournament(session, tournament_id)

            view = await self._results_view(session, tournament.id)
            readiness = await self._readiness_view(session, tournament, view=view)
            if not readiness.is_ready:
                raise ResultValidationError(readiness.reasons)

            rules = await self._runtime_rules(session, tournament, require_recalculable=True)

            players = [
                replace(
                    player,
                    tournament_points=calculate_tournament_points_from_rules(
                        Decimal(fund), player.place, rules
                    ),
                    knockout_points=calculate_knockout_points_from_rules(
                        player.knockouts_count, player.big_knockouts_count, rules
                    ),
                )
                for player in view.players
            ]

            return replace(
                view,
                tournament_fund=fund,
                players=players,
            )

    async def close_tournament(
        self,
        actor_user_id: int,
        tournament_id: int,
        tournament_fund: int | Decimal,
    ) -> TournamentResultsView:
        fund = validate_tournament_fund(tournament_fund)
        async with self.session_factory() as session:
            await acquire_sqlite_write_lock(session)
            await access_policy.require_superadmin(session, actor_user_id)
            tournament = await self._require_closeable_tournament(session, tournament_id)
            view = await self._results_view(session, tournament.id)
            readiness = await self._readiness_view(session, tournament, view=view)
            if not readiness.is_ready:
                raise ResultValidationError(readiness.reasons)

            rules = await self._runtime_rules(session, tournament, require_recalculable=True)
            tournament.tournament_fund = fund
            tournament.status = TournamentStatus.CLOSED
            results = await TournamentResultRepository(session).list_by_tournament(tournament.id)
            for item in results:
                item.tournament_points = calculate_tournament_points_from_rules(
                    Decimal(fund), item.place, rules
                )
                item.knockout_points = calculate_knockout_points_from_rules(
                    item.knockouts_count, item.big_knockouts_count, rules
                )
            issued_rewards = await PlayerRewardService(
                self.session_factory,
                clock=self.clock,
                tournament_day_start_hour=self.tournament_day_start_hour,
            ).issue_prize_stack_bonuses_for_closed_tournament(
                session,
                tournament,
                issued_date=self.clock.today(),
            )
            await session.commit()
            return replace(
                await self._results_view(session, tournament.id),
                newly_issued_rewards=issued_rewards,
            )

    async def get_closeable_tournament_results(
        self,
        actor_user_id: int,
        tournament_id: int,
    ) -> TournamentResultsView:
        async with self.session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            tournament = await self._require_closeable_tournament(session, tournament_id)
            return await self._results_view(session, tournament.id)

    async def validate_closeable_results(
        self,
        actor_user_id: int,
        tournament_id: int,
    ) -> list[str]:
        async with self.session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            tournament = await self._require_closeable_tournament(session, tournament_id)
            view = await self._results_view(session, tournament.id)
            return (await self._readiness_view(session, tournament, view=view)).reasons

    async def get_close_readiness(
        self,
        actor_user_id: int,
        tournament_id: int,
    ) -> TournamentCloseReadinessView:
        async with self.session_factory() as session:
            await access_policy.require_superadmin(session, actor_user_id)
            tournament = await self._require_closeable_tournament(session, tournament_id)
            return await self._readiness_view(session, tournament)

    async def _require_active_tournament(
        self,
        session: AsyncSession,
        tournament_id: int,
    ) -> Tournament:
        tournament = await TournamentRepository(session).get_by_id(tournament_id)
        if tournament is None or tournament.status != TournamentStatus.ACTIVE:
            raise ResultTournamentNotFoundError
        return tournament

    async def _require_editable_tournament_for_actor(
        self,
        session: AsyncSession,
        tournament_id: int,
        *,
        actor_role: UserRole,
    ) -> Tournament:
        tournament = await self._require_active_tournament(session, tournament_id)
        if not can_edit_open_tournament_for_actor(
            actor_role=actor_role,
            tournament_status=tournament.status,
            tournament_date=tournament.date,
            business_date=self._tournament_day(),
            admin_current_day_only=False,
        ):
            raise TournamentResultsEditingUnavailableError
        return tournament

    async def _require_closeable_tournament(
        self,
        session: AsyncSession,
        tournament_id: int,
    ) -> Tournament:
        tournament = await TournamentRepository(session).get_by_id(tournament_id)
        if tournament is None:
            raise ResultTournamentNotFoundError
        if tournament.status != TournamentStatus.ACTIVE:
            raise TournamentResultsEditingUnavailableError
        if not is_tournament_closeable(tournament, self._tournament_day()):
            raise FutureTournamentCannotBeClosedError
        return tournament

    async def _update_result_field(
        self,
        *,
        session: AsyncSession,
        tournament: Tournament,
        player_id: int,
        field: ResultField,
        value: int,
    ) -> None:
        repository = TournamentResultRepository(session)
        result = await repository.get_by_tournament_and_player(tournament.id, player_id)
        if result is None:
            raise ResultUserNotFoundError

        rules = await self._runtime_rules(session, tournament)
        if not result_field_is_allowed(
            field=field,
            knockout_mode=rules.knockout_mode.value,
            supports_bonus_points=rules.supports_bonus_points,
            knockout_enabled=rules.knockout_enabled,
            big_knockout_enabled=rules.big_knockout_enabled,
        ):
            raise ResultInvalidPlayerDataError
        if value < 0:
            raise ResultInvalidPlayerDataError
        if field == ResultField.PLACE and value not in set(rules.required_places):
            raise ResultInvalidPlayerDataError

        if field == ResultField.PLACE:
            occupied = await repository.list_by_tournament_and_place(
                tournament.id,
                value,
                exclude_result_id=result.id,
            )
            for occupied_result in occupied:
                occupied_result.place = None
            result.place = value
        elif field == ResultField.KNOCKOUTS:
            result.knockouts_count = value
        elif field == ResultField.BIG_KNOCKOUTS:
            result.big_knockouts_count = value
        elif field == ResultField.BONUS:
            result.bonus_points = value

    def _tournament_day(self) -> date:
        return resolve_tournament_day(self.clock, self.tournament_day_start_hour)

    async def _runtime_rules(
        self,
        session: AsyncSession,
        tournament: Tournament,
        *,
        require_recalculable: bool = False,
    ) -> TournamentRuntimeRules:
        return await tournament_runtime_rules_resolver.load(
            session,
            tournament,
            require_recalculable=require_recalculable,
        )

    async def _results_view(
        self,
        session: AsyncSession,
        tournament_id: int,
    ) -> TournamentResultsView:
        tournament = await TournamentRepository(session).get_by_id(tournament_id)
        if tournament is None:
            raise ResultTournamentNotFoundError
        result_rows = await TournamentResultRepository(session).list_with_users(
            tournament_id,
            order_by_user_id=True,
        )
        players = [
            TournamentResultPlayerView(
                player_id=row.user.id,
                display_name=row.user.display_name,
                place=row.result.place,
                knockouts_count=row.result.knockouts_count,
                big_knockouts_count=row.result.big_knockouts_count,
                bonus_points=row.result.bonus_points,
                tournament_points=row.result.tournament_points,
                knockout_points=row.result.knockout_points,
                result_id=row.result.id,
            )
            for row in result_rows
        ]
        players.sort(key=lambda player: player.display_name.casefold())
        rules = await self._runtime_rules(session, tournament)
        photos = await self._photo_service.list_for_tournament_in_session(
            session,
            tournament.id,
        )
        return TournamentResultsView(
            tournament=tournament_view(tournament),
            tournament_fund=tournament.tournament_fund,
            players=players,
            photo_count=len(photos),
            photos=tuple(photos),
            knockout_mode=rules.knockout_mode.value,
            supports_bonus_points=rules.supports_bonus_points,
            knockout_enabled=rules.knockout_enabled,
            big_knockout_enabled=rules.big_knockout_enabled,
            configured_prize_places=rules.required_places,
        )

    async def _readiness_view(
        self,
        session: AsyncSession,
        tournament: Tournament,
        *,
        view: TournamentResultsView | None = None,
    ) -> TournamentCloseReadinessView:
        results = view or await self._results_view(session, tournament.id)
        validation_errors = validate_game_results(results)
        has_checkins = bool(results.players)
        has_photos = results.photo_count > 0
        reasons: list[str] = []
        if not has_checkins:
            reasons.append("Турнир ещё не начался.")
        if has_checkins and any(error.startswith("Введи места:") for error in validation_errors):
            reasons.append("Не введены призовые места.")
        if not has_photos:
            reasons.append("Фото не добавлены.")
        other_errors = [
            error
            for error in validation_errors
            if not error.startswith("Введи места:") and error != "Нет участников турнира."
        ]
        if other_errors:
            reasons.append("Результаты заполнены не полностью.")
        return TournamentCloseReadinessView(
            tournament=tournament_view(tournament),
            is_ready=not reasons,
            players_count=len(results.players),
            photo_count=results.photo_count,
            has_photos=has_photos,
            has_checkins=has_checkins,
            validation_errors=validation_errors,
            reasons=reasons,
        )


result_service = ResultService(SessionFactory)
