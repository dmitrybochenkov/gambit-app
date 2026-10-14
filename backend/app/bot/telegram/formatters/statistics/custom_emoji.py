from html import escape


def achievement_emoji(achievement: object) -> str:
    emoji = escape(str(achievement.emoji))
    custom_emoji_id = getattr(achievement, "custom_emoji_id", None)
    if not custom_emoji_id or not str(custom_emoji_id).isdigit():
        return emoji
    return f'<tg-emoji emoji-id="{custom_emoji_id}">{emoji}</tg-emoji>'
