#!/usr/bin/env sh

set -eu
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/common.sh"

require_command python3
require_command grep

"$SCRIPT_DIR/sync-prometheus-alerts.sh" --check
"$SCRIPT_DIR/sync-grafana-dashboards.sh" --check

tmp_dir=$(mktemp -d "${TMPDIR:-/tmp}/happygallery-k3s-validate.XXXXXX")
trap 'rm -rf "$tmp_dir"' EXIT HUP INT TERM
rendered="$tmp_dir/rendered.yaml"

PUBLIC_HOST=happy-gallery.com \
ACME_EMAIL=ops@example.com \
APP_IMAGE=localhost/happygallery-app:0123456789abcdef0123456789abcdef01234567 \
FRONTEND_IMAGE=localhost/happygallery-frontend:0123456789abcdef0123456789abcdef01234567 \
APP_IMAGE_DIGEST=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
FRONTEND_IMAGE_DIGEST=sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb \
IMAGE_TAG=0123456789abcdef0123456789abcdef01234567 \
    "$SCRIPT_DIR/render-manifests.sh" "$rendered"

if [ -n "${CI_MANIFEST_DIR:-}" ]; then
    # GitOps 전용 PreSync·PostSync·SyncFail Job까지 동일한 렌더러로 검사한다.
    GITHUB_SHA=0123456789abcdef0123456789abcdef01234567 \
    ACME_EMAIL=ops@example.com \
    APP_REGISTRY_DIGEST=sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
    FRONTEND_REGISTRY_DIGEST=sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb \
        python3 "$SCRIPT_DIR/gitops_release.py" "$CI_MANIFEST_DIR"
fi

runtime_references="$tmp_dir/runtime-image-references.tsv"
runtime_metadata="$tmp_dir/runtime-images.env"
runtime_inventory="$tmp_dir/runtime-image-inventory.tsv"
python3 "$SCRIPT_DIR/runtime_images_from_manifest.py" \
    --references "$rendered" > "$runtime_references"
[ -s "$runtime_references" ] || die "release manifest에서 runtime image 참조를 추출하지 못했습니다."

tab=$(printf '\t')
while IFS="$tab" read -r runtime_key runtime_image unexpected; do
    [ -n "$runtime_key" ] && [ -n "$runtime_image" ] && [ -z "$unexpected" ] \
        || die "runtime image 참조 inventory 형식이 올바르지 않습니다."
    printf '%s' "$runtime_key" | grep -Eq '^[A-Z][A-Z0-9_]*$' \
        || die "runtime image key 형식이 올바르지 않습니다: $runtime_key"
    printf '%s_IMAGE=%s\n%s_IMAGE_DIGEST=sha256:%064d\n' \
        "$runtime_key" "$runtime_image" "$runtime_key" 0
done < "$runtime_references" > "$runtime_metadata"
validate_env_file "$runtime_metadata"
python3 "$SCRIPT_DIR/runtime_images_from_manifest.py" \
    --inventory "$rendered" "$runtime_metadata" > "$runtime_inventory"

python3 "$SCRIPT_DIR/validate_manifests.py" runtime "$rendered" "$runtime_references" "$runtime_inventory"

invalid_runtime_metadata="$tmp_dir/invalid-runtime-images.env"
cp "$runtime_metadata" "$invalid_runtime_metadata"
printf 'UNKNOWN_IMAGE=example.invalid/unknown:1\n' >> "$invalid_runtime_metadata"
if python3 "$SCRIPT_DIR/runtime_images_from_manifest.py" \
    --inventory "$rendered" "$invalid_runtime_metadata" >/dev/null 2>&1; then
    die "runtime image parser가 알 수 없는 metadata key를 허용합니다."
fi

python3 "$SCRIPT_DIR/validate_manifests.py" rendered "$rendered" \
    "$REPO_ROOT/monitoring/alerts.yml" \
    "$REPO_ROOT/monitoring/dashboards/system.json" \
    "$REPO_ROOT/monitoring/dashboards/funnel.json"

