#!/usr/bin/env bash
# 네트워크가 차단된 일회용 Ubuntu 컨테이너 전용이다.
set -euo pipefail
[[ -f /.dockerenv && "$PWD" == /test && ! -e /etc/happygallery ]]
install -d -m 700 -o ronaldo -g ronaldo /etc/happygallery
for f in backup-recipient.txt cd-backup.env recovery-alert.env recovery-smtp.env; do
  install -m 600 -o ronaldo -g ronaldo /dev/null "/etc/happygallery/$f"
done
touch /usr/bin/rclone /usr/local/bin/k3s
chmod +x /usr/bin/rclone
play=(sudo -u ronaldo -H /venv/bin/ansible-playbook -i deploy/ansible/inventory.yml deploy/ansible/site.yml -c local)
other='0 0 * * * true'
echo "$other" | crontab -u ronaldo -
"${play[@]}" --tags host,binlog
# 수동 설치 상태에서 기존 작업을 인수할 때도 중복 없이 유지해야 한다.
crontab -u ronaldo -l | grep -v '^#Ansible:' > /tmp/old-cron
crontab -u ronaldo /tmp/old-cron
"${play[@]}" --tags binlog
crontab -u ronaldo -l > /tmp/new-cron
grep -Fxq "$other" /tmp/new-cron
[[ $(grep -c 'binlog_archive.py' /tmp/new-cron) == 1 ]]
grep -Fxq '#Ansible: happygallery-binlog' /tmp/new-cron
minutes=$(python3 -c 'import yaml; print(yaml.safe_load(open("deploy/k3s/host-settings.yml"))["binlog_interval_minutes"])')
clock=$(python3 -c 'import yaml; print(yaml.safe_load(open("deploy/k3s/host-settings.yml"))["daily_backup_time"])')
grep -Fq "*/$minutes * * * * " /tmp/new-cron
grep -Fq "$clock:00 Asia/Seoul" /etc/systemd/system/happygallery-daily-backup.timer.d/40-schedule.conf
"${play[@]}" --tags host,binlog | tee /tmp/repeat.log
grep -Eq 'changed=0 +unreachable=0 +failed=0' /tmp/repeat.log
sed -i 's|^\*/[0-9]* |*/1 |' /tmp/new-cron
crontab -u ronaldo /tmp/new-cron
"${play[@]}" --tags schedule
crontab -u ronaldo -l | grep -Fq "*/$minutes * * * * "
cat /tmp/old-cron /tmp/new-cron | crontab -u ronaldo -
if "${play[@]}" --tags binlog > /tmp/duplicate.log 2>&1; then exit 1; fi
grep -q '기존 binlog_archive.py 예약' /tmp/duplicate.log
