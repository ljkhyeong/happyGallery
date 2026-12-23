#!/usr/bin/env bash
# 일회용 Ubuntu에서 k3s, 공개 HTTPS, systemd만 대체해 실제 complete 경로를 실행한다.
set -euo pipefail
[[ -f /.dockerenv && "$PWD" == /test && ! -e /opt/happygallery-ops ]]
lib=/usr/local/lib/happygallery
state=/home/ronaldo/.local/state/happygallery
checkout=$state/cd/gitops-source
mkdir -p /opt/happygallery "$lib" "$checkout/deploy" "$state/releases/current" /usr/local/libexec
cp -r deploy/k3s "$checkout/deploy/"
cp deploy/k3s/scripts/{ops_common,gitops_release,schema_guard,gitops_recovery,gitops_control}.py "$lib/"
for unit in happygallery-backup.service happygallery-backup-failure@.service; do
  cp "deploy/k3s/systemd/$unit.example" "/etc/systemd/system/$unit"
done
echo 'exit 0' > "$checkout/deploy/k3s/scripts/verify.sh"
git -C "$checkout" init -q
git -C "$checkout" add .
git -C "$checkout" -c user.email=test@example.org -c user.name=fixture commit -qm fixture
sha=$(git -C "$checkout" rev-parse HEAD)
digest=sha256:$(printf 'b%.0s' {1..64})
echo "IMAGE_TAG=$sha
APP_IMAGE_DIGEST=$digest
FRONTEND_IMAGE_DIGEST=$digest" > "$state/releases/current/metadata.env"
echo 'kind: Deployment' > "$state/releases/current/manifests.yaml"
jq -n --arg revision "$sha" --arg digest "$digest" '{source_sha:$revision,app_digest:$digest,frontend_digest:$digest,acme_email:"test@example.org",manifest_sha256:($digest|split(":")[1])}' > "$state/cd/gitops-request.json"
chown -R ronaldo:ronaldo "$state"
cat >/usr/local/bin/systemctl <<'SH'
#!/bin/bash
case "$*" in
  *ActiveState*) echo inactive ;;
  *WorkingDirectory*) [[ ! -e /tmp/fail-late ]] && echo /opt/happygallery-ops/current ;;
  daemon-reload) ;;
  *) exit 1 ;;
esac
SH
cat >/usr/local/libexec/happygallery-kubectl <<'SH'
#!/bin/bash
source /home/ronaldo/.local/state/happygallery/releases/current/metadata.env
printf %s "ghcr.io/ljkhyeong/happygallery-$5:$IMAGE_TAG@$APP_IMAGE_DIGEST"
SH
cat >/usr/local/bin/k3s <<'SH'
#!/bin/bash
if [[ "$*" == *go-template* ]]; then cat /tmp/version; exit; fi
image=$(/usr/local/libexec/happygallery-kubectl -n happygallery get deployment app)
jq -n --arg image "$image" --arg hash "$(cat /tmp/version)" '{metadata:{annotations:{"happygallery.io/host-tools-sha256":$hash}},spec:{template:{spec:{containers:[{image:$image}]}}}}'
SH
chmod 755 /usr/local/bin/{systemctl,k3s} /usr/local/libexec/happygallery-kubectl
play=(sudo -u ronaldo -H /venv/bin/ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/postsync.yml -c local)
echo '0 0 * * * true
#Ansible: happygallery-binlog
*/5 * * * * /usr/bin/python3 -I "$HOME/.local/state/happygallery/binlogs/binlog_archive.py" archive --notify' | crontab -u ronaldo -
crontab -u ronaldo -l > /tmp/before-cron
echo invalid >/tmp/version
if "${play[@]}" >/tmp/rejected.log 2>&1; then exit 1; fi
grep -q 'CI와 운영 도구 해시가 다릅니다' "$state/cd/gitops.log" || { tail "$state/cd/gitops.log" || true; tail /tmp/rejected.log; exit 1; }
[[ ! -e "$lib/sync_host_tools.py" && ! -e /etc/sudoers.d/happygallery-host-tools && ! -e /opt/happygallery-ops/current ]]
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=deploy/k3s/scripts python3 -c 'from sync_host_tools import Path,collect,digest; print(digest(collect(Path("deploy/k3s"))))' >/tmp/version
# 새 링크가 생긴 뒤 마지막 서비스 확인에서 실패해도 예약과 기존 도구가 유지돼야 한다.
touch /tmp/fail-late
if "${play[@]}" >/tmp/late.log 2>&1; then exit 1; fi
grep -q '운영 도구 전환 완료' "$state/cd/gitops.log"
[[ ! -L /opt/happygallery-ops/current && ! -e "$lib/sync_host_tools.py" ]]
crontab -u ronaldo -l | cmp /tmp/before-cron -
rm /tmp/fail-late
"${play[@]}" || { tail -20 "$state/cd/gitops.log"; exit 1; }
[[ $(readlink -e /opt/happygallery-ops/current) == "/opt/happygallery-ops/releases/$(cat /tmp/version)" ]]
grep -q '운영 도구 전환 완료' "$state/cd/gitops.log"
printf "[Service]\nExecStart=/usr/bin/true\n" >/etc/systemd/system/k3s.service
systemd-analyze verify happygallery-backup.service happygallery-backup-failure@test.service 2>/tmp/units.log || { cat /tmp/units.log; exit 1; }
# 같은 버전으로 다시 실행해도 이전 설정 사본과 설치 결과가 늘지 않아야 한다.
"${play[@]}" > /tmp/recheck.log
grep -q '이미 전환된 구성과 일치' /tmp/recheck.log
crontab -u ronaldo -l | cmp /tmp/before-cron -
