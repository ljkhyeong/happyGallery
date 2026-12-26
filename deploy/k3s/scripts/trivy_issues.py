"""정기 이미지·npm 검사의 미해결 발견사항과 검사 장애를 GitHub 이슈로 추적한다."""
import argparse
import base64
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zlib
from collections import Counter


REPOSITORY = 'ljkhyeong/happyGallery'
COMPONENTS = {'backend': 'app', 'frontend': 'frontend'}
IMAGE_LEVELS = ('HIGH', 'CRITICAL')
RANK = {level: rank for rank, level in enumerate(('INFO', 'LOW', 'MODERATE', *IMAGE_LEVELS))}
STATE_CHUNK = 40000
PREFIX = '<!-- happygallery-trivy-'
TITLES = {'audit': '[보안 검사] 프론트엔드 npm 의존성 취약점',
          'findings': '[보안 검사] GitOps·후보 이미지의 미해결 취약점',
          'critical': '[긴급 보안] GitOps 이미지 CRITICAL 대응',
          'source': '[보안 검사] 소스 비밀값 탐지',
          'workflow': '[보안 검사] Security Scan 실행 실패',
          'errors': '[보안 검사] 정기 이미지 검사 미완료'}


def cell(value):
    # 외부 패키지 정보로 Markdown 표·멘션·HTML이 삽입되지 않게 한다.
    return html.escape(str(value)[:300]).replace('@', '&#64;').replace('|', '&#124;').replace('`', '&#96;').replace('\n', ' ').replace('\r', ' ')


def key(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode()).hexdigest()


def redact(report):
    # 원문이나 해당 소스 줄이 artifact에 포함되지 않도록 탐지 규칙과 등급만 보관한다.
    if report.exists():
        raw = report.read_text()
        report.unlink()
        data = json.loads(raw)
        # 이미지 환경 변수와 빌드 이력은 검사 결과 요약에 필요하지 않다.
        if isinstance(data.get('Metadata'), dict):
            data['Metadata'] = {'OS': data['Metadata'].get('OS')}
        for result in data.get('Results') or []:
            if result.get('Secrets'):
                result['Secrets'] = [{'Severity': item['Severity'], 'RuleID': item['RuleID']}
                                     for item in result['Secrets']]
        report.write_text(json.dumps(data))


def record(folder, env):
    for name in COMPONENTS:
        redact(Path(folder) / f'trivy-{name}.json')
    status = {name: env.get(name.upper() + '_OUTCOME', 'skipped') for name in COMPONENTS}
    data = {'schema': 1, 'source_sha': env['GITHUB_SHA'], 'run_id': env['GITHUB_RUN_ID'],
            'outcomes': status}
    (Path(folder) / 'trivy-scan-status.json').write_text(json.dumps(data))


