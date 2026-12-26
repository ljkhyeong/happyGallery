"""Trivy로 인프라 패치를 검증하고 잔여 CRITICAL의 마이너 후보를 비교한다."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from renovate_policy import IMAGE, INFRA_IMAGES, git, image_patch
from trivy_issues import GitHub

DASHBOARD = 'issues/198'
MANUAL_JOB = '- [ ] <!-- manual job -->Check this box to trigger a request for Renovate to run again on this repository'
BASE = 'deploy/k3s/base/'


def findings(report, *, all_levels=False):
    if (report.get('SchemaVersion') != 2 or report.get('ArtifactType') != 'container_image'
            or not isinstance(report.get('Results'), list) or not report['Results'] or not report.get('Metadata')):
        raise ValueError('Trivy 결과 형식 오류')
    result = set()
    for row in report['Results']:
        if row.get('Secrets'):
            raise ValueError('이미지 비밀값 탐지: 별도 확인 필요')
        for item in row.get('Vulnerabilities') or []:
            if all_levels or item['Severity'] in ('HIGH', 'CRITICAL'):
                result.add((item['Severity'], row['Type'], item['PkgName'], item['VulnerabilityID']))
    if (report['Metadata'].get('OS') or {}).get('EOSL'):
        result.add(('HIGH', 'os', '', 'EOL'))
    return result


def scan(image, *, all_levels=False):
    raw = subprocess.check_output([
        'trivy', 'image', '--image-src', 'remote', '--platform', 'linux/amd64',
        '--timeout', '4m', '--scanners', 'vuln,secret', '--severity',
        'UNKNOWN,LOW,MEDIUM,HIGH,CRITICAL' if all_levels else 'HIGH,CRITICAL',
        '--format', 'json', '--no-progress', image],
        env={k: v for k, v in os.environ.items() if k != 'GH_TOKEN'})
    report = json.loads(raw)
    if report['ArtifactName'] != image:
        raise ValueError('이미지 검사 대상 불일치')
    return findings(report, all_levels=all_levels)


def compare(name, before, after):
    added, removed = after - before, before - after
    critical = any(row[0] == 'CRITICAL' for row in added)
    safe = not critical and ('HIGH', 'os', '', 'EOL') not in added and len(after) <= len(before)
    summary = (f'{name} 위험 항목 {len(before)} → {len(after)}, 해소 {len(removed)}, '
               f'신규 {len(added)}, 신규 CRITICAL {sum(row[0] == "CRITICAL" for row in added)}')
    report(summary)
    return safe


def report(message):
    print(message)
    if 'GITHUB_STEP_SUMMARY' in os.environ:
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as output:
            print('- ' + message, file=output)


def reference(name, text):
    image, = re.findall(r'^ +image: +(\S+)$', text, re.MULTILINE)
    parsed = IMAGE.fullmatch(image)
    if not parsed or parsed['repo'] != INFRA_IMAGES[name]:
        raise ValueError('예상하지 않은 인프라 이미지')
    return parsed


SCAN_ERRORS = (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError)
ACTIONS = {'Awaiting Schedule': 'unschedule', 'Rate-Limited': 'unlimit', 'Pending Status Checks': 'unpend'}


def candidates(body, section='Awaiting Schedule'):
    action = ACTIONS[section]
    waiting = body.partition(f'## {section}\n')[2].split('\n## ', 1)[0]
    for name, repo in INFRA_IMAGES.items():
        topic = repo.replace('/', '-')
        branch = f'-branch=codex/work-renovate-infra-{topic}-patch -->'
        marker = f'<!-- {action}{branch}'
        prefix = f' - [ ] {marker}chore(deps): update {repo} docker tag to '
        for line in waiting.splitlines():
            if not line.startswith(prefix) or body.count(branch) != 1:
                continue
            version = line[len(prefix):].removeprefix('v')
            if re.fullmatch(r'\d+\.\d+\.\d+', version):
                yield name, version, line


def minor_candidates(body, ref):
    """공식 Dashboard의 단일 패키지 마이너만 읽는다. 승인·메이저·다른 이미지 변형은 제외한다."""
    major, minor = map(int, ref['series'].strip('v.').split('.'))
    repo = ref['repo']
    topic = repo.replace('/', '-')
    branch = f'-branch=codex/work-renovate-{topic}-{major}.x -->'
    if body.count(branch) != 1:
        return
    for section, action in ACTIONS.items():
        waiting = body.partition(f'## {section}\n')[2].split('\n## ', 1)[0]
        prefix = f' - [ ] <!-- {action}{branch}chore(deps): update {repo} docker tag to '
        for line in waiting.splitlines():
            if not line.startswith(prefix):
                continue
            version = line[len(prefix):].removeprefix('v')
            if not re.fullmatch(r'[0-9]+[.][0-9]+[.][0-9]+', version):
                continue
            left, middle, _ = map(int, version.split('.'))
            if left == major and middle > minor:
                yield ('v' if ref['series'].startswith('v') else '') + version + (ref['variant'] or '')


def review_minors(body, images, folder, resolved, failed):
    for name in INFRA_IMAGES:
        label = 'infra-' + name
        if label not in images:
            continue
        ref = reference(name, Path(BASE + name + '.yaml').read_text())
        if images[label] != ref[0]:
            continue
        for tag in minor_candidates(body, ref):
            old = findings(json.loads((folder / f'trivy-{label}.json').read_text()))
            remaining = {row[3] for row in old if row[0] == 'CRITICAL'} - resolved.get(name, set())
            if not remaining:
                continue
            image = f"{ref['repo']}:{tag}"
            try:
                scanned = scan(image, all_levels=True)
            except SCAN_ERRORS as error:
                failed.append(image)
                report(f'{image} 마이너 후보 검사 실패 · {type(error).__name__}')
                continue
            new = {row for row in scanned if row[0] in ('HIGH', 'CRITICAL')}
            fixed = remaining - {row[3] for row in scanned}
            safe = compare(image, old, new)
            report(f'{image} 마이너 수동 검토 · 패치 미해소 CRITICAL {len(remaining)}개 중 '
                   f'해소 {len(fixed)}개 · 잔여 {len(remaining - fixed)}개 · '
                   f'신규 HIGH {sum(row[0] == "HIGH" for row in new - old)}개 · '
                   + ('위험 비교 통과' if safe else '위험 비교 미통과'))


def dashboard(api):
    issue = api.api(DASHBOARD)
    if (issue['user']['login'] != 'renovate[bot]' or issue['title'] != 'Dependency Dashboard'
            or issue['state'] != 'open' or 'pull_request' in issue):
        raise ValueError('공식 Renovate Dashboard 확인 실패')
    return issue['body']


def expedite(folder, api):
    from scan_desired import targets
    from trivy_issues import inspect_reports
    revision, images = targets()
    _, errors = inspect_reports(folder, os.environ, images, revision)
    if errors:
        raise ValueError('이번 GitOps 검사 미완료: 패치 요청 보류')
    original = body = dashboard(api)
    failed = []
    resolved = {}
    rerun = False
    pending = ((section, *row) for section in ACTIONS for row in candidates(original, section))
    for section, name, version, line in pending:
        report(f'{name} {version} 대기 사유 · {section}')
        ref = reference(name, Path(BASE + name + '.yaml').read_text())
        label = 'infra-' + name
        if images[label] != ref[0]:
            continue
        series, _, patch = version.rpartition('.')
        if series != ref['series'].strip('v.') or int(patch) <= int(ref['patch']):
            continue
        old = findings(json.loads((folder / f'trivy-{label}.json').read_text()))
        if not old:
            continue
        tag = ref['series'] + patch + (ref['variant'] or '')
        critical = {row[3] for row in old if row[0] == 'CRITICAL'}
        # 다른 패키지에 남거나 등급만 낮아진 ID는 긴급 요청 근거에서 제외한다.
        try:
            scanned = scan(f"{ref['repo']}:{tag}", all_levels=bool(critical))
        except SCAN_ERRORS as error:
            failed.append(name)
            report(f'{name} 후보 검사 실패 · {type(error).__name__} · 요청 제외')
            continue
        new = {row for row in scanned if row[0] in ('HIGH', 'CRITICAL')}
        fixed = critical - {row[3] for row in scanned}
        safe = compare(name, old, new)
        if critical:
            report(f'{name} CRITICAL ID {len(critical)}개 중 해소 {len(fixed)}개 · 잔여 {len(critical - fixed)}개')
        if safe and (fixed or (section == 'Awaiting Schedule' and len(new) < len(old))):
            body = body.replace(line, line.replace('[ ]', '[x]', 1))
            if fixed:
                resolved[name] = fixed
                rerun = True
            report(f'{name} {version} 요청 대상 · ' + ('CRITICAL 긴급' if fixed else '일정 앞당김'))
    review_minors(original, images, folder, resolved, failed)
    if rerun:
        if body.count('<!-- manual job -->') == 1 and MANUAL_JOB in body.splitlines():
            body = body.replace(MANUAL_JOB, MANUAL_JOB.replace('[ ]', '[x]', 1))
            report('CRITICAL 해소 후보 확인 · Renovate 재실행 요청 포함')
        else:
            report('재실행 요청이 이미 있거나 Dashboard 형식이 달라 패치 요청만 반영')
    if body != original:
        if (api.main_sha() != os.environ['GITHUB_SHA']
                or api.api('git/ref/heads/gitops-production')['object']['sha'] != revision
                or dashboard(api) != original):
            raise ValueError('검사 중 소스·배포·Dashboard 갱신: 다음 검사로 연기')
        api.api(DASHBOARD, 'PATCH', {'body': body})
        print('검증된 패치의 Renovate 우선 요청 완료')
    if failed:
        raise ValueError('인프라 업데이트 후보 검사 실패: ' + ', '.join(failed))


def review(pr):
    old, new = pr['base']['sha'], pr['head']['sha']
    if (pr['user']['login'] != 'renovate[bot]' or pr['base']['repo']['full_name'] != pr['head']['repo']['full_name']
            or not all(re.fullmatch('[a-f0-9]{40}', sha) for sha in (old, new))):
        raise ValueError('공식 Renovate 인프라 패치만 허용')
    path, = git('.', 'diff', '--name-only', '--no-renames', old, new, '--').splitlines()
    name = Path(path).stem
    if name not in INFRA_IMAGES or path != BASE + name + '.yaml':
        raise ValueError('인프라 파일 경로 확인 필요')
    left, right = (git('.', 'show', f'{rev}:{path}') for rev in (old, new))
    image_patch(name, left, right)
    before, after = (scan(reference(name, text)[0]) for text in (left, right))
    if not compare(name, before, after):
        raise ValueError('신규 CRITICAL·OS 지원 종료 또는 위험 항목 증가: 자동 병합 차단')


if __name__ == '__main__':
    if sys.argv[1] == 'review':
        review(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['pull_request'])
    elif sys.argv[1] == 'expedite':
        expedite(Path(sys.argv[2]), GitHub())
    else:
        sys.exit('review 또는 expedite를 지정하세요.')
