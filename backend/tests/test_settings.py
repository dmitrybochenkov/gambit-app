from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config.settings import BACKEND_ROOT, DEFAULT_DATABASE_PATH, PROJECT_ROOT, Settings

REQUIRED_SETTINGS = {
    "club_timezone": "Europe/Moscow",
    "tournament_day_start_hour": 11,
    "reward_reminder_run_hour": 12,
    "telegram_webapp_auth_max_age_seconds": 86_400,
}
REQUIRED_ENVIRONMENT_VARIABLES = {
    "CLUB_TIMEZONE",
    "TOURNAMENT_DAY_START_HOUR",
    "REWARD_REMINDER_RUN_HOUR",
    "TELEGRAM_WEBAPP_AUTH_MAX_AGE_SECONDS",
}
SUPPORTED_ENVIRONMENT_VARIABLES = {field_name.upper() for field_name in Settings.model_fields}


def build_settings(**overrides: object) -> Settings:
    return Settings(_env_file=None, **(REQUIRED_SETTINGS | overrides))


def test_default_database_path_is_project_relative_and_cwd_independent(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)
    settings = build_settings(database_url="")

    assert DEFAULT_DATABASE_PATH == PROJECT_ROOT / "data/gambit.db"
    assert settings.effective_database_url == (
        f"sqlite+aiosqlite:///{DEFAULT_DATABASE_PATH.as_posix()}"
    )


def test_database_url_override_is_preserved() -> None:
    settings = build_settings(database_url="sqlite+aiosqlite:////tmp/override.db")

    assert settings.effective_database_url == "sqlite+aiosqlite:////tmp/override.db"
    assert settings.effective_sync_database_url == "sqlite:////tmp/override.db"


def test_relative_database_url_is_resolved_from_project_root(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.chdir(tmp_path)

    settings = build_settings(database_url="sqlite+aiosqlite:///data/relative.db")

    assert settings.effective_sqlite_database_path == PROJECT_ROOT / "data/relative.db"


@pytest.mark.parametrize(
    "database_url",
    ["postgresql+asyncpg://localhost/gambit", "sqlite+aiosqlite:///:memory:"],
)
def test_non_filesystem_sqlite_database_is_rejected_for_deployment(
    database_url: str,
) -> None:
    settings = build_settings(database_url=database_url)

    with pytest.raises(ValueError, match="SQLite"):
        _ = settings.effective_sqlite_database_path


def test_env_files_are_absolute_and_cwd_independent() -> None:
    assert Settings.model_config["env_file"] == (
        BACKEND_ROOT / ".env",
        PROJECT_ROOT / ".env",
    )


@pytest.mark.parametrize("cwd", [PROJECT_ROOT, BACKEND_ROOT])
def test_settings_load_required_process_environment_from_supported_working_directories(
    monkeypatch: pytest.MonkeyPatch,
    cwd: Path,
) -> None:
    monkeypatch.chdir(cwd)

    settings = Settings()

    assert settings.club_timezone == "Europe/Moscow"


def test_public_url_requires_complete_telegram_webhook_configuration() -> None:
    with pytest.raises(ValidationError, match="TELEGRAM_BOT_TOKEN"):
        build_settings(public_base_url="https://gambit.example")
    with pytest.raises(ValidationError, match="TELEGRAM_WEBHOOK_SECRET"):
        build_settings(
            public_base_url="https://gambit.example",
            telegram_bot_token="token",
        )

    settings = build_settings(
        public_base_url="https://gambit.example",
        telegram_bot_token="token",
        telegram_webhook_secret="secret",
    )
    assert settings.effective_public_base_url == "https://gambit.example"


def test_local_start_without_telegram_configuration_remains_supported() -> None:
    settings = build_settings(public_base_url="")

    assert settings.telegram_bot_token == ""
    assert settings.telegram_webhook_secret == ""


@pytest.mark.parametrize(
    ("chat_id", "channel_id", "expected_chat_id", "expected_channel_id"),
    [
        ("-1001", "-1002", -1001, -1002),
        ("", "-1002", None, -1002),
        ("-1001", "", -1001, None),
        (" ", "", None, None),
    ],
)
def test_telegram_publication_destination_configuration_is_optional(
    chat_id: str,
    channel_id: str,
    expected_chat_id: int | None,
    expected_channel_id: int | None,
) -> None:
    settings = build_settings(
        telegram_club_chat_id=chat_id,
        telegram_club_channel_id=channel_id,
    )

    assert settings.telegram_club_chat_id == expected_chat_id
    assert settings.telegram_club_channel_id == expected_channel_id


def test_required_settings_fail_fast_when_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for variable in REQUIRED_ENVIRONMENT_VARIABLES:
        monkeypatch.delenv(variable, raising=False)

    with pytest.raises(ValidationError) as exc_info:
        Settings(_env_file=None)

    errors = {error["loc"][0] for error in exc_info.value.errors()}
    assert errors == {
        "club_timezone",
        "tournament_day_start_hour",
        "reward_reminder_run_hour",
        "telegram_webapp_auth_max_age_seconds",
    }


@pytest.mark.parametrize("timezone_name", ["", "Not/A-Timezone"])
def test_club_timezone_must_be_valid(timezone_name: str) -> None:
    with pytest.raises(ValidationError, match="valid IANA timezone"):
        build_settings(club_timezone=timezone_name)


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("tournament_day_start_hour", -1),
        ("tournament_day_start_hour", 24),
        ("reward_reminder_run_hour", -1),
        ("reward_reminder_run_hour", 24),
    ],
)
def test_hour_settings_must_be_valid(field_name: str, value: int) -> None:
    with pytest.raises(ValidationError, match="must be between 0 and 23"):
        build_settings(**{field_name: value})


def test_telegram_webapp_auth_max_age_must_be_positive() -> None:
    with pytest.raises(ValidationError, match="must be positive"):
        build_settings(telegram_webapp_auth_max_age_seconds=0)


def test_environment_template_matches_supported_settings() -> None:
    template_keys = {
        line.split("=", maxsplit=1)[0]
        for line in (PROJECT_ROOT / ".env.example").read_text().splitlines()
        if line and not line.startswith("#")
    }

    assert template_keys == SUPPORTED_ENVIRONMENT_VARIABLES


def test_obsolete_environment_variables_are_ignored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    obsolete_variables = {
        "APP_HOST": "0.0.0.0",
        "APP_PORT": "9999",
        "APP_NAME": "Old Gambit",
        "DATA_DIR": "/tmp/data",
        "WEBAPP_DIR": "/tmp/webapp",
        "SITE_DIR": "/tmp/site",
        "DEBUG": "false",
    }
    for name, value in obsolete_variables.items():
        monkeypatch.setenv(name, value)

    settings = build_settings()

    assert set(Settings.model_fields) == {
        "club_timezone",
        "tournament_day_start_hour",
        "reward_reminder_run_hour",
        "telegram_webapp_auth_max_age_seconds",
        "public_base_url",
        "database_url",
        "telegram_bot_token",
        "telegram_webhook_secret",
        "telegram_club_chat_id",
        "telegram_club_channel_id",
    }
    assert settings.effective_database_url.endswith("/data/gambit.db")
