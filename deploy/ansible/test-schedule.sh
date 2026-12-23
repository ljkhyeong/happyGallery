#!/usr/bin/env bash
set -euo pipefail
cd deploy/ansible
python3 -B - <<'PY'
from settings import schedule
valid = 'binlog_interval_minutes: 10\ndaily_backup_time: "04:15"'
for value in ('2', '7', 'true', '10.0', '"{{ lookup }}"'):
    try:
        schedule(valid.replace('10', value))
    except ValueError:
        continue
    raise AssertionError(value)
for clock in ('24:00', '03:60', '12:10 UTC', '03:00\\nExecStart=other'):
    try:
        schedule(valid.replace('04:15', clock))
    except ValueError:
        continue
    raise AssertionError(clock)
PY

# 전용 Ubuntu에서 로컬 GitOps 브랜치과 실제 cron을 사용하고 systemd와 API 응답만 대체한다.
cd ../..
[[ -f /.dockerenv && "$PWD" == /test && ! -e /opt/happygallery && -f /etc/sudoers.d/test-user ]]
lib=/usr/local/lib/happygallery
mkdir -p "$lib" /opt/happygallery /tmp/source
cp deploy/k3s/scripts/{gitops_control,gitops_recovery,ops_common,schema_guard,gitops_release}.py "$lib/"
cp -r deploy /tmp/source/
chown -R ronaldo:ronaldo /tmp/source /opt/happygallery
user=(sudo -u ronaldo -H)
src=("${user[@]}" git -C /tmp/source)
"${src[@]}" init -qb main
"${src[@]}" add deploy
"${src[@]}" -c user.name=test -c user.email=test@example.org commit -qm initial
"${src[@]}" checkout -qb gitops-production
cp -r /tmp/source/deploy/k3s /tmp/source/schedule
"${src[@]}" add schedule
"${src[@]}" -c user.name=test -c user.email=test@example.org commit -qm promote
"${user[@]}" git -C /opt/happygallery init -q
"${user[@]}" git config --global url.file:///tmp/source.insteadOf https://github.com/ljkhyeong/happyGallery.git
cat >/usr/local/bin/k3s <<'SH'
#!/bin/bash
case "$*" in
  'kubectl apply -f -') grep -q 'kind: Application' && echo 'application created';;
  *'get configmap/happygallery-schedule -o json') jq -n --rawfile yaml /tmp/live '{data:{"host-settings.yml":$yaml}}';;
  *) exit 1;;
esac
SH
cat >/usr/bin/systemctl <<'SH'
#!/bin/bash
case "$1" in
  is-active|daemon-reload) exit 0;;
  restart) echo restarted >>/tmp/restarts;;
  show) test ! -e /tmp/fail || exit 1
        cat /etc/systemd/system/happygallery-daily-backup.timer.d/40-schedule.conf;;
  *) exit 1;;
esac
SH
chmod 755 /usr/local/bin/k3s /usr/bin/systemctl
echo '0 0 * * * true
#Ansible: happygallery-binlog
*/5 * * * * /usr/bin/timeout 270 /usr/bin/python3 -I "$HOME/.local/state/happygallery/binlogs/binlog_archive.py" archive --notify 2>&1 | /usr/bin/logger -t happygallery-binlog' | crontab -u ronaldo -
"${user[@]}" /venv/bin/ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/schedule-gitops.yml -c local
mv /etc/sudoers.d/test-user /tmp/disabled
request() {
  echo '{"phase":"schedule"}' | "${user[@]}" /usr/bin/python3 "$lib/gitops_control.py" | tee /tmp/result
}
publish() {
  printf 'binlog_interval_minutes: %s\ndaily_backup_time: "%s"\n' "$1" "$2" >/tmp/source/schedule/host-settings.yml
  "${src[@]}" -c user.name=test -c user.email=test@example.org commit --allow-empty -qam schedule
}
timer=/etc/systemd/system/happygallery-daily-backup.timer.d/40-schedule.conf
publish 10 04:15
echo stale >/tmp/live
request | jq -e '.ok == false and (.message | contains("ConfigMap"))'
[[ ! -f "$timer" ]]
cp /tmp/source/schedule/host-settings.yml /tmp/live
request | jq -e '.ok'
crontab -u ronaldo -l >/tmp/expected
grep -Fq '*/10 * * * * ' /tmp/expected
grep -Fxq '0 0 * * * true' /tmp/expected
grep -Fq '04:15:00 Asia/Seoul' "$timer"
request | jq -e '.ok'
[[ $(wc -l </tmp/restarts) == 1 ]]
publish 15 06:00
cp /tmp/source/schedule/host-settings.yml /tmp/live
touch /tmp/fail
request | jq -e '.ok == false'
crontab -u ronaldo -l | cmp /tmp/expected -
grep -Fq '04:15:00 Asia/Seoul' "$timer"
[[ $(wc -l </tmp/restarts) == 3 ]]
echo '예약 적용과 중복 실행, 오래된 설정 거절, 두 예약 복구 확인'
