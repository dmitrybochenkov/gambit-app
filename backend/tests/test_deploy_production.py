import os
import subprocess
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_SCRIPT = PROJECT_ROOT / "scripts" / "deploy-production.sh"
LOCAL_DEPLOY_WRAPPER = PROJECT_ROOT / "scripts" / "deploy.sh"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content)
    path.chmod(0o755)


@pytest.fixture
def deploy_checkout(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    root = tmp_path / "checkout"
    scripts = root / "scripts"
    backend = root / "backend"
    data = root / "data"
    bin_dir = tmp_path / "bin"
    home_dir = tmp_path / "home"
    home_bin_dir = home_dir / ".local" / "bin"
    scripts.mkdir(parents=True)
    backend.mkdir()
    data.mkdir()
    bin_dir.mkdir()
    home_bin_dir.mkdir(parents=True)
    (backend / "alembic.ini").write_text("[alembic]\n")
    (backend / "pyproject.toml").write_text("[project]\n")
    (data / "gambit.db").write_bytes(b"database")
    script = scripts / "deploy-production.sh"
    script.write_text(DEPLOY_SCRIPT.read_text())
    script.chmod(0o755)

    command_log = tmp_path / "commands.log"
    lock_path = tmp_path / "deploy.lock"
    common_header = '#!/usr/bin/env bash\nset -eu\nprintf \'%s\\n\' "$0 $*" >> "$COMMAND_LOG"\n'
    _write_executable(
        bin_dir / "git",
        common_header
        + """
case "$*" in
  *"rev-parse --show-toplevel"*) printf '%s\n' "$TEST_REPO_ROOT" ;;
  *"branch --show-current"*) printf 'main\n' ;;
  *"diff --cached --quiet"*) [[ "${FAIL_STAGED_DIRT:-0}" != 1 ]] ;;
  *"diff --quiet"*) [[ "${FAIL_TRACKED_DIRT:-0}" != 1 ]] ;;
  *"merge --ff-only"*) [[ "${FAIL_UPDATE:-0}" != 1 ]] ;;
  *"merge-base --is-ancestor"*) [[ "${FAIL_FAST_FORWARD:-0}" != 1 ]] ;;
  *"ls-tree -r --name-only"*) printf 'backend/alembic/versions/head.py\n' ;;
  *"show origin/main:backend/alembic/versions/head.py"*)
    printf 'revision: str = "e5f6a7b8c9d1"\n'
    printf 'down_revision: str | None = "d4e5f6a7b8c9"\n'
    ;;
  *"rev-parse HEAD"*) printf '0123456789abcdef0123456789abcdef01234567\n' ;;
esac
""",
    )
    _write_executable(
        bin_dir / "sqlite3",
        common_header
        + """
if [[ "$2" == .backup* ]]; then
  [[ "${FAIL_BACKUP:-0}" != 1 ]] || exit 1
  backup_path="${2:9:${#2}-10}"
  printf 'backup\n' > "$backup_path"
elif [[ "$2" == *"foreign_key_check"* ]]; then
  if [[ "$1" == *"/backups/"* ]]; then
    [[ "${FAIL_BACKUP_FOREIGN_KEYS:-0}" != 1 ]] || printf 'broken-row\n'
  else
    [[ "${FAIL_DATABASE_FOREIGN_KEYS:-0}" != 1 ]] || printf 'broken-row\n'
  fi
elif [[ "$2" == *"integrity_check"* ]]; then
  if [[ "$1" == *"/backups/"* ]]; then
    [[ "${FAIL_BACKUP_INTEGRITY:-0}" != 1 ]] && printf 'ok\n' || printf 'broken\n'
  else
    [[ "${FAIL_DATABASE_INTEGRITY:-0}" != 1 ]] && printf 'ok\n' || printf 'broken\n'
  fi
else
  exit 0
fi
""",
    )
    _write_executable(
        home_bin_dir / "uv",
        common_header
        + """
case "$*" in
  "run python -m app.cli.resolve_database_path")
    [[ "${FAIL_DB_RESOLUTION:-0}" != 1 ]] || exit 1
    printf '%s\n' "${RUNTIME_DB_PATH:-$TEST_REPO_ROOT/data/gambit.db}"
    ;;
  "run alembic heads") printf 'e5f6a7b8c9d1 (head)\n' ;;
  "run alembic upgrade head") [[ "${FAIL_MIGRATION:-0}" != 1 ]] ;;
  "run alembic current") printf 'e5f6a7b8c9d1 (head)\n' ;;
esac
""",
    )
    _write_executable(
        bin_dir / "sudo",
        common_header + 'exec "$@"\n',
    )
    _write_executable(
        bin_dir / "systemctl",
        common_header
        + """
case "$1" in
  show) printf '%s (ignore_errors=no)\n' "${SYSTEMD_ENV_FILE:-$TEST_REPO_ROOT/.env}" ;;
  stop)
    [[ "${SERVICE_ACTIVE_AFTER_STOP:-0}" == 1 ]] || printf 'inactive\n' > "$SERVICE_STATE"
    ;;
  start) printf 'active\n' > "$SERVICE_STATE" ;;
  is-active) [[ "$(cat "$SERVICE_STATE")" == active ]] || exit 3 ;;
esac
""",
    )
    _write_executable(bin_dir / "journalctl", common_header + "exit 0\n")
    _write_executable(bin_dir / "curl", common_header + "exit 0\n")
    _write_executable(
        bin_dir / "fuser",
        common_header + '[[ "${OTHER_WRITER:-0}" != 1 ]] || exit 0\nexit 1\n',
    )
    _write_executable(
        bin_dir / "sha256sum",
        common_header
        + (
            "printf 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
            '  %s\\n\' "$1"\n'
        ),
    )
    _write_executable(
        bin_dir / "flock",
        common_header + '[[ "${LOCK_HELD:-0}" != 1 ]]\n',
    )
    _write_executable(
        bin_dir / "rm",
        common_header
        + '[[ "${FAIL_RETENTION_DELETE:-0}" != 1 ]] || exit 1\n'
        + 'exec /bin/rm "$@"\n',
    )

    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(home_dir),
            "COMMAND_LOG": str(command_log),
            "TEST_REPO_ROOT": str(root),
            "GAMBIT_HEALTH_ATTEMPTS": "1",
            "GAMBIT_HEALTH_DELAY_SECONDS": "0",
            "GAMBIT_DEPLOY_LOCK_PATH": str(lock_path),
            "SERVICE_STATE": str(tmp_path / "service.state"),
        }
    )
    (tmp_path / "service.state").write_text("active\n")
    return script, command_log, env


