"""CI·Ansible·Argo CD에서 같은 예약값을 검증한다. 운영 적용은 설치된 두 예약만 수정한다."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import tempfile
import re
import sys


def schedule(text):
    import yaml

    if len(text) > 2048:
        raise ValueError('백업 예약 파일 크기 초과')
    doc = yaml.compose(text, Loader=yaml.SafeLoader)
    # 두 개의 스칼라만 허용한다. 템플릿, 중복 키, 추가 명령은 전달하지 않는다.
    if not isinstance(doc, yaml.MappingNode) or len(doc.value) != 2 or not all(
            isinstance(k, yaml.ScalarNode) and isinstance(v, yaml.ScalarNode) for k, v in doc.value):
        raise ValueError('백업 예약은 주기와 시각 두 항목이 필요합니다.')
    values = yaml.safe_load(text)
    if not isinstance(values, dict) or set(values) != {'binlog_interval_minutes', 'daily_backup_time'}:
        raise ValueError('알 수 없는 백업 설정')
    minutes, clock = values['binlog_interval_minutes'], values['daily_backup_time']
    if type(minutes) is not int or minutes < 5 or minutes > 30 or 60 % minutes:
        raise ValueError('변경 로그 간격은 5~30분 사이의 60의 약수여야 합니다.')
    if not isinstance(clock, str) or not re.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]', clock):
        raise ValueError('전체 백업 시각은 한국 시간 HH:MM 형식이어야 합니다.')
    return values


TIMER = 'happygallery-daily-backup.timer'
OVERRIDE = Path('/etc/systemd/system', TIMER + '.d', '40-schedule.conf')
CRON = ('/usr/bin/crontab', '-u', 'ronaldo')


def command(*args, text=None):
    return subprocess.run(args, input=text, text=True, capture_output=True, check=True, timeout=10).stdout


def change_interval(tab, minutes):
    lines = tab.splitlines(keepends=True)
    marker = '#Ansible: happygallery-binlog'
    jobs = [i for i, line in enumerate(lines) if not line.lstrip().startswith('#') and 'binlog_archive.py' in line]
    if len(jobs) != 1 or not jobs[0] or [i + 1 for i, line in enumerate(lines) if line.rstrip() == marker] != jobs:
        raise ValueError('기존 변경 로그 예약과 관리 주석을 확인하세요.')
    i = jobs[0]
    if not re.match(r'^\*/[0-9]+ \* \* \* \* /usr/bin/timeout 270 /usr/bin/python3 -I ', lines[i]):
        raise ValueError('기존 변경 로그 예약 형식이 다릅니다.')
    lines[i] = re.sub(r'^\*/[0-9]+', f'*/{minutes}', lines[i])
    return ''.join(lines)


def write_timer(content):
    if content is None:
        OVERRIDE.unlink(missing_ok=True)
    else:
        OVERRIDE.parent.mkdir(mode=0o755, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=OVERRIDE.parent, delete=False) as out:
            out.write(content)
            os.fchmod(out.fileno(), 0o644)
        os.replace(out.name, OVERRIDE)
    command('/usr/bin/systemctl', 'daemon-reload')
    # 진입 시 실행 상태를 확인한다. 재시작 실패로 inactive가 되어도 이전 예약을 다시 켠다.
    command('/usr/bin/systemctl', 'restart', TIMER)


def apply(text):
    # Git과 동기화된 실제 ConfigMap을 잠금 안에서 대조한다. 소켓 요청에는 설정값이 없다.
    live = command('/usr/local/bin/k3s', 'kubectl', '--kubeconfig=/etc/rancher/k3s/k3s.yaml',
                   '-n', 'happygallery-schedule', 'get', 'configmap/happygallery-schedule', '-o', 'json')
    if json.loads(live)['data']['host-settings.yml'].strip() != text.strip():
        raise ValueError('gitops-production과 예약 ConfigMap이 다릅니다. 최신 동기화를 확인하세요.')
    values = schedule(text)
    minutes = values['binlog_interval_minutes']
    clock = values['daily_backup_time'] + ':00 Asia/Seoul'
    for service in ('cron.service', TIMER):
        command('/usr/bin/systemctl', 'is-active', service)
    before = command(*CRON, '-l')
    after = change_interval(before, minutes)
    old = OVERRIDE.read_bytes() if OVERRIDE.exists() else None
    new = f'[Timer]\nOnCalendar=\nOnCalendar=*-*-* {clock}\n'.encode()
    show = ('/usr/bin/systemctl', 'show', '-p', 'TimersCalendar', '--value', TIMER)
    update_timer = old != new or clock not in command(*show)
    try:
        if update_timer:
            write_timer(new)
        if after != before:
            if command(*CRON, '-l') != before:
                raise ValueError('적용 중 cron이 변경됐습니다.')
            command(*CRON, '-', text=after)
        if command(*CRON, '-l') != after or clock not in command(*show):
            raise ValueError('적용 후 예약 검증 실패')
        command('/usr/bin/systemctl', 'is-active', TIMER)
    except Exception:
        try:
            if after != before and command(*CRON, '-l') == after:
                command(*CRON, '-', text=before)
        finally:
            if update_timer:
                write_timer(old)
        raise
    print(f'변경 로그 {minutes}분 간격, 전체 백업 {clock} 확인 완료')


if __name__ == '__main__':
    source = sys.stdin.read(2049)
    if sys.argv[1:] == ['--apply']:
        try:
            with open('/run/happygallery-postsync.lock', 'a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                apply(source)
        except Exception as error:
            sys.exit(f'백업 예약 적용 실패: {error}')
    else:
        print(json.dumps(schedule(source)))
