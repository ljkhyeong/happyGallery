#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
image="hg-host-check:$$"
# 관리하는 소스만 전달해 로컬 인증 파일이나 백업을 빌드에서 제외한다.
tar -cf - deploy/ansible/{Dockerfile.test,requirements.txt,inventory.yml,site.yml,binlog.yml,test.sh} \
  deploy/k3s/systemd deploy/k3s/scripts/{daily-backup.sh,ops_common.py,alert_delivery.py,binlog_archive.py} |
  docker build -t "$image" -f deploy/ansible/Dockerfile.test -
trap 'docker image rm "$image" >/dev/null' EXIT
docker run --rm --network none "$image"
