from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
PRECONSTRUCTOR_REVISION = "0a1b2c3d4e5f"


def run_alembic(
    db_path: Path,
    *arguments: str,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    env["UV_CACHE_DIR"] = "/tmp/gambit-uv-cache"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=BACKEND_ROOT,
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def database_at_revision(
    tmp_path: Path,
    name: str,
    revision: str,
    *,
    populated: bool = False,
) -> Path:
    db_path = tmp_path / name
    if populated:
        run_alembic(db_path, "upgrade", PRECONSTRUCTOR_REVISION)
        populate_preconstructor_history(db_path)
        if revision != PRECONSTRUCTOR_REVISION:
            run_alembic(db_path, "upgrade", revision)
    else:
        run_alembic(db_path, "upgrade", revision)
    return db_path


def populate_preconstructor_history(db_path: Path) -> None:
    with sqlite3.connect(db_path) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        users = [(101, 100_101, "superadmin", "Synthetic Admin", "synthetic admin", "male")]
        users.extend(
            (
                player_id,
                100_000 + player_id,
                "player",
                f"Synthetic Player {player_id}",
                f"synthetic player {player_id}",
                "female" if player_id % 2 == 0 else "male",
            )
            for player_id in range(102, 117)
        )
        connection.executemany(
            """
            INSERT INTO users (
                id, telegram_id, status, role, display_name, display_name_normalized,
                gender, created_at, updated_at
            )
            VALUES (?, ?, 'active', ?, ?, ?, ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
            """,
            users,
        )

        type_ids = dict(connection.execute("SELECT code, id FROM tournament_types ORDER BY id"))
        nonlegacy_codes = [code for code in type_ids if code != "legacy_unknown"]
        tournament_codes = [
            *nonlegacy_codes,
            *nonlegacy_codes,
            nonlegacy_codes[0],
            *(["legacy_unknown"] * 139),
        ]
        assert len(tournament_codes) == 184
        start = date(2026, 6, 1)
        tournament_ids: dict[str, int] = {}
        result_id = 2_001
        nonlegacy_index = 0
        for offset, code in enumerate(tournament_codes):
            type_id = type_ids[code]
            tournament_id = 1_001 + offset
            tournament_ids.setdefault(code, tournament_id)
            scoring_id = (
                1
                if code
                in {
                    "bounty",
                    "classic",
                    "freezeout",
                    "double_double",
                    "mystery_bounty",
                    "boss_bounty",
                }
                else 2
            )
            is_legacy = code == "legacy_unknown"
            fund = None if is_legacy else 1_000
            connection.execute(
                """
                INSERT INTO tournaments (
                    id, season_id, tournament_type_id, scoring_config_id, date,
                    tournament_fund, status, registration_open, created_at, updated_at
                )
                VALUES (?, 3, ?, ?, ?, ?, 'closed', 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                """,
                (
                    tournament_id,
                    type_id,
                    scoring_id,
                    (start + timedelta(days=offset)).isoformat(),
                    fund,
                ),
            )
            if not is_legacy:
                result_count = 15 if nonlegacy_index < 44 else 8
                for player_offset in range(result_count):
                    place = (player_offset % 5) + 1
                    tournament_points, knockout_points = _old_runtime_points(
                        connection,
                        type_id,
                        scoring_id,
                        Decimal(fund),
                        place,
                    )
                    connection.execute(
                        """
                        INSERT INTO tournament_results (
                            id, tournament_id, player_id, source, checked_in_at,
                            checked_in_by_user_id, place, knockouts_count,
                            big_knockouts_count, tournament_points, knockout_points,
                            bonus_points, created_at, updated_at
                        )
                        VALUES (?, ?, ?, 'registered', CURRENT_TIMESTAMP, 101, ?, 2, 1,
                                ?, ?, 3, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                        """,
                        (
                            result_id,
                            tournament_id,
                            102 + player_offset,
                            place,
                            str(tournament_points),
                            str(knockout_points),
                        ),
                    )
                    result_id += 1
                nonlegacy_index += 1
        assert result_id - 2_001 == 668

        bounty_id = tournament_ids["bounty"]
        connection.execute(
            """
            INSERT INTO tournament_registrations (
                id, tournament_id, player_id, created_at
            )
            VALUES (3001, ?, 102, CURRENT_TIMESTAMP)
            """,
            (bounty_id,),
        )
        connection.execute(
            """
            INSERT INTO player_rewards (
                id, player_id, reward_type, chips_amount, source_tournament_id,
                source_place, issued_at, valid_through, created_at, updated_at
            )
            VALUES (
                4001, 102, 'prize_stack_bonus', 40000, ?, 1,
                '2026-06-01 20:00:00', '2026-06-08',
                CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            """,
            (bounty_id,),
        )
        connection.execute(
            """
            INSERT INTO hall_of_fame_achievements (
                id, season_id, player_id, kind, awarded_at, created_at, updated_at
            )
            VALUES (
                5001, 2, 102, 'rating_winner', '2026-05-31',
                CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            """
        )
        connection.commit()


def _old_runtime_points(
    connection: sqlite3.Connection,
    tournament_type_id: int,
    scoring_config_id: int,
    fund: Decimal,
    place: int,
) -> tuple[Decimal, Decimal]:
    connection.row_factory = sqlite3.Row
    scoring = connection.execute(
        "SELECT * FROM scoring_configs WHERE id = ?",
        (scoring_config_id,),
    ).fetchone()
    rule = connection.execute(
        "SELECT * FROM tournament_type_rules WHERE tournament_type_id = ?",
        (tournament_type_id,),
    ).fetchone()
    assert scoring is not None
    assert rule is not None

    multiplier = Decimal(str(rule["points_multiplier"]))
    special_places = (
        set(json.loads(rule["prize_place_multiplier_places"]))
        if rule["prize_place_multiplier_places"]
        else set()
    )
    if place in special_places:
        multiplier *= Decimal(str(rule["prize_place_multiplier"]))
    tournament_points = (
        fund * Decimal(str(scoring[f"place_{place}_coefficient"])) * multiplier
    ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    mode = str(rule["knockout_mode"])
    if mode == "none":
        knockout_points = Decimal("0")
    elif mode == "small":
        knockout_points = Decimal(2 * scoring["knockout_small_points"])
    elif mode == "small_big":
        knockout_points = Decimal(
            2 * scoring["knockout_small_points"] + scoring["knockout_big_points"]
        )
    elif mode == "main_ko":
        knockout_points = Decimal(
            2 * scoring["knockout_main_points"] + scoring["knockout_main_final_points"]
        )
    else:
        raise AssertionError(f"Unknown synthetic knockout mode: {mode}")
    return tournament_points, knockout_points.quantize(Decimal("0.01"))
