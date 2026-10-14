from app.db.models.achievement_type import AchievementType
from app.db.models.hall_of_fame_achievement import HallOfFameAchievement
from app.db.models.hall_of_fame_photo import HallOfFamePhoto
from app.db.models.player_reward import PlayerReward
from app.db.models.registration_request import RegistrationRequest
from app.db.models.scoring_config import ScoringConfig
from app.db.models.season import Season
from app.db.models.tournament import Tournament
from app.db.models.tournament_combination import TournamentCombination
from app.db.models.tournament_constructor import (
    ConstructorTournamentType,
    EconomyOperation,
    TournamentVariant,
    VariantOperation,
    VariantPrizeRule,
    VariantRewardRule,
)
from app.db.models.tournament_photo import TournamentPhoto
from app.db.models.tournament_publication import TournamentPublication
from app.db.models.tournament_registration import TournamentRegistration
from app.db.models.tournament_result import TournamentResult
from app.db.models.tournament_type import (
    TournamentEconomyConfig,
    TournamentRebuyConfig,
    TournamentType,
    TournamentTypeRule,
    WeeklyTournamentTemplate,
)
from app.db.models.user import User

__all__ = [
    "AchievementType",
    "RegistrationRequest",
    "HallOfFameAchievement",
    "HallOfFamePhoto",
    "PlayerReward",
    "ScoringConfig",
    "Season",
    "Tournament",
    "TournamentCombination",
    "ConstructorTournamentType",
    "EconomyOperation",
    "TournamentEconomyConfig",
    "TournamentRebuyConfig",
    "TournamentType",
    "TournamentTypeRule",
    "TournamentVariant",
    "VariantOperation",
    "VariantPrizeRule",
    "VariantRewardRule",
    "WeeklyTournamentTemplate",
    "TournamentRegistration",
    "TournamentPhoto",
    "TournamentPublication",
    "TournamentResult",
    "User",
]
