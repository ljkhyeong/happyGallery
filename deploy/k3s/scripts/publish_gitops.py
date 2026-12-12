"""최신 main의 검증된 이미지를 게시하고 대체된 소스는 정상 생략한다."""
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


def publish(directory, source_sha):
    if not current_source(source_sha):
        return False
    branch = 'refs/heads/' + BRANCH
    previous = git('ls-remote', 'origin', branch).split()
    if previous:
        git('fetch', '--no-tags', 'origin', branch)
    with tempfile.TemporaryDirectory(prefix='happygallery-gitops-index-') as temporary:
        environment = {'GIT_INDEX_FILE': temporary + '/index'}
        git('read-tree', '--empty', environment=environment)
        for name in ('manifests.yaml', 'hooks.yaml', 'release.json'):
            blob = git('hash-object', '-w', '--stdin', input=(Path(directory) / name).read_text())
            git('update-index', '--add', '--cacheinfo', f'100644,{blob},production/{name}', environment=environment)
        tree = git('write-tree', environment=environment)
        parents = ['-p', source_sha]
        if previous:
            parents = ['-p', previous[0], *parents]
        identity = {'GIT_AUTHOR_NAME': 'github-actions[bot]', 'GIT_AUTHOR_EMAIL': '41898282+github-actions[bot]@users.noreply.github.com',
                    'GIT_COMMITTER_NAME': 'github-actions[bot]', 'GIT_COMMITTER_EMAIL': '41898282+github-actions[bot]@users.noreply.github.com'}
        commit = git('commit-tree', tree, *parents, input='Chore: 검증한 운영 이미지를 GitOps에 반영\n', environment=identity)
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
    args = parser.parse_args()
    try:
        if os.environ.get('GITHUB_REF') != 'refs/heads/main':
            raise ValueError('main에서만 승격합니다.')
        if args.check_source:
            report('current', current_source(os.environ['GITHUB_SHA']))
        elif args.directory:
            report('promoted', publish(args.directory, os.environ['GITHUB_SHA']))
        else:
            raise ValueError('게시할 디렉터리 또는 --check-source가 필요합니다.')
    except Exception as error:
        sys.exit(f'오류: {error}')
