import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

PREVIOUS_REVISION = "3d4e5f6a7b8c"
TARGET_REVISION = "4e5f6a7b8c9d"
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


def test_variant_only_expand_preserves_snapshot_rows_and_ids(tmp_path: Path) -> None:
    db_path = tmp_path / "stage5a-snapshot.db"
    shutil.copy2(SNAPSHOT, db_path)
    _alembic(db_path, "upgrade", PREVIOUS_REVISION)
    with sqlite3.connect(db_path) as connection:
        before = {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
            for table in (
                "tournaments",
                "tournament_results",
                "tournament_registrations",
                "player_rewards",
                "hall_of_fame_achievements",
                "weekly_tournament_templates",
            )
        }

    _alembic(db_path, "upgrade", TARGET_REVISION)

    with sqlite3.connect(db_path) as connection:
        for table, rows in before.items():
            assert connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() == rows
        tournament_columns = {
            row[1]: row for row in connection.execute("PRAGMA table_info(tournaments)")
        }
        template_columns = {
            row[1]: row
            for row in connection.execute("PRAGMA table_info(weekly_tournament_templates)")
        }
        assert tournament_columns["tournament_type_id"][3] == 0
        assert template_columns["tournament_type_id"][3] == 0
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_variant_only_rows_make_downgrade_fail_closed_without_data_loss(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "stage5a-downgrade.db"
    shutil.copy2(SNAPSHOT, db_path)
    _alembic(db_path, "upgrade", TARGET_REVISION)
    with sqlite3.connect(db_path) as connection:
        season_id, scoring_config_id = connection.execute(
            "SELECT id, scoring_config_id FROM seasons ORDER BY id DESC LIMIT 1"
        ).fetchone()
        variant_id = connection.execute(
            "SELECT id FROM tournament_variants "
            "WHERE is_archived=0 AND is_legacy_unknown=0 ORDER BY id LIMIT 1"
        ).fetchone()[0]
        connection.execute(
            "INSERT INTO tournaments "
            "(season_id,tournament_type_id,scoring_config_id,variant_id,date,status,"
            "registration_open,created_at,updated_at) "
            "VALUES (?,NULL,?,?,?,'active',0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",
            (season_id, scoring_config_id, variant_id, "2099-01-01"),
        )
        tournament_id = connection.execute("SELECT last_insert_rowid()").fetchone()[0]
        connection.execute(
            "INSERT INTO weekly_tournament_templates "
            "(weekday,tournament_type_id,variant_id,rotation_order,is_active,"
            "created_at,updated_at) "
            "VALUES (0,NULL,?,99,1,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)",
            (variant_id,),
        )
        template_id = connection.execute("SELECT last_insert_rowid()").fetchone()[0]
        connection.commit()

    failed = _alembic(db_path, "downgrade", PREVIOUS_REVISION, check=False)

    assert failed.returncode != 0
    assert "Cannot downgrade variant-only planning rows" in (failed.stdout + failed.stderr)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute(
            "SELECT tournament_type_id,variant_id FROM tournaments WHERE id=?",
            (tournament_id,),
        ).fetchone() == (None, variant_id)
        assert connection.execute(
            "SELECT tournament_type_id,variant_id FROM weekly_tournament_templates WHERE id=?",
            (template_id,),
        ).fetchone() == (None, variant_id)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
