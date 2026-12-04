import sqlite3
from pathlib import Path

from migration_test_database import database_at_revision, run_alembic

PREVIOUS_REVISION = "2c3d4e5f6a7b"
TARGET_REVISION = "3d4e5f6a7b8c"


def _copy_at_previous_revision(tmp_path: Path, name: str) -> Path:
    return database_at_revision(tmp_path, name, PREVIOUS_REVISION, populated=True)


def _historical_snapshot(connection: sqlite3.Connection) -> dict[str, list[tuple]]:
    return {
        table: connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
        for table in ("tournaments", "tournament_results", "player_rewards")
    }


def test_reward_rule_backfill_preserves_history_and_recomputes_fingerprints(
    tmp_path: Path,
) -> None:
    db_path = _copy_at_previous_revision(tmp_path, "reward-rules.db")
    with sqlite3.connect(db_path) as connection:
        before = _historical_snapshot(connection)
        old_fingerprints = dict(
            connection.execute("SELECT id, fingerprint FROM tournament_variants")
        )

    run_alembic(db_path, "upgrade", TARGET_REVISION)

    with sqlite3.connect(db_path) as connection:
        assert _historical_snapshot(connection) == before
        assert connection.execute("SELECT COUNT(*) FROM variant_reward_rules").fetchone() == (66,)
        assert connection.execute(
            """
            SELECT COUNT(*)
            FROM tournament_variants AS variant
            WHERE variant.is_legacy_unknown = 0
              AND (
                SELECT COUNT(*) FROM variant_reward_rules AS reward
                WHERE reward.variant_id = variant.id
              ) != 3
            """
        ).fetchone() == (0,)
        assert connection.execute(
            """
            SELECT COUNT(*)
            FROM variant_reward_rules AS reward
            JOIN tournament_variants AS variant ON variant.id = reward.variant_id
            WHERE variant.is_legacy_unknown = 1
            """
        ).fetchone() == (0,)
        assert connection.execute(
            """
            SELECT place, chips_amount, validity_days, COUNT(*)
            FROM variant_reward_rules
            GROUP BY place, chips_amount, validity_days
            ORDER BY place
            """
        ).fetchall() == [
            (1, 40_000, 7, 22),
            (2, 30_000, 7, 22),
            (3, 20_000, 7, 22),
        ]
        new_fingerprints = dict(
            connection.execute("SELECT id, fingerprint FROM tournament_variants")
        )
        nonlegacy_ids = {
            row[0]
            for row in connection.execute(
                "SELECT id FROM tournament_variants WHERE is_legacy_unknown = 0"
            )
        }
        assert all(new_fingerprints[item] != old_fingerprints[item] for item in nonlegacy_ids)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_reward_rule_migration_downgrade_restores_previous_fingerprints(
    tmp_path: Path,
) -> None:
    db_path = _copy_at_previous_revision(tmp_path, "reward-rules-downgrade.db")
    with sqlite3.connect(db_path) as connection:
        before = dict(connection.execute("SELECT id, fingerprint FROM tournament_variants"))

    run_alembic(db_path, "upgrade", TARGET_REVISION)
    run_alembic(db_path, "downgrade", PREVIOUS_REVISION)

    with sqlite3.connect(db_path) as connection:
        assert dict(connection.execute("SELECT id, fingerprint FROM tournament_variants")) == before
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = 'variant_reward_rules'"
            ).fetchone()
            is None
        )


def test_reward_rule_migration_downgrade_fails_closed_for_custom_rules(
    tmp_path: Path,
) -> None:
    db_path = _copy_at_previous_revision(tmp_path, "reward-rules-custom.db")
    run_alembic(db_path, "upgrade", TARGET_REVISION)
    with sqlite3.connect(db_path) as connection:
        variant_id = connection.execute(
            "SELECT id FROM tournament_variants WHERE is_legacy_unknown = 0 ORDER BY id LIMIT 1"
        ).fetchone()[0]
        connection.execute(
            "UPDATE variant_reward_rules SET validity_days = 14 WHERE variant_id = ? AND place = 1",
            (variant_id,),
        )
        connection.commit()

    result = run_alembic(db_path, "downgrade", PREVIOUS_REVISION, check=False)

    assert result.returncode != 0
    assert "not representable" in (result.stdout + result.stderr)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            TARGET_REVISION,
        )
        assert connection.execute(
            "SELECT validity_days FROM variant_reward_rules WHERE variant_id = ? AND place = 1",
            (variant_id,),
        ).fetchone() == (14,)


def test_reward_rule_migration_fails_closed_when_top_three_prize_place_is_missing(
    tmp_path: Path,
) -> None:
    db_path = _copy_at_previous_revision(tmp_path, "reward-rules-invalid.db")
    with sqlite3.connect(db_path) as connection:
        variant_id = connection.execute(
            "SELECT id FROM tournament_variants WHERE is_legacy_unknown = 0 ORDER BY id LIMIT 1"
        ).fetchone()[0]
        connection.execute(
            "DELETE FROM variant_prize_rules WHERE variant_id = ? AND place = 3",
            (variant_id,),
        )
        connection.commit()

    result = run_alembic(db_path, "upgrade", TARGET_REVISION, check=False)

    assert result.returncode != 0
    assert "missing prize places [3]" in (result.stdout + result.stderr)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (
            PREVIOUS_REVISION,
        )
        assert (
            connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'table' AND name = 'variant_reward_rules'"
            ).fetchone()
            is None
        )
