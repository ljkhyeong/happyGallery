"""이번 검사에 해당하는 Java·npm 패치만 공식 Dashboard에서 일정 변경을 요청한다."""
import json
import os
from pathlib import Path
import re
import sys

from infra_security import DASHBOARD, dashboard
from renovate_policy import APP_PREFIX, patch
from security_update import plan, version
from trivy_issues import GitHub, audit_findings, inspect_reports

MAVEN = {
    'tomcat.version': 'org.apache.tomcat.embed:tomcat-embed-core',
    'netty.version': 'io.netty:netty-bom',
    'httpcore5.version': 'org.apache.httpcomponents.core5:httpcore5',
    'jackson-2-bom.version': 'com.fasterxml.jackson:jackson-bom',
    'jackson-bom.version': 'tools.jackson:jackson-bom',
}


def java_targets(source, report):
    _, updates, _ = plan(source, [report])
    installed = dict(re.findall(r"ext\['([^']+)'\] = '([^']+)'", source))
    return {MAVEN[prop]: (installed[prop], fixed) for prop, fixed in updates.items() if prop in MAVEN}


def npm_targets(manifest, lock, report):
    direct = {name for field in ('dependencies', 'devDependencies', 'overrides')
              for name, value in manifest.get(field, {}).items() if isinstance(value, str)}
    targets = {}
    for name, item in report['vulnerabilities'].items():
        if (name not in direct or name == 'orval' or name.startswith('@orval/')
                or item['severity'].upper() not in ('HIGH', 'CRITICAL')
                or 'node_modules/' + name not in item.get('nodes', [])):
            continue
        current = lock['packages']['node_modules/' + name]['version']
        fix = item.get('fixAvailable')
        if fix is True:
            # npm이 버전을 생략하면 실제 해결 여부는 PR의 npm audit에서 확인한다.
            targets[name] = current, None
        elif isinstance(fix, dict) and fix.get('name') == name and isinstance(fix.get('version'), str):
            try:
                patch(current, fix['version'])
            except ValueError:
                continue
            targets[name] = current, fix['version']
    return targets


def request_body(body, targets):
    waiting = body.partition('## Awaiting Schedule\n')[2].split('\n## ', 1)[0]
    for name, (current, minimum) in targets.items():
        topic = re.sub('[:/]', '-', re.sub('^@', 'scope-', name))
        marker = f'<!-- unschedule-branch={APP_PREFIX}{topic} -->'
        if body.count(marker) != 1:
            continue
        pattern = (r' - \[ \] ' + re.escape(marker) + r'(?:fix|chore)\(deps(?:-dev)?\): update '
                   + re.escape(name) + r' to v?(\d+\.\d+\.\d+(?:\.[Ff]inal)?)')
        for line in waiting.splitlines():
            match = re.fullmatch(pattern, line)
            if not match:
                continue
            candidate = match[1].replace('.final', '.Final')
            if minimum and version(candidate) < version(minimum):
                continue
            try:
                patch(current, candidate)
            except ValueError:
                continue
            body = body.replace(line, line.replace('[ ]', '[x]', 1))
    return body


def expedite(images, npm, api, env):
    targets = {}
    _, errors = inspect_reports(images, env)
    if 'status' not in errors and 'backend' not in errors:
        targets.update(java_targets(Path('build.gradle').read_text(),
                                    json.loads((images / 'trivy-backend.json').read_text())))
    try:
        audit_findings(npm, env['AUDIT_RESULT'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        print('npm 검사 미완료로 npm 요청 보류')
    else:
        targets.update(npm_targets(json.loads(Path('frontend/package.json').read_text()),
                                   json.loads(Path('frontend/package-lock.json').read_text()),
                                   json.loads((npm / 'npm-audit.json').read_text())))
    if not targets:
        return
    original = dashboard(api)
    body = request_body(original, targets)
    if original != body:
        if api.main_sha() != env['GITHUB_SHA'] or dashboard(api) != original:
            raise ValueError('main 또는 Dashboard 변경으로 요청 보류')
        api.api(DASHBOARD, 'PATCH', {'body': body})
        print('Java·npm 패치의 Renovate 일정 앞당김 요청 완료')


if __name__ == '__main__':
    expedite(Path(sys.argv[1]), Path(sys.argv[2]), GitHub(), os.environ)