def inspect_reports(folder, env, expected=None, revision=None):
    if expected is None:
        expected = {name: f'happygallery-{image}:candidate' for name, image in COMPONENTS.items()}
    findings, errors = {}, {}
    try:
        status = json.loads((folder / 'trivy-scan-status.json').read_text())
        if (status.get('schema') != 1 or status.get('source_sha') != env['GITHUB_SHA'] or
                status.get('run_id') != env['GITHUB_RUN_ID'] or status.get('revision') != revision):
            raise ValueError('검사 출처 불일치')
    except (OSError, ValueError, AttributeError):
        return {}, {'status': '이번 실행의 검사 상태 기록이 없거나 유효하지 않습니다.'}

    for name, image in expected.items():
        try:
            report = json.loads((folder / f'trivy-{name}.json').read_text())
            if (report.get('SchemaVersion') != 2 or report.get('ArtifactType') != 'container_image' or
                    report.get('ArtifactName') != image or
                    not isinstance(report.get('Metadata'), dict) or not isinstance(report.get('Results'), list)):
                raise ValueError('보고서 형식 오류')
            entries = {}
            for result in report['Results']:
                for finding in result.get('Vulnerabilities') or []:
                    severity = finding['Severity']
                    if severity not in IMAGE_LEVELS:
                        continue
                    package, cve = finding['PkgName'], finding['VulnerabilityID']
                    identity = key(name, 'vulnerability', result.get('Type', ''), package, cve)
                    old = entries.get(identity)
                    current = finding['InstalledVersion']
                    fixed = finding.get('FixedVersion') or '수정 버전 미공개'
                    versions = sorted(set(old['versions'] if old else []) | {current})
                    fixes = sorted(set(old['fixes'] if old else []) | {fixed})
                    item = {'severity': severity, 'count': 1, 'versions': versions, 'fixes': fixes,
                            'detail': f'{name} | {cell(cve)} | {cell(package)} | {cell(", ".join(versions))} | {cell(", ".join(fixes))}'}
                    if old:
                        item['count'] += old['count']
                        item['severity'] = max((severity, old['severity']), key=RANK.get)
                    entries[identity] = item
                for finding in result.get('Secrets') or []:
                    severity = finding['Severity']
                    if severity not in IMAGE_LEVELS:
                        continue
                    rule = finding['RuleID']
                    identity = key(name, 'secret', rule)
                    old = entries.get(identity)
                    entries[identity] = {'severity': max((severity, old['severity']), key=RANK.get) if old else severity,
                                         'count': old['count'] + 1 if old else 1,
                                         'detail': f'{name} | 비밀값 탐지 | {cell(rule)} | 원문 비공개 | 제거·키 회전 검토'}
            operating_system = report['Metadata'].get('OS') or {}
            if not isinstance(operating_system, dict) or not isinstance(operating_system.get('EOSL', False), bool):
                raise ValueError('OS 검사 결과 형식 오류')
            if operating_system.get('EOSL') is True:
                entries[key(name, 'eol')] = {'severity': 'HIGH', 'count': 1,
                                             'detail': f'{name} | OS 지원 종료 | 기반 OS | — | 지원 버전으로 전환'}
            outcome = status['outcomes'].get(name)
            if outcome not in ('success', 'failure') or (outcome == 'failure' and not entries):
                errors[name] = f'{name}: 검사 실행이 실패했거나 완료되지 않았습니다.'
            for entry in entries.values():
                entry['image'] = name
            findings.update(entries)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            errors[name] = f'{name}: 보고서가 없거나 형식이 유효하지 않습니다.'
    return findings, errors


class GitHub:
    def api(self, path, method='GET', data=None, paginate=False):
        command = ['gh', 'api', '--method', method, f'repos/{REPOSITORY}/{path}']
        if paginate:
            command += ['--paginate', '--slurp']
        if data is not None:
            command += ['--input', '-']
        result = subprocess.run(command, input=json.dumps(data) if data is not None else None,
                                text=True, capture_output=True, check=True)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def main_sha(self):
        return self.api('git/ref/heads/main')['object']['sha']

    def issues(self):
        pages = self.api('issues?state=all&creator=github-actions%5Bbot%5D&per_page=100', paginate=True)
        return [issue for page in pages for issue in page if 'pull_request' not in issue and
                issue.get('user', {}).get('login') == 'github-actions[bot]']


def encode_state(state):
    raw = json.dumps(state, sort_keys=True, separators=(',', ':')).encode()
    return base64.b64encode(zlib.compress(raw)).decode()


