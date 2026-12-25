"""인프라 보안 갱신에서 신뢰 경계와 대시보드의 변경 범위를 확인한다."""
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import infra_security as policy

LINE = ' - [ ] <!-- unschedule-branch=codex/work-renovate-infra-redis-patch -->chore(deps): update redis docker tag to v7.4.12'
BODY = '## Awaiting Schedule\n' + LINE + '\n## Pending Approval\n - [ ] approve all'
HIGH = ('HIGH', 'apk', 'library', 'old')


class InfraSecurityTest(unittest.TestCase):
    def test_일정_대기_중인_단일_패치만_선택한다(self):
        self.assertEqual([('redis', '7.4.12', LINE)], list(policy.candidates(BODY)))
        for body in (BODY.replace('Awaiting Schedule', 'Pending Approval'), BODY.replace('v7.4.12', 'latest'),
                     BODY.replace('-patch', '-pinDigest'), BODY.replace('[ ]', '[x]'), BODY + '\n' + LINE):
            self.assertEqual([], list(policy.candidates(body)))

    def test_총수_감소와_무관하게_신규_심각_취약점과_지원_종료를_차단한다(self):
        old = {HIGH, ('HIGH', 'apk', 'second', 'old')}
        for row in (('CRITICAL', 'apk', 'library', 'new'), ('HIGH', 'os', '', 'EOL')):
            self.assertFalse(policy.compare('redis', old, {row}))
        self.assertFalse(policy.compare('redis', set(), old))
        self.assertTrue(policy.compare('redis', old, {HIGH}))

    def test_대시보드_작성자_검증(self):
        api = Mock()
        api.api.return_value = dict(user=dict(login='unknown'), title='Dependency Dashboard', state='open')
        with self.assertRaisesRegex(ValueError, '공식'):
            policy.dashboard(api)

    def test_위험이_줄어든_동일_계열만_체크하고_동시_수정은_보존한다(self):
        api = Mock()
        api.main_sha.return_value = 'mainsha'
        api.api.return_value = {'object': {'sha': 'gitsha'}}
        ref = 'redis:7.4.9-alpine'
        with patch.dict(os.environ, GITHUB_SHA='mainsha'), \
             patch('scan_desired.targets', return_value=('gitsha', {'infra-redis': ref})), \
             patch('trivy_issues.inspect_reports', return_value=({}, {})), \
             patch.object(policy, 'INFRA_IMAGES', {'redis': 'redis'}), \
             patch.object(policy, 'reference', return_value=policy.IMAGE.fullmatch(ref)), \
             patch.object(Path, 'read_text', return_value='{}'), \
             patch.object(policy, 'findings', return_value={HIGH}), \
             patch.object(policy, 'scan', return_value=set()) as scan, \
             patch.object(policy, 'dashboard', return_value=BODY) as dashboard:
            policy.expedite(Path('.'), api)
            scan.assert_called_once_with('redis:7.4.12-alpine')
            api.api.assert_called_with('issues/198', 'PATCH', {'body': BODY.replace('[ ]', '[x]', 1)})
            api.reset_mock()
            limited = BODY.replace('Awaiting Schedule', 'Rate-Limited').replace('unschedule-', 'unlimit-')
            dashboard.return_value = limited
            scan.reset_mock()
            with patch.object(policy, 'report') as report:
                policy.expedite(Path('.'), api)
                self.assertIn('Rate-Limited', report.call_args_list[0].args[0])
            scan.assert_called_once_with('redis:7.4.12-alpine')
            api.api.assert_not_called()
            dashboard.side_effect = [BODY, BODY + 'changed']
            with self.assertRaisesRegex(ValueError, '갱신'):
                policy.expedite(Path('.'), api)
            self.assertEqual(1, api.api.call_count)
            dashboard.side_effect = None
            dashboard.return_value = BODY.replace('7.4.12', '7.5.0')
            scan.reset_mock()
            policy.expedite(Path('.'), api)
            scan.assert_not_called()
