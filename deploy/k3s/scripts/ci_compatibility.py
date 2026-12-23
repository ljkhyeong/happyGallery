"""CI에서 PR 기준 또는 마지막 GitOps 승격 소스와 호환성을 비교한다."""
import json
import os
import re
import sys
from ops_common import git, run
import rolling_release
from publish_gitops import schedule_files


PUBLISHED = 'refs/remotes/origin/gitops-production'


def has_release():
    result = run('git', 'show-ref', '--verify', '--quiet', PUBLISHED, check=False)
    if result.returncode not in (0, 1):
        raise ValueError('운영 브랜치를 확인하지 못했습니다.')
    return result.returncode == 0


def published_sha():
    if not has_release():
        return os.environ.get('INITIAL_RELEASE_SHA')
    return json.loads(git('.', 'show', PUBLISHED + ':production/release.json'))['source_sha']


def publication_scope(event_name, head, paths):
    if event_name == 'pull_request':
        return skip_app_build(paths), False
    if not has_release():
        return False, True
    schedule = schedule_files(head, 'deploy/k3s') != schedule_files(PUBLISHED, 'schedule')
    # 앱 배포 당시 값으로 예약을 되돌리면 앱 기준 diff가 비어도 예약 게시가 필요하다.
    light = event_name == 'push' and (skip_app_build(paths) or (not paths and schedule))
    return light, schedule


def baseline(event, published_source):
    source = event['pull_request']['base']['sha'] if 'pull_request' in event else published_source
    if not source or not re.fullmatch('[a-f0-9]{40}', source):
        raise ValueError('비교할 소스 SHA가 없습니다. gitops-production의 release.json을 확인하세요.')
    return source


def backend_checks(paths):
    # 의존성이 바뀔 수 있으면 테스트 그룹을 나누지 않고 한 실행기에서 검사한다.
    if any(path.endswith(('.gradle', '.gradle.kts', 'gradle.properties', 'gradle.lockfile'))
           or path.startswith('gradle/') for path in paths):
        return [{'module': 'combined', 'task': ':application:check :adapter-in-web:check'}]
    return [
        {'module': 'application-core', 'task': ':application:check -PciTestGroup=core'},
        {'module': 'application-commerce', 'task': ':application:check -PciTestGroup=commerce'},
        {'module': 'adapter-in-web', 'task': ':adapter-in-web:check'},
    ]


def skip_app_build(paths):
    # 전용 워크플로가 예약 파일을 검증한다. 배포되지 않은 앱 변경이 섞이면 전체 빌드한다.
    app_paths = [path for path in paths if path != 'deploy/k3s/host-settings.yml']
    return bool(paths) and (not app_paths or docs_only(app_paths))


def docs_only(paths):
    # OpenAPI 스냅샷과 배포 설정, 실행 스크립트는 전체 검증한다.
    root_docs = {'README.md', 'HANDOFF.md', 'AGENTS.md', 'CLAUDE.md', 'plan.md', 'simple-idea.md'}
    return bool(paths) and all(
        path in root_docs
        or (path.startswith(('docs/', 'deploy/', '.agents/skills/')) and path.endswith('.md'))
        or re.fullmatch(r'\.agents/skills/[^/]+/agents/openai\.yaml', path)
        for path in paths
    )


if __name__ == '__main__':
    try:
        with open(os.environ['GITHUB_EVENT_PATH']) as stream:
            event = json.load(stream)
        published = None if 'pull_request' in event else published_sha()
        base = baseline(event, published)
        head = os.environ['GITHUB_SHA']
        changed = run('git', 'diff', '--no-renames', '--name-only', '-z', base, head, '--').stdout
        paths = changed.rstrip('\0').split('\0') if changed else []
        light, schedule = publication_scope(os.environ['GITHUB_EVENT_NAME'], head, paths)
        if os.environ.get('GITHUB_OUTPUT'):
            with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
                print(f'schedule_changed={str(schedule).lower()}', file=output)
                print(f'docs_only={str(light).lower()}', file=output)
                print(f'backend_checks={json.dumps(backend_checks(paths))}', file=output)
        if light:
            print('문서 또는 백업 예약만 변경되어 앱 빌드와 이미지 게시를 생략합니다.')
        rolling_release.check_protected_sources('.', base, head)
        reset = rolling_release.check_source('.', base, head)
        print(f'배포 소스 호환성 통과: {base} → {head}')
        if reset:
            print(f'스키마 초기화 release({reset}): 서버 배포에 HAPPYGALLERY_SCHEMA_RESET 확인이 필요합니다.')
    except Exception as error:
        sys.exit(f'오류: {error}')