def previous(issue, api=None):
    match = re.search(r'<!-- happygallery-trivy-state:(z:)?([A-Za-z0-9+/=]+) -->', issue.get('body') or '')
    if not match:
        raise ValueError('기존 자동 이슈의 상태 기록이 없어 갱신·종료를 중단합니다.')
    raw = base64.b64decode(match[2], validate=True)
    try:
        # 기존 이슈는 압축하지 않은 JSON을 사용한다.
        state = json.loads(zlib.decompress(raw) if match[1] else raw)
        if isinstance(state, dict) and state.get('schema') == 2:
            chunks = []
            for number in state['comments']:
                if type(number) is not int:
                    raise ValueError('상태 댓글 번호가 유효하지 않습니다.')
                comment = api.api(f'issues/comments/{number}')
                part = re.search(r'<!-- happygallery-trivy-part:([A-Za-z0-9+/=]+) -->', comment['body'])
                if not part or comment['issue_url'].split('/')[-1] != str(issue['number']):
                    raise ValueError('상태 댓글이 유효하지 않습니다.')
                chunks.append(part[1])
            encoded = ''.join(chunks)
            if hashlib.sha256(encoded.encode()).hexdigest() != state['digest']:
                raise ValueError('상태 댓글의 내용이 변경됐습니다.')
            state['items'] = json.loads(zlib.decompress(base64.b64decode(encoded, validate=True)))
    except (zlib.error, KeyError, TypeError) as error:
        raise ValueError('자동 이슈의 상태 기록을 읽을 수 없습니다.') from error
    if (not isinstance(state, dict) or state.get('schema') not in (1, 2) or not isinstance(state.get('items'), dict) or
            not isinstance(state.get('run_number'), int)):
        raise ValueError('기존 자동 이슈의 상태 기록이 유효하지 않습니다.')
    for identity, item in state['items'].items():
        if (not re.fullmatch('[a-f0-9]{64}', identity) or not isinstance(item, dict) or item.get('severity') not in RANK or
                not isinstance(item.get('count'), int) or item['count'] < 1):
            raise ValueError('기존 자동 이슈의 발견사항 상태가 유효하지 않습니다.')
    return state


def update_issue(api, issue, kind, items, observation, details):
    prior = observation['prior'].get(kind, {})
    old = prior.get('items', {})
    new = {identity: {'severity': item['severity'], 'count': item['count']} for identity, item in items.items()}
    added = new.keys() - old.keys()
    increased = {key for key in new.keys() & old.keys()
                 if RANK[new[key]['severity']] > RANK[old[key]['severity']] or new[key]['count'] > old[key]['count']}
    notify = bool(added or increased)
    if kind == 'findings':
        delta = (f"직전 유효 검사 대비 신규 {len(added)}건 · 증가 {len(increased)}건 · "
                 f"기존 유지 {len(new) - len(added) - len(increased)}건 · 해소 {len(old.keys() - new.keys())}건")
        details = delta + '\n\n' + details
        if 'GITHUB_STEP_SUMMARY' in os.environ:
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as output:
                print('- ' + delta, file=output)
    state = {'schema': 1, 'run_number': observation['run_number'], 'items': new}
    encoded = encode_state(state)
    scope = ('frontend/package-lock.json 기준입니다.' if kind == 'audit' else
             '소스 검사 로그에서 파일과 규칙을 확인하세요.' if kind == 'source' else
             '실패 작업과 실행 로그를 확인하세요.' if kind == 'workflow' else
             'GitOps 선언 기준입니다. 실제 Pod의 노출 여부를 확인하세요.' if kind == 'critical' else
             'GitOps 선언과 후보 이미지 기준입니다. 실행 중인 Pod는 별도로 확인하세요.')
    body = (f'{PREFIX}{kind}:v1 -->\n'
            f'이 이슈는 정기 Security Scan이 관리합니다. {scope}\n\n'
            + (details if items else '최신 검사에서 이 항목이 해소됐습니다.')
            + '\n\n' + observation['text'])
    created = False
    if len(encoded) > STATE_CHUNK:
        # 댓글을 모두 저장한 뒤에만 본문의 참조를 교체한다.
        if not issue:
            initial = encode_state({**state, 'items': {}})
            issue = api.api('issues', 'POST', {'title': TITLES[kind], 'body':
                            body + f'\n\n상태 저장 중입니다.\n<!-- happygallery-trivy-state:z:{initial} -->'})
            created = True
        payload = encode_state(new)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        comments = prior.get('comments', []) if prior.get('digest') == digest else []
        if not comments:
            for start in range(0, len(payload), STATE_CHUNK):
                chunk = payload[start:start + STATE_CHUNK]
                comment = api.api(f'issues/{issue["number"]}/comments', 'POST',
                                  {'body': f'자동 비교용 상태 {len(comments) + 1} (수정·삭제 금지)\n'
                                           f'<!-- happygallery-trivy-part:{chunk} -->'})
                comments.append(comment['id'])
        encoded = encode_state({'schema': 2, 'run_number': state['run_number'],
                                'comments': comments, 'digest': digest})
    body += f'\n\n<!-- happygallery-trivy-state:z:{encoded} -->'
    if not items:
        if issue:
            if issue['state'] == 'open':
                api.api(f'issues/{issue["number"]}/comments', 'POST',
                        {'body': '해당 검사가 정상 완료되어 이 항목을 종료합니다. 운영 배포 완료를 의미하지 않습니다.\n\n' + observation['text']})
            # 종료 시에도 최신 실행 번호를 보존해 이전 검사 재시도의 재개방을 막는다.
            api.api(f'issues/{issue["number"]}', 'PATCH', {'body': body, 'state': 'closed', 'state_reason': 'completed'})
        return
    if not issue:
        api.api('issues', 'POST', {'title': TITLES[kind], 'body': body})
    else:
        api.api(f'issues/{issue["number"]}', 'PATCH', {'body': body, 'state': 'open'})
        if not created and (notify or issue['state'] == 'closed'):
            api.api(f'issues/{issue["number"]}/comments', 'POST',
                    {'body': '새 발견사항·심각도 상승·재발을 확인했습니다. 최신 내용은 이슈 본문을 확인하세요.\n\n' + observation['text']})


