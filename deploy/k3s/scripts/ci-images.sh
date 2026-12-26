#!/usr/bin/env bash
set -Eeuo pipefail
. "$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)/common.sh"
cd "$REPO_ROOT"

[[ ${GITHUB_SHA:-} =~ ^[a-f0-9]{40}$ ]] || die "40자리 GITHUB_SHA가 필요합니다."
[[ ${GITHUB_REPOSITORY:-} == ljkhyeong/happyGallery ]] || die "허용되지 않은 저장소입니다."

case "${1:-}" in
    build|prepare)
        profile=${2:-production}
        case "$profile" in
            ci)
                VITE_TOSS_CLIENT_KEY=test_ck_ci
                VITE_SENTRY_DSN=
                VITE_SENTRY_TRACES_SAMPLE_RATE=0
                ;;
            production|candidate)
                if [[ $profile == production ]]; then
                    [[ ${GITHUB_REF:-} == refs/heads/main ]] || die "main에서만 운영 이미지를 빌드합니다."
                fi
                [[ -n ${VITE_TOSS_CLIENT_KEY:-} && $VITE_TOSS_CLIENT_KEY != test_ck_ci ]] \
                    || die "PRODUCTION_TOSS_CLIENT_KEY를 GitHub Actions 변수에 설정하세요."
                ;;
            *) die "알 수 없는 이미지 빌드 프로필입니다: $profile" ;;
        esac
        jar=bootstrap/build/libs/happygallery-app.jar
        [[ -s $jar ]] || die "같은 CI 실행에서 검증한 app JAR가 없습니다."
        # artifact의 권한과 무관하게 Dockerfile이 앱 사용자에게 읽기 권한을 부여해야 한다.
        chmod 600 "$jar"
        VITE_SENTRY_TRACES_SAMPLE_RATE=${VITE_SENTRY_TRACES_SAMPLE_RATE:-0.1}
        export IMAGE_PROFILE="$profile" VITE_TOSS_CLIENT_KEY VITE_SENTRY_DSN VITE_SENTRY_TRACES_SAMPLE_RATE
        if [[ $1 == prepare ]]; then
            docker buildx bake -f deploy/k3s/images/docker-bake.hcl --print
        else
            docker buildx bake -f deploy/k3s/images/docker-bake.hcl --load
            "$SCRIPT_DIR/verify-app-image.sh" "happygallery-app:$profile"
        fi
        ;;
    *) die "사용법: $0 build|prepare [ci|candidate|production]" ;;
esac
