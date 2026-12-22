#!/usr/bin/env bash
# Docker 내부에서만 GitHub 응답과 systemd를 대체한다. cron과 Ansible은 Ubuntu 패키지를 쓴다.
set -euo pipefail
[[ -f /.dockerenv && "$PWD" == /test && ! -e /usr/local/bin/systemctl ]]
cd deploy/ansible
python3 -B - <<'PY'
from pathlib import Path
import os
from unittest.mock import patch
from settings import report_result, schedule
marker = Path('/tmp/notified')
with patch('settings.subprocess.run') as alert:
    for result in ('exit-code', 'timeout', 'success', 'exit-code'):
        os.environ['SERVICE_RESULT'] = result
        report_result(marker)
    assert alert.call_count == 2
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
for ext in service timer; do
  cp "../k3s/systemd/happygallery-schedule.$ext.example" "/etc/systemd/system/happygallery-schedule.$ext"
done
mkdir -p /usr/local/lib/happygallery
cp settings.py schedule.yml backup-schedule.yml /usr/local/lib/happygallery/
systemd-analyze verify happygallery-schedule.service happygallery-schedule.timer
cat > /usr/local/bin/systemctl <<'SH'
#!/bin/bash
case "$*" in
  *TimersCalendar*) grep '^OnCalendar=.' /etc/systemd/system/happygallery-daily-backup.timer.d/40-schedule.conf || true ;;
  daemon-reload|restart*) ;;
  is-active*) test ! -e /tmp/reject ;;
  *) exit 1 ;;
esac
SH
chmod 755 /usr/local/bin/systemctl
printf 'binlog_interval_minutes: 10\ndaily_backup_time: "04:15"\n' >/tmp/remote
cd /usr/local/lib/happygallery
mv settings.py validated.py
cat > settings.py <<'PY'
import runpy
from unittest.mock import patch
with patch("urllib.request.urlopen") as fetch:
    reply = fetch.return_value.__enter__.return_value
    reply.status = 200
    reply.url = "https://raw.githubusercontent.com/ljkhyeong/happyGallery/refs/heads/main/deploy/k3s/host-settings.yml"
    with open("/tmp/remote","rb") as fixture:
        reply.read.return_value = fixture.read()
    runpy.run_path("validated.py", run_name="__main__")
PY
play=(/usr/bin/ansible-playbook -i localhost, -c local backup-schedule.yml)
timer=/etc/systemd/system/happygallery-daily-backup.timer.d/40-schedule.conf
echo "0 0 * * * true" | crontab -u ronaldo -
"${play[@]}"
crontab -u ronaldo -l > /tmp/expected
grep -Fxq '0 0 * * * true' /tmp/expected
grep -Fq '*/10 * * * * ' /tmp/expected
grep -Fq '04:15:00 Asia/Seoul' "$timer"
cp "$timer" /tmp/expected-time
# 서버에서만 변경한 두 설정이 같은 Git 입력으로 복원되는지 확인한다.
sed 's|\*/10 |*/20 |' /tmp/expected | crontab -u ronaldo -
sed -i s/04:15/04:45/ "$timer"
"${play[@]}"
crontab -u ronaldo -l | cmp /tmp/expected -
cmp /tmp/expected-time "$timer"
"${play[@]}" | tee /tmp/stable
grep -q 'changed=0 ' /tmp/stable
printf 'binlog_interval_minutes: 15\ndaily_backup_time: "02:00"\n' >/tmp/remote
touch /tmp/reject
if "${play[@]}" >/tmp/rejection 2>&1; then exit 1; fi
grep -q '이전 타이머 재적용' /tmp/rejection
crontab -u ronaldo -l | cmp /tmp/expected -
cmp /tmp/expected-time "$timer"
echo 'extra: forbidden' >>/tmp/remote
if "${play[@]}" >/tmp/invalid 2>&1; then exit 1; fi
grep -q '백업 예약은 주기와 시각' /tmp/invalid
crontab -u ronaldo -l | cmp /tmp/expected -
cmp /tmp/expected-time "$timer"
echo '예약 불일치 복원, 반복 실행과 실패 복구 검증 완료'
