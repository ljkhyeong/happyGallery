#!/usr/bin/env bash
set -Eeuo pipefail
. "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)/common.sh"

[[ $# -eq 2 || $# -eq 4 ]] || die "사용법: $0 <cd-backup.env> <CD 백업 검증 디렉터리> [현재 release 경로 recent|최소 UTC epoch]"
cd_backup_env=$1
cd_backup_root=$2
require_private_file "$cd_backup_env"
validate_env_file "$cd_backup_env"
RCLONE_BIN=$(require_env_value RCLONE_BIN "$cd_backup_env")
RCLONE_CONFIG=$(require_env_value RCLONE_CONFIG "$cd_backup_env")
RCLONE_BACKUP_REMOTE=$(require_env_value RCLONE_BACKUP_REMOTE "$cd_backup_env")
export RCLONE_BIN RCLONE_CONFIG RCLONE_BACKUP_REMOTE
bash "$SCRIPT_DIR/rclone-backup.sh" check >&2
umask 077
mkdir -p "$cd_backup_root"
cd_backup_listing=$(mktemp)
trap 'rm -f "$cd_backup_listing"' EXIT
"$RCLONE_BIN" --config "$RCLONE_CONFIG" --contimeout 10s --timeout 2m --retries 2 \
    lsf "$RCLONE_BACKUP_REMOTE" --max-depth 1 --files-only > "$cd_backup_listing"
cd_backup_name=$(python3 "$SCRIPT_DIR/ops_commands.py" backup-latest "$cd_backup_listing")
cd_backup_stamp=${cd_backup_name#happygallery-}
cd_backup_stamp=${cd_backup_stamp%.recovery.env}
cd_backup_destination="$cd_backup_root/$cd_backup_stamp"
check_window() {
    local earliest=$1
    if [[ $earliest == recent ]]; then
        earliest=$(( $(date -u +%s) - 1800 ))
    fi
    python3 "$SCRIPT_DIR/ops_commands.py" backup-window "$cd_backup_stamp" "$earliest"
}
if [[ $# -eq 4 ]]; then
    check_window "$4"
fi
if [[ ! -d $cd_backup_destination ]]; then
    bash "$SCRIPT_DIR/rclone-backup.sh" download "$cd_backup_name" "$cd_backup_destination" >&2
    printf '%s\n' "$RCLONE_BACKUP_REMOTE" > "$cd_backup_destination/.verified-remote"
fi
if [[ $# -eq 4 || -f $cd_backup_destination/.verified-remote ]]; then
    [[ $(cat "$cd_backup_destination/.verified-remote") == "$RCLONE_BACKUP_REMOTE" ]] \
        || die "검증 캐시의 원격 백업 경로가 다릅니다."
fi
verify_recovery_bundle_files "$cd_backup_destination/$cd_backup_name" >&2
[[ $(require_env_value BACKUP_CREATED_AT "$cd_backup_destination/$cd_backup_name") == "$cd_backup_stamp" ]] \
    || die "백업의 생성 시각과 파일명이 다릅니다."

if [[ $# -eq 4 ]]; then
    metadata="$cd_backup_destination/$cd_backup_name"
    for key in IMAGE_TAG APP_IMAGE_DIGEST FRONTEND_IMAGE_DIGEST; do
        expected=$(require_env_value "$key" "$3/metadata.env")
        actual=$(require_env_value "$key" "$metadata")
        [[ "$actual" == "$expected" ]] || die "백업이 현재 release와 다릅니다: $key"
    done
    schema=$(mysql_database_query --execute="SELECT version FROM flyway_schema_history WHERE success = 1 ORDER BY installed_rank DESC LIMIT 1")
    [[ -n $schema && "$schema" == "$(require_env_value FLYWAY_SCHEMA_VERSION "$metadata")" ]] || die "백업과 현재 DB 스키마가 다릅니다."
    key_id=$(require_env_value FIELD_ENCRYPTION_KEY_ID "$metadata")
    rotation=$(require_env_value KEY_ROTATION_PHASE "$metadata")
    verify_runtime_keyring "$metadata" "$key_id" "$rotation"
    check_window "$4"
fi

# 이 스크립트가 만든 검증 캐시만 두 세대 보관한다. 원격 백업과 운영 PVC는 건드리지 않는다.
python3 "$SCRIPT_DIR/ops_commands.py" backup-prune-cache "$cd_backup_root" "$cd_backup_stamp"
printf '%s\n' "$cd_backup_destination/$cd_backup_name"
