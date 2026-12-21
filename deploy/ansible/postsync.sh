#!/usr/bin/env bash
# postsync.yml에서 검증한 기존 운영 호스트의 최초 전환 전용이다.
set -euo pipefail
umask 077
[[ $EUID == 0 && $PWD == /root/hg-postsync-* ]]
lib=/usr/local/lib/happygallery
root=/opt/happygallery-ops
state=/home/ronaldo/.local/state/happygallery
units=/etc/systemd/system
rule=/etc/sudoers.d/happygallery-host-tools
services=(happygallery-backup.service happygallery-backup-failure@.service)
exec 9>/run/happygallery-postsync.lock
flock -n 9
idle() {
  [[ ! -e "$state/releases/gitops-active" && ! -e "$state/cd/recovery.json" && ! -e "$state/cd/recovery-request.json" ]]
  for service in happygallery-backup.service happygallery-recovery.service happygallery-daily-backup.service; do
    [[ $(systemctl show -p ActiveState --value "$service") == inactive ]]
  done
}
verify() {
  local hash
  hash=$(/usr/local/bin/k3s kubectl -n happygallery get deployment/app -o 'go-template={{index .metadata.annotations "happygallery.io/host-tools-sha256"}}')
  [[ $hash =~ ^[a-f0-9]{64}$ && $(readlink -e "$root/current") == "$root/releases/$hash" ]]
  for service in "${services[@]}"; do
    cmp "$service.example" "$units/$service"
    cmp host-tools.conf.example "$units/$service.d/20-host-tools.conf"
  done
  [[ $(systemctl show -p WorkingDirectory --value happygallery-backup.service) == "$root/current" ]]
}
idle
visudo -cf host-tools-sudoers.example
if [[ -e "$lib/sync_host_tools.py" ]]; then
  cmp backup-schedule.yml "$lib/backup-schedule.yml"
  cmp sync_host_tools.py "$lib/sync_host_tools.py"
  cmp host-tools-sudoers.example "$rule"
  cmp schema_guard.py "$lib/schema_guard.py"
  cmp gitops_recovery.py "$lib/gitops_recovery.py"
  verify
  echo '이미 전환된 구성과 일치합니다.'
  exit 0
fi
[[ ! -e "$lib/backup-schedule.yml" && ! -L "$lib/backup-schedule.yml" ]]
[[ ! -e "$rule" && ! -L "$rule" && ! -L "$lib/sync_host_tools.py" && ! -L "$root" ]]
for service in "${services[@]}"; do
  [[ ! -e "$units/$service.d" && ! -L "$units/$service.d" ]]
done
snapshot=$(mktemp -d /root/hg-before-postsync.XXXXXXXX)
echo "이전 설정 $snapshot"
cp -p "$lib/schema_guard.py" "$lib/gitops_recovery.py" "$snapshot/"
for service in "${services[@]}"; do cp -p "$units/$service" "$snapshot/"; done
rollback() {
  local code=$?
  trap - EXIT
  set +e
  rm -f "$lib/sync_host_tools.py" "$lib/backup-schedule.yml" "$rule"
  cp -p "$snapshot/"*.py "$lib/"
  for service in "${services[@]}"; do
    cp -p "$snapshot/$service" "$units/$service"
    rm -f "$units/$service.d/20-host-tools.conf"
    rmdir --ignore-fail-on-non-empty "$units/$service.d" 2>/dev/null
  done
  systemctl daemon-reload
  echo "전환 실패. 이전 설정 복구를 시도했습니다. 확인 위치 $snapshot" >&2
  exit "$code"
}
trap rollback EXIT
install -d -o root -g root -m 755 "$root"
install -m 440 host-tools-sudoers.example "$rule"
visudo -c >/dev/null
install -m 644 backup-schedule.yml schema_guard.py gitops_recovery.py sync_host_tools.py "$lib/"
# complete가 실행 이미지, GitOps 이력, 공개 HTTPS, 클러스터 해시를 검증한다.
runuser -u ronaldo -- /usr/bin/python3 -I -c '
import json, pathlib
request = json.loads((pathlib.Path.home()/".local/state/happygallery/cd/gitops-request.json").read_text())
print(json.dumps(dict(request, phase="complete")))' |
  runuser -u ronaldo -- env HOME=/home/ronaldo PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 "$lib/gitops_control.py" |
  /usr/bin/python3 -I -c 'import json,sys; sys.exit(0 if json.load(sys.stdin).get("ok") is True else 1)'
idle
for service in "${services[@]}"; do
  install -m 644 "$service.example" "$units/$service"
  install -d -m 755 "$units/$service.d"
  install -m 644 host-tools.conf.example "$units/$service.d/20-host-tools.conf"
done
systemctl daemon-reload
verify
trap - EXIT
echo '운영 도구 전환 완료'
