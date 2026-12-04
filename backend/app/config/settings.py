from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
DEFAULT_DATABASE_PATH = PROJECT_ROOT / "data" / "gambit.db"


class Settings(BaseSettings):
    club_timezone: str
    tournament_day_start_hour: int
    reward_reminder_run_hour: int
    telegram_webapp_auth_max_age_seconds: int

    public_base_url: str = ""
    database_url: str = ""
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""
    telegram_club_chat_id: int | None = None
    telegram_club_channel_id: int | None = None

    @field_validator("telegram_club_chat_id", "telegram_club_channel_id", mode="before")
    @classmethod
    def _empty_telegram_destination_is_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("club_timezone")
    @classmethod
    def _club_timezone_is_valid(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("club_timezone must be a valid IANA timezone") from exc
        return value

    @field_validator("tournament_day_start_hour")
    @classmethod
    def _tournament_day_start_hour_is_valid(cls, value: int) -> int:
        if not 0 <= value <= 23:
            raise ValueError("tournament_day_start_hour must be between 0 and 23")
        return value

    @field_validator("reward_reminder_run_hour")
    @classmethod
    def _reward_reminder_run_hour_is_valid(cls, value: int) -> int:
        if not 0 <= value <= 23:
            raise ValueError("reward_reminder_run_hour must be between 0 and 23")
        return value

    @field_validator("telegram_webapp_auth_max_age_seconds")
    @classmethod
    def _telegram_webapp_auth_max_age_seconds_is_valid(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("telegram_webapp_auth_max_age_seconds must be positive")
        return value

    model_config = SettingsConfigDict(
        env_file=(BACKEND_ROOT / ".env", PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def effective_public_base_url(self) -> str:
        return self.public_base_url.strip().rstrip("/")

    @property
    def effective_database_url(self) -> str:
        configured = self.database_url.strip()
        if not configured:
            return f"sqlite+aiosqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"
        url = make_url(configured)
        if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
            return configured
        database_path = Path(url.database)
        if not database_path.is_absolute():
            database_path = PROJECT_ROOT / database_path
        return url.set(database=str(database_path.absolute())).render_as_string(hide_password=False)

    @property
    def effective_sqlite_database_path(self) -> Path:
        url = make_url(self.effective_database_url)
        if url.get_backend_name() != "sqlite":
            raise ValueError("DATABASE_URL must use SQLite for filesystem deployment")
        if not url.database or url.database == ":memory:" or url.query.get("uri") == "true":
            raise ValueError("DATABASE_URL must reference a SQLite filesystem database")
        path = Path(url.database)
        if not path.is_absolute():
            raise ValueError("SQLite database path must resolve to an absolute path")
        return path.absolute()

    @model_validator(mode="after")
    def _public_telegram_configuration_is_complete(self) -> "Settings":
        if self.effective_public_base_url:
            if not self.telegram_bot_token.strip():
                raise ValueError("TELEGRAM_BOT_TOKEN is required when PUBLIC_BASE_URL is set")
            if not self.telegram_webhook_secret.strip():
                raise ValueError("TELEGRAM_WEBHOOK_SECRET is required when PUBLIC_BASE_URL is set")
        return self

    @property
    def effective_sync_database_url(self) -> str:
        return self.effective_database_url.replace("+aiosqlite", "")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]


settings = get_settings()
