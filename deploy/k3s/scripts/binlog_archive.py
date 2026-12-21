"""MySQL 로그를 R2에 암호화해 이어 쓰고 격리 장비에서만 복원한다."""
import argparse
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid

CHUNK = 16 * 1024 * 1024
STATE = Path.home() / '.local/state/happygallery/binlogs'
CONFIG = Path('/etc/happygallery')
KUBE = ['sudo', '-n', '/usr/local/bin/k3s', 'kubectl', '-n', 'happygallery', 'exec', 'mysql-0', '--']
NAME = re.compile(r'binlog\.(\d{6,})')
PART = re.compile(r'(\d+)-(\d+)-([a-f0-9]{64})\.age')
MAGIC = b'\xfebin'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(*args, data=None):
    return subprocess.run(args, input=data, capture_output=True, check=True, timeout=180).stdout


def snapshot():
    # 먼저 확정 위치를 잡고 목록을 읽는다. 사이에 회전된 파일의 나머지는 다음 실행에서 읽는다.
    rows = run(*KUBE, 'sh', '-ec', '''MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -N -B -e "
        SELECT @@server_uuid, @@log_bin_basename, @@binlog_encryption;
        SHOW BINARY LOG STATUS; SHOW BINARY LOGS;"''').decode().splitlines()
    source, base, encrypted = rows[0].split()
    require(str(uuid.UUID(source)) == source and base == '/var/lib/mysql/binlog' and encrypted == '0',
            '지원하지 않는 MySQL 로그 설정')
    active, position = rows[1].split()[:2]
    files = {}
    for row in rows[2:]:
        name, size, flag = row.split()
        require(NAME.fullmatch(name) and flag == 'No', '로그 이름 또는 암호화 설정 변경')
        if name == active:
            require(4 <= int(position) <= int(size), '확정 위치 오류')
            files[name] = int(position)
            return source, files
        files[name] = int(size)
    raise ValueError('활성 로그 누락')


def read_bytes(name, offset, length):
    require(NAME.fullmatch(name) and 0 < length <= CHUNK, '로그 범위 오류')
    block = run(*KUBE, 'dd', 'if=/var/lib/mysql/' + name, 'bs=64K', 'iflag=skip_bytes,count_bytes',
                f'skip={offset}', f'count={length}', 'status=none')
    require(len(block) == length and (offset or block.startswith(MAGIC)), '로그 누락 또는 잘못된 헤더')
    return block


def parts(names):
    segments = []
    for name in names:
        match = PART.fullmatch(name)
        require(match, '알 수 없는 로그 조각')
        start, end, digest = match.groups()
        segments.append((int(start), int(end), digest, name))
    cursor = 0
    for start, end, digest, name in sorted(segments):
        require(start == cursor and 0 < end - start <= CHUNK, '로그 구간 누락 또는 중복')
        cursor = end
    return sorted(segments)


def unpack(directory, key, expected):
    # 마지막 조각 누락은 파일명만으로 판정할 수 없으므로 별도 종료 위치를 받는다.
    require(NAME.fullmatch(directory.name) and str(uuid.UUID(directory.parent.name)) == directory.parent.name,
            '서버 UUID/binlog.번호 폴더가 필요합니다.')
    segments = parts(p.name for p in directory.iterdir())
    require(segments and segments[-1][1] == expected, '최종 위치 불일치')
    for start, end, digest, name in segments:
        path = directory / name
        require(not path.is_symlink() and sha(path.read_bytes()) == digest, '암호문 체크섬 오류')
        content = run('age', '-d', '-i', key, path)
        header, compressed = content.split(b'\n', 1)
        require(json.loads(header) == [directory.parent.name, directory.name, start, end], '원본 또는 위치 불일치')
        block = gzip.decompress(compressed)
        require(len(block) == end - start and (start or block.startswith(MAGIC)), '로그 복원 실패')
        yield block


