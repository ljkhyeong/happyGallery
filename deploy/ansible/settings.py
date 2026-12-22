"""승인된 백업 주기와 시각만 Ansible에 전달한다."""
import json
import os
from pathlib import Path
import subprocess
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


def report_result(marker):
    # systemd가 실패한 실행도 포함해 호출한다. 첫 경보 전송에 성공한 경우만 중복을 막는다.
    if os.environ['SERVICE_RESULT'] == 'success':
        marker.unlink(missing_ok=True)
    elif not marker.exists():
        subprocess.run(['/usr/bin/systemctl', 'start', 'happygallery-backup-failure@happygallery-schedule.service.service'],
                       check=True)
        marker.touch()


if __name__ == '__main__':
    if sys.argv[1:] == ['--result']:
        report_result(Path('/run/happygallery-schedule-notified'))
        sys.exit(0)
    if sys.argv[1:] == ['--main']:
        from urllib.request import urlopen
        url = 'https://raw.githubusercontent.com/ljkhyeong/happyGallery/refs/heads/main/deploy/k3s/host-settings.yml'
        with urlopen(url, timeout=15) as response:
            if response.url != url or response.status != 200:
                raise ValueError('예약 파일을 확인할 수 없습니다.')
            text = response.read(2049).decode('utf-8')
    else:
        text = sys.stdin.read(2049)
    print(json.dumps(schedule(text)))
