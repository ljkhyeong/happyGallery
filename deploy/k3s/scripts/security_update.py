"""Renovate가 해결하지 못한 Trivy 결과의 동일 계열 패치 계획을 수동으로 만든다."""
import json
from pathlib import Path
import re
import sys

GROUPS = {'com.fasterxml.jackson.': 'jackson-2-bom.version', 'tools.jackson.': 'jackson-bom.version',
          'org.apache.tomcat.': 'tomcat.version', 'io.netty:': 'netty.version',
          'org.apache.httpcomponents.core5:': 'httpcore5.version', 'org.springframework:': 'spring-framework.version'}


def plan(source, reports):
    updates, blocked = {}, []
    for report in reports:
        for result in report['Results']:
            for finding in result.get('Vulnerabilities') or []:
                if finding['Severity'] not in ('HIGH', 'CRITICAL'):
                    continue
                package = finding['PkgName']
                prop = next((value for prefix, value in GROUPS.items() if package.startswith(prefix)), None)
                pattern = r"ext\['" + re.escape(prop or '') + r"'\] = '([^']+)'"
                match = re.search(pattern, source)
                current = match[1] if match else None
                candidates = []
                if current and re.fullmatch(r'\d+\.\d+\.\d+(?:\.Final)?', current):
                    for value in finding.get('FixedVersion', '').split(','):
                        value = value.strip()
                        if (re.fullmatch(r'\d+\.\d+\.\d+(?:\.Final)?', value) and finding['InstalledVersion'] == current and
                            value.split('.')[:2] == current.split('.')[:2] and value.endswith('.Final') == current.endswith('.Final') and version(value) > version(current)):
                            candidates.append(value)
                if prop and candidates:
                    candidate = min(candidates, key=version)
                    if prop not in updates or version(candidate) > version(updates[prop]):
                        updates[prop] = candidate
                else:
                    blocked.append(f'{finding["VulnerabilityID"]}: {package} — 관리 BOM·현재 버전 일치·동일 계열 수정판 조건 미충족')
    for prop, value in updates.items():
        pattern = r"(ext\['" + re.escape(prop) + r"'\] = ')[^']+(')"
        source = re.sub(pattern, lambda m: m[1] + value + m[2], source, count=1)
    return source, updates, list(dict.fromkeys(blocked))


def version(value):
    return tuple(int(x) for x in value.split('.')[:3])


if __name__ == '__main__':
    try:
        if len(sys.argv) == 1:
            raise ValueError('Trivy 결과 JSON 경로가 필요합니다. 자동 PR은 Renovate가 생성합니다.')
        if '--apply' in sys.argv:
            raise ValueError('수정안을 검토한 후 의존성 버전을 갱신하세요. 이 명령은 조회만 수행합니다.')
        reports = [json.loads(Path(path).read_text()) for path in sys.argv[1:]]
        source, updates, blocked = plan(Path('build.gradle').read_text(), reports)
        print(json.dumps({'updates': updates, 'blocked': blocked}, ensure_ascii=False, indent=2))
    except Exception as error:
        sys.exit(str(error))
