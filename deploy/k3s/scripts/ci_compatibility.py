"""CI에서 PR 기준 또는 마지막 GitOps 승격 소스와 호환성을 비교한다."""
import json
import os
import re
import sys
from ops_common import git, run
import rolling_release


def api(path):
    return json.loads(run('gh', 'api', '--paginate', '--slurp', path).stdout)


def baseline(event, production, repository, api=api, published_source=None):
    if 'pull_request' in event:
        return event['pull_request']['base']['sha']
    if production and published_source:
        if not re.fullmatch('[a-f0-9]{40}', published_source):
            raise ValueError('GitOps 배포 소스 SHA가 올바르지 않습니다.')
        return published_source
    before = event.get('before', '')
    if not production and re.fullmatch('[a-f0-9]{40}', before) and before != '0' * 40:
        return before
    runs = [run for page in api(f'repos/{repository}/actions/workflows/production.yml/runs?branch=main&status=success&per_page=100') for run in page['workflow_runs']]
    for entry in sorted(runs, key=lambda item: item['updated_at'], reverse=True):
        jobs = [job for page in api(f'repos/{repository}/actions/runs/{entry["id"]}/jobs?per_page=100') for job in page['jobs']]
        if any(job['name'] == 'Roll out production' and job['conclusion'] == 'success' for job in jobs):
            return entry['head_sha']
    raise ValueError('성공한 운영 배포 이력이 없습니다. 최초 배포 기준을 별도로 확인하세요.')


if __name__ == '__main__':
    try:
        with open(os.environ['GITHUB_EVENT_PATH']) as stream:
            event = json.load(stream)
        production = os.environ.get('PRODUCTION_RELEASE') == 'true'
        published = None
        if production and 'pull_request' not in event and run('git', 'show-ref', '--verify', '--quiet', 'refs/remotes/origin/gitops-production', check=False).returncode == 0:
            published = json.loads(git('.', 'show', 'refs/remotes/origin/gitops-production:production/release.json'))['source_sha']
        base = baseline(event, production, os.environ['GITHUB_REPOSITORY'], published_source=published)
        head = os.environ['GITHUB_SHA']
        reset = rolling_release.check_source('.', base, head)
        print(f'배포 소스 호환성 통과: {base} → {head}')
        if reset:
            print(f'스키마 초기화 release({reset}): 서버 배포에 HAPPYGALLERY_SCHEMA_RESET 확인이 필요합니다.')
    except Exception as error:
        sys.exit(f'오류: {error}')
