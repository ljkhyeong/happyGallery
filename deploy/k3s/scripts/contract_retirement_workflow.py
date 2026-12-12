"""수동 워크플로의 입력·산출물·브랜치 갱신을 검증한다."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import sys

from contract_retirement import OPENAPI_PATH, RETIREMENT_PATH
from ops_common import git, run
from prepare_contract_retirement import QUESTIONS, collect_removals, prepare, validate_candidate
import rolling_release

CLIENT_DIRECTORY = 'frontend/src/generated/api'
GENERATED_PATHS = (RETIREMENT_PATH, OPENAPI_PATH, CLIENT_DIRECTORY)


def validate_inputs(inputs):
    branch = inputs.get('target_branch', '')
    if (not re.fullmatch(r'codex/work-[A-Za-z0-9._/-]+', branch)
            or run('git', 'check-ref-format', 'refs/heads/' + branch, check=False).returncode):
        raise ValueError('대상은 codex/work-* 작업 브랜치여야 합니다.')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', inputs.get('name', '')):
        raise ValueError('전환 이름은 영문 소문자·숫자·하이픈으로 1~40자 입력하세요.')
    for field in QUESTIONS:
        value = inputs.get(field)
        if not isinstance(value, str) or not value.strip() or len(value) > 10000:
            raise ValueError(f'{field}: 검토 근거를 1~10000자로 입력하세요.')
    return branch


def inspect_pull_request(repository, inputs, baseline, api=None):
    branch = validate_inputs(inputs)
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repository):
        raise ValueError('저장소 이름이 올바르지 않습니다.')
    if api is None:
        def api(path):
            return json.loads(run('gh', 'api', path).stdout)
    owner = repository.split('/')[0]
    path = f'repos/{repository}/pulls?state=open&base=main&head={owner}:{branch}&per_page=100'
    # branch에는 URL query 구분자를 허용하지 않는다.
    matches = [pr for pr in api(path)
               if pr['head']['ref'] == branch and pr['head']['repo']
               and pr['head']['repo']['full_name'] == repository
               and pr['base']['ref'] == 'main'
               and pr['base']['repo']['full_name'] == repository]
    if len(matches) != 1:
        raise ValueError('같은 저장소의 작업 브랜치에서 main으로 열린 PR이 하나 있어야 합니다.')
    pr = matches[0]
    if pr['base']['sha'] != baseline:
        raise ValueError('main이 변경됐습니다. 최신 main에서 워크플로를 다시 실행하세요.')
    head = pr['head']['sha']
    if not re.fullmatch('[a-f0-9]{40}', head):
        raise ValueError('PR 기준 SHA가 올바르지 않습니다.')
    return branch, head, pr['number']


def require_current_main(repository, baseline):
    if run('git', '-C', str(repository), 'merge-base', '--is-ancestor', baseline, 'HEAD', check=False).returncode:
        raise ValueError('대상 브랜치에 최신 main을 먼저 merge 또는 rebase하세요.')


def generate_patch(repository, baseline, inputs, destination):
    validate_inputs(inputs)
    require_current_main(repository, baseline)
    answers = iter(inputs[field] for field in QUESTIONS)
    review = prepare(repository, baseline, inputs['name'], prompt=lambda _: next(answers))
    git(repository, 'add', '-A', '--', *GENERATED_PATHS)
    patch = run('git', '-C', str(repository), 'diff', '--cached', '--binary', '--', *GENERATED_PATHS).stdout
    if not patch:
        raise ValueError('생성한 변경이 없습니다.')
    Path(destination).write_text(patch)
    return review


def apply_patch(repository, patch):
    if git(repository, 'status', '--porcelain'):
        raise ValueError('게시 작업 폴더는 변경이 없는 상태여야 합니다.')
    git(repository, 'apply', '--index', '--whitespace=error', str(Path(patch).resolve()))
    paths = git(repository, 'diff', '--cached', '--name-only', '-z').rstrip('\0').split('\0')
    if RETIREMENT_PATH not in paths:
        raise ValueError('산출물에 계약 폐기 기록이 없습니다.')
    for path in paths:
        allowed = path in (RETIREMENT_PATH, OPENAPI_PATH) or (
            path.startswith(CLIENT_DIRECTORY + '/') and path.endswith('.ts'))
        if not allowed:
            raise ValueError('생성 파일 외의 변경은 게시할 수 없습니다: ' + path)
        entry = git(repository, 'ls-files', '--stage', '--', path)
        # 삭제된 client는 허용하되 symlink·실행 파일은 허용하지 않는다.
        if entry and not entry.startswith('100644 '):
            raise ValueError('생성 파일은 일반 파일이어야 합니다: ' + path)
    if any(not (Path(repository) / path).is_file() for path in (RETIREMENT_PATH, OPENAPI_PATH)):
        raise ValueError('검토 기록과 OpenAPI 파일은 삭제할 수 없습니다.')
    return paths


def commit_patch(repository, baseline, expected, inputs, patch):
    validate_inputs(inputs)
    if git(repository, 'rev-parse', 'HEAD') != expected:
        raise ValueError('검증한 PR head와 게시 작업 폴더가 다릅니다.')
    require_current_main(repository, baseline)
    apply_patch(repository, patch)
    review = json.loads((Path(repository) / RETIREMENT_PATH).read_text())
    if review.get('baseline') != baseline or not re.fullmatch(r'\d{8}-' + re.escape(inputs['name']), review.get('id', '')):
        raise ValueError('산출물의 기준 커밋 또는 전환 이름이 입력과 다릅니다.')
    if any(review.get(field) != inputs[field].strip() for field in QUESTIONS):
        raise ValueError('산출물의 검토 근거가 입력과 다릅니다.')
    documents, removals = collect_removals(repository, baseline)
    if review.get('removals') != removals:
        raise ValueError('산출물의 폐기 대상이 실제 변경과 다릅니다.')
    validate_candidate(repository, review, documents)
    git(repository, '-c', 'core.hooksPath=/dev/null', '-c', 'user.name=github-actions[bot]',
        '-c', 'user.email=41898282+github-actions[bot]@users.noreply.github.com',
        '-c', 'commit.gpgsign=false', 'commit', '-m', 'Chore: 계약 폐기 검토 기록과 생성 계약 갱신')
    head = git(repository, 'rev-parse', 'HEAD')
    # SQL 등 생성 기록으로 허용하지 않는 변경도 게시 전에 차단한다.
    rolling_release.check_source(repository, baseline, head)
    return head


def push_commit(repository, remote, branch, expected, token=None):
    validate_inputs({'target_branch': branch, 'name': 'publish',
                     **{field: '게시 범위 확인' for field in QUESTIONS}})
    if git(repository, 'rev-parse', 'HEAD^') != expected:
        raise ValueError('새 커밋은 검증한 PR head의 직접 후속 커밋이어야 합니다.')
    environment = {'GIT_TERMINAL_PROMPT': '0'}
    if token:
        if not remote.startswith('https://github.com/'):
            raise ValueError('게시 토큰은 GitHub HTTPS 주소에서만 사용합니다.')
        encoded = base64.b64encode(('x-access-token:' + token).encode()).decode()
        environment.update({'GIT_CONFIG_COUNT': '1',
                            'GIT_CONFIG_KEY_0': 'http.https://github.com/.extraheader',
                            'GIT_CONFIG_VALUE_0': 'AUTHORIZATION: basic ' + encoded})
    # 정확히 검증한 head일 때만 원자적으로 갱신한다. 다른 작업자의 새 커밋은 덮어쓰지 않는다.
    git(repository, '-c', 'core.hooksPath=/dev/null', 'push',
        '--force-with-lease=refs/heads/' + branch + ':' + expected,
        remote, 'HEAD:refs/heads/' + branch, env=environment)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['inspect', 'prepare', 'publish'])
    parser.add_argument('--repository', default='.')
    parser.add_argument('--baseline', required=True)
    parser.add_argument('--expected')
    parser.add_argument('--patch')
    args = parser.parse_args()
    try:
        inputs = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['inputs']
        if os.environ.get('GITHUB_REF') != 'refs/heads/main':
            raise ValueError('Run workflow의 실행 브랜치는 main을 선택하세요.')
        if not re.fullmatch('[a-f0-9]{40}', args.baseline):
            raise ValueError('기준 SHA가 올바르지 않습니다.')
        repository_name = os.environ['GITHUB_REPOSITORY']
        if args.command == 'inspect':
            branch, head, number = inspect_pull_request(repository_name, inputs, args.baseline)
            with open(os.environ['GITHUB_OUTPUT'], 'a') as stream:
                stream.write(f'branch={branch}\nhead={head}\npr={number}\n')
        elif args.command == 'prepare':
            generate_patch(args.repository, args.baseline, inputs, args.patch)
        else:
            branch, current, number = inspect_pull_request(repository_name, inputs, args.baseline)
            if current != args.expected:
                raise ValueError('생성 중 PR에 새 커밋이 추가됐습니다. 최신 버전에서 다시 실행하세요.')
            token = os.environ.get('CONTRACT_RETIREMENT_PUSH_TOKEN')
            if not token:
                raise ValueError('CONTRACT_RETIREMENT_PUSH_TOKEN 저장소 Secret을 설정하세요.')
            head = commit_patch(args.repository, args.baseline, args.expected, inputs, args.patch)
            push_commit(args.repository, f'https://github.com/{repository_name}.git', branch, args.expected, token)
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as stream:
                stream.write(f'## 계약 폐기 기록 생성 완료\n\nPR #{number}의 `{branch}`에 `{head}`를 커밋했습니다. '
                             'PR의 기존 CI 결과와 생성된 diff를 확인하세요.\n')
    except (ValueError, RuntimeError, KeyError) as error:
        sys.exit('계약 폐기 기록 생성 중단: ' + str(error))


if __name__ == '__main__':
    main()
