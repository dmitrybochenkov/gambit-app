from app.services.result_fields import ResultField


def is_result_field_allowed(
    *,
    field: ResultField,
    knockout_mode: str,
    supports_bonus_points: bool,
    knockout_enabled: bool | None = None,
    big_knockout_enabled: bool | None = None,
) -> bool:
    if field == ResultField.PLACE:
        return True
    if field == ResultField.BONUS:
        return supports_bonus_points
    if field == ResultField.KNOCKOUTS:
        if knockout_enabled is not None:
            return knockout_enabled
        return knockout_mode in {"small", "small_big", "main_ko"}
    if field == ResultField.BIG_KNOCKOUTS:
        if big_knockout_enabled is not None:
            return big_knockout_enabled
        return knockout_mode in {"small_big", "main_ko"}
    return False
