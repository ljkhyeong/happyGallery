"""검증 취소가 게시를 중단하거나 공용 CI의 잠금으로 대기하지 않는지 검사한다."""
from pathlib import Path
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


class ProductionConcurrencyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.production = yaml.safe_load((ROOT / '.github/workflows/production.yml').read_text())
        cls.ci = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())

    def test_검증만_취소하고_이미지와_GitOps_게시는_각각_보호한다(self):
        self.assertNotIn('concurrency', self.production)
        jobs = self.production['jobs']
        self.assertTrue(jobs['validate']['concurrency']['cancel-in-progress'])
        groups = {jobs['validate']['concurrency']['group']}
        for name in ('publish', 'promote'):
            with self.subTest(job=name):
                self.assertFalse(jobs[name]['concurrency']['cancel-in-progress'])
                self.assertNotIn(jobs[name]['concurrency']['group'], groups)
                groups.add(jobs[name]['concurrency']['group'])
        self.assertEqual('validate', jobs['publish']['needs'])
        self.assertEqual('publish', jobs['promote']['needs'])

    def test_Production은_공용_CI의_전체실행_잠금을_공유하지_않는다(self):
        self.assertTrue(self.production['jobs']['validate']['with']['caller_controls_concurrency'])
        group = self.ci['concurrency']['group']
        self.assertIn('inputs.caller_controls_concurrency && github.run_id', group)
        self.assertEqual("${{ github.event_name == 'pull_request' }}",
                         self.ci['concurrency']['cancel-in-progress'])
        events = self.ci.get('on', self.ci.get(True))
        self.assertFalse(events['workflow_call']['inputs']['caller_controls_concurrency']['default'])
        scheduled = yaml.safe_load((ROOT / '.github/workflows/security-scan.yml').read_text())
        self.assertNotIn('caller_controls_concurrency', scheduled['jobs']['validate']['with'])

    def test_오래된_소스는_이미지_업로드와_GitOps_게시를_모두_생략한다(self):
        jobs = self.production['jobs']
        self.assertEqual("needs.publish.outputs.current == 'true'", jobs['promote']['if'])
        for name in ('publish', 'promote'):
            with self.subTest(job=name):
                steps = jobs[name]['steps']
                source = next(i for i, step in enumerate(steps) if step.get('id') == 'source')
                self.assertIn('--check-source', steps[source]['run'])
                for step in steps[source + 1:]:
                    self.assertEqual("steps.source.outputs.current == 'true'", step['if'])
