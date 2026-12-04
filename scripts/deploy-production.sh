#!/usr/bin/env bash

set -Eeuo pipefail

export PATH="$HOME/.local/bin:$PATH"

readonly SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
readonly REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
readonly BACKEND_DIR="$REPO_ROOT/backend"
readonly SERVICE_NAME="${GAMBIT_SERVICE_NAME:-gambit.service}"
configured_db_path="${GAMBIT_DB_PATH:-$REPO_ROOT/data/gambit.db}"
if [[ "$configured_db_path" != /* ]]; then
    configured_db_path="$REPO_ROOT/$configured_db_path"
fi
readonly DB_PATH="$configured_db_path"
readonly BACKUP_DIR="${GAMBIT_BACKUP_DIR:-$REPO_ROOT/data/backups}"
readonly HEALTH_URL="${GAMBIT_HEALTH_URL:-http://127.0.0.1:8100/health}"
readonly REMOTE_NAME="${GAMBIT_DEPLOY_REMOTE:-origin}"
readonly DEPLOY_BRANCH="${GAMBIT_DEPLOY_BRANCH:-main}"
readonly HEALTH_ATTEMPTS="${GAMBIT_HEALTH_ATTEMPTS:-12}"
readonly HEALTH_DELAY_SECONDS="${GAMBIT_HEALTH_DELAY_SECONDS:-2}"
readonly LOCK_PATH="${GAMBIT_DEPLOY_LOCK_PATH:-/tmp/gambit-deploy.lock}"

stage="preflight"
service_stopped=false
service_start_attempted=false
backup_path=""
backup_sha256=""
source_commit=""
source_revision=""
expected_head=""

log_stage() {
    printf '\n[%s]\n' "$1"
}

diagnose_service() {
    sudo systemctl status "$SERVICE_NAME" --no-pager || true
    sudo journalctl -u "$SERVICE_NAME" -n 50 --no-pager -o cat || true
}

on_error() {
    local exit_code=$?
    trap - ERR
    printf '\nDeployment failed during [%s].\n' "$stage" >&2
    if [[ -n "$backup_path" ]]; then
        printf 'Database backup: %s\n' "$backup_path" >&2
    fi
    if [[ "$service_stopped" == true && "$service_start_attempted" == false ]]; then
        printf '%s remains stopped; no automatic rollback or restore was attempted.\n' \
            "$SERVICE_NAME" >&2
    fi
    if [[ "$service_start_attempted" == true ]]; then
        diagnose_service
    fi
    exit "$exit_code"
}

trap on_error ERR

require_command() {
    command -v "$1" >/dev/null 2>&1 || {
        printf 'Required command is unavailable: %s\n' "$1" >&2
        return 1
    }
}

cleanup_old_deployment_backups() {
    local candidate candidate_name candidate_size sidecar
    local cleanup_failed=false
    local removed_backups=0
    local removed_sidecars=0
    local freed_bytes=0

    printf 'Keeping current backup: %s\n' "$backup_path"
    for candidate in "$BACKUP_DIR"/gambit-before-deploy-*.db; do
        [[ -f "$candidate" ]] || continue
        [[ "$candidate" != "$backup_path" ]] || continue
        candidate_name="${candidate##*/}"
        if [[ ! "$candidate_name" =~ ^gambit-before-deploy-[0-9]{8}-[0-9]{6}-[0-9a-f]{12}\.db$ ]]; then
            continue
        fi
        if ! candidate_size="$(wc -c < "$candidate")"; then
            printf 'Cannot determine backup size; preserving: %s\n' "$candidate" >&2
            cleanup_failed=true
            continue
        fi
        candidate_size="${candidate_size//[[:space:]]/}"
        printf 'Deleting old backup: %s (%s bytes)\n' "$candidate" "$candidate_size"
        if ! rm -- "$candidate"; then
            printf 'Cannot delete old backup: %s\n' "$candidate" >&2
            cleanup_failed=true
            continue
        fi
        removed_backups=$((removed_backups + 1))
        freed_bytes=$((freed_bytes + candidate_size))

        sidecar="$candidate.sha256"
        if [[ -f "$sidecar" ]]; then
            if ! candidate_size="$(wc -c < "$sidecar")"; then
                printf 'Cannot determine sidecar size; preserving: %s\n' "$sidecar" >&2
                cleanup_failed=true
                continue
            fi
            candidate_size="${candidate_size//[[:space:]]/}"
            printf 'Deleting backup checksum: %s (%s bytes)\n' "$sidecar" "$candidate_size"
            if ! rm -- "$sidecar"; then
                printf 'Cannot delete backup checksum: %s\n' "$sidecar" >&2
                cleanup_failed=true
                continue
            fi
            removed_sidecars=$((removed_sidecars + 1))
            freed_bytes=$((freed_bytes + candidate_size))
        fi
    done

    printf 'Removed old backup copies: %s; checksum files: %s; freed: %s bytes.\n' \
        "$removed_backups" "$removed_sidecars" "$freed_bytes"
    [[ "$cleanup_failed" == false ]]
}

