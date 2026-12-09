"""배포 도구의 공통 입출력. YAML 객체 생성과 shell 문자열 실행을 허용하지 않는다."""
from contextlib import contextmanager
import signal
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import yaml


def run(*args, cwd=None, env=None, input=None, check=True, text=True):
    merged = dict(os.environ)
    if env:
        for key, value in env.items():
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = str(value)
    result = subprocess.run(args, cwd=cwd, env=merged, input=input, text=text,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and result.returncode:
        raise RuntimeError(f"명령 실패 ({args[0]}): {result.stderr.strip()}")
    return result


def git(root, *args, **kwargs):
    return run('git', '-C', str(root), *args, **kwargs).stdout.strip()


class StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ValueError('YAML 별칭은 허용하지 않습니다.')
        return super().compose_node(parent, index)


def mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ValueError(f'중복 YAML 키: {key}')
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)


def documents(path):
    return [x for x in yaml.load_all(Path(path).read_text(), Loader=StrictLoader) if x is not None]


def json_text(value, pretty=False):
    return json.dumps(value, ensure_ascii=False, sort_keys=not pretty,
                      indent=2 if pretty else None, separators=None if pretty else (',', ':'))


def fingerprint(value):
    return hashlib.sha256(json_text(value).encode()).hexdigest()


def atomic_write(path, content, mode=0o600, owner=None):
    path = Path(path)
    descriptor, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(descriptor, 'w') as stream:
            os.fchmod(stream.fileno(), mode)
            if owner and os.getuid() == 0:
                os.fchown(stream.fileno(), owner.st_uid, owner.st_gid)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def locked(path):
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    stream = os.fdopen(descriptor, 'a+')
    try:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        stream.close()
        raise
    return stream


def dig(value, *keys):
    for key in keys:
        try:
            value = value[key]
        except (KeyError, IndexError, TypeError):
            return None
    return value


@contextmanager
def time_limit(seconds):
    """소켓의 개별 timeout과 별도로 전체 요청 시간을 제한한다. Unix CLI 전용이다."""
    def expired(*_):
        raise TimeoutError('전체 요청 시간이 초과됐습니다.')
    previous = signal.signal(signal.SIGALRM, expired)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