def summarize(findings):
    counts = Counter((item['image'], item['severity']) for item in findings.values())
    totals = Counter(item['severity'] for item in findings.values())
    lines = [f"전체 {len(findings)}개 (OS 지원 종료 포함)", '',
             '| 이미지 | CRITICAL | HIGH |', '| --- | ---: | ---: |']
    for image in sorted({item['image'] for item in findings.values()}):
        lines.append(f"| {cell(image)} | {counts[image, 'CRITICAL']} | {counts[image, 'HIGH']} |")
    lines.extend([f"| 합계 | {totals['CRITICAL']} | {totals['HIGH']} |", '',
                  '| 이미지 | 발견 항목 | 패키지·규칙 | 설치 버전 | 수정 버전·조치 | 심각도 | 건수 |',
                  '| --- | --- | --- | --- | --- | --- | --- |'])
    size = 0
    ordered = sorted(findings.values(), key=lambda item: (-RANK[item['severity']], item['detail']))
    for index, item in enumerate(ordered):
        row = f"| {item['detail']} | {item['severity']} | {item['count']} |"
        size += len(row.encode()) + 1
        if index == 100 or size > 18000:
            lines.append('\n일부 항목만 표시합니다. 전체 결과는 실행 보고서에서 확인하세요.')
            break
        lines.append(row)
    return '\n'.join(lines)


