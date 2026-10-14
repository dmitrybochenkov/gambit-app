import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.enums import StickerType
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.base import Base
from app.db.models import AchievementType

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "sync_achievement_custom_emoji.py"
spec = importlib.util.spec_from_file_location("achievement_custom_emoji_sync", SCRIPT)
assert spec is not None
assert spec.loader is not None
sync = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = sync
spec.loader.exec_module(sync)


def pack_emoji(emoji: str, custom_emoji_id: str) -> object:
    return sync.PackEmoji(
        emoji=emoji,
        custom_emoji_id=custom_emoji_id,
        file_id=f"file-{custom_emoji_id}",
    )


def test_pack_mapping_is_exact_except_for_variation_selectors() -> None:
    mapping = sync.pack_mapping(
        (
            pack_emoji("💍", "101"),
            pack_emoji("🏆\ufe0f", "102"),
        )
    )

    assert mapping["💍"].custom_emoji_id == "101"
    assert mapping["🏆"].custom_emoji_id == "102"
    assert "🏅" not in mapping


def test_pack_mapping_rejects_ambiguous_custom_emoji() -> None:
    with pytest.raises(sync.AchievementEmojiSyncError, match="Ambiguous"):
        sync.pack_mapping(
            (
                pack_emoji("🏆", "101"),
                pack_emoji("🏆\ufe0f", "102"),
            )
        )


async def test_fetch_pack_accepts_aiogram_custom_emoji_sticker_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = SimpleNamespace(close=AsyncMock())
    bot = SimpleNamespace(
        session=session,
        get_sticker_set=AsyncMock(
            return_value=SimpleNamespace(
                sticker_type=StickerType.CUSTOM_EMOJI,
                stickers=(
                    SimpleNamespace(
                        emoji="💍",
                        custom_emoji_id="101",
                        file_id="file-101",
                    ),
                ),
            )
        ),
    )
    monkeypatch.setattr(sync, "Bot", lambda _token: bot)

    assert await sync.fetch_pack("token", "GambitAwards") == (pack_emoji("💍", "101"),)
    bot.get_sticker_set.assert_awaited_once_with(name="GambitAwards")
    session.close.assert_awaited_once()


async def test_apply_is_idempotent_and_changes_only_empty_custom_emoji(tmp_path: Path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'emoji.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            session.add_all(
                [
                    AchievementType(
                        kind="grand_season",
                        title="Победитель Grand Season",
                        emoji="💍",
                    ),
                    AchievementType(
                        kind="rating_winner",
                        title="Победитель Season Rating",
                        emoji="🏆",
                        custom_emoji_id="102",
                    ),
                ]
            )
            await session.commit()

        stickers = (pack_emoji("💍", "101"), pack_emoji("🏆\ufe0f", "102"))
        async with session_factory() as session:
            achievement_types = await sync.load_achievement_types(session)
            plan = sync.build_plan(achievement_types, stickers)
            assert [item.status for item in plan] == ["update", "unchanged"]
            assert await sync.apply_plan(session, achievement_types, plan) == 1
            await session.commit()

        async with session_factory() as session:
            achievement_types = await sync.load_achievement_types(session)
            plan = sync.build_plan(achievement_types, stickers)
            assert [item.status for item in plan] == ["unchanged", "unchanged"]
            assert await sync.apply_plan(session, achievement_types, plan) == 0
            assert achievement_types[0].title == "Победитель Grand Season"
            assert achievement_types[0].emoji == "💍"
            assert achievement_types[0].custom_emoji_id == "101"
    finally:
        await engine.dispose()


async def test_conflict_aborts_before_any_custom_emoji_mutation(tmp_path: Path) -> None:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'conflict.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            session.add_all(
                [
                    AchievementType(
                        kind="grand_season",
                        title="Победитель Grand Season",
                        emoji="💍",
                    ),
                    AchievementType(
                        kind="rating_winner",
                        title="Победитель Season Rating",
                        emoji="🏆",
                        custom_emoji_id="manual-id",
                    ),
                ]
            )
            await session.commit()

        stickers = (pack_emoji("💍", "101"), pack_emoji("🏆", "102"))
        async with session_factory() as session:
            achievement_types = await sync.load_achievement_types(session)
            plan = sync.build_plan(achievement_types, stickers)
            with pytest.raises(sync.AchievementEmojiSyncError, match="Existing"):
                await sync.apply_plan(session, achievement_types, plan)
            assert achievement_types[0].custom_emoji_id is None
            assert achievement_types[1].custom_emoji_id == "manual-id"
    finally:
        await engine.dispose()
