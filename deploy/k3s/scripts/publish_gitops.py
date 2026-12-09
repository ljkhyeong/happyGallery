"""최신 main의 검증된 이미지만 GitOps 브랜치에 fast-forward로 게시한다."""
import os
from pathlib import Path
import sys
import tempfile
from gitops_release import BRANCH
from ops_common import run


def git(*args, input=None, environment=None):
    return run('git', *args, input=input, env=environment).stdout.strip()


def publish(directory, source_sha):
    branch = 'refs/heads/' + BRANCH
    latest = git('ls-remote', 'origin', 'refs/heads/main').split()
    if not latest or latest[0] != source_sha:
        raise ValueError('최신 main 소스만 승격합니다.')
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
        git('push', 'origin', f'{commit}:{branch}')
        print(f'GitOps 승격 완료: {source_sha} → {commit}')


if __name__ == '__main__':
    try:
        if os.environ.get('GITHUB_REF') != 'refs/heads/main':
            raise ValueError('main에서만 승격합니다.')
        publish(sys.argv[1], os.environ['GITHUB_SHA'])
    except Exception as error:
        sys.exit(f'오류: {error}')