class Remote:
    def __init__(self, source):
        env = dict(line.split('=', 1) for line in (CONFIG / 'cd-backup.env').read_text().splitlines()
                   if line and not line.startswith('#'))
        root = env['RCLONE_BACKUP_REMOTE']
        require(re.fullmatch(r'[A-Za-z0-9_-]+:[A-Za-z0-9.-]+/[\w-]+', root), 'R2 전용 경로가 필요합니다.')
        self.root = root + '/binlogs/' + source
        self.command = [env['RCLONE_BIN'], '--config', env['RCLONE_CONFIG'], '--timeout', '60s',
                        '--contimeout', '10s', '--retries', '2']
        self.source = source
        self.recipient = (CONFIG / 'backup-recipient.txt').read_text().strip()
        require(re.fullmatch(r'age1[a-z0-9]{58}', self.recipient), 'age 공개키 형식 오류')

    def list(self, name):
        return parts(run(*self.command, 'lsf', self.root + '/' + name, '--files-only').decode().splitlines())

    def verify(self, name, part, digest):
        target = f'{self.root}/{name}/{part}'
        pending = STATE / 'pending.age'
        mismatch = None
        for attempt in range(3):
            if attempt:
                time.sleep(2)
            # 전송 장애는 손상 증거가 아니다. cat 실패 시 쓰기 없이 다음 주기에 재시도한다.
            received = run(*self.command, 'cat', target)
            actual = sha(received)
            if actual == digest:
                return
            require(mismatch is None or mismatch == actual, 'R2 재검증 결과가 서로 다름')
            mismatch = actual

        require(pending.is_file() and sha(pending.read_bytes()) == digest, '검증 가능한 원본 암호문 없음')
        quarantine = f'{self.root}/quarantine/{name}/{part}.{mismatch}.damaged'
        with tempfile.TemporaryDirectory(dir=STATE) as tmp:
            damaged = Path(tmp) / 'damaged'
            damaged.write_bytes(received)
            run(*self.command, 'copyto', '--immutable', damaged, quarantine)
        require(sha(run(*self.command, 'cat', quarantine)) == mismatch, '격리 사본 검증 실패')
        require(sha(run(*self.command, 'cat', target)) == mismatch, '격리 중 원격 조각 변경')
        # 검증한 원본과 같은 객체 키에만 다시 쓴다. 부분 삭제나 복구 목록 중복을 피한다.
        run(*self.command, 'copyto', '--ignore-times', pending, target)
        require(sha(run(*self.command, 'cat', target)) == digest, 'R2 복구 후 검증 실패')
        (STATE / 'repaired').touch()
        print('손상된 변경 로그 격리 및 복구 완료', name)

    def save(self, name, start, block):
        end = start + len(block)
        header = json.dumps([self.source, name, start, end]).encode()
        encrypted = run('age', '-r', self.recipient, data=header + b'\n' + gzip.compress(block, compresslevel=3))
        digest = sha(encrypted)
        part = f'{start:012}-{end:012}-{digest}.age'
        # age는 같은 입력도 다른 암호문을 만든다. 검증 전 중단돼도 동일한 암호문으로 복구한다.
        pending = STATE / 'pending.age'
        temp = STATE / 'pending.tmp'
        temp.write_bytes(encrypted)
        temp.replace(pending)
        run(*self.command, 'copyto', '--immutable', pending, f'{self.root}/{name}/{part}')
        self.verify(name, part, digest)
        pending.unlink()