for script in "$SCRIPT_DIR"/*.sh; do
    case "$(head -n 1 "$script")" in
        *bash) bash -n "$script" ;;
        *) sh -n "$script" ;;
    esac
done

rotation_job="$tmp_dir/data-key-rotation-job.yaml"
awk '
  /^apiVersion: batch\/v1$/ { capture = 1 }
  capture && /^EOF$/ { exit }
  capture {
    gsub(/\$NAMESPACE/, "happygallery")
    gsub(/\$app_image/, "localhost/happygallery-app:test@sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")
    print
  }
' "$SCRIPT_DIR/rotate-data-keys.sh" > "$rotation_job"
python3 "$SCRIPT_DIR/validate_manifests.py" rotation "$rotation_job"

grep -q 'kind: StatefulSet' "$rendered" || die "MySQL StatefulSet이 없습니다."
grep -q 'storageClassName: local-path-retain' "$rendered" || die "Retain PVC가 없습니다."
grep -q 'terminationGracePeriodSeconds: 45' "$rendered" || die "앱 종료 유예가 없습니다."
grep -q 'responseHeaderTimeout: 30s' "$rendered" || die "Traefik app 응답 헤더 timeout이 없습니다."
grep -q 'idleConnTimeout: 15s' "$rendered" || die "Traefik app upstream keep-alive timeout이 없습니다."
grep -q 'service.serverstransport: happygallery-app-upstream@kubernetescrd' "$rendered" \
    || die "app Service가 전용 Traefik ServersTransport를 사용하지 않습니다."
grep -q -- '--maxmemory 192mb --maxmemory-policy noeviction' "$rendered" \
    || die "Redis memory 상한과 noeviction 정책이 없습니다."
grep -q 'startupProbe:' "$rendered" || die "startup probe가 없습니다."
grep -q 'readinessProbe:' "$rendered" || die "readiness probe가 없습니다."
grep -q 'livenessProbe:' "$rendered" || die "liveness probe가 없습니다."
grep -q 'include: readinessState,db,redis' "$REPO_ROOT/bootstrap/src/main/resources/application-prod.yml" \
    || die "운영 readiness가 DB와 Redis를 포함하지 않습니다."
grep -q '/actuator/health/readiness' "$SCRIPT_DIR/verify.sh" \
    || die "운영 검증이 readiness endpoint를 확인하지 않습니다."
grep -q 'imagePullPolicy: Never' "$rendered" || die "로컬 이미지 import 정책이 없습니다."
grep -q 'app-management:8081' "$rendered" || die "Prometheus가 내부 관리 포트를 scrape하지 않습니다."
grep -q 'alert: PaymentConfirmReconciliationRequired' "$rendered" \
    || die "결제 confirm 수동 대사 critical 알림이 없습니다."
grep -q 'alert: PaymentReconciliationRequiredBacklog' "$rendered" \
    || die "결제 대사 DB backlog 지속 알림이 없습니다."
grep -q 'alert: NotificationLogPersistenceFailed' "$rendered" \
    || die "알림 감사 이력 저장 실패 알림이 없습니다."
grep -q 'alert: RefundActionRequiredBacklog' "$rendered" \
    || die "환불 조치 필요 backlog 알림이 없습니다."
grep -q 'alert: NotificationOutboxPendingStalled' "$rendered" \
    || die "알림 outbox 정체 알림이 없습니다."
grep -q 'alert: OperationalBacklogRefreshStalled' "$rendered" \
    || die "운영 backlog 스냅샷 정체 알림이 없습니다."
grep -q 'alertmanager:9093' "$rendered" \
    || die "Prometheus와 Alertmanager 연결이 없습니다."
grep -q -- '--config.file=/etc/alertmanager/secrets/alertmanager.yml' "$rendered" \
    && grep -q 'secretName: happygallery-alertmanager' "$rendered" \
    || die "Alertmanager 설정 Secret 파일 연결이 없습니다."
grep -q 'receiver: webhook-business' "$DEPLOY_DIR/alertmanager.yml" \
    && grep -q 'category="business"' "$DEPLOY_DIR/alertmanager.yml" \
    && grep -q 'repeat_interval: 30m' "$DEPLOY_DIR/alertmanager.yml" \
    || die "업무 backlog 경보의 30분 재알림 경로가 없습니다."
grep -q 'GOOGLE_OAUTH_REDIRECT_URI: https://happy-gallery.com/api/v1/auth/social/callback/google' "$rendered" \
    || die "Google OAuth callback이 공개 host와 일치하지 않습니다."
grep -q 'NAVER_OAUTH_REDIRECT_URI: https://happy-gallery.com/api/v1/auth/social/callback/naver' "$rendered" \
    || die "Naver OAuth callback이 공개 host와 일치하지 않습니다."
grep -q 'KAKAO_OAUTH_REDIRECT_URI: https://happy-gallery.com/api/v1/auth/social/callback/kakao' "$rendered" \
    || die "Kakao OAuth callback이 공개 host와 일치하지 않습니다."

if grep -Eq 'type: (NodePort|LoadBalancer)|hostPort:' "$rendered"; then
    die "Ingress 외 직접 공개 포트가 manifest에 있습니다."
fi
if grep -Eq 'image: [^[:space:]]*:latest([[:space:]]|$)' "$rendered"; then
    die "latest 이미지 태그를 사용할 수 없습니다."
fi

grep -q 'wait_for_no_pods.*app.kubernetes.io/name=app' "$SCRIPT_DIR/restore-mysql.sh" \
    || die "복원 스크립트가 실제 app Pod 종료를 기다리지 않습니다."
grep -q 'set image deployment/app' "$SCRIPT_DIR/rollback.sh" \
    || die "rollback이 app digest 이미지를 직접 지정하지 않습니다."
if grep -Eq 'apply .*manifests|rollout status statefulset/mysql|rollout status deployment/redis' "$SCRIPT_DIR/rollback.sh"; then
    die "rollback이 stateful 또는 전체 release manifest를 재적용할 수 있습니다."
fi
grep -q 'rotate-mysql-credentials.sh' "$SCRIPT_DIR/create-secrets.sh" \
    || die "기존 PVC의 MySQL Secret 단독 교체 방지가 없습니다."
grep -q 'rotate-redis-credentials.sh' "$SCRIPT_DIR/create-secrets.sh" \
    || die "Redis Secret 단독 교체 방지가 없습니다."
grep -q 'rotate-data-keys.sh/finalize-data-key-rotation.sh' "$SCRIPT_DIR/create-secrets.sh" \
    || die "데이터 키/키링의 일반 Secret 교체 방지가 없습니다."
grep -q 'activate-restored-release.sh' "$SCRIPT_DIR/restore-recovery-backup.sh" \
    || die "데이터 복원 후 guarded 호환 digest 활성화 절차 안내가 없습니다."
grep -q 'k3s_ctr images export' "$SCRIPT_DIR/backup-mysql.sh" \
    || die "off-device 백업에 호환 app/frontend 이미지 archive가 없습니다."
grep -q -- '--references "$release_manifest"' "$SCRIPT_DIR/backup-mysql.sh" \
    || die "off-device 백업이 release manifest에서 runtime 이미지를 추출하지 않습니다."
grep -q -- '--inventory "$release_tmp/manifests.yaml" "$runtime_metadata"' \
    "$SCRIPT_DIR/backup-mysql.sh" \
    || die "off-device 백업이 parser의 runtime image inventory를 사용하지 않습니다."
grep -q -- '--inventory "$manifest" "$runtime_metadata"' \
    "$SCRIPT_DIR/prepare-restored-release-images.sh" \
    || die "복원 준비가 보존 manifest와 metadata를 하나의 runtime image inventory로 검증하지 않습니다."
while IFS="$tab" read -r runtime_key runtime_image unexpected; do
    for consumer in \
        "$SCRIPT_DIR/backup-mysql.sh" \
        "$SCRIPT_DIR/prepare-restored-release-images.sh"; do
        if grep -q "${runtime_key}_IMAGE" "$consumer"; then
            die "runtime workload 목록은 manifest parser만 소유해야 합니다: $consumer"
        fi
    done
done < "$runtime_references"
grep -q 'FLYWAY_SCHEMA_VERSION=' "$SCRIPT_DIR/backup-mysql.sh" \
    || die "복구 메타데이터에 Flyway version이 없습니다."
grep -q 'FIELD_ENCRYPTION_KEY_ID=' "$SCRIPT_DIR/backup-mysql.sh" \
    || die "복구 메타데이터에 암호화 키 ID가 없습니다."
grep -q 'ensure_media_pvc' "$SCRIPT_DIR/backup-data-online.sh" \
    || die "기존 클러스터의 첫 미디어 백업을 위한 PVC 사전 생성이 없습니다."
grep -q 'VERIFIED_RECOVERY_BUNDLE' "$SCRIPT_DIR/rollout.sh" \
    || die "rollout이 완성된 복구 묶음 marker를 요구하지 않습니다."
grep -q 'verify_recovery_bundle_files.*recovery_bundle' "$SCRIPT_DIR/rollout.sh" \
    || die "rollout이 DB·미디어·release 복구 묶음 전체를 검증하지 않습니다."
if grep -q 'VERIFIED_BACKUP_FILE' "$SCRIPT_DIR/rollout.sh"; then
    die "rollout에 DB 단일 파일만 검증하는 이전 계약이 남아 있습니다."
fi
grep -q 'k3s_ctr images import' "$SCRIPT_DIR/prepare-restored-release-images.sh" \
    || die "복원 release가 외부 이미지 archive를 containerd에 가져오지 않습니다."
grep -q 'prepare-restored-release-images.sh.*release_dir' "$SCRIPT_DIR/restore-mysql.sh" \
    || die "파괴적 DB 복원 전에 호환 release 이미지 선검증이 없습니다."
grep -q 'restored_flyway_version' "$SCRIPT_DIR/restore-recovery-backup.sh" \
    || die "복구 진입점이 restored Flyway version을 확인하지 않습니다."
grep -q 'backup_created_at=.*BACKUP_CREATED_AT' "$SCRIPT_DIR/restore-recovery-backup.sh" \
    && grep -q 'recovery_metadata_sha256=.*sha256_file.*recovery_metadata' \
        "$SCRIPT_DIR/restore-recovery-backup.sh" \
    && grep -q 'reconciliation_token=.*backup_created_at.*recovery_metadata_sha256' \
        "$SCRIPT_DIR/restore-recovery-backup.sh" \
    && grep -q 'pending_marker=.*reconciliation_token.*pending' \
        "$SCRIPT_DIR/restore-recovery-backup.sh" \
    || die "복구 진입점이 backup timestamp와 recovery metadata checksum으로 대사 토큰을 발급하지 않습니다."
if grep -q 'activate-restored-release.sh.*release_dir' "$SCRIPT_DIR/restore-recovery-backup.sh"; then
    die "데이터 복원 진입점이 운영 대사 전에 app을 자동 활성화합니다."
fi
if grep -Eq 'CONFIRM_RESTORED_(PAYMENT|NOTIFICATION|PRIVACY_REQUEST)_RECONCILIATION:-}" = "\$IMAGE_TAG"' \
    "$SCRIPT_DIR/activate-restored-release.sh"; then
    die "복원 대사 확인이 backup이 아닌 IMAGE_TAG에만 결합되어 있습니다."
fi
for consumer in restore-recovery-backup.sh prepare-cd-backup.sh; do
    grep -q 'verify_runtime_keyring ' "$SCRIPT_DIR/$consumer" || die "$consumer 키 검증이 없습니다."
done
grep -q 'runtime_key_id.*expected_key_id' "$SCRIPT_DIR/common.sh" \
    || die "복구 진입점이 runtime 암호화 키 ID를 확인하지 않습니다."
grep -q 'runtime_rotation_phase.*expected_rotation_phase' "$SCRIPT_DIR/common.sh" \
    || die "복구 진입점이 키 회전 단계를 확인하지 않습니다."
grep -q 'verify_checksum.*images_archive' "$SCRIPT_DIR/restore-recovery-backup.sh" \
    || die "복구 진입점이 이미지 archive 무결성을 선검증하지 않습니다."
grep -q 'OnFailure=happygallery-backup-failure@%n.service' \
    "$DEPLOY_DIR/systemd/happygallery-backup.service.example" \
    || die "백업 실패 systemd 알림 연결이 없습니다."
grep -q 'backup.last-success' "$DEPLOY_DIR/systemd/happygallery-backup.service.example" \
    || die "백업 성공 heartbeat 파일이 없습니다."
grep -q 'TimeoutStartSec=30m' "$DEPLOY_DIR/systemd/happygallery-backup.service.example" \
    && grep -q 'TimeoutStopSec=10m' "$DEPLOY_DIR/systemd/happygallery-backup.service.example" \
    || die "백업 실행 제한과 정리 종료 유예가 없습니다."
if grep -q 'manage-backup-alert-silence' "$DEPLOY_DIR/systemd/happygallery-backup.service.example"; then
    die "온라인 백업은 AppDown 경보를 숨기면 안 됩니다."
fi
if grep -Eq 'happygallery-backup\.(timer|watchdog)|backup-watchdog' \
    "$SCRIPT_DIR/deploy.sh" "$DEPLOY_DIR/examples/cd-sudoers.example"; then
    die "배포 경로에 정기 백업 timer 또는 watchdog 의존이 남아 있습니다."
fi
grep -q 'APP_IMAGE_DIGEST=' "$SCRIPT_DIR/build-import-images.sh" \
    || die "이미지 build/import 결과에 digest가 없습니다."
if grep -Eq '(MYSQL_ROOT_PASSWORD|DB_PASSWORD|ENCRYPT_KEY|HMAC_KEY|PREVIOUS_ENCRYPT_KEYS|PREVIOUS_HMAC_KEYS|GUEST_TOKEN_HMAC_SECRET|GUEST_TOKEN_PREVIOUS_HMAC_SECRET|TOSS_SECRET_KEY): [^[:space:]]+' "$rendered"; then
    die "평문 secret으로 의심되는 값이 manifest에 있습니다."
fi

python3 "$SCRIPT_DIR/validate_manifests.py" scripts "$SCRIPT_DIR"

python3 -m unittest discover -s "$SCRIPT_DIR/python_tests"
bash "$SCRIPT_DIR/tests/rotate-mysql-credentials-test.sh"
bash "$SCRIPT_DIR/tests/create-secrets-allowlist-test.sh"

ddns_rendered="$tmp_dir/ddns.yaml"
kube kustomize "$DEPLOY_DIR/addons/cloudflare-ddns" > "$ddns_rendered"
python3 "$SCRIPT_DIR/validate_manifests.py" ddns "$ddns_rendered"

if [ -n "${CI_MANIFEST_DIR:-}" ]; then
    cp "$ddns_rendered" "$CI_MANIFEST_DIR/ddns.yaml"
fi

info "k3s manifest와 운영 스크립트 검증 완료"
