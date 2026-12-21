"""실제 CI Gate 스크립트가 필수 검사 실패와 예상하지 않은 생략을 차단하는지 확인한다."""
import json
import os
from pathlib import Path
import subprocess
import unittest

import yaml


ROOT = Path(__file__).resolve().parents[2]


class CiGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workflow = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text())
        gate = workflow['jobs']['gate']
        cls.required = gate['needs']
        cls.script = gate['steps'][0]['run']

    def run_gate(self, event, results, docs=False):
        return subprocess.run(
            ['bash', '-eo', 'pipefail', '-c', self.script],
            env={**os.environ, 'EVENT_NAME': event, 'DOCS_ONLY': str(docs).lower(),
                 'NEEDS_JSON': json.dumps({name: {'result': result}
                                           for name, result in results.items()})},
            capture_output=True, text=True, timeout=10,
        )

    def results(self, event):
        return {name: 'skipped' if name == 'dependency-review' and event != 'pull_request'
                else 'success' for name in self.required}

    def test_PR과_운영과_정기검사의_정상결과는_통과한다(self):
        for event in ('pull_request', 'push', 'schedule', 'workflow_dispatch'):
            with self.subTest(event=event):
                result = self.run_gate(event, self.results(event))
                self.assertEqual(0, result.returncode, result.stderr)

    def test_필수검사의_실패와_취소와_생략은_최종성공으로_처리하지_않는다(self):
        for event in ('pull_request', 'push'):
            results = self.results(event)
            for name in self.required:
                if results[name] == 'skipped':
                    continue
                for failure in ('failure', 'cancelled', 'skipped'):
                    with self.subTest(event=event, check=name, result=failure):
                        result = self.run_gate(event, {**results, name: failure})
                        self.assertNotEqual(0, result.returncode)
                        self.assertIn(name, result.stderr)

    def test_운영에서_의존성검사가_실패하면_예상된_생략으로_오인하지_않는다(self):
        result = self.run_gate('push', {**self.results('push'), 'dependency-review': 'failure'})
        self.assertNotEqual(0, result.returncode)
        self.assertIn('dependency-review', result.stderr)

    def test_문서_PR도_정책과_구조검사_실패를_차단한다(self):
        results = self.results('pull_request')
        for job in ('backend-dependencies', 'backend-package', 'backend-tests', 'frontend', 'deployment-config',
                    'container-security', 'e2e-smoke'):
            results[job] = 'skipped'
        self.assertEqual(0, self.run_gate('pull_request', results, True).returncode)
        for job in ('compatibility', 'agent-feedback', 'dependency-review', 'dependency-policy'):
            self.assertNotEqual(0, self.run_gate('pull_request', {**results, job: 'failure'}, True).returncode)
