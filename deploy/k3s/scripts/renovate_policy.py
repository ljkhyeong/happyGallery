"""Renovate 보안 PR에 업무 코드나 같은 계열 밖 버전 변경이 섞이면 CI를 차단한다."""
import json
import os
from pathlib import Path
import re
import sys
import subprocess

def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()

PREFIX = 'codex/work-renovate-security-'
APP_PREFIX = 'codex/work-renovate-app-patch-'
VERSION = re.compile(r'(?P<prefix>[~^]?)(?P<version>\d+\.\d+\.\d+)(?P<suffix>\.Final)?')


INFRA_IMAGES = {
    'mysql': 'mysql', 'redis': 'redis', 'prometheus': 'prom/prometheus',
    'alertmanager': 'prom/alertmanager', 'grafana': 'grafana/grafana',
}
IMAGE = re.compile(
    r'(?P<repo>[a-z0-9/.-]+):(?P<series>v?(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.)'
    r'(?P<patch>0|[1-9][0-9]*)(?P<variant>-[a-z0-9.-]+)?(?P<digest>@sha256:[a-f0-9]{64})?'
)


def allowed_image(name, old, new, *, patch_only=False):
    left, right = (IMAGE.fullmatch(ref) if isinstance(ref, str) else None for ref in (old, new))
    if not left or not right or not right['digest'] or left['repo'] != INFRA_IMAGES[name]:
        return False
    if left.group('repo', 'series', 'variant') != right.group('repo', 'series', 'variant'):
        return False
    return int(right['patch']) > int(left['patch']) or (
        not patch_only and right['patch'] == left['patch'] and right['digest'] != left['digest'])


def image_patch(name, old, new):
    # 신뢰한 기준 브랜치에서 별도 YAML 패키지 없이 이미지 한 줄만 허용한다.
    before, after = old.splitlines(), new.splitlines()
    changes = [(a, b) for a, b in zip(before, after) if a != b]
    if len(before) == len(after) and len(changes) == 1:
        left, right = (re.fullmatch(r'( +image: +)(\S+)', line) for line in changes[0])
        if left and right and left[1] == right[1] and allowed_image(name, left[2], right[2], patch_only=True):
            return
    raise ValueError('운영 이미지 보안 PR에는 고정된 동일 계열 패치만 허용합니다.')


def patch(old, new):
    before, after = VERSION.fullmatch(old), VERSION.fullmatch(new)
    if not before or not after or before['prefix'] != after['prefix'] or before['suffix'] != after['suffix']:
        raise ValueError('정식 버전의 동일 계열 패치만 자동 병합할 수 있습니다.')
    left, right = tuple(map(int, before['version'].split('.'))), tuple(map(int, after['version'].split('.')))
    if left[0] == 0 or left[:2] != right[:2] or right <= left:
        raise ValueError('마이너·메이저 변경 또는 다운그레이드는 자동 병합하지 않습니다.')


def gradle(old, new):
    # 버전 문자열 이외의 공백·실행 코드·주석까지 동일해야 한다.
    pattern = re.compile(r"(?P<quote>['\"])(?P<value>\d+\.\d+\.\d+(?:\.Final)?)(?P=quote)")
    left, right = list(pattern.finditer(old)), list(pattern.finditer(new))
    if pattern.sub('VERSION', old) != pattern.sub('VERSION', new) or len(left) != len(right):
        raise ValueError('Gradle의 버전 문자열 외 변경은 수동 검토가 필요합니다.')
    for before, after in zip(left, right):
        if before['value'] != after['value']:
            patch(before['value'], after['value'])


def package(old, new):
    left, right = json.loads(old), json.loads(new)
    for field in ('dependencies', 'devDependencies', 'optionalDependencies', 'peerDependencies', 'overrides', 'resolutions'):
        before, after = left.pop(field, {}), right.pop(field, {})
        if before.keys() != after.keys():
            raise ValueError('의존성 추가·삭제는 수동 검토가 필요합니다.')
        for key in before:
            if before[key] != after[key]:
                if not isinstance(before[key], str) or not isinstance(after[key], str):
                    raise ValueError('중첩 override 변경은 수동 검토가 필요합니다.')
                patch(before[key], after[key])
    if left != right:
        raise ValueError('package.json의 실행 스크립트·메타데이터 변경은 수동 검토가 필요합니다.')


def lockfile(old, new):
    left, right = json.loads(old), json.loads(new)
    before, after = left.pop('packages', {}), right.pop('packages', {})
    if left != right or before.keys() != after.keys():
        raise ValueError('잠금 파일의 구조·의존성 추가·삭제는 수동 검토가 필요합니다.')
    for key in before:
        a, b = before[key].copy(), after[key].copy()
        if a == b:
            continue
        if key == '':
            package(json.dumps(a), json.dumps(b))
            continue
        patch(a.pop('version', ''), b.pop('version', ''))
        for entry in (a, b):
            resolved = entry.pop('resolved', '')
            if not re.fullmatch(r'https://registry\.npmjs\.org/[^\s?#]+\.tgz', resolved):
                raise ValueError('npm 공식 registry 외 변경은 수동 검토가 필요합니다.')
            if not re.fullmatch(r'sha512-[A-Za-z0-9+/]+=*', entry.pop('integrity', '')):
                raise ValueError('npm 잠금 파일에 sha512 무결성 정보가 필요합니다.')
        if a != b:
            raise ValueError('간접 의존성 계약·설치 스크립트 변경은 수동 검토가 필요합니다.')


def check(root, event):
    pr = event.get('pull_request')
    if not pr or not pr['head']['ref'].startswith((PREFIX, APP_PREFIX)):
        return '일반 PR: 자동 병합 대상이 아닙니다.'
    if pr.get('user', {}).get('login') != 'renovate[bot]' or pr['head']['repo']['full_name'] != pr['base']['repo']['full_name']:
        raise ValueError('공식 Renovate 앱의 같은 저장소 보안 PR만 허용합니다.')
    old, new = pr['base']['sha'], pr['head']['sha']
    if not all(re.fullmatch('[a-f0-9]{40}', sha) for sha in (old, new)):
        raise ValueError('PR의 전체 commit SHA가 필요합니다.')
    paths = git(root, 'diff', '--name-only', '--no-renames', old, new, '--').splitlines()
    if not paths:
        raise ValueError('변경이 없는 보안 PR입니다.')
    if any(path.startswith('deploy/k3s/base/') for path in paths):
        if len(paths) != 1 or paths[0] not in {f'deploy/k3s/base/{name}.yaml' for name in INFRA_IMAGES}:
            raise ValueError('운영 이미지 보안 PR은 한 구성 요소만 변경할 수 있습니다.')
        path = paths[0]
        image_patch(Path(path).stem, git(root, 'show', f'{old}:{path}'), git(root, 'show', f'{new}:{path}'))
        return '운영 이미지 보안 패치 검사 통과'
    for path in paths:
        if path == 'frontend/package.json':
            validator = package
        elif path == 'frontend/package-lock.json':
            validator = lockfile
        elif path.endswith(('.gradle', '.gradle.kts')) and (path == 'build.gradle' or len(Path(path).parts) == 2):
            validator = gradle
        else:
            raise ValueError('자동 병합 허용 범위 밖 변경: ' + path)
        left = git(root, 'show', f'{old}:{path}')
        right = git(root, 'show', f'{new}:{path}')
        validator(left, right)
    return 'Renovate 보안 PR 변경 범위·동일 계열 패치 검사 통과'


if __name__ == '__main__':
    try:
        print(check('.', json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())))
    except Exception as error:
        sys.exit(str(error))