remote_alembic_head() {
    local target_ref="$1"
    local file content revision parent candidate
    local -a revisions=()
    local -a parents=()
    local -a heads=()

    while IFS= read -r file; do
        [[ -n "$file" ]] || continue
        content="$(git -C "$REPO_ROOT" show "$target_ref:$file")"
        revision="$(
            printf '%s\n' "$content" \
                | sed -nE 's/^revision[^=]*=[[:space:]]*"([^"]+)".*/\1/p' \
                | head -n 1
        )"
        parent="$(
            printf '%s\n' "$content" \
                | sed -nE 's/^down_revision[^=]*=[[:space:]]*"([^"]+)".*/\1/p' \
                | head -n 1
        )"
        if [[ -z "$revision" ]]; then
            printf 'Cannot read Alembic revision from %s at %s.\n' "$file" "$target_ref" >&2
            return 1
        fi
        revisions+=("$revision")
        [[ -z "$parent" ]] || parents+=("$parent")
    done < <(
        git -C "$REPO_ROOT" ls-tree -r --name-only "$target_ref" -- \
            backend/alembic/versions
    )

    if ((${#revisions[@]} == 0)); then
        printf 'No Alembic revisions found at %s.\n' "$target_ref" >&2
        return 1
    fi
    for candidate in "${revisions[@]}"; do
        local referenced=false
        for parent in "${parents[@]}"; do
            if [[ "$candidate" == "$parent" ]]; then
                referenced=true
                break
            fi
        done
        [[ "$referenced" == true ]] || heads+=("$candidate")
    done
    if ((${#heads[@]} != 1)); then
        printf 'Expected exactly one Alembic head at %s, found %s.\n' \
            "$target_ref" "${#heads[@]}" >&2
        return 1
    fi
    printf '%s\n' "${heads[0]}"
}

log_stage "$stage"
for command_name in git uv sqlite3 curl sudo systemctl journalctl sha256sum flock fuser sed awk head wc rm realpath; do
    require_command "$command_name"
done

exec 9>"$LOCK_PATH"
if ! flock -n 9; then
    printf 'Another Gambit deployment is already running (lock: %s).\n' "$LOCK_PATH" >&2
    false
fi

actual_root="$(git -C "$REPO_ROOT" rev-parse --show-toplevel)"
if [[ "$actual_root" != "$REPO_ROOT" ]]; then
    printf 'Script is not inside the expected repository root: %s\n' "$REPO_ROOT" >&2
    false
fi
if [[ ! -f "$BACKEND_DIR/alembic.ini" || ! -f "$BACKEND_DIR/pyproject.toml" ]]; then
    printf 'Backend deployment files are missing under %s\n' "$BACKEND_DIR" >&2
    false
fi
if [[ ! -f "$DB_PATH" ]]; then
    printf 'Production database does not exist: %s\n' "$DB_PATH" >&2
    false
fi

runtime_db_path="$(cd "$BACKEND_DIR" && uv run python -m app.cli.resolve_database_path)"
if [[ "$runtime_db_path" != /* ]]; then
    printf 'Runtime database resolver did not return an absolute path.\n' >&2
    false
fi
deployment_db_path="$(realpath "$DB_PATH")"
runtime_db_path="$(realpath "$runtime_db_path")"
if [[ "$deployment_db_path" != "$runtime_db_path" ]]; then
    printf 'Deployment database does not match the runtime/Alembic database.\n' >&2
    printf 'Deployment database: %s\nRuntime database: %s\n' \
        "$deployment_db_path" "$runtime_db_path" >&2
    false
fi
service_environment_files="$(sudo systemctl show "$SERVICE_NAME" --property=EnvironmentFiles --value)"
if [[ "$service_environment_files" != *"$REPO_ROOT/.env"* ]]; then
    printf '%s must load environment from %s/.env.\n' \
        "$SERVICE_NAME" "$REPO_ROOT" >&2
    false
fi

git -C "$REPO_ROOT" diff --quiet
git -C "$REPO_ROOT" diff --cached --quiet
current_branch="$(git -C "$REPO_ROOT" branch --show-current)"
if [[ "$current_branch" != "$DEPLOY_BRANCH" ]]; then
    printf 'Expected branch %s, found %s.\n' "$DEPLOY_BRANCH" "$current_branch" >&2
    false
fi
source_commit="$(git -C "$REPO_ROOT" rev-parse HEAD)"
source_revision_output="$(cd "$BACKEND_DIR" && uv run alembic current)"
source_revision="${source_revision_output%% *}"
if [[ -z "$source_revision" || "$source_revision_output" == *$'\n'* ]]; then
    printf 'Cannot determine one current Alembic revision: %s\n' "$source_revision_output" >&2
    false
fi

stage="fetch"
log_stage "$stage"
git -C "$REPO_ROOT" fetch "$REMOTE_NAME" "$DEPLOY_BRANCH"
target_ref="$REMOTE_NAME/$DEPLOY_BRANCH"
if ! git -C "$REPO_ROOT" merge-base --is-ancestor HEAD "$target_ref"; then
    printf 'Production checkout cannot fast-forward to %s.\n' "$target_ref" >&2
    false
fi
expected_head="$(remote_alembic_head "$target_ref")"

stage="stop"
log_stage "$stage"
sudo systemctl stop "$SERVICE_NAME"
service_stopped=true
if sudo systemctl is-active --quiet "$SERVICE_NAME"; then
    printf '%s is still active after stop.\n' "$SERVICE_NAME" >&2
    false
fi
if sudo fuser "$DB_PATH" >/dev/null 2>&1; then
    printf 'Another process still has the production database open: %s\n' "$DB_PATH" >&2
    false
fi

stage="backup"
log_stage "$stage"
mkdir -p "$BACKUP_DIR"
timestamp="$(date -u +%Y%m%d-%H%M%S)"
backup_path="$BACKUP_DIR/gambit-before-deploy-${timestamp}-${source_commit:0:12}.db"
if [[ -e "$backup_path" ]]; then
    printf 'Refusing to overwrite existing backup: %s\n' "$backup_path" >&2
    false
fi
sqlite3 "$DB_PATH" ".backup \"$backup_path\""
if [[ ! -s "$backup_path" ]]; then
    printf 'SQLite backup is missing or empty: %s\n' "$backup_path" >&2
    false
fi
backup_integrity="$(sqlite3 "$backup_path" "PRAGMA integrity_check;")"
if [[ "$backup_integrity" != "ok" ]]; then
    printf 'SQLite backup integrity check failed: %s\n' "$backup_integrity" >&2
    false
fi
backup_foreign_keys="$(sqlite3 "$backup_path" "PRAGMA foreign_key_check;")"
if [[ -n "$backup_foreign_keys" ]]; then
    printf 'SQLite backup foreign-key check failed:\n%s\n' "$backup_foreign_keys" >&2
    false
fi
backup_sha256="$(sha256sum "$backup_path" | awk '{print $1}')"
if [[ ! "$backup_sha256" =~ ^[0-9a-f]{64}$ ]]; then
    printf 'Cannot calculate SQLite backup SHA-256: %s\n' "$backup_sha256" >&2
    false
fi

stage="update"
log_stage "$stage"
git -C "$REPO_ROOT" merge --ff-only "$target_ref"
deployed_commit="$(git -C "$REPO_ROOT" rev-parse HEAD)"

stage="dependencies"
log_stage "$stage"
(cd "$BACKEND_DIR" && uv sync)

stage="migrate"
log_stage "$stage"
checked_out_head_output="$(cd "$BACKEND_DIR" && uv run alembic heads)"
checked_out_head="${checked_out_head_output%% *}"
if [[ "$checked_out_head" != "$expected_head" || "$checked_out_head_output" == *$'\n'* ]]; then
    printf 'Checked-out Alembic head mismatch: current=%s expected=%s\n' \
        "$checked_out_head_output" "$expected_head" >&2
    false
fi
(cd "$BACKEND_DIR" && uv run alembic upgrade head)
current_revision_output="$(cd "$BACKEND_DIR" && uv run alembic current)"
current_revision="${current_revision_output%% *}"
if [[ "$current_revision" != "$expected_head" ]]; then
    printf 'Alembic revision mismatch: current=%s expected=%s\n' \
        "$current_revision" "$expected_head" >&2
    false
fi

stage="database-check"
log_stage "$stage"
database_foreign_keys="$(sqlite3 "$DB_PATH" "PRAGMA foreign_key_check;")"
if [[ -n "$database_foreign_keys" ]]; then
    printf 'Production database foreign-key check failed:\n%s\n' "$database_foreign_keys" >&2
    false
fi
database_integrity="$(sqlite3 "$DB_PATH" "PRAGMA integrity_check;")"
if [[ "$database_integrity" != "ok" ]]; then
    printf 'Production database integrity check failed: %s\n' "$database_integrity" >&2
    false
fi

stage="start"
log_stage "$stage"
service_start_attempted=true
sudo systemctl start "$SERVICE_NAME"
sudo systemctl is-active --quiet "$SERVICE_NAME"
service_stopped=false

stage="health"
log_stage "$stage"
health_ok=false
for ((attempt = 1; attempt <= HEALTH_ATTEMPTS; attempt++)); do
    if curl --fail --silent --show-error --max-time 5 "$HEALTH_URL" >/dev/null; then
        health_ok=true
        break
    fi
    if ((attempt < HEALTH_ATTEMPTS)); then
        sleep "$HEALTH_DELAY_SECONDS"
    fi
done
if [[ "$health_ok" != true ]]; then
    printf 'Health check failed after %s attempts: %s\n' \
        "$HEALTH_ATTEMPTS" "$HEALTH_URL" >&2
    false
fi

post_start_revision_output="$(cd "$BACKEND_DIR" && uv run alembic current)"
post_start_revision="${post_start_revision_output%% *}"
if [[ "$post_start_revision" != "$expected_head" ]]; then
    printf 'Post-start Alembic revision mismatch: current=%s expected=%s\n' \
        "$post_start_revision" "$expected_head" >&2
    false
fi

stage="backup-retention"
log_stage "$stage"
if ! cleanup_old_deployment_backups; then
    printf 'WARNING: backup retention cleanup was incomplete; the deployment remains successful.\n' >&2
fi

stage="done"
log_stage "$stage"
printf 'Deployed git commit: %s\n' "$deployed_commit"
printf 'Alembic revision: %s\n' "$post_start_revision"
printf 'Service state: active\n'
printf 'Health result: ok (%s)\n' "$HEALTH_URL"
printf 'Database backup: %s\n' "$backup_path"
printf 'Database backup SHA-256: %s\n' "$backup_sha256"
printf 'Previous git commit: %s\n' "$source_commit"
printf 'Previous Alembic revision: %s\n' "$source_revision"
