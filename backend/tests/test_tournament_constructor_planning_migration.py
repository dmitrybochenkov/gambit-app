import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

PREVIOUS_REVISION = "1b2c3d4e5f6a"
TARGET_REVISION = "2c3d4e5f6a7b"
SNAPSHOT = Path(__file__).resolve().parents[2] / "gambit-production-snapshot.db"


def _alembic(db_path: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite+aiosqlite:///{db_path}"
    env["UV_CACHE_DIR"] = "/tmp/gambit-uv-cache"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        check=check,
        capture_output=True,
        text=True,
    )


def test_planning_binding_preserves_snapshot_and_template_ids(tmp_path: Path) -> None:
    db_path = tmp_path / "planning.db"
    shutil.copy2(SNAPSHOT, db_path)
    with sqlite3.connect(db_path) as connection:
        tournaments = connection.execute("SELECT * FROM tournaments ORDER BY id").fetchall()
        results = connection.execute("SELECT * FROM tournament_results ORDER BY id").fetchall()
        template_ids = connection.execute(
            "SELECT id FROM weekly_tournament_templates ORDER BY id"
        ).fetchall()
    _alembic(db_path, "upgrade", TARGET_REVISION)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM weekly_tournament_templates WHERE variant_id IS NULL"
        ).fetchone() == (0,)
        assert (
            connection.execute("SELECT id FROM weekly_tournament_templates ORDER BY id").fetchall()
            == template_ids
        )
        tournament_columns = [
            row[1]
            for row in connection.execute("PRAGMA table_info(tournaments)")
            if row[1] != "variant_id"
        ]
        tournament_query = f"SELECT {', '.join(tournament_columns)} FROM tournaments ORDER BY id"
        assert connection.execute(tournament_query).fetchall() == tournaments
        assert (
            connection.execute("SELECT * FROM tournament_results ORDER BY id").fetchall() == results
        )
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_planning_binding_fails_before_schema_change_for_unmapped_template(tmp_path: Path) -> None:
    db_path = tmp_path / "broken.db"
    shutil.copy2(SNAPSHOT, db_path)
    _alembic(db_path, "upgrade", PREVIOUS_REVISION)
    with sqlite3.connect(db_path) as connection:
        old_type_id = connection.execute(
            "SELECT tournament_type_id FROM weekly_tournament_templates LIMIT 1"
        ).fetchone()[0]
        connection.execute(
            "UPDATE tournament_variants SET legacy_tournament_type_id=NULL "
            "WHERE legacy_tournament_type_id=?",
            (old_type_id,),
        )
        connection.commit()
    failed = _alembic(db_path, "upgrade", TARGET_REVISION, check=False)
    assert failed.returncode != 0
    with sqlite3.connect(db_path) as connection:
        assert "variant_id" not in {
            row[1] for row in connection.execute("PRAGMA table_info(weekly_tournament_templates)")
        }


def test_planning_binding_downgrade_keeps_old_template_data(tmp_path: Path) -> None:
    db_path = tmp_path / "downgrade.db"
    shutil.copy2(SNAPSHOT, db_path)
    _alembic(db_path, "upgrade", TARGET_REVISION)
    with sqlite3.connect(db_path) as connection:
        before = connection.execute(
            "SELECT id,weekday,tournament_type_id,rotation_order,is_active "
            "FROM weekly_tournament_templates ORDER BY id"
        ).fetchall()
    _alembic(db_path, "downgrade", PREVIOUS_REVISION)
    with sqlite3.connect(db_path) as connection:
        assert (
            connection.execute(
                "SELECT id,weekday,tournament_type_id,rotation_order,is_active "
                "FROM weekly_tournament_templates ORDER BY id"
            ).fetchall()
            == before
        )
