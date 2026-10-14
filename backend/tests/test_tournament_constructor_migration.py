import os
import shutil
import sqlite3
import subprocess
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.db.models import Tournament, TournamentResult, TournamentType
from app.db.models.enums import TournamentStatus
from app.services.tournament_runtime_rules import (
    calculate_knockout_points_from_rules,
    calculate_tournament_points_from_rules,
    tournament_runtime_rules_resolver,
)

PREVIOUS_REVISION = "0a1b2c3d4e5f"
TARGET_REVISION = "1b2c3d4e5f6a"
RUNTIME_REVISION = "3d4e5f6a7b8c"
SNAPSHOT = Path(__file__).resolve().parents[2] / "gambit-production-snapshot.db"


def _alembic(
    db_path: Path,
    *arguments: str,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    env["UV_CACHE_DIR"] = "/tmp/gambit-uv-cache"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def _copy_snapshot(tmp_path: Path, name: str) -> Path:
    target = tmp_path / name
    shutil.copy2(SNAPSHOT, target)
    return target


def _old_data_snapshot(connection: sqlite3.Connection) -> dict[str, list[tuple[object, ...]]]:
    tables = (
        "users",
        "scoring_configs",
        "seasons",
        "tournament_types",
        "tournament_type_rules",
        "tournament_economy_configs",
        "tournament_rebuy_configs",
        "tournament_results",
        "player_rewards",
        "hall_of_fame_achievements",
    )
    snapshot = {
        table: connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
        for table in tables
    }
    tournament_columns = [
        row[1]
        for row in connection.execute("PRAGMA table_info(tournaments)")
        if row[1] != "variant_id"
    ]
    snapshot["tournaments"] = connection.execute(
        f"SELECT {', '.join(tournament_columns)} FROM tournaments ORDER BY id"
    ).fetchall()
    return snapshot


@pytest.mark.parametrize("copy_number", [1, 2])
def test_snapshot_upgrade_is_deterministic_and_preserves_old_data(
    tmp_path: Path,
    copy_number: int,
) -> None:
    db_path = _copy_snapshot(tmp_path, f"constructor-{copy_number}.db")
    with sqlite3.connect(db_path) as connection:
        before = _old_data_snapshot(connection)

    _alembic(db_path, "upgrade", TARGET_REVISION)

    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            TARGET_REVISION,
        )
        assert connection.execute(
            "SELECT COUNT(*) FROM constructor_tournament_types"
        ).fetchone() == (16,)
        assert connection.execute("SELECT COUNT(*) FROM tournament_variants").fetchone() == (23,)
        assert connection.execute("SELECT COUNT(*) FROM economy_operations").fetchone() == (30,)
        assert connection.execute(
            "SELECT COUNT(*) FROM tournaments WHERE variant_id IS NOT NULL"
        ).fetchone() == (184,)
        assert _old_data_snapshot(connection) == before
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_snapshot_mapping_preserves_variant_numbers_and_legacy_boundary(
    tmp_path: Path,
) -> None:
    db_path = _copy_snapshot(tmp_path, "mapping.db")
    _alembic(db_path, "upgrade", TARGET_REVISION)

    expected = {
        "classic": ("Классика", 1),
        "classic_v2": ("Классика", 2),
        "classic_v3": ("Классика", 3),
        "bounty": ("Bounty", 1),
        "bounty_v2": ("Bounty", 2),
        "bounty_v3": ("Bounty", 3),
        "freezeout": ("Freezeout", 1),
        "freezeout_v2": ("Freezeout", 2),
        "deep_stack": ("Deep Stack", 1),
        "deep_stack_v2": ("Deep Stack", 2),
        "satellite": ("Satellite", 1),
        "satellite_v2": ("Satellite", 2),
    }
    with sqlite3.connect(db_path) as connection:
        for old_code, expected_mapping in expected.items():
            mappings = connection.execute(
                """
                SELECT DISTINCT new_type.name, variant.variant_number
                FROM tournaments AS tournament
                JOIN tournament_types AS old_type
                  ON old_type.id = tournament.tournament_type_id
                JOIN tournament_variants AS variant ON variant.id = tournament.variant_id
                JOIN constructor_tournament_types AS new_type
                  ON new_type.id = variant.tournament_type_id
                WHERE old_type.code = ?
                """,
                (old_code,),
            ).fetchall()
            assert mappings == [expected_mapping]

        legacy = connection.execute(
            """
            SELECT variant.id, COUNT(tournament.id)
            FROM tournament_variants AS variant
            JOIN tournaments AS tournament ON tournament.variant_id = variant.id
            WHERE variant.is_legacy_unknown = 1
            GROUP BY variant.id
            """
        ).fetchone()
        assert legacy is not None
        legacy_variant_id, tournament_count = legacy
        assert tournament_count == 139
        assert connection.execute(
            "SELECT COUNT(*) FROM variant_operations WHERE variant_id = ?",
            (legacy_variant_id,),
        ).fetchone() == (0,)
        assert connection.execute(
            "SELECT COUNT(*) FROM variant_prize_rules WHERE variant_id = ?",
            (legacy_variant_id,),
        ).fetchone() == (0,)


