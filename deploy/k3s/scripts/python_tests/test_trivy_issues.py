"""정기 이미지 보안 이슈의 재실행·중복 알림·불완전 검사·해소 경계를 검증한다."""
import base64
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import trivy_issues as trivy


class FakeGitHub:
    def __init__(self, sha):
        self.sha = sha
        self.saved = []
        self.calls = []

    def main_sha(self):
        return self.sha

    def issues(self):
        return copy.deepcopy(self.saved)

    def api(self, path, method='GET', data=None):
        self.calls.append((path, method, copy.deepcopy(data)))
        if path == 'issues' and method == 'POST':
            issue = {'number': len(self.saved) + 1, 'state': 'open', 'comments': [], **data}
            self.saved.append(issue)
            return copy.deepcopy(issue)
        parts = path.split('/')
        if parts[1] == 'comments':
            return {'body': self.saved[0]['comments'][int(parts[2]) - 1], 'issue_url': 'issues/1'}
        issue = self.saved[int(parts[1]) - 1]
        if parts[-1] == 'comments' and method == 'POST':
            issue['comments'].append(data['body'])
            return {'id': len(issue['comments'])}
        elif method == 'PATCH':
            issue.update(data)
        else:
            raise AssertionError((path, method))
        return copy.deepcopy(issue)


class TrivyIssuesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.env = {'GITHUB_REPOSITORY': trivy.REPOSITORY, 'GITHUB_REF': 'refs/heads/main',
                    'GITHUB_EVENT_NAME': 'schedule', 'GITHUB_SHA': 'a' * 40,
                    'GITHUB_RUN_ID': '100', 'GITHUB_RUN_NUMBER': '10',
                    'BACKEND_OUTCOME': 'success', 'FRONTEND_OUTCOME': 'success'}
        self.api = FakeGitHub(self.env['GITHUB_SHA'])
        self.reports = {name: {'SchemaVersion': 2, 'ArtifactType': 'container_image',
                              'ArtifactName': f'happygallery-{image}:candidate',
                              'Metadata': {'OS': {'Family': 'alpine', 'EOSL': False}},
                              'Results': [{'Type': 'jar', 'Vulnerabilities': [], 'Secrets': []}]}
                        for name, image in trivy.COMPONENTS.items()}

    def finding(self, cve='CVE-EXAMPLE-1', severity='HIGH', package='example:library'):
        return {'VulnerabilityID': cve, 'Severity': severity, 'PkgName': package,
                'InstalledVersion': '1.2.3', 'FixedVersion': '1.2.4'}

    def scan(self, number=None):
        if number is not None:
            self.env['GITHUB_RUN_NUMBER'] = str(number)
            self.env['GITHUB_RUN_ID'] = str(100 + number)
        trivy.record(self.folder, self.env)
        for name, report in self.reports.items():
            (self.folder / f'trivy-{name}.json').write_text(json.dumps(report))
        trivy.synchronize(self.api, self.folder, self.env)

    def vulnerable(self):
        self.reports['backend']['Results'][0]['Vulnerabilities'] = [self.finding()]
        self.env['BACKEND_OUTCOME'] = 'failure'

    def test_보고서로_확인한_탐지만_실행_장애에서_제외한다(self):
        jobs = {'desired': {'result': 'failure'}, 'report': {'result': 'success', 'outputs': {}}}

        def sync():
            trivy.synchronize(self.api, self.folder, dict(self.env, SCAN_JOBS=json.dumps(jobs)), workflow=True)

        sync()
        issue, = self.api.saved
        self.assertEqual('open', issue['state'])
        jobs['report']['outputs']['desired'] = 'true'
        sync()
        self.assertEqual('closed', issue['state'])
        jobs['report']['result'] = 'failure'
        sync()
        self.assertEqual('open', issue['state'])
        self.assertIn('실패 작업 · report', issue['body'])
        self.assertNotIn('desired', issue['body'])

    def test_불완전한_후보_검사를_정상_탐지로_표시하지_않는다(self):
        output = self.folder / 'outputs'
        self.env['GITHUB_OUTPUT'] = str(output)
        self.vulnerable()
        self.env['FRONTEND_OUTCOME'] = 'skipped'
        self.scan()
        self.assertFalse(output.exists())
        self.env['FRONTEND_OUTCOME'] = 'success'
        self.scan()
        self.assertEqual('candidate=true', output.read_text().strip())

    def test_소스_비밀값은_별도_추적하고_검사_장애_동안_보존한다(self):
        def sync(result, detected):
            jobs = {'source-secrets': {'result': result, 'outputs': {'detected': detected}}}
            trivy.synchronize(self.api, self.folder, dict(self.env, SCAN_JOBS=json.dumps(jobs)), workflow=True)

        sync('failure', 'true')
        source, = self.api.saved
        self.assertEqual(trivy.TITLES['source'], source['title'])
        sync('failure', '')
        self.assertEqual('open', source['state'])
        sync('success', '')
        self.assertEqual('closed', source['state'])

    def test_검사_작업_실패를_중복_없이_알리고_취소_후_보존한다(self):
        def sync(source, report):
            jobs = {'source-secrets': {'result': source}, 'report': {'result': report}}
            trivy.synchronize(self.api, self.folder, dict(self.env, SCAN_JOBS=json.dumps(jobs)), workflow=True)

        sync('failure', 'success')
        sync('failure', 'success')
        issue, = self.api.saved
        self.assertIn('source-secrets', issue['body'])
        self.assertEqual([], issue['comments'])
        sync('failure', 'failure')
        self.assertEqual(1, len(issue['comments']))
        sync('cancelled', 'success')
        self.assertEqual('open', issue['state'])
        sync('success', 'success')
        self.assertEqual('closed', issue['state'])

    def test_npm_권고는_간접영향을_구분하고_이미지_이슈와_독립적으로_종료한다(self):
        self.vulnerable()
        self.scan()
        image = copy.deepcopy(self.api.saved[0])
        path = self.folder / 'npm-audit.json'
        advisory = {'source': 123, 'severity': 'critical', 'range': '<1.2.3',
                    'url': 'https://github.com/advisories/example'}
        report = {'auditReportVersion': 2, 'vulnerabilities': {
            'example': {'name': 'example', 'severity': 'critical', 'via': [advisory]},
            'parent': {'name': 'parent', 'severity': 'moderate', 'via': ['example']}},
            'metadata': {'vulnerabilities': {'info': 0, 'low': 0, 'moderate': 1,
                                             'high': 0, 'critical': 1, 'total': 2}}}
        path.write_text(json.dumps(report))
        self.env['AUDIT_RESULT'] = 'failure'
        trivy.synchronize(self.api, self.folder, self.env, audit=True)
        trivy.synchronize(self.api, self.folder, self.env, audit=True)
        issue = self.api.saved[1]
        self.assertIn('간접 영향 포함 2개', issue['body'])
        self.assertEqual(1, len(trivy.previous(issue)['items']))
        self.assertEqual([], issue['comments'])
        report['vulnerabilities'].clear()
        path.write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            trivy.synchronize(self.api, self.folder, self.env, audit=True)
        report['metadata']['vulnerabilities'] = dict.fromkeys(report['metadata']['vulnerabilities'], 0)
        path.write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            trivy.synchronize(self.api, self.folder, self.env, audit=True)
        self.assertEqual('open', issue['state'])
        self.env['AUDIT_RESULT'] = 'success'
        trivy.synchronize(self.api, self.folder, self.env, audit=True)
        self.assertEqual('closed', issue['state'])
        self.assertEqual(image, self.api.saved[0])

    def test_최초발견은_한이슈를_생성하고_동일결과는_댓글을_반복하지_않는다(self):
        self.vulnerable()
        self.scan()
        self.scan(11)
        self.assertEqual(1, len(self.api.saved))
        issue = self.api.saved[0]
        self.assertIn('CVE-EXAMPLE-1', issue['body'])
        self.assertIn('1.2.4', issue['body'])
        self.assertEqual([], issue['comments'])
        self.assertEqual(11, trivy.previous(issue)['run_number'])

    def test_새취약점과_심각도상승은_기존이슈에_한번씩_댓글을_남긴다(self):
        self.vulnerable()
        self.scan()
        entries = self.reports['backend']['Results'][0]['Vulnerabilities']
        entries.append(self.finding('CVE-EXAMPLE-2'))
        self.scan(11)
        entries[0]['Severity'] = 'CRITICAL'
        self.scan(12)
        self.scan(13)
        self.assertEqual(1, len(self.api.saved))
        self.assertEqual(2, len(self.api.saved[0]['comments']))

    def test_부분해결은_본문만_갱신하고_완료후_종료하며_재발은_재개방한다(self):
        self.vulnerable()
        self.reports['backend']['Results'][0]['Vulnerabilities'].append(self.finding('CVE-EXAMPLE-2'))
        self.scan()
        self.reports['backend']['Results'][0]['Vulnerabilities'].pop()
        self.scan(11)
        self.assertNotIn('CVE-EXAMPLE-2', self.api.saved[0]['body'])
        self.assertEqual([], self.api.saved[0]['comments'])
        self.reports['backend']['Results'][0]['Vulnerabilities'] = []
        self.env['BACKEND_OUTCOME'] = 'success'
        self.scan(12)
        self.assertEqual('closed', self.api.saved[0]['state'])
        self.assertEqual({}, trivy.previous(self.api.saved[0])['items'])
        self.scan(13)
        self.assertEqual(1, len(self.api.saved[0]['comments']))
        self.vulnerable()
        self.scan(14)
        self.assertEqual('open', self.api.saved[0]['state'])
        self.assertEqual(2, len(self.api.saved[0]['comments']))

    def test_보고서누락은_검사장애로_구분하고_기존취약점이슈를_보존한다(self):
        self.vulnerable()
        self.scan()
        original = copy.deepcopy(self.api.saved[0])
        (self.folder / 'trivy-frontend.json').unlink()
        trivy.synchronize(self.api, self.folder, self.env)
        trivy.synchronize(self.api, self.folder, self.env)
        self.assertEqual(original, self.api.saved[0])
        self.assertEqual(2, len(self.api.saved))
        self.assertEqual([], self.api.saved[1]['comments'])
        self.assertIn(trivy.TITLES['errors'], self.api.saved[1]['title'])
        self.scan(12)
        self.assertEqual('closed', self.api.saved[1]['state'])
        self.assertEqual('open', self.api.saved[0]['state'])

    def test_누락과_파손과_이전실행보고서와_실행실패를_정상결과로_오인하지_않는다(self):
        self.scan()
        self.assertEqual([], self.api.saved)
        status_path = self.folder / 'trivy-scan-status.json'
        for invalid in ('', '{}', '[]', '{bad json'):
            with self.subTest(invalid=invalid):
                status_path.write_text(invalid)
                self.assertTrue(trivy.inspect_reports(self.folder, self.env)[1])
        trivy.record(self.folder, {**self.env, 'GITHUB_RUN_ID': '99'})
        self.assertTrue(trivy.inspect_reports(self.folder, self.env)[1])
        trivy.record(self.folder, {**self.env, 'BACKEND_OUTCOME': 'failure'})
        self.assertIn('backend', trivy.inspect_reports(self.folder, self.env)[1])
        trivy.record(self.folder, self.env)
        for invalid in ('', '[]', '{}', '{bad json'):
            (self.folder / 'trivy-backend.json').write_text(invalid)
            self.assertIn('backend', trivy.inspect_reports(self.folder, self.env)[1])

    def test_다른소스와_이전실행재시도는_최신해결상태를_덮어쓰지_않는다(self):
        self.vulnerable()
        self.scan(10)
        self.reports['backend']['Results'][0]['Vulnerabilities'] = []
        self.env['BACKEND_OUTCOME'] = 'success'
        self.scan(20)
        latest = copy.deepcopy(self.api.saved)
        self.vulnerable()
        self.scan(15)
        self.assertEqual(latest, self.api.saved)
        self.api.sha = 'b' * 40
        self.scan(30)
        self.assertEqual(latest, self.api.saved)

    def test_PR과_타저장소와_타브랜치는_이슈를_갱신하지_않는다(self):
        for changes in ({'GITHUB_EVENT_NAME': 'pull_request'}, {'GITHUB_REF': 'refs/heads/feature'},
                        {'GITHUB_REPOSITORY': 'other/repo'}):
            with self.assertRaises(ValueError):
                trivy.synchronize(self.api, self.folder, {**self.env, **changes})
        self.assertEqual([], self.api.calls)

    def test_비밀값원문과_Markdown과_멘션은_이슈에_노출하지_않는다(self):
        self.vulnerable()
        finding = self.reports['backend']['Results'][0]['Vulnerabilities'][0]
        finding['PkgName'] = '<script>@someone|`\npackage'
        self.reports['frontend']['Results'][0]['Secrets'] = [
            {'RuleID': 'token', 'Severity': 'CRITICAL', 'Match': 'PRIVATE_SECRET_VALUE',
             'Code': {'Lines': [{'Content': 'PRIVATE_SOURCE'}]}}]
        self.env['FRONTEND_OUTCOME'] = 'failure'
        self.scan()
        text = json.dumps(self.api.saved)
        for hidden in ('PRIVATE_SECRET_VALUE', 'PRIVATE_SOURCE', '@someone', '<script>'):
            self.assertNotIn(hidden, text)
        self.assertIn('비밀값 탐지', self.api.saved[0]['body'])

    def test_OS지원종료와_수정판없는취약점도_추적한다(self):
        self.vulnerable()
        self.reports['backend']['Results'][0]['Vulnerabilities'][0]['FixedVersion'] = ''
        self.reports['frontend']['Metadata']['OS']['EOSL'] = True
        self.env['FRONTEND_OUTCOME'] = 'failure'
        self.scan()
        body = self.api.saved[0]['body']
        self.assertIn('OS 지원 종료', body)
        self.assertIn('수정 버전 미공개', body)

    def test_자동이슈의_상태기록이_삭제되면_임의로_종료하지_않는다(self):
        self.vulnerable()
        self.scan()
        self.api.saved[0]['body'] = f'{trivy.PREFIX}findings:v1 -->'
        self.reports['backend']['Results'][0]['Vulnerabilities'] = []
        self.env['BACKEND_OUTCOME'] = 'success'
        with self.assertRaises(ValueError):
            self.scan(11)
        self.assertEqual('open', self.api.saved[0]['state'])

    def test_같은패키지의_여러설치버전과_발견건수도_보존한다(self):
        self.vulnerable()
        other = self.finding()
        other['InstalledVersion'] = '1.2.2'
        self.reports['backend']['Results'][0]['Vulnerabilities'].append(other)
        self.scan()
        self.assertIn('1.2.2, 1.2.3', self.api.saved[0]['body'])
        self.assertEqual(2, next(iter(trivy.previous(self.api.saved[0])['items'].values()))['count'])

    def test_대량발견은_심각도순으로_요약하고_생략된_항목도_추적한다(self):
        entries = [self.finding(f'CVE-{i:04}') for i in range(350)]
        entries.append(self.finding('CVE-Z', 'CRITICAL'))
        self.reports['backend']['Results'][0]['Vulnerabilities'] = entries
        self.scan()
        issue = self.api.saved[0]
        self.assertIn('| backend | 1 | 350 |', issue['body'])
        self.assertLess(issue['body'].index('CVE-Z'), issue['body'].index('CVE-0000'))
        self.assertEqual(100, issue['body'].count('CVE-'))
        self.assertNotIn('CVE-0349', issue['body'])
        self.assertEqual(351, len(trivy.previous(issue)['items']))
        self.assertLess(len(issue['body'].encode()), 65000)
        entries[349]['Severity'] = 'CRITICAL'
        self.scan(11)
        self.scan(12)
        self.assertEqual(1, len(self.api.saved))
        self.assertEqual(1, len(issue['comments']))
        self.assertIn('CVE-0349', issue['body'])

    def test_압축전_이슈를_중복알림_없이_이어받는다(self):
        self.vulnerable()
        self.scan()
        issue = self.api.saved[0]
        legacy = base64.b64encode(json.dumps(trivy.previous(issue)).encode()).decode()
        issue['body'] = f'{trivy.PREFIX}findings:v1 -->\n{trivy.PREFIX}state:{legacy} -->'
        self.scan(11)
        self.assertEqual([], issue['comments'])
        self.assertEqual(11, trivy.previous(issue)['run_number'])

    def test_대용량_상태는_댓글을_재사용하고_손상되면_종료하지_않는다(self):
        self.reports['backend']['Results'][0]['Vulnerabilities'] = [self.finding(str(i)) for i in range(1200)]
        self.scan()
        issue = self.api.saved[0]
        self.assertGreater(len(issue['comments']), 1)
        original = issue['comments'].copy()
        self.scan(11)
        self.assertEqual(original, issue['comments'])
        self.assertEqual(1200, len(trivy.previous(issue, self.api)['items']))
        issue['comments'][0] = '수정됨'
        self.reports['backend']['Results'][0]['Vulnerabilities'] = []
        with self.assertRaises(ValueError):
            self.scan(12)
        self.assertEqual('open', issue['state'])

    def test_페이지전체를_읽되_다른작성자의이슈와_PR은_건드리지_않는다(self):
        records = [[{'number': 1, 'user': {'login': 'github-actions[bot]'}},
                    {'number': 2, 'user': {'login': 'someone'}}],
                   [{'number': 3, 'user': {'login': 'github-actions[bot]'}, 'pull_request': {}}]]
        with patch.object(trivy.subprocess, 'run', return_value=SimpleNamespace(stdout=json.dumps(records))) as command:
            self.assertEqual([1], [issue['number'] for issue in trivy.GitHub().issues()])
            self.assertIn('--paginate', command.call_args.args[0])
            self.assertIn('--slurp', command.call_args.args[0])

    def test_보고서에_비밀값과_소스줄을_보관하지_않는다(self):
        path = self.folder / 'trivy-backend.json'
        report = self.reports['backend']
        report['Results'][0]['Secrets'] = [{'RuleID': 'demo', 'Severity': 'HIGH',
                                            'Match': 'PRIVATE', 'Code': {'Lines': ['PRIVATE']}}]
        path.write_text(json.dumps(report))
        trivy.record(self.folder, self.env)
        self.assertNotIn('PRIVATE', path.read_text())
        self.assertIn('demo', path.read_text())

    def test_수정_버전_없는_CRITICAL도_긴급_이슈로_추적하고_불완전_검사는_보존한다(self):
        self.env['CHECK_DESIRED'] = 'true'
        desired = self.folder / 'desired'
        desired.mkdir()
        ref = 'mysql:8.4.11'
        report = dict(self.reports['backend'], ArtifactName=ref)
        report['Results'] = [{'Type': 'rpm', 'Vulnerabilities': [
            dict(self.finding(severity='CRITICAL'), FixedVersion='')]}]
        path = desired / 'trivy-infra-mysql.json'
        path.write_text(json.dumps(report))
        status = {'schema': 1, 'run_id': '100', 'source_sha': self.env['GITHUB_SHA'],
                  'revision': 'b' * 40, 'outcomes': {'infra-mysql': 'failure'}}
        state = desired / 'trivy-scan-status.json'
        state.write_text(json.dumps(status))
        with patch('scan_desired.targets', return_value=('b' * 40, {'infra-mysql': ref})):
            self.scan()
            self.scan()
            alert, = [issue for issue in self.api.saved if issue['title'] == trivy.TITLES['critical']]
            self.assertIn('수정 버전 미공개', alert['body'])
            self.assertEqual([], alert['comments'])
            path.unlink()
            self.scan()
            self.assertEqual('open', alert['state'])
            report['Results'][0]['Vulnerabilities'] = []
            path.write_text(json.dumps(report))
            status['outcomes']['infra-mysql'] = 'success'
            state.write_text(json.dumps(status))
            self.scan()
            self.assertEqual('closed', alert['state'])

    def test_GitOps_취약점은_후보가_깨끗해도_유지하고_이전_승격_보고서는_거절한다(self):
        self.env['CHECK_DESIRED'] = 'true'
        desired = self.folder / 'desired'
        desired.mkdir()
        ref = 'ghcr.io/ljkhyeong/happygallery-app@sha256:' + 'd' * 64
        report = copy.deepcopy(self.reports['backend'])
        report['ArtifactName'] = ref
        report['Results'][0]['Vulnerabilities'] = [self.finding()] + [self.finding(str(i)) for i in range(201)]
        (desired / 'trivy-gitops-app.json').write_text(json.dumps(report))
        status = {'schema': 1, 'run_id': '100', 'source_sha': self.env['GITHUB_SHA'],
                  'revision': 'b' * 40, 'outcomes': {'gitops-app': 'failure'}}
        (desired / 'trivy-scan-status.json').write_text(json.dumps(status))
        with patch('scan_desired.targets', return_value=('b' * 40, {'gitops-app': ref})):
            self.scan()
        self.assertIn('| gitops-app | 0 | 202 |', self.api.saved[0]['body'])
        with patch('scan_desired.targets', return_value=('c' * 40, {'gitops-app': ref})):
            self.scan()
        self.assertEqual('open', self.api.saved[0]['state'])
        self.assertEqual(trivy.TITLES['errors'], self.api.saved[1]['title'])


if __name__ == '__main__':
    unittest.main()