def audit_findings(folder, result):
    report = json.loads((folder / 'npm-audit.json').read_text())
    if not isinstance(report, dict):
        raise ValueError('npm 감사 보고서가 유효하지 않습니다.')
    packages = report.get('vulnerabilities')
    if report.get('auditReportVersion') != 2 or 'error' in report or not isinstance(packages, dict):
        raise ValueError('npm 감사 보고서가 유효하지 않습니다.')
    counts = Counter()
    items = {}
    for name, package in packages.items():
        severity = package['severity'].upper()
        if (severity not in RANK or package['name'] != name
                or not isinstance(package['via'], list) or not package['via']):
            raise ValueError('npm 패키지 정보가 유효하지 않습니다.')
        counts[severity] += 1
        # 간접 영향은 패키지 합계에 포함하고, 알림은 실제 권고별로 비교한다.
        for advisory in package['via']:
            if isinstance(advisory, str):
                continue
            level = advisory['severity'].upper()
            if level not in RANK:
                raise ValueError('npm 보안 권고의 심각도가 유효하지 않습니다.')
            identity = key('npm', name, advisory['source'])
            items[identity] = {'severity': level, 'count': 1,
                               'detail': f"| {level} | {cell(name)} | {cell(advisory['range'])} | {cell(advisory['url'])} |"}
    summary = report['metadata']['vulnerabilities']
    expected = 'failure' if counts['HIGH'] or counts['CRITICAL'] else 'success'
    if (result != expected or summary['total'] != len(packages) or (packages and not items)
            or any(summary[level.lower()] != counts[level] for level in RANK)):
        raise ValueError('npm 감사 결과와 집계가 일치하지 않아 기존 이슈를 보존합니다.')
    totals = ' · '.join(f'{level} {counts[level]}' for level in reversed(RANK))
    lines = [f'간접 영향 포함 {len(packages)}개 패키지 ({totals})', '',
             '| 심각도 | 패키지 | 영향 버전 | 보안 권고 |', '| --- | --- | --- | --- |']
    ordered = sorted(items.values(), key=lambda item: (-RANK[item['severity']], item['detail']))
    size = 0
    for item in ordered:
        size += len(item['detail'].encode()) + 1
        if size > 18000:
            lines.append('\n전체 권고는 실행 보고서에서 확인하세요.')
            break
        lines.append(item['detail'])
    return items, '\n'.join(lines)


def mark_detection(env, name):
    # 검증된 이번 실행의 보고서만 작업 실패 사유로 인정한다.
    if env.get('GITHUB_OUTPUT'):
        with open(env['GITHUB_OUTPUT'], 'a') as output:
            print(f'{name}=true', file=output)


