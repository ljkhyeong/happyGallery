#!/usr/bin/env bash
set -eu
state="$HOME/.local/state/happygallery/releases"
exec 8>"$state/.deploy.lock"
# GitOps는 훅 사이에 flock을 놓지만 배포 진행 표식은 유지한다.
for ((attempt = 0; attempt < 60; attempt++)); do
    if flock -n 8; then
        if [[ ! -e "$state/gitops-active" ]]; then
            sudo -n /usr/bin/systemctl start --wait happygallery-backup.service
            exit 0
        fi
        flock -u 8
    fi
    sleep 60
done
echo '배포 진행 중으로 1시간 내 정기 백업을 시작하지 못했습니다.' >&2
exit 1
