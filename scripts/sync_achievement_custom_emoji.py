from __future__ import annotations

# ruff: noqa: E402, I001

import argparse
import asyncio
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

PROJECT_ROOT = Path(__file__).resolve().parents[1]
BACKEND_ROOT = PROJECT_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from aiogram import Bot  # noqa: E402
from aiogram.enums import StickerType  # noqa: E402

from app.config import settings  # noqa: E402
from app.db.models import AchievementType  # noqa: E402

DEFAULT_STICKER_SET = "GambitAwards"
VARIATION_SELECTORS = {"\ufe0e", "\ufe0f"}


class AchievementEmojiSyncError(RuntimeError):
    pass


@dataclass(frozen=True)
class PackEmoji:
    emoji: str
    custom_emoji_id: str
    file_id: str


@dataclass(frozen=True)
class SyncPlanItem:
    kind: str
    emoji: str
    current_custom_emoji_id: str | None
    pack_custom_emoji_id: str | None

    @property
    def status(self) -> str:
        if self.pack_custom_emoji_id is None:
            return "missing"
        if self.current_custom_emoji_id is None:
            return "update"
        if self.current_custom_emoji_id == self.pack_custom_emoji_id:
            return "unchanged"
        return "conflict"


def normalize_emoji(value: str) -> str:
    return "".join(character for character in value if character not in VARIATION_SELECTORS)


def pack_mapping(stickers: tuple[PackEmoji, ...]) -> dict[str, PackEmoji]:
    matches: dict[str, PackEmoji] = {}
    conflicts: dict[str, set[str]] = {}
    for sticker in stickers:
        emoji = normalize_emoji(sticker.emoji)
        if not emoji or not sticker.custom_emoji_id.isdigit():
            raise AchievementEmojiSyncError(
                f"Invalid custom emoji metadata for file_id={sticker.file_id!r}"
            )
        existing = matches.get(emoji)
        if existing is None:
            matches[emoji] = sticker
            continue
        if existing.custom_emoji_id != sticker.custom_emoji_id:
            conflicts.setdefault(emoji, {existing.custom_emoji_id}).add(sticker.custom_emoji_id)
    if conflicts:
        details = ", ".join(
            f"{emoji}: {', '.join(sorted(ids))}" for emoji, ids in sorted(conflicts.items())
        )
        raise AchievementEmojiSyncError(f"Ambiguous pack emoji mapping: {details}")
    return matches


def build_plan(
    achievement_types: tuple[AchievementType, ...],
    stickers: tuple[PackEmoji, ...],
) -> tuple[SyncPlanItem, ...]:
    by_emoji = pack_mapping(stickers)
    return tuple(
        SyncPlanItem(
            kind=achievement_type.kind,
            emoji=achievement_type.emoji,
            current_custom_emoji_id=achievement_type.custom_emoji_id,
            pack_custom_emoji_id=(
                match.custom_emoji_id
                if (match := by_emoji.get(normalize_emoji(achievement_type.emoji)))
                else None
            ),
        )
        for achievement_type in achievement_types
    )


async def load_achievement_types(session: AsyncSession) -> tuple[AchievementType, ...]:
    result = await session.scalars(select(AchievementType).order_by(AchievementType.kind))
    return tuple(result)


def validate_plan(plan: tuple[SyncPlanItem, ...]) -> None:
    conflicts = [item for item in plan if item.status == "conflict"]
    if conflicts:
        details = ", ".join(
            f"{item.kind}: DB={item.current_custom_emoji_id}, pack={item.pack_custom_emoji_id}"
            for item in conflicts
        )
        raise AchievementEmojiSyncError(f"Existing custom emoji conflicts: {details}")


async def apply_plan(
    session: AsyncSession,
    achievement_types: tuple[AchievementType, ...],
    plan: tuple[SyncPlanItem, ...],
) -> int:
    validate_plan(plan)
    by_kind = {achievement_type.kind: achievement_type for achievement_type in achievement_types}
    updates = 0
    for item in plan:
        if item.status != "update":
            continue
        by_kind[item.kind].custom_emoji_id = item.pack_custom_emoji_id
        updates += 1
    await session.flush()
    return updates


async def fetch_pack(bot_token: str, sticker_set_name: str) -> tuple[PackEmoji, ...]:
    if not bot_token:
        raise AchievementEmojiSyncError("TELEGRAM_BOT_TOKEN is required")
    bot = Bot(bot_token)
    try:
        sticker_set = await bot.get_sticker_set(name=sticker_set_name)
    finally:
        await bot.session.close()
    if sticker_set.sticker_type != StickerType.CUSTOM_EMOJI:
        raise AchievementEmojiSyncError(
            f"Sticker set {sticker_set_name!r} is not a custom emoji set"
        )
    return tuple(
        PackEmoji(
            emoji=sticker.emoji or "",
            custom_emoji_id=sticker.custom_emoji_id or "",
            file_id=sticker.file_id,
        )
        for sticker in sticker_set.stickers
    )


async def run(*, apply: bool, database_url: str, sticker_set_name: str) -> None:
    stickers = await fetch_pack(settings.telegram_bot_token, sticker_set_name)
    engine = create_async_engine(database_url)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session:
            achievement_types = await load_achievement_types(session)
            plan = build_plan(achievement_types, stickers)
            print_plan(sticker_set_name, stickers, plan, apply=apply)
            validate_plan(plan)
            if not apply:
                return
            try:
                updates = await apply_plan(session, achievement_types, plan)
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            print(f"Updated: {updates}")
    finally:
        await engine.dispose()


def print_plan(
    sticker_set_name: str,
    stickers: tuple[PackEmoji, ...],
    plan: tuple[SyncPlanItem, ...],
    *,
    apply: bool,
) -> None:
    print(f"Sticker set: {sticker_set_name} ({len(stickers)} items)")
    print(f"Mode: {'apply' if apply else 'dry-run'}")
    for item in plan:
        print(f"{item.kind}: {item.emoji} -> {item.pack_custom_emoji_id or '-'} [{item.status}]")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Synchronize achievement custom emoji from a Telegram sticker set."
    )
    parser.add_argument("--sticker-set", default=DEFAULT_STICKER_SET)
    parser.add_argument("--database-url", default=settings.effective_database_url)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply safe updates. Default is dry-run.",
    )
    args = parser.parse_args()
    try:
        asyncio.run(
            run(
                apply=args.apply,
                database_url=args.database_url,
                sticker_set_name=args.sticker_set,
            )
        )
    except AchievementEmojiSyncError as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()
