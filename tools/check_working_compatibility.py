"""사용자 인덱스를 보존하면서 미커밋·새 파일의 배포 호환성을 검사한다."""
import os
from pathlib import Path
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy/k3s/scripts'))
import rolling_release
from ops_common import git


def check(root, base):
    with tempfile.TemporaryDirectory(prefix='happygallery-compatibility-') as folder:
        env = {'GIT_INDEX_FILE': folder + '/index'}
        def command(*args):
            return git(root, *args, env=env)
        command('read-tree', 'HEAD')
        paths = [path for path in rolling_release.COMPATIBILITY_PATHS if (Path(root) / path).exists() or command('ls-files', '--', path)]
        if paths:
            command('add', '-A', '--', *paths)
        tree = command('write-tree')
        base_commit = command('rev-parse', '--verify', base + '^{commit}')
        changed = rolling_release.git_diff_paths(root, base_commit, tree)
        if changed:
            rolling_release.validate_source_compatibility(root, base_commit, tree, changed)


if __name__ == '__main__':
    try:
        check(os.getcwd(), sys.argv[1])
        print('작업 트리 배포 소스 호환성 통과 (운영 기준 비교는 CI에서 재검증)')
    except Exception as error:
        sys.exit(str(error))
