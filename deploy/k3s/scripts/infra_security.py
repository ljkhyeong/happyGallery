"""Trivy 결과로 대기 중인 인프라 패치만 앞당기고 PR의 고정 이미지도 재검사한다."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from renovate_policy import IMAGE, INFRA_IMAGES, git, image_patch
from trivy_issues import GitHub

DASHBOARD = 'issues/198'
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


def dashboard(api):
    issue = api.api(DASHBOARD)
    if (issue['user']['login'] != 'renovate[bot]' or issue['title'] != 'Dependency Dashboard'
            or issue['state'] != 'open' or 'pull_request' in issue):
        raise ValueError('공식 Renovate Dashboard 확인 실패')
    return issue['body']


def pin(tag):
    result = subprocess.check_output(['docker', 'buildx', 'imagetools', 'inspect', tag],
                                     env={k: v for k, v in os.environ.items() if k != 'GH_TOKEN'}, text=True)
    digest, = re.findall(r'^Digest:\s+(sha256:[a-f0-9]{64})$', result, re.MULTILINE)
    return tag + '@' + digest


def resolved(before, scanned):
    critical = {row[3] for row in before if row[0] == 'CRITICAL'}
    return critical - {row[3] for row in scanned}


def expedite(folder, api):
    from scan_desired import targets
    from trivy_issues import inspect_reports
    revision, images = targets()
    _, errors = inspect_reports(folder, os.environ, images, revision)
    if errors:
        raise ValueError('이번 GitOps 검사 미완료: 패치 요청 보류')
    original = body = dashboard(api)
    failed = []
    urgent = {}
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
            candidate = f"{ref['repo']}:{tag}"
            if critical and os.environ.get('PATCH_APP_CLIENT_ID'):
                candidate = pin(candidate)
            scanned = scan(candidate, all_levels=bool(critical))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as error:
            failed.append(name)
            report(f'{name} 후보 검사 실패 · {type(error).__name__} · 요청 제외')
            continue
        new = {row for row in scanned if row[0] in ('HIGH', 'CRITICAL')}
        fixed = resolved(old, scanned)
        safe = compare(name, old, new)
        if critical:
            report(f'{name} CRITICAL ID {len(critical)}개 중 해소 {len(fixed)}개 · 잔여 {len(critical - fixed)}개')
        if safe and (fixed or (section == 'Awaiting Schedule' and len(new) < len(old))):
            if fixed and os.environ.get('PATCH_APP_CLIENT_ID'):
                urgent[name] = candidate
            else:
                body = body.replace(line, line.replace('[ ]', '[x]', 1))
            report(f'{name} {version} 요청 대상 · ' + ('CRITICAL 긴급' if fixed else '일정 앞당김'))
    if body != original or urgent:
        if (api.main_sha() != os.environ['GITHUB_SHA']
                or api.api('git/ref/heads/gitops-production')['object']['sha'] != revision
                or dashboard(api) != original):
            raise ValueError('검사 중 소스·배포·Dashboard 갱신: 다음 검사로 연기')
        if urgent:
            with open(os.environ['GITHUB_OUTPUT'], 'a') as output:
                print('patches=' + json.dumps({'revision': revision, 'images': urgent}), file=output)
        if body != original:
            api.api(DASHBOARD, 'PATCH', {'body': body})
            print('검증된 패치의 Renovate 우선 요청 완료')
    if failed:
        raise ValueError('인프라 패치 후보 검사 실패: ' + ', '.join(failed))


def review(pr, *, urgent=False):
    old, new = pr['base']['sha'], pr['head']['sha']
    if ((not urgent and pr['user']['login'] != 'renovate[bot]') or pr['base']['repo']['full_name'] != pr['head']['repo']['full_name']
            or not all(re.fullmatch('[a-f0-9]{40}', sha) for sha in (old, new))):
        raise ValueError('인프라 패치 출처 또는 커밋 불일치')
    path, = git('.', 'diff', '--name-only', '--no-renames', old, new, '--').splitlines()
    name = Path(path).stem
    if name not in INFRA_IMAGES or path != BASE + name + '.yaml':
        raise ValueError('인프라 파일 경로 확인 필요')
    left, right = (git('.', 'show', f'{rev}:{path}') for rev in (old, new))
    image_patch(name, left, right)
    before = scan(reference(name, left)[0])
    scanned = scan(reference(name, right)[0], all_levels=urgent)
    if urgent and not resolved(before, scanned):
        raise ValueError('고정 이미지에서 CRITICAL 해소 미확인')
    after = {row for row in scanned if row[0] in ('HIGH', 'CRITICAL')}
    if not compare(name, before, after):
        raise ValueError('신규 CRITICAL·OS 지원 종료 또는 위험 항목 증가: 자동 병합 차단')


if __name__ == '__main__':
    if sys.argv[1] == 'review':
        review(json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())['pull_request'])
    elif sys.argv[1] == 'expedite':
        expedite(Path(sys.argv[2]), GitHub())
    else:
        sys.exit('review 또는 expedite를 지정하세요.')
