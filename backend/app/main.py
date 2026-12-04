import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import ApiError, api_error_handler
from app.api.health import router as health_router
from app.api.telegram_webhook import router as telegram_webhook_router
from app.api.v1 import router as api_v1_router
from app.bot.telegram.reward_reminder_scheduler import (
    shutdown_reward_reminder_scheduler,
    start_reward_reminder_scheduler,
)
from app.bot.telegram.runtime import setup_telegram_webhook, shutdown_telegram_bot, telegram_bot
from app.config import settings
from app.db.session import engine

APP_NAME = "Gambit App"
logger = logging.getLogger(__name__)


def _log_publication_integration_state(
    *,
    club_channel_id: int | None,
    club_chat_id: int | None,
) -> None:
    logger.info(
        "Telegram club channel publication integration: %s",
        "enabled" if club_channel_id is not None else "disabled",
    )
    logger.info(
        "Telegram club chat publication integration: %s",
        "enabled" if club_chat_id is not None else "disabled",
    )


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    del app
    _log_publication_integration_state(
        club_channel_id=settings.telegram_club_channel_id,
        club_chat_id=settings.telegram_club_chat_id,
    )
    await setup_telegram_webhook()
    await start_reward_reminder_scheduler(telegram_bot)
    yield
    await shutdown_reward_reminder_scheduler()
    await shutdown_telegram_bot()
    await engine.dispose()


app = FastAPI(title=APP_NAME, lifespan=lifespan)
app.add_exception_handler(ApiError, api_error_handler)
app.include_router(health_router)
app.include_router(api_v1_router)
app.include_router(telegram_webhook_router)
