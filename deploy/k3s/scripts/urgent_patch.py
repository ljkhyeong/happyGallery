"""main의 신뢰한 코드에서만 긴급 이미지 PR을 작성하고 CI 완료 후 재검사한다."""
import json
import os
from pathlib import Path
import re
import sys

from infra_security import BASE, reference, review
from renovate_policy import IMAGE, INFRA_IMAGES, git, image_patch
from trivy_issues import GitHub, REPOSITORY

PREFIX = 'codex/work-critical-'


def create(api, plan, base):
    if api.main_sha() != base or api.api('git/ref/heads/gitops-production')['object']['sha'] != plan['revision']:
        raise ValueError('검사 이후 main 또는 GitOps 변경')
    for name, tag in plan['images'].items():
        match = IMAGE.fullmatch(tag)
        if not match or not match['digest'] or match['repo'] != INFRA_IMAGES[name]:
            raise ValueError('긴급 패치 이미지 오류')
        path = BASE + name + '.yaml'
        before = Path(path).read_text()
        old = reference(name, before)[0]
        after = before.replace(old, tag)
        image_patch(name, before, after)
        branch = f'{PREFIX}{name}-{base[:12]}'
        if pulls(api, branch):
            print(f'{name} 긴급 PR 대기 중')
            continue
        title = f'Fix: {name} CRITICAL 해소를 위해 {tag.split("@")[0]} 적용'
        tree = api.api('git/trees', 'POST', {'base_tree': git('.', 'rev-parse', 'HEAD^{tree}'),
                       'tree': [{'path': path, 'mode': '100644', 'type': 'blob', 'content': after}]})
        commit = api.api('git/commits', 'POST', {'message': title, 'tree': tree['sha'], 'parents': [base]})
        refs = api.api('git/matching-refs/heads/' + branch)
        if not refs:
            api.api('git/refs', 'POST', {'ref': 'refs/heads/' + branch, 'sha': commit['sha']})
        else:
            # PR 생성만 실패한 재시도에서는 같은 트리의 기존 브랜치만 재사용한다.
            ref, = refs
            prior = api.api('git/commits/' + ref['object']['sha'])
            if (ref['ref'] != 'refs/heads/' + branch or prior['tree']['sha'] != tree['sha']
                    or [parent['sha'] for parent in prior['parents']] != [base]):
                raise ValueError('긴급 패치 브랜치 충돌')
        api.api('pulls', 'POST', {'base': 'main', 'head': branch, 'title': title,
                'body': f'GitOps의 `{old}`에서 CRITICAL이 검출됐습니다. 동일 계열 패치의 digest를 고정했습니다.\n\n'
                        'Security Scan에서 후보를 비교했습니다. CI와 고정 이미지 재검사를 통과해야 병합합니다. '
                        '이미지 한 줄 변경으로 문서 변경은 없습니다.'})


def pulls(api, branch):
    return api.api(f"pulls?state=open&base=main&head={REPOSITORY.split('/')[0]}:{branch}")


def merge(api, run, bot):
    branch = run['head_branch']
    if (run['event'] != 'pull_request' or run['conclusion'] != 'success'
            or run['head_repository']['full_name'] != REPOSITORY or run['path'] != '.github/workflows/ci.yml'
            or not re.fullmatch(r'codex/work-critical-[a-z]+-[a-f0-9]{12}', branch)):
        raise ValueError('긴급 PR의 CI 실행 정보 불일치')
    matches = pulls(api, branch)
    if not matches:
        return
    pr, = matches
    head, base = pr['head']['sha'], pr['base']['sha']
    if (pr['user']['login'] != bot or pr['draft'] or pr['head']['repo']['full_name'] != REPOSITORY
            or pr['head']['ref'] != branch or head != run['head_sha'] or base != api.main_sha()
            or base != git('.', 'rev-parse', 'HEAD') or git('.', 'show', '-s', '--format=%P', head) != base
            or git('.', 'diff', '--summary', base, head)):
        raise ValueError('긴급 PR 작성자·커밋·기준 브랜치 확인 필요')
    review(pr, urgent=True)
    if api.main_sha() != base:
        raise ValueError('재검사 중 main 변경')
    result = api.api(f"pulls/{pr['number']}/merge", 'PUT', {'sha': head, 'merge_method': 'merge'})
    if not result['merged']:
        raise ValueError('필수 검사와 브랜치 보호 규칙 확인 필요')


if __name__ == '__main__':
    if os.environ['GITHUB_REPOSITORY'] != REPOSITORY or os.environ['GITHUB_REF'] != 'refs/heads/main':
        sys.exit('정식 저장소 main에서만 실행하세요.')
    if sys.argv[1] == 'create':
        create(GitHub(), json.loads(os.environ['PATCH_PLAN']), os.environ['GITHUB_SHA'])
    elif sys.argv[1] == 'merge':
        merge(GitHub(), json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['workflow_run'],
              os.environ['APP_SLUG'] + '[bot]')
