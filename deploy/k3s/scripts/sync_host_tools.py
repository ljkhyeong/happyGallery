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
    return hashlib.sha256(json.dumps(contents, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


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
                if current.is_symlink():
                    link.symlink_to(current.resolve(strict=True))
                    link.replace(previous)
                link.symlink_to(target)
                link.replace(current)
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
