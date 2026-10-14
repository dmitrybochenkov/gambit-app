from collections.abc import Iterable
from html import escape

from app.bot.telegram.formatters import common as fmt_common
from app.bot.telegram.formatters.statistics.achievements import ACHIEVEMENT_KIND_ORDER
from app.bot.telegram.formatters.statistics.custom_emoji import achievement_emoji

RATING_UNAVAILABLE = (
    "Рейтинг доступен зарегистрированным игрокам. Нажми /start, чтобы зарегистрироваться!"
)
RATING_MENU_PROMPT = "Какой рейтинг ты хочешь посмотреть?"
RATING_ACTIVE_ONLY = "Рейтинг доступен только активным игрокам."
RATING_EMPTY = "В рейтинге пока нет данных."


def message(
    title: str,
    page: object,
    current_player_id: int,
) -> str:
    if not page.items:
        return f"{title}\n\n{RATING_EMPTY}"

    has_points_rows = hasattr(page.items[0], "total_points")
    lines = [escape(title)]
    lines.append(
        "🎲 - количество турниров" if has_points_rows else "🎲 - количество турниров с нокаутами"
    )
    lines.extend(_achievement_legend(page.items))
    lines.append("")
    start_position = page.page * page.page_size + 1
    for position, row in enumerate(page.items, start=start_position):
        position_label = _position_label(position, row.player_id == current_player_id)
        display_name = _display_name(row, current_player_id)
        if hasattr(row, "total_points"):
            points = fmt_common.points(row.total_points)
            lines.append(f"{position_label} {display_name} — {points} | 🎲 {row.tournaments_count}")
        else:
            lines.append(
                f"{position_label} {display_name} — {row.total_knockouts_count} | "
                f"🎲 {row.knockout_tournaments_count}"
            )
    return "\n".join(lines)


def _position_label(position: int, is_current_player: bool = False) -> str:
    medals = {
        1: "🥇",
        2: "🥈",
        3: "🥉",
    }
    label = medals.get(position, f"{position}.")
    if is_current_player:
        return f"👉 {position}."
    return label


def _display_name(row: object, current_player_id: int) -> str:
    if row.player_id == current_player_id:
        display_name = escape(row.display_name)
        honours = _honours(row)
        if honours:
            return f"<b>{display_name}</b> {honours}"
        return f"<b>{display_name}</b>"
    return _display_name_with_honours(row)


def _display_name_with_honours(row: object) -> str:
    honours = _honours(row)
    display_name = escape(row.display_name)
    return f"{display_name} {honours}" if honours else display_name


def _honours(row: object) -> str:
    achievements = getattr(row, "hall_of_fame_achievements", ())
    return "".join(
        achievement_emoji(achievement) for achievement in _ordered_achievements(achievements)
    )


def _achievement_legend(rows: Iterable[object]) -> list[str]:
    by_kind = {
        str(achievement.kind): achievement
        for row in rows
        for achievement in getattr(row, "hall_of_fame_achievements", ())
    }
    return [
        f"{achievement_emoji(by_kind[kind])} - {escape(_lowercase_first(by_kind[kind].title))}"
        for kind in ACHIEVEMENT_KIND_ORDER
        if kind in by_kind
    ]


def _lowercase_first(value: str) -> str:
    return value[:1].lower() + value[1:]


def _ordered_achievements(achievements: Iterable[object]) -> list[object]:
    kind_order = {kind: index for index, kind in enumerate(ACHIEVEMENT_KIND_ORDER)}
    return sorted(
        achievements,
        key=lambda achievement: (
            achievement.awarded_at,
            kind_order[str(achievement.kind)],
            achievement.id,
        ),
    )