def test_new_variants_reproduce_all_closed_nonlegacy_points(tmp_path: Path) -> None:
    db_path = _copy_snapshot(tmp_path, "equivalence.db")
    _alembic(db_path, "upgrade", TARGET_REVISION)

    checked_rows = 0
    with sqlite3.connect(db_path) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT result.tournament_points,
                   result.knockout_points AS stored_knockout_points,
                   result.place, result.knockouts_count, result.big_knockouts_count,
                   tournament.tournament_fund,
                   variant.knockout_enabled, variant.knockout_points AS ko_value,
                   variant.big_knockout_enabled,
                   variant.big_knockout_points AS bko_value,
                   variant.common_prize_multiplier,
                   prize.coefficient, prize.multiplier
            FROM tournament_results AS result
            JOIN tournaments AS tournament ON tournament.id = result.tournament_id
            JOIN tournament_types AS old_type
              ON old_type.id = tournament.tournament_type_id
            JOIN tournament_variants AS variant ON variant.id = tournament.variant_id
            LEFT JOIN variant_prize_rules AS prize
              ON prize.variant_id = variant.id AND prize.place = result.place
            WHERE tournament.status = 'closed'
              AND old_type.code != 'legacy_unknown'
            ORDER BY result.id
            """
        ).fetchall()
        for row in rows:
            expected_tournament = Decimal("0")
            if row["place"] in {1, 2, 3, 4, 5}:
                expected_tournament = (
                    Decimal(row["tournament_fund"])
                    * Decimal(str(row["coefficient"]))
                    * Decimal(str(row["common_prize_multiplier"]))
                    * Decimal(str(row["multiplier"]))
                ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            expected_knockout = Decimal("0")
            if row["knockout_enabled"]:
                expected_knockout += Decimal(row["knockouts_count"]) * Decimal(str(row["ko_value"]))
            if row["big_knockout_enabled"]:
                expected_knockout += Decimal(row["big_knockouts_count"]) * Decimal(
                    str(row["bko_value"])
                )
            assert Decimal(str(row["tournament_points"])) == expected_tournament
            assert Decimal(str(row["stored_knockout_points"])) == expected_knockout
            checked_rows += 1

    assert checked_rows == 668


@pytest.mark.asyncio
async def test_runtime_rules_reproduce_migrated_snapshot_points(tmp_path: Path) -> None:
    db_path = _copy_snapshot(tmp_path, "runtime-equivalence.db")
    _alembic(db_path, "upgrade", RUNTIME_REVISION)
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    checked_rows = 0
    async with session_factory() as session:
        tournaments = list(
            (
                await session.execute(
                    select(Tournament)
                    .join(TournamentType, TournamentType.id == Tournament.tournament_type_id)
                    .where(
                        Tournament.status == TournamentStatus.CLOSED,
                        TournamentType.code != "legacy_unknown",
                    )
                    .order_by(Tournament.id)
                )
            ).scalars()
        )
        for tournament in tournaments:
            rules = await tournament_runtime_rules_resolver.load(
                session,
                tournament,
                require_recalculable=True,
            )
            results = list(
                (
                    await session.execute(
                        select(TournamentResult).where(
                            TournamentResult.tournament_id == tournament.id
                        )
                    )
                ).scalars()
            )
            for result in results:
                assert tournament.tournament_fund is not None
                assert result.tournament_points == calculate_tournament_points_from_rules(
                    Decimal(tournament.tournament_fund), result.place, rules
                )
                assert result.knockout_points == calculate_knockout_points_from_rules(
                    result.knockouts_count,
                    result.big_knockouts_count,
                    rules,
                )
                checked_rows += 1
    await engine.dispose()
    assert checked_rows == 668


def test_downgrade_removes_only_expand_schema(tmp_path: Path) -> None:
    db_path = _copy_snapshot(tmp_path, "downgrade.db")
    with sqlite3.connect(db_path) as connection:
        before = _old_data_snapshot(connection)

    _alembic(db_path, "upgrade", TARGET_REVISION)
    _alembic(db_path, "downgrade", PREVIOUS_REVISION)

    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            PREVIOUS_REVISION,
        )
        assert _old_data_snapshot(connection) == before
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "tournament_variants" not in tables
        assert "variant_id" not in {
            row[1] for row in connection.execute("PRAGMA table_info(tournaments)")
        }
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_conflicting_source_configuration_fails_before_expand_schema(tmp_path: Path) -> None:
    db_path = _copy_snapshot(tmp_path, "conflict.db")
    with sqlite3.connect(db_path) as connection:
        connection.execute(
            """
            UPDATE tournament_economy_configs
            SET entry_fee = 777
            WHERE tournament_type_id = (
                SELECT id FROM tournament_types WHERE code = 'classic'
            )
            """
        )
        connection.commit()

    failed = _alembic(db_path, "upgrade", TARGET_REVISION, check=False)

    assert failed.returncode != 0
    assert "Unexpected full configuration for tournament type 'classic'" in failed.stderr
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            PREVIOUS_REVISION,
        )
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert "constructor_tournament_types" not in tables
        assert "variant_id" not in {
            row[1] for row in connection.execute("PRAGMA table_info(tournaments)")
        }
        assert connection.execute(
            """
            SELECT entry_fee FROM tournament_economy_configs
            WHERE tournament_type_id = (
                SELECT id FROM tournament_types WHERE code = 'classic'
            )
            """
        ).fetchone() == (777,)
