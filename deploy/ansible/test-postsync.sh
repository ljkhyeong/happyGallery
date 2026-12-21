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
  *WorkingDirectory*) echo /opt/happygallery-ops/current ;;
  *TimersCalendar*)
    if [[ -e /tmp/reject-time ]]; then echo invalid; else
      grep '^OnCalendar=.' /etc/systemd/system/happygallery-daily-backup.timer.d/40-schedule.conf
    fi ;;
  daemon-reload|restart*|is-active*) ;;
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
echo invalid >/tmp/version
if "${play[@]}" >/tmp/rejected.log 2>&1; then exit 1; fi
grep -q 'CI와 운영 도구 해시가 다릅니다' "$state/cd/gitops.log" || { tail "$state/cd/gitops.log" || true; tail /tmp/rejected.log; exit 1; }
[[ ! -e "$lib/sync_host_tools.py" && ! -e /etc/sudoers.d/happygallery-host-tools && ! -e /opt/happygallery-ops/current ]]
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=deploy/k3s/scripts python3 -c 'from sync_host_tools import Path,collect,digest; print(digest(collect(Path("deploy/k3s"))))' >/tmp/version
"${play[@]}" || { tail -20 "$state/cd/gitops.log"; exit 1; }
[[ $(readlink -e /opt/happygallery-ops/current) == "/opt/happygallery-ops/releases/$(cat /tmp/version)" ]]
grep -q '운영 도구 전환 완료' "$state/cd/gitops.log"
printf "[Service]\nExecStart=/usr/bin/true\n" >/etc/systemd/system/k3s.service
systemd-analyze verify happygallery-backup.service happygallery-backup-failure@test.service 2>/tmp/units.log || { cat /tmp/units.log; exit 1; }
# 같은 버전으로 다시 실행해도 이전 설정 사본과 설치 결과가 늘지 않아야 한다.
"${play[@]}" > /tmp/recheck.log
grep -q '이미 전환된 구성과 일치' /tmp/recheck.log
# 변경된 예약 적용 실패 시 이전 링크·타이머·cron을 모두 복구한다.
previous=$(readlink -e /opt/happygallery-ops/current)
timer=/etc/systemd/system/happygallery-daily-backup.timer.d/40-schedule.conf
cp "$timer" /tmp/before-time
crontab -u ronaldo -l >/tmp/before-jobs
grep -q '/opt/happygallery-ops/current/deploy/k3s/scripts/binlog_archive.py' /tmp/before-jobs
export PYTHONPATH=deploy/k3s/scripts
python3 -B - <<'PY'
import json
import subprocess
from pathlib import Path
import sync_host_tools as tools
files = tools.collect(Path('deploy/k3s'))
settings = tools.schedule(files[tools.SETTINGS])
interval = 10 if settings['binlog_interval_minutes'] != 10 else 15
clock = '04:15' if settings['daily_backup_time'] != '04:15' else '05:15'
files[tools.SETTINGS] = f'binlog_interval_minutes: {interval}\ndaily_backup_time: "{clock}"\n'
Path('/tmp/version').write_text(tools.digest(files))
image = subprocess.check_output(['/usr/local/libexec/happygallery-kubectl', '-n', 'happygallery', 'get', 'deployment', 'app'], text=True)
Path('/tmp/request').write_text(json.dumps(dict(image=image, files=files)))
Path('/tmp/interval').write_text(str(interval))
Path('/tmp/time').write_text(clock)
PY
touch /tmp/reject-time
if python3 -I "$lib/sync_host_tools.py" </tmp/request >/tmp/refused.log 2>&1; then exit 1; fi
grep -q '이전 타이머 재적용' /tmp/refused.log || { tail /tmp/refused.log; exit 1; }
[[ $(readlink -e /opt/happygallery-ops/current) == "$previous" ]]
cmp /tmp/before-time "$timer"
crontab -u ronaldo -l | cmp /tmp/before-jobs -
rm /tmp/reject-time
python3 -I "$lib/sync_host_tools.py" </tmp/request
grep -Fq "$(cat /tmp/time):00 Asia/Seoul" "$timer"
crontab -u ronaldo -l | grep -Fq "*/$(cat /tmp/interval) * * * * "
crontab -u ronaldo -l | grep -Fxq '0 0 * * * true'
[[ $(readlink -e /opt/happygallery-ops/previous) == "$previous" ]]
