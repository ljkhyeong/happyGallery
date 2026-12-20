"""후보 소스와 독립적으로 호스트에 설치하는 DB 전환 롤백 제한 검사다."""
import json
from pathlib import Path
import re
from ops_common import git, run

SHA = r'[a-f0-9]{40}'
BARRIERS = 'schema-rollback-barriers.json'
PLAN = 'schema-transition-plan.json'


TRANSITION_PATHS = (
    'bootstrap/src/main/resources/db/migration',
    'bootstrap/src/main/java/com/personal/happygallery/bootstrap/migration',
    'deploy/k3s/schema-reset.json', 'deploy/k3s/migration-reviews', 'deploy/k3s/contract-retirement.json',
)


def require_unchanged_schema(repository, previous, target):
    if not all(re.fullmatch(SHA, revision) for revision in (previous, target)):
        raise ValueError('DB 변경 비교에 필요한 배포 SHA가 없습니다.')
    ancestor(repository, previous, target)
    if git(repository, 'diff', '--no-renames', '--name-only', previous, target, '--', *TRANSITION_PATHS):
        raise ValueError('DB 또는 계약 전환은 신규 백업이 필요하며 자동 복구를 제한합니다.')


def ancestor(repository, floor, revision):
    if not isinstance(floor, str) or not re.fullmatch(SHA, floor):
        raise ValueError('호환 버전은 40자리 commit SHA여야 합니다.')
    git(repository, 'cat-file', '-e', floor + '^{commit}')
    if run('git', '-C', str(repository), 'merge-base', '--is-ancestor', floor, revision, check=False).returncode:
        raise ValueError('선행 호환 버전이 배포 기준에 포함되지 않았습니다: ' + floor)


def barrier_check(repository, revision, state_root):
    path = Path(state_root) / BARRIERS
    barriers = json.loads(path.read_text()) if path.exists() else []
    if not isinstance(barriers, list):
        raise ValueError('DB 전환 롤백 제한 기록이 올바르지 않습니다.')
    # current 승격 전 실패한 후보도 포함한다. 제한 파일 유실 시 보존한 계획으로 보완한다.
    for plan in Path(state_root).glob('*/' + PLAN):
        for value in json.loads(plan.read_text())['reviews']:
            item = {key: value[key] for key in ('migration', 'sha256', 'compatible_source')}
            if item not in barriers:
                barriers.append(item)
    for value in barriers:
        ancestor(repository, value['compatible_source'], revision)
    return barriers