def _run(script: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(script)],
        cwd=script.parent.parent,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_deploy_script_has_valid_bash_syntax() -> None:
    subprocess.run(["bash", "-n", str(DEPLOY_SCRIPT)], check=True)
    subprocess.run(["bash", "-n", str(LOCAL_DEPLOY_WRAPPER)], check=True)


def test_local_deploy_wrapper_calls_expected_remote_entrypoint(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    command_log = tmp_path / "ssh.log"
    _write_executable(
        bin_dir / "ssh",
        "#!/usr/bin/env bash\n"
        "set -eu\n"
        'printf \'%s\\n\' "$*" > "$SSH_COMMAND_LOG"\n'
        'exit "${SSH_EXIT_CODE:-0}"\n',
    )
    env = os.environ.copy()
    env.update(
        {
            "PATH": f"{bin_dir}:{env['PATH']}",
            "SSH_COMMAND_LOG": str(command_log),
        }
    )

    result = subprocess.run(
        ["bash", str(LOCAL_DEPLOY_WRAPPER)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert command_log.read_text().strip() == (
        '-t gambit-oz export PATH="$HOME/.local/bin:$PATH"; '
        "cd /opt/apps/gambit && scripts/deploy-production.sh"
    )


def test_local_deploy_wrapper_propagates_remote_failure(tmp_path: Path) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_executable(bin_dir / "ssh", "#!/usr/bin/env bash\nexit 23\n")
    env = os.environ.copy()
    env.update({"PATH": f"{bin_dir}:{env['PATH']}"})

    result = subprocess.run(
        ["bash", str(LOCAL_DEPLOY_WRAPPER)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 23


def test_local_deploy_wrapper_contains_no_deployment_implementation() -> None:
    source = LOCAL_DEPLOY_WRAPPER.read_text()

    for forbidden in ("git ", "uv ", "alembic", "sqlite3", "systemctl", "curl"):
        assert forbidden not in source
    assert source.count("ssh ") == 1
    assert "scripts/deploy-production.sh" in source


def test_fast_forward_failure_does_not_stop_service(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["FAIL_FAST_FORWARD"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    commands = command_log.read_text()
    assert "merge-base --is-ancestor HEAD origin/main" in commands
    assert "merge --ff-only origin/main" not in commands
    assert "systemctl stop" not in commands
    assert "sqlite3" not in commands


def test_deploy_resolves_uv_from_home_local_bin(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout

    result = _run(script, env)

    assert result.returncode == 0, result.stderr
    uv_path = Path(env["HOME"]) / ".local" / "bin" / "uv"
    assert any(line.startswith(str(uv_path)) for line in command_log.read_text().splitlines())


def test_missing_uv_fails_preflight_before_service_stop(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    (Path(env["HOME"]) / ".local" / "bin" / "uv").unlink()

    result = _run(script, env)

    assert result.returncode != 0
    assert "Required command is unavailable: uv" in result.stderr
    assert not command_log.exists() or "systemctl stop" not in command_log.read_text()


def test_database_path_mismatch_fails_before_service_stop(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    other_database = Path(env["TEST_REPO_ROOT"]) / "data" / "other.db"
    other_database.write_bytes(b"database")
    env["GAMBIT_DB_PATH"] = str(other_database)

    result = _run(script, env)

    assert result.returncode != 0
    assert "does not match the runtime/Alembic database" in result.stderr
    commands = command_log.read_text()
    assert "systemctl stop" not in commands
    assert ".backup" not in commands


def test_unsupported_runtime_database_configuration_fails_before_service_stop(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["FAIL_DB_RESOLUTION"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    commands = command_log.read_text()
    assert "systemctl stop" not in commands
    assert ".backup" not in commands


def test_relative_database_path_is_resolved_from_repository_root(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, _, env = deploy_checkout
    env["GAMBIT_DB_PATH"] = "data/gambit.db"

    result = _run(script, env)

    assert result.returncode == 0, result.stderr


def test_wrong_systemd_environment_file_fails_before_service_stop(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["SYSTEMD_ENV_FILE"] = "/etc/gambit.env"

    result = _run(script, env)

    assert result.returncode != 0
    assert "must load environment" in result.stderr
    assert "systemctl stop" not in command_log.read_text()


@pytest.mark.parametrize("dirty_flag", ["FAIL_TRACKED_DIRT", "FAIL_STAGED_DIRT"])
def test_tracked_or_staged_changes_block_before_update(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
    dirty_flag: str,
) -> None:
    script, command_log, env = deploy_checkout
    env[dirty_flag] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    commands = command_log.read_text()
    assert "merge --ff-only" not in commands
    assert "systemctl stop" not in commands


def test_untracked_runtime_file_does_not_block_deploy(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, _, env = deploy_checkout
    runtime_archive = Path(env["TEST_REPO_ROOT"]) / "data" / "gambit.db.before-import"
    runtime_archive.write_bytes(b"archive")

    result = _run(script, env)

    assert result.returncode == 0, result.stderr


def test_migration_failure_leaves_service_stopped_and_does_not_start_it(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["FAIL_MIGRATION"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    commands = command_log.read_text()
    assert "systemctl stop gambit.service" in commands
    assert "run alembic upgrade head" in commands
    assert "systemctl start" not in commands
    assert "remains stopped" in result.stderr
    assert "no automatic rollback or restore" in result.stderr


def test_backup_failure_blocks_update_and_migration(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["FAIL_BACKUP"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    commands = command_log.read_text()
    assert "systemctl stop gambit.service" in commands
    assert ".backup" in commands
    assert "merge --ff-only" not in commands
    assert "upgrade head" not in commands
    assert "systemctl start" not in commands


def test_database_integrity_failure_blocks_service_start(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["FAIL_DATABASE_INTEGRITY"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    commands = command_log.read_text()
    assert "upgrade head" in commands
    assert "systemctl start" not in commands


def test_other_database_writer_blocks_backup_and_update(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["OTHER_WRITER"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    commands = command_log.read_text()
    assert "systemctl stop gambit.service" in commands
    assert "/fuser " in commands
    assert ".backup" not in commands
    assert "merge --ff-only" not in commands


def test_parallel_deploy_is_rejected_before_service_stop(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout
    env["LOCK_HELD"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    assert "already running" in result.stderr
    assert not command_log.exists() or "systemctl stop" not in command_log.read_text()


def test_successful_deploy_runs_fail_safe_sequence(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, command_log, env = deploy_checkout

    result = _run(script, env)

    assert result.returncode == 0, result.stderr
    commands = command_log.read_text().splitlines()
    fetch_index = next(i for i, item in enumerate(commands) if " fetch origin main" in item)
    fast_forward_index = next(
        i for i, item in enumerate(commands) if "merge-base --is-ancestor" in item
    )
    backup_index = next(i for i, item in enumerate(commands) if ".backup" in item)
    stop_index = next(i for i, item in enumerate(commands) if "systemctl stop" in item)
    update_index = next(i for i, item in enumerate(commands) if "merge --ff-only" in item)
    sync_index = next(i for i, item in enumerate(commands) if item.endswith("/uv sync"))
    migrate_index = next(i for i, item in enumerate(commands) if "upgrade head" in item)
    start_index = next(i for i, item in enumerate(commands) if "systemctl start" in item)
    health_index = next(i for i, item in enumerate(commands) if "/curl " in item)
    assert fetch_index < fast_forward_index < stop_index < backup_index < update_index
    assert update_index < sync_index < migrate_index < start_index
    assert start_index < health_index
    assert any("foreign_key_check" in item for item in commands)
    assert any("integrity_check" in item for item in commands)
    assert "Alembic revision: e5f6a7b8c9d1" in result.stdout
    assert "Service state: active" in result.stdout
    assert "Health result: ok" in result.stdout
    assert "Database backup SHA-256:" in result.stdout
    assert "[backup-retention]" in result.stdout
    assert "Removed old backup copies: 0" in result.stdout


def test_successful_deploy_keeps_current_backup_and_removes_old_verified_backups(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, _, env = deploy_checkout
    backup_dir = Path(env["TEST_REPO_ROOT"]) / "data" / "backups"
    backup_dir.mkdir()
    old_backup = backup_dir / "gambit-before-deploy-20260101-120000-abcdef123456.db"
    old_checksum = Path(f"{old_backup}.sha256")
    old_backup.write_bytes(b"old backup")
    old_checksum.write_text("checksum\n")

    result = _run(script, env)

    assert result.returncode == 0, result.stderr
    current_backups = list(backup_dir.glob("gambit-before-deploy-*.db"))
    assert len(current_backups) == 1
    assert current_backups[0] != old_backup
    assert not old_backup.exists()
    assert not old_checksum.exists()
    assert "Removed old backup copies: 1; checksum files: 1" in result.stdout


def test_failed_deploy_preserves_previous_and_current_backups(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, _, env = deploy_checkout
    backup_dir = Path(env["TEST_REPO_ROOT"]) / "data" / "backups"
    backup_dir.mkdir()
    old_backup = backup_dir / "gambit-before-deploy-20260101-120000-abcdef123456.db"
    old_backup.write_bytes(b"old backup")
    env["FAIL_MIGRATION"] = "1"

    result = _run(script, env)

    assert result.returncode != 0
    assert old_backup.exists()
    assert len(list(backup_dir.glob("gambit-before-deploy-*.db"))) == 2
    assert "[backup-retention]" not in result.stdout


def test_retention_deletion_failure_warns_without_failing_deployment(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, _, env = deploy_checkout
    backup_dir = Path(env["TEST_REPO_ROOT"]) / "data" / "backups"
    backup_dir.mkdir()
    old_backup = backup_dir / "gambit-before-deploy-20260101-120000-abcdef123456.db"
    old_backup.write_bytes(b"old backup")
    env["FAIL_RETENTION_DELETE"] = "1"

    result = _run(script, env)

    assert result.returncode == 0
    assert old_backup.exists()
    assert "Cannot delete old backup" in result.stderr
    assert "WARNING: backup retention cleanup was incomplete" in result.stderr
    assert "Service state: active" in result.stdout


def test_retention_preserves_unrelated_and_unrecognized_files(
    deploy_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    script, _, env = deploy_checkout
    backup_dir = Path(env["TEST_REPO_ROOT"]) / "data" / "backups"
    backup_dir.mkdir()
    unrelated = backup_dir / "technodrome-export.db"
    malformed = backup_dir / "gambit-before-deploy-manual.db"
    wal = backup_dir / "gambit.db-wal"
    notes = backup_dir / "gambit-before-deploy-20260101-120000-abcdef123456.db.notes"
    for path in (unrelated, malformed, wal, notes):
        path.write_bytes(b"preserve")

    result = _run(script, env)

    assert result.returncode == 0, result.stderr
    assert all(path.exists() for path in (unrelated, malformed, wal, notes))


def test_script_contains_no_automatic_rollback_or_restore() -> None:
    source = DEPLOY_SCRIPT.read_text()

    assert "alembic downgrade" not in source
    assert "git reset" not in source
    assert 'cp "$backup_path"' not in source
