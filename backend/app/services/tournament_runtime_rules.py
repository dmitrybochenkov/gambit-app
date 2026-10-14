import logging
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Tournament
from app.db.models.enums import KnockoutMode
from app.db.repositories.scoring_config_repository import ScoringConfigRepository
from app.db.repositories.tournament_type_repository import TournamentTypeRepository
from app.db.repositories.tournament_variant_repository import TournamentVariantRepository
from app.domain.prize_multiplier_places import (
    PrizeMultiplierPlacesError,
    parse_prize_multiplier_places,
)
from app.domain.tournament_constructor import (
    EconomyOperationSpec,
    TournamentVariantSpec,
    TournamentVariantValidationError,
)
from app.services.result_errors import (
    ResultInvalidTournamentTypeRuleError,
    ResultTournamentNotFoundError,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RuntimePrizeRule:
    place: int
    coefficient: Decimal
    multiplier: Decimal


@dataclass(frozen=True, slots=True)
class RuntimeRewardRule:
    place: int
    chips_amount: int
    validity_days: int


@dataclass(frozen=True, slots=True)
class TournamentRuntimeRules:
    source: Literal["variant", "legacy"]
    variant_id: int | None
    prize_rules: tuple[RuntimePrizeRule, ...]
    common_prize_multiplier: Decimal
    knockout_enabled: bool
    knockout_points: Decimal | None
    big_knockout_enabled: bool
    big_knockout_points: Decimal | None
    supports_bonus_points: bool
    economy_operations: tuple[EconomyOperationSpec, ...]
    reward_rules: tuple[RuntimeRewardRule, ...] = ()
    is_legacy_unknown: bool = False

    @property
    def knockout_mode(self) -> KnockoutMode:
        if self.knockout_enabled and self.big_knockout_enabled:
            return KnockoutMode.SMALL_BIG
        if self.knockout_enabled:
            return KnockoutMode.SMALL
        if self.big_knockout_enabled:
            return KnockoutMode.SMALL_BIG
        return KnockoutMode.NONE

    @property
    def required_places(self) -> tuple[int, ...]:
        return tuple(rule.place for rule in self.prize_rules)


class TournamentRuntimeRulesResolver:
    async def load(
        self,
        session: AsyncSession,
        tournament: Tournament,
        *,
        require_recalculable: bool = False,
    ) -> TournamentRuntimeRules:
        if tournament.variant_id is not None:
            rules = await self._variant_rules(session, tournament.variant_id)
        else:
            logger.warning(
                "Tournament %s uses transitional legacy runtime rules because variant_id is null",
                tournament.id,
            )
            rules = await self._legacy_rules(session, tournament)
        if require_recalculable and rules.is_legacy_unknown:
            raise ResultInvalidTournamentTypeRuleError
        return rules

    @staticmethod
    async def _variant_rules(
        session: AsyncSession,
        variant_id: int,
    ) -> TournamentRuntimeRules:
        try:
            spec = await TournamentVariantRepository(session).get_spec(variant_id)
        except (TournamentVariantValidationError, ValueError) as exc:
            raise ResultInvalidTournamentTypeRuleError from exc
        if spec is None:
            raise ResultInvalidTournamentTypeRuleError
        return _rules_from_variant(variant_id, spec)

    @staticmethod
    async def _legacy_rules(
        session: AsyncSession,
        tournament: Tournament,
    ) -> TournamentRuntimeRules:
        scoring = await ScoringConfigRepository(session).get_by_id(tournament.scoring_config_id)
        if scoring is None:
            raise ResultTournamentNotFoundError
        rule = await TournamentTypeRepository(session).get_rule(tournament.tournament_type_id)
        place_multipliers: set[int] = set()
        if rule is not None and rule.prize_place_multiplier_places:
            try:
                place_multipliers = set(
                    parse_prize_multiplier_places(rule.prize_place_multiplier_places)
                )
            except PrizeMultiplierPlacesError as exc:
                raise ResultInvalidTournamentTypeRuleError from exc
        prize_multiplier = rule.prize_place_multiplier if rule is not None else Decimal("1")
        prize_rules = tuple(
            RuntimePrizeRule(
                place=place,
                coefficient=getattr(scoring, f"place_{place}_coefficient"),
                multiplier=prize_multiplier if place in place_multipliers else Decimal("1"),
            )
            for place in range(1, 6)
        )
        mode = rule.knockout_mode if rule is not None else KnockoutMode.NONE
        knockout_enabled = mode in {
            KnockoutMode.SMALL,
            KnockoutMode.SMALL_BIG,
            KnockoutMode.MAIN_KO,
        }
        big_knockout_enabled = mode in {KnockoutMode.SMALL_BIG, KnockoutMode.MAIN_KO}
        knockout_points = (
            scoring.knockout_main_points
            if mode is KnockoutMode.MAIN_KO
            else scoring.knockout_small_points
        )
        big_knockout_points = (
            scoring.knockout_main_final_points
            if mode is KnockoutMode.MAIN_KO
            else scoring.knockout_big_points
        )
        if knockout_enabled and knockout_points is None:
            raise ResultInvalidTournamentTypeRuleError
        if big_knockout_enabled and big_knockout_points is None:
            raise ResultInvalidTournamentTypeRuleError
        return TournamentRuntimeRules(
            source="legacy",
            variant_id=None,
            prize_rules=prize_rules,
            common_prize_multiplier=rule.points_multiplier if rule is not None else Decimal("1"),
            knockout_enabled=knockout_enabled,
            knockout_points=Decimal(knockout_points) if knockout_enabled else None,
            big_knockout_enabled=big_knockout_enabled,
            big_knockout_points=(Decimal(big_knockout_points) if big_knockout_enabled else None),
            supports_bonus_points=bool(rule and rule.supports_bonus_points),
            economy_operations=(),
            reward_rules=(),
        )


def calculate_tournament_points_from_rules(
    tournament_fund: Decimal,
    place: int | None,
    rules: TournamentRuntimeRules,
) -> Decimal:
    if place is None:
        return Decimal("0")
    rule = next((item for item in rules.prize_rules if item.place == place), None)
    if rule is None:
        return Decimal("0")
    return (
        tournament_fund * rule.coefficient * rules.common_prize_multiplier * rule.multiplier
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calculate_knockout_points_from_rules(
    knockouts_count: int,
    big_knockouts_count: int,
    rules: TournamentRuntimeRules,
) -> Decimal:
    points = Decimal("0")
    if rules.knockout_enabled:
        if rules.knockout_points is None:
            raise ResultInvalidTournamentTypeRuleError
        points += knockouts_count * rules.knockout_points
    if rules.big_knockout_enabled:
        if rules.big_knockout_points is None:
            raise ResultInvalidTournamentTypeRuleError
        points += big_knockouts_count * rules.big_knockout_points
    return points.quantize(Decimal("0.01"))


def _rules_from_variant(variant_id: int, spec: TournamentVariantSpec) -> TournamentRuntimeRules:
    return TournamentRuntimeRules(
        source="variant",
        variant_id=variant_id,
        prize_rules=tuple(
            RuntimePrizeRule(rule.place, rule.coefficient, rule.multiplier)
            for rule in spec.prize_rules
        ),
        common_prize_multiplier=spec.common_prize_multiplier,
        knockout_enabled=spec.knockout_enabled,
        knockout_points=spec.knockout_points,
        big_knockout_enabled=spec.big_knockout_enabled,
        big_knockout_points=spec.big_knockout_points,
        supports_bonus_points=spec.supports_bonus_points,
        economy_operations=tuple(item.operation for item in spec.operations),
        reward_rules=tuple(
            RuntimeRewardRule(rule.place, rule.chips_amount, rule.validity_days)
            for rule in spec.reward_rules
        ),
        is_legacy_unknown=spec.is_legacy_unknown,
    )


tournament_runtime_rules_resolver = TournamentRuntimeRulesResolver()
