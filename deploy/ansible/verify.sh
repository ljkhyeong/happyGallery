#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
image="hg-host-check:$$"
# 관리하는 소스만 전달해 로컬 인증 파일이나 백업을 빌드에서 제외한다.
# 실제 운영 도구 허용 목록을 재사용한다.
tools=()
while IFS= read -r file; do tools+=("deploy/k3s/$file"); done < <(
  PYTHONPATH=deploy/k3s/scripts python3 -B -c 'from sync_host_tools import FILES, SCHEDULE_FILES; print(*FILES, *SCHEDULE_FILES, sep="\n")'
)
[[ ${#tools[@]} -gt 0 ]]
COPYFILE_DISABLE=1 tar -czf - deploy/ansible/{Dockerfile.test,requirements.txt,inventory.yml,site.yml,binlog.yml,settings.py,schedule.yml,schedule-gitops.yml,preflight.yml,rebuild.yml,rebuild-inventory.yml,install-cluster.sh,test-rebuild.sh,prepare-restore.py,prepare-restore.yml,test.sh,test-schedule.sh,postsync.yml,postsync.sh,test-postsync.sh} \
  deploy/k3s/base/{storage-class,app-config,app,worker,frontend,mysql,redis,ingress}.yaml deploy/k3s/systemd deploy/k3s/cluster/traefik-config.yaml deploy/k3s/examples/{host-tools,schedule}-sudoers.example deploy/k3s/kustomization.yaml deploy/k3s/argocd/schedule-{application,job}.yaml "${tools[@]}" \
  deploy/k3s/scripts/{bootstrap-cluster.sh,cd-kubectl.sh,gitops_hook.js,daily-backup.sh,gitops_control.py,gitops_release.py,gitops_recovery.py,schema_guard.py,sync_host_tools.py} |
  docker build -t "$image" -f deploy/ansible/Dockerfile.test -
trap 'docker image rm "$image" >/dev/null' EXIT
docker run --rm --network none "$image" bash deploy/ansible/test-schedule.sh
docker run --rm --network none "$image" bash deploy/ansible/test-rebuild.sh
docker run --rm --network none "$image"
docker run --rm --network none "$image" bash deploy/ansible/test-postsync.sh
