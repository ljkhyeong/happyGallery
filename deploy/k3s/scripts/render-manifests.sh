#!/usr/bin/env sh

set -eu
. "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)/common.sh"

[ "$#" -eq 1 ] || die "사용법: $0 <출력 YAML 경로>"
output=$1

: "${PUBLIC_HOST:?PUBLIC_HOST가 필요합니다.}"
: "${ACME_EMAIL:?ACME_EMAIL이 필요합니다.}"
: "${APP_IMAGE:?APP_IMAGE가 필요합니다.}"
: "${FRONTEND_IMAGE:?FRONTEND_IMAGE가 필요합니다.}"
: "${APP_IMAGE_DIGEST:?APP_IMAGE_DIGEST가 필요합니다.}"
: "${FRONTEND_IMAGE_DIGEST:?FRONTEND_IMAGE_DIGEST가 필요합니다.}"
: "${IMAGE_TAG:?IMAGE_TAG가 필요합니다.}"

[ "$PUBLIC_HOST" = "happy-gallery.com" ] \
    || die "PUBLIC_HOST는 SEO 대표 host인 happy-gallery.com이어야 합니다."
printf '%s' "$PUBLIC_HOST" | grep -Eq '^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$' \
    || die "PUBLIC_HOST는 소문자 DNS 이름이어야 합니다."
printf '%s' "$ACME_EMAIL" | grep -Eq '^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$' \
    || die "ACME_EMAIL 형식이 올바르지 않습니다."
printf '%s' "$APP_IMAGE" | grep -Eq '^[A-Za-z0-9./_:@-]+$' \
    || die "APP_IMAGE에 허용되지 않은 문자가 있습니다."
printf '%s' "$FRONTEND_IMAGE" | grep -Eq '^[A-Za-z0-9./_:@-]+$' \
    || die "FRONTEND_IMAGE에 허용되지 않은 문자가 있습니다."
printf '%s' "$APP_IMAGE_DIGEST" | grep -Eq '^sha256:[a-f0-9]{64}$' \
    || die "APP_IMAGE_DIGEST는 sha256 digest여야 합니다."
printf '%s' "$FRONTEND_IMAGE_DIGEST" | grep -Eq '^sha256:[a-f0-9]{64}$' \
    || die "FRONTEND_IMAGE_DIGEST는 sha256 digest여야 합니다."
printf '%s' "$IMAGE_TAG" | grep -Eq '^[A-Fa-f0-9]{12,40}$' \
    || die "IMAGE_TAG는 12~40자리 Git SHA여야 합니다."

image_pull_policy=Never
case "$APP_IMAGE" in
    ghcr.io/ljkhyeong/happygallery-app:*) image_pull_policy=IfNotPresent ;;
esac
app_image_ref="$APP_IMAGE@$APP_IMAGE_DIGEST"
frontend_image_ref="$FRONTEND_IMAGE@$FRONTEND_IMAGE_DIGEST"

worker_enabled=$(python3 "$SCRIPT_DIR/ops_commands.py" background-mode)
worker_replicas=0
api_background=true
worker_targets='[]'
if [ "$worker_enabled" = true ]; then
    worker_replicas=1
    api_background=false
    worker_targets='[worker-management:8081]'
fi

# subPath로 마운트한 설정·경보는 Pod를 교체해야 반영된다.
prometheus_sha=$(python3 - "$BASE_DIR" "$worker_targets" <<'PYTHON'
import hashlib
from pathlib import Path
import sys
base = Path(sys.argv[1])
digest = hashlib.sha256(sys.argv[2].encode())
for name in ('prometheus.yaml', 'prometheus-alerts.generated.yml'):
    digest.update((base / name).read_bytes())
print(digest.hexdigest())
PYTHON
)

require_command awk
mkdir -p "$(dirname -- "$output")"
tmp=$(mktemp "${TMPDIR:-/tmp}/happygallery-manifests.XXXXXX")
trap 'rm -f "$tmp" "$tmp.rendered"' EXIT HUP INT TERM

{
    kube kustomize "$BASE_DIR"
    printf '%s\n' '---'
    cat "$DEPLOY_DIR/cluster/cluster-issuer.yaml"
} > "$tmp"

awk \
    -v worker_replicas="$worker_replicas" \
    -v api_background="$api_background" \
    -v prometheus_sha="$prometheus_sha" \
    -v worker_targets="$worker_targets" \
    -v host="$PUBLIC_HOST" \
    -v email="$ACME_EMAIL" \
    -v app_image="$app_image_ref" \
    -v frontend_image="$frontend_image_ref" \
    -v image_tag="$IMAGE_TAG" \
    -v image_pull_policy="$image_pull_policy" '
    {
        gsub(/__PROMETHEUS_CONFIG_SHA__/, prometheus_sha)
        gsub(/__WORKER_REPLICAS__/, worker_replicas)
        gsub(/__API_BACKGROUND_ENABLED__/, "\"" api_background "\"")
        gsub(/__WORKER_METRICS_TARGETS__/, worker_targets)
        gsub(/__PUBLIC_HOST__/, host)
        gsub(/__ACME_EMAIL__/, email)
        gsub(/__APP_IMAGE__/, app_image)
        gsub(/__FRONTEND_IMAGE__/, frontend_image)
        gsub(/__IMAGE_TAG__/, image_tag)
        sub(/imagePullPolicy: Never/, "imagePullPolicy: " image_pull_policy)
        print
    }
' "$tmp" > "$tmp.rendered"

if grep -Eq '__[A-Z0-9_]+__' "$tmp.rendered"; then
    die "치환되지 않은 manifest 토큰이 남아 있습니다."
fi

mv "$tmp.rendered" "$output"
info "manifest 렌더링 완료: $output"
