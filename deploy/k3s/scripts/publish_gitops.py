"""CI를 통과한 앱과 예약을 같은 GitOps 커밋의 독립 경로에 게시한다."""
import argparse
import os
from pathlib import Path
import re
import sys
import tempfile
from gitops_release import BRANCH
from ops_common import run


def git(*args, input=None, environment=None):
    return run('git', *args, input=input, env=environment).stdout.strip()


def current_source(source_sha):
    if not re.fullmatch('[a-f0-9]{40}', source_sha):
        raise ValueError('40자리 소스 SHA가 필요합니다.')
    latest = git('ls-remote', 'origin', 'refs/heads/main').split()
    if len(latest) != 2 or latest[1] != 'refs/heads/main' or not re.fullmatch('[a-f0-9]{40}', latest[0]):
        raise ValueError('원격 main 소스 SHA를 확인하지 못했습니다.')
    if latest[0] != source_sha:
        print(f'최신 main으로 대체되어 게시를 생략합니다: {source_sha} → {latest[0]}')
        return False
    return True


SCHEDULE_FILES = ('host-settings.yml', 'kustomization.yaml', 'argocd/schedule-job.yaml', 'scripts/gitops_hook.js')


def schedule_files(revision, prefix):
    paths = [prefix + '/' + name for name in SCHEDULE_FILES]
    result = {}
    for line in git('ls-tree', '-r', revision, '--', *paths).splitlines():
        mode, kind, blob, path = line.split()
        if mode != '100644' or kind != 'blob' or path not in paths:
            raise ValueError('예약 게시 파일은 일반 파일이어야 합니다.')
        result[path[len(prefix) + 1:]] = blob
    if prefix == 'deploy/k3s' and set(result) != set(SCHEDULE_FILES):
        raise ValueError('예약 게시에 필요한 파일 누락')
    return result


def publish(directory, source_sha, *, schedule=False):
    if not current_source(source_sha):
        return False
    branch = 'refs/heads/' + BRANCH
    previous = git('ls-remote', 'origin', branch).split()
    if previous:
        git('fetch', '--no-tags', 'origin', branch)
        if git('rev-parse', 'FETCH_HEAD') != previous[0]:
            raise ValueError('GitOps 게시 대상이 변경됐습니다. 최신 실행을 확인하세요.')
    elif not directory:
        raise ValueError('최초 게시에는 앱 배포 설정이 필요합니다.')
    with tempfile.TemporaryDirectory(prefix='happygallery-gitops-index-') as temporary:
        environment = {'GIT_INDEX_FILE': temporary + '/index'}
        git('read-tree', previous[0] if previous else '--empty', environment=environment)
        if directory:
            for name in ('manifests.yaml', 'hooks.yaml', 'release.json'):
                blob = git('hash-object', '-w', '--stdin', input=(Path(directory) / name).read_text())
                git('update-index', '--add', '--cacheinfo', f'100644,{blob},production/{name}', environment=environment)
        if schedule:
            for name, blob in schedule_files(source_sha, 'deploy/k3s').items():
                git('update-index', '--add', '--cacheinfo', f'100644,{blob},schedule/{name}', environment=environment)
        tree = git('write-tree', environment=environment)
        parents = ['-p', source_sha]
        if previous:
            parents = ['-p', previous[0], *parents]
        identity = {'GIT_AUTHOR_NAME': 'github-actions[bot]', 'GIT_AUTHOR_EMAIL': '41898282+github-actions[bot]@users.noreply.github.com',
                    'GIT_COMMITTER_NAME': 'github-actions[bot]', 'GIT_COMMITTER_EMAIL': '41898282+github-actions[bot]@users.noreply.github.com'}
        commit = git('commit-tree', tree, *parents, input='Chore: 검증한 운영 설정을 GitOps에 반영\n', environment=identity)
        # 이미지 게시나 commit 생성 중 도착한 새 main도 push 직전에 다시 확인한다.
        if not current_source(source_sha):
            return False
        git('push', 'origin', f'{commit}:{branch}')
        print(f'GitOps 승격 완료: {source_sha} → {commit}')
        return True


def report(name, value):
    result = str(value).lower()
    print(f'{name}={result}')
    if os.environ.get('GITHUB_OUTPUT'):
        with Path(os.environ['GITHUB_OUTPUT']).open('a') as stream:
            stream.write(f'{name}={result}\n')
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        message = ('GitOps 게시 완료' if name == 'promoted' else '최신 main 확인 완료') if value else '최신 main으로 대체되어 게시 생략'
        with Path(os.environ['GITHUB_STEP_SUMMARY']).open('a') as stream:
            stream.write(f'- {message}: `{os.environ["GITHUB_SHA"]}`\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', nargs='?')
    parser.add_argument('--check-source', action='store_true')
    parser.add_argument('--schedule', action='store_true')
    args = parser.parse_args()
    try:
        if os.environ.get('GITHUB_REF') != 'refs/heads/main':
            raise ValueError('main에서만 승격합니다.')
        if args.check_source:
            report('current', current_source(os.environ['GITHUB_SHA']))
        elif args.directory or args.schedule:
            report('promoted', publish(args.directory, os.environ['GITHUB_SHA'], schedule=args.schedule))
        else:
            raise ValueError('게시할 디렉터리 또는 --check-source가 필요합니다.')
    except Exception as error:
        sys.exit(f'오류: {error}')