def synchronize(api, folder, env, audit=False, workflow=False):
    if (env.get('GITHUB_REPOSITORY') != REPOSITORY or env.get('GITHUB_REF') != 'refs/heads/main' or
            env.get('GITHUB_EVENT_NAME') not in ('schedule', 'workflow_dispatch')):
        raise ValueError('정식 저장소 main의 정기·수동 Security Scan에서만 이슈를 갱신합니다.')
    sha, run_id = env['GITHUB_SHA'], env['GITHUB_RUN_ID']
    run_number = int(env['GITHUB_RUN_NUMBER'])
    if not re.fullmatch('[a-f0-9]{40}', sha) or not run_id.isdigit() or run_number < 1:
        raise ValueError('검사 실행 정보가 유효하지 않습니다.')
    if not workflow and api.main_sha() != sha:
        print('main이 변경되어 이전 소스의 결과로 이슈를 갱신하지 않습니다.')
        return
    managed = {}
    issues = api.issues()
    kinds = ('workflow', 'source') if workflow else ('audit',) if audit else ('findings', 'errors', 'critical')
    for kind in kinds:
        matches = [issue for issue in issues if f'{PREFIX}{kind}:v1 -->' in (issue.get('body') or '')]
        if len(matches) > 1:
            raise ValueError('같은 종류의 자동 이슈가 중복되어 수동 확인이 필요합니다.')
        managed[kind] = matches[0] if matches else None
    # 이전 실행 재시도가 최신 실행의 해결·발견 상태를 덮어쓰지 않게 한다.
    prior = {kind: previous(issue, api) for kind, issue in managed.items() if issue}
    for state in prior.values():
        if state['run_number'] > run_number:
            print('더 최신 정기 검사 결과가 있어 이슈를 갱신하지 않습니다.')
            return
    observation = {'run_number': run_number, 'prior': prior,
                   'text': f'검사 소스: `{sha}`\n\n[검사 실행·원본 보고서](https://github.com/{REPOSITORY}/actions/runs/{run_id})'}
    if workflow:
        jobs = json.loads(env['SCAN_JOBS'])
        if api.main_sha() != sha or any(job['result'] in ('cancelled', 'skipped') for job in jobs.values()):
            return
        reports = jobs.get('report', {}).get('outputs', {})
        detected = {name for name in ('candidate', 'desired', 'audit') if reports.get(name) == 'true'}
        source = jobs.get('source-secrets', {})
        if source.get('result') == 'failure' and source.get('outputs', {}).get('detected') == 'true':
            detected.add('source-secrets')
            update_issue(api, managed['source'], 'source', {key('source'): {'severity': 'HIGH', 'count': 1}},
                         observation, '소스에서 비밀값을 탐지했습니다. 노출 범위와 키 교체 필요성을 확인하세요.')
        elif source.get('result') == 'success':
            update_issue(api, managed['source'], 'source', {}, observation, '')
        failed = sorted(name for name, job in jobs.items() if job['result'] == 'failure' and name not in detected)
        items = {key(name): {'severity': 'HIGH', 'count': 1} for name in failed}
        details = '실패 작업 · ' + ', '.join(failed) + '\n\n보고서 누락·검사 도구·후속 처리 오류를 실행 로그에서 확인하세요.'
        update_issue(api, managed['workflow'], 'workflow', items, observation, details)
        return
    if audit:
        items, details = audit_findings(folder, env['AUDIT_RESULT'])
        if env['AUDIT_RESULT'] == 'failure':
            mark_detection(env, 'audit')
        update_issue(api, managed['audit'], 'audit', items, observation, details)
        return
    findings, errors = inspect_reports(folder, env)
    if findings and not errors:
        mark_detection(env, 'candidate')
    if env.get('CHECK_DESIRED') == 'true':
        from scan_desired import targets
        revision, expected = targets()
        deployed, missing = inspect_reports(folder / 'desired', env, expected, revision)
        observation['text'] += f'\n\nGitOps 기준: `{revision}`'
        if not missing:
            if deployed:
                mark_detection(env, 'desired')
            urgent = {k: item for k, item in deployed.items() if item['severity'] == 'CRITICAL'}
            details = ('수정 버전 미공개 또는 자동 요청 대상이 아닌 항목은 즉시 노출 범위와 완화책을 검토하세요. '
                       '패치 요청 결과는 검사 실행 요약과 Renovate #198에서 확인하세요.\n\n' + summarize(urgent))
            update_issue(api, managed['critical'], 'critical', urgent, observation, details)
        findings.update(deployed)
        errors.update({'desired-' + name: message for name, message in missing.items()})
    if errors:
        items = {key(name, message): {'severity': 'HIGH', 'count': 1} for name, message in errors.items()}
        details = '\n'.join('- ' + message for message in errors.values())
        details += '\n\n검사가 불완전하므로 기존 취약점 이슈는 갱신·종료하지 않습니다.'
        update_issue(api, managed['errors'], 'errors', items, observation, details)
    else:
        update_issue(api, managed['errors'], 'errors', {}, observation, '')
        details = summarize(findings)
        update_issue(api, managed['findings'], 'findings', findings, observation, details)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('record', 'sync', 'sync-audit', 'sync-workflow'))
    parser.add_argument('folder', type=Path)
    arguments = parser.parse_args()
    try:
        if arguments.operation == 'record':
            record(arguments.folder, os.environ)
        else:
            synchronize(GitHub(), arguments.folder, os.environ, audit=arguments.operation == 'sync-audit',
                        workflow=arguments.operation == 'sync-workflow')
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError, AttributeError) as error:
        sys.exit(f'보안 검사 이슈 처리 실패: {error}')