def archive(source, files, remote, state):
    cursor = json.loads(state.read_text()) if state.exists() else None
    if cursor:
        require(cursor['source'] == source and cursor['name'] in files, 'DB 교체 또는 미전송 로그 만료')
        require(cursor['key'] == sha(remote.recipient.encode()), '백업 키 변경은 별도 전환 필요')
    names = list(files)
    first = cursor['name'] if cursor else names[0]
    previous = None
    for name in names[names.index(first):]:
        number = int(NAME.fullmatch(name)[1])
        require(previous is None or number == previous + 1, 'MySQL 로그 순번 누락')
        previous = number
        segments = remote.list(name)
        offset = segments[-1][1] if segments else 0
        require(offset <= files[name], '원본 로그가 줄어듦')
        if cursor and name == first:
            require(offset >= cursor['end'], '원격 로그 유실')
            length = min(cursor['end'], 4096)
            require(sha(read_bytes(name, cursor['end'] - length, length)) == cursor['tail'], '원본 로그 변경')
        # 업로드 응답 유실 시 원격 암호문을 확인한 뒤 이어간다.
        for start, end, digest, part in segments:
            if not cursor or name != first or end > cursor['end']:
                remote.verify(name, part, digest)
        while offset < files[name]:
            block = read_bytes(name, offset, min(CHUNK, files[name] - offset))
            remote.save(name, offset, block)
            offset += len(block)
        if cursor and name == first and offset == cursor['end']:
            tail = cursor['tail']
        else:
            length = min(offset, 4096)
            tail = sha(read_bytes(name, offset - length, length))
        updated = dict(source=source, name=name, end=offset, tail=tail,
                       key=sha(remote.recipient.encode()), checked=int(time.time()))
        temp = state.with_suffix('.tmp')
        temp.write_text(json.dumps(updated))
        temp.replace(state)
    print(f'R2 검증 완료 {name} {offset}')


def archive_once():
    source, files = snapshot()
    archive(source, files, Remote(source), STATE / 'cursor.json')
    # 응답 유실 뒤 기존 원격 조각을 재검증해 완료한 경우에도 임시 암호문을 정리한다.
    (STATE / 'pending.age').unlink(missing_ok=True)


def monitored_archive(send, limit):
    failed, repaired = STATE / 'failure-notified', STATE / 'repaired'
    try:
        # cron의 외부 종료 제한 270초 안에 알림 전송 시간도 확보한다.
        with limit(230):
            archive_once()
    except Exception as error:
        if not failed.exists():
            send('MySQL 변경 로그 보관 실패',
                 f'R2 저장 또는 검증 오류({type(error).__name__}). 다음 주기에 다시 시도합니다. '
                 'journalctl -t happygallery-binlog로 확인하세요.')
            failed.touch()
        raise
    if failed.exists() or repaired.exists():
        detail = '손상 조각을 격리하고 원본 암호문으로 복구했습니다.' if repaired.exists() else '변경 로그 전송이 재개됐습니다.'
        send('MySQL 변경 로그 보관 정상화', detail + ' R2 재검증을 통과했습니다.')
        failed.unlink(missing_ok=True)
        repaired.unlink(missing_ok=True)


def notify(title, message):
    from alert_delivery import send_notification
    send_notification(CONFIG / 'recovery-smtp.env', CONFIG / 'recovery-alert.env',
                      '[happyGallery] ' + title, message)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('archive').add_argument('--notify', action='store_true')
    restore = commands.add_parser('unpack')
    restore.add_argument('directory', type=Path)
    restore.add_argument('identity', type=Path)
    restore.add_argument('end', type=int)
    restore.add_argument('--stdout', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    if args.command == 'unpack':
        require(not args.stdout or not sys.stdout.isatty(), '터미널로 평문 출력 금지')
        for block in unpack(args.directory, args.identity, args.end):
            if args.stdout:
                sys.stdout.buffer.write(block)
        print('로그 복호화와 연속성 검증 완료', file=sys.stderr)
        return
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / 'lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.notify:
            sys.path.insert(0, '/usr/local/lib/happygallery')
            from ops_common import time_limit
            monitored_archive(notify, time_limit)
        else:
            archive_once()


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f'{exc.cmd[0]} 실패 (종료 {exc.returncode})')
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        sys.exit(str(exc))
