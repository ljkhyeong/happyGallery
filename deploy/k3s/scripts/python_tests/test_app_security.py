"""공식 Dashboard의 일정 대기 패치만 변경하는지 확인한다."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app_security as app

NAME = 'org.apache.tomcat.embed:tomcat-embed-core'
SOURCE = "ext['tomcat.version'] = '11.0.25'"
REPORT = {'Results': [{'Vulnerabilities': [
    {'Severity': 'CRITICAL', 'PkgName': NAME, 'InstalledVersion': '11.0.25',
     'FixedVersion': '11.0.29, 10.1.62', 'VulnerabilityID': 'CVE-test'}]}]}


def dashboard(name, target):
    topic = name.replace('@', 'scope-').replace('/', '-').replace(':', '-')
    return ('## Awaiting Schedule\n'
            f' - [ ] <!-- unschedule-branch=codex/work-renovate-app-patch-{topic} -->'
            f'chore(deps): update {name} to {target}\n')


class AppSecurityTest(unittest.TestCase):
    def test_only_sufficient_patch_and_unique_marker(self):
        targets = app.java_targets(SOURCE, REPORT)
        body = dashboard(NAME, '11.0.29')
        self.assertEqual(body.replace('[ ]', '[x]'), app.request_body(body, targets))
        for other in (dashboard(NAME, '11.0.28'), dashboard(NAME, '11.1.0'), body + body,
                      body.replace('Awaiting Schedule', 'Pending Approval'), body.replace('unschedule-', 'approve-')):
            self.assertEqual(other, app.request_body(other, targets))
        self.assertFalse(app.java_targets(SOURCE.replace('25', '29'), REPORT))

    def test_npm_checks_root_installation_and_patch_series(self):
        name = '@types/react'
        manifest = {'devDependencies': {name: '^19.0.0'}}
        path = 'node_modules/' + name
        lock = {'packages': {path: {'version': '19.0.2'}}}
        item = {'severity': 'high', 'nodes': [path], 'fixAvailable': True}
        report = {'vulnerabilities': {name: item}}
        targets = app.npm_targets(manifest, lock, report)
        body = dashboard(name, '19.0.3') + dashboard('react', '19.0.3')
        self.assertEqual(body.replace('[ ]', '[x]', 1), app.request_body(body, targets))
        item['fixAvailable'] = {'name': name, 'version': '19.1.0'}
        self.assertFalse(app.npm_targets(manifest, lock, report))
        item.update(nodes=['node_modules/other/' + path], fixAvailable=True)
        self.assertFalse(app.npm_targets(manifest, lock, report))

    def test_stale_snapshot_does_not_write(self):
        api = Mock()
        body = dashboard(NAME, '11.0.29')
        env = {'GITHUB_SHA': 'abc', 'AUDIT_RESULT': 'failure'}
        with patch.object(app, 'inspect_reports', return_value=({}, {})), \
                patch.object(app, 'audit_findings', side_effect=ValueError), \
                patch.object(app, 'java_targets', return_value={NAME: ('11.0.25', '11.0.29')}), \
                patch.object(Path, 'read_text', return_value='{}'), \
                patch.object(app, 'dashboard', side_effect=[body, body, body + 'changed']):
            for sha in ('old', 'abc'):
                api.main_sha.return_value = sha
                with self.assertRaises(ValueError):
                    app.expedite(Path('.'), Path('.'), api, env)
        api.api.assert_not_called()
