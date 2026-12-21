"""PostSync에서 systemd가 사용하는 파일만 검증해 root 소유 경로에 게시한다."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path('/opt/happygallery-ops')
ANNOTATION = 'happygallery.io/host-tools-sha256'
SETTINGS = 'host-settings.yml'
SCHEDULE_FILES = (SETTINGS, 'scripts/binlog_archive.py')
FILES = (
    'scripts/backup-mysql.sh', 'scripts/backup-data-online.sh', 'scripts/prune-backups.sh',
    'scripts/rclone-backup.sh', 'scripts/cache-verified-backup.sh',
    'scripts/notify-backup-failure.sh', 'scripts/alert_delivery.py', 'scripts/notify_indexnow.py',
    'scripts/common.sh', 'scripts/ops_common.py', 'scripts/ops_commands.py',
    'scripts/runtime_images_from_manifest.py', 'base/app-media-pvc.yaml',
)


def collect(directory):
    contents = {}
    # 초기 전환 전의 배포 기록에는 예약 파일이 없고 이전 해시를 그대로 사용한다.
    names = FILES + SCHEDULE_FILES if (directory / SETTINGS).exists() else FILES
    for name in names:
        path = directory / name
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(directory.resolve()):
            raise ValueError('운영 파일 누락 또는 잘못된 경로: ' + name)
        contents[name] = path.read_bytes().decode('utf-8')
    return contents


def digest(contents):
    if contents.keys() not in (set(FILES), set(FILES + SCHEDULE_FILES)) or not all(
            isinstance(v, str) for v in contents.values()):
        raise ValueError('운영 도구 파일 목록이 다릅니다.')
    if SETTINGS in contents:
        schedule(contents[SETTINGS])
    return hashlib.sha256(json.dumps(contents, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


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


def apply_schedule(settings):
    # 실행할 플레이북과 프로그램 경로는 관리자 설치 시 고정한다.
    if settings is None:
        values = dict(binlog_interval_minutes=5, daily_backup_time='03:00',
                      archive_path='$HOME/.local/state/happygallery/binlogs/binlog_archive.py')
    else:
        values = schedule(settings)
        values['archive_path'] = str(ROOT / 'current/deploy/k3s/scripts/binlog_archive.py')
    subprocess.run(['/usr/bin/ansible-playbook', '-i', 'localhost,', '-c', 'local',
                    '/usr/local/lib/happygallery/backup-schedule.yml',
                    '--extra-vars', json.dumps(values)], check=True, cwd='/root', stdout=sys.stderr,
                   env={'PATH': '/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': '/root',
                        'ANSIBLE_NOCOLOR': '1'})


def live_digest(image):
    # 호출자가 보낸 파일과 별개로 Argo CD가 적용한 app 리소스에서 CI 기준값을 읽는다.
    raw = subprocess.check_output([
        '/usr/local/bin/k3s', 'kubectl', '--kubeconfig=/etc/rancher/k3s/k3s.yaml',
        '-n', 'happygallery', 'get', 'deployment/app', '-o', 'json',
    ], timeout=30, env={'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': '/root'})
    app = json.loads(raw)
    if app['spec']['template']['spec']['containers'][0]['image'] != image:
        raise ValueError('실행 이미지와 운영 도구 배포 대상이 다릅니다.')
    return app['metadata']['annotations'][ANNOTATION]


def prune(releases, keep):
    for path in releases.iterdir():
        if path in keep or not re.fullmatch('[0-9a-f]{64}', path.name) or not path.is_dir() or path.is_symlink():
            continue
        # systemd 작업은 시작한 디렉터리에 공유 잠금을 유지한다.
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            shutil.rmtree(path)
        finally:
            os.close(fd)


def install(root, image, contents):
    version = digest(contents)
    if live_digest(image) != version:
        raise ValueError('CI와 운영 도구 해시가 다릅니다.')
    releases = root / 'releases'
    releases.mkdir(exist_ok=True)
    target = releases / version
    current = root / 'current'
    previous = root / 'previous'
    with (root / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if target.exists():
            if digest(collect(target / 'deploy/k3s')) != version:
                raise ValueError('보관 중인 운영 도구가 변경됐습니다.')
        else:
            with tempfile.TemporaryDirectory(dir=root) as temp:
                candidate = Path(temp) / 'candidate'
                for name, text in contents.items():
                    path = candidate / 'deploy/k3s' / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(text.encode())
                    if name.endswith('.sh'):
                        subprocess.run(['/bin/bash', '-n', str(path)], check=True)
                        path.chmod(0o755)
                    elif name.endswith('.py'):
                        compile(text, name, 'exec')
                candidate.rename(target)
        if current.resolve() != target:
            if live_digest(image) != version:
                raise ValueError('준비 중 운영 도구 배포 대상이 바뀌었습니다.')
            with tempfile.TemporaryDirectory(dir=root) as temp:
                link = Path(temp) / 'next'
                old = current.resolve(strict=True) if current.is_symlink() else None
                prior = (old / 'deploy/k3s' / SETTINGS) if old else None
                before = prior.read_text() if prior and prior.is_file() else None
                link.symlink_to(target)
                link.replace(current)
                try:
                    if before != contents.get(SETTINGS):
                        apply_schedule(contents.get(SETTINGS))
                except Exception:
                    if old:
                        link.symlink_to(old)
                        link.replace(current)
                    else:
                        current.unlink()
                    raise
                if old:
                    link.symlink_to(old)
                    link.replace(previous)
        try:
            prune(releases, {target, previous.resolve()})
        except OSError as error:
            print(f'이전 운영 도구 정리 보류: {error}', file=sys.stderr)


if __name__ == '__main__':
    os.umask(0o022)
    if os.geteuid() != 0 or ROOT.stat().st_uid != 0 or ROOT.stat().st_mode & 0o022 or ROOT.is_symlink():
        sys.exit('전용 root 소유 디렉터리가 필요합니다.')
    payload = sys.stdin.buffer.read(2 * 1024 * 1024 + 1)
    if len(payload) > 2 * 1024 * 1024:
        sys.exit('운영 도구 입력 크기를 초과했습니다.')
    data = json.loads(payload)
    install(ROOT, data['image'], data['files'])
