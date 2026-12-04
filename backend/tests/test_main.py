import logging

import pytest

from app.main import APP_NAME, _log_publication_integration_state, app


def test_application_name_is_internal_constant() -> None:
    assert APP_NAME == "Gambit App"
    assert app.title == APP_NAME


@pytest.mark.parametrize(
    ("channel_id", "chat_id", "channel_state", "chat_state"),
    [
        (-200, -100, "enabled", "enabled"),
        (-200, None, "enabled", "disabled"),
        (None, -100, "disabled", "enabled"),
        (None, None, "disabled", "disabled"),
    ],
)
def test_publication_integrations_log_enabled_state_without_identifiers(
    caplog: pytest.LogCaptureFixture,
    channel_id: int | None,
    chat_id: int | None,
    channel_state: str,
    chat_state: str,
) -> None:
    with caplog.at_level(logging.INFO, logger="app.main"):
        _log_publication_integration_state(
            club_channel_id=channel_id,
            club_chat_id=chat_id,
        )

    messages = [record.getMessage() for record in caplog.records]
    assert messages == [
        f"Telegram club channel publication integration: {channel_state}",
        f"Telegram club chat publication integration: {chat_state}",
    ]
    assert all(str(value) not in " ".join(messages) for value in (-100, -200))
