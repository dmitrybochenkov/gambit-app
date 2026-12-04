from aiogram.fsm.state import State, StatesGroup


class RegistrationStates(StatesGroup):
    entering_new_display_name = State()
    confirming_new_display_name = State()
    entering_link_name = State()


class AdminAddStates(StatesGroup):
    entering_candidate_name = State()


class UserRenameStates(StatesGroup):
    entering_current_name = State()
    entering_new_display_name = State()
    confirming_user_rename = State()


class HallOfFameStates(StatesGroup):
    entering_awarded_at = State()
    entering_player_name = State()
    selecting_player = State()
    confirming_achievement = State()
    selecting_achievement_deletion = State()
    confirming_achievement_deletion = State()
    collecting_photo = State()


class CalendarSeasonCreationStates(StatesGroup):
    entering_name = State()
    entering_starts_at = State()


class WeeklyTemplateEditorStates(StatesGroup):
    editing = State()


class WeeklyAutofillEditorStates(StatesGroup):
    editing = State()


class TournamentConstructorStates(StatesGroup):
    editing_draft = State()
    entering_value = State()
    creating_type_name = State()
    creating_type_description = State()
    creating_type_prefix = State()


class AdminResultStates(StatesGroup):
    entering_manual_value = State()
    entering_tournament_fund = State()
    entering_registered_check_in_search = State()
    entering_database_check_in_search = State()
    entering_new_check_in_player = State()
    confirming_new_check_in_player = State()
    collecting_tournament_photos = State()
    entering_closed_add_player_search = State()
    entering_closed_result_replacement_search = State()
    entering_closed_result_bonus_value = State()
    entering_closed_tournament_fund = State()
