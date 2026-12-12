"""수동 폼부터 산출물 검증·커밋·원격 경합 방지까지 실제 Git으로 검증한다."""
from contextlib import redirect_stdout
import io
import json
import os
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contract_retirement_workflow as workflow
from contract_retirement import OPENAPI_PATH, RETIREMENT_PATH
from ops_common import git

CONFIG_PATH = 'bootstrap/src/main/resources/application.yml'
CLIENT_PATH = workflow.CLIENT_DIRECTORY + '/legacy.ts'


class ContractRetirementWorkflowTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.repository = self.root / 'candidate'
        self.repository.mkdir()
        self.remote = self.root / 'remote.git'
        git(self.remote.parent, 'init', '--bare', '-q', str(self.remote))
        git(self.repository, 'init', '-q')
        git(self.repository, 'config', 'user.name', '검증')
        git(self.repository, 'config', 'user.email', 'test@example.invalid')
        self.api = {'paths': {'/api/v1/old': {'get': {'responses': {'200': {'description': 'ok'}}}},
                              '/api/v1/current': {'get': {'responses': {'200': {'description': 'ok'}}}}},
                    'components': {'schemas': {'Old': {'type': 'object'}}}}
        self.write(OPENAPI_PATH, self.api)
        self.write(CONFIG_PATH, {'app': {'admin': {'setup': {'token': 'unused'}, 'require-mfa-enrollment': True}}})
        self.write(CLIENT_PATH, '// 이전 계약\n')
        self.commit('기준')
        self.baseline = git(self.repository, 'rev-parse', 'HEAD')
        git(self.repository, 'push', '-q', str(self.remote), 'HEAD:refs/heads/main')
        self.inputs = {'target_branch': 'codex/work-retire-test', 'name': 'remove-old',
                       'reason': '호출 중단 확인', 'compatibility': '전환 완료',
                       'recovery': '이전 이미지 복구', 'verification': '관련 테스트 통과'}
        git(self.repository, 'checkout', '-qb', self.inputs['target_branch'])
        del self.api['paths']['/api/v1/old']
        del self.api['components']['schemas']['Old']
        self.write(OPENAPI_PATH, self.api)
        self.write(CONFIG_PATH, {'app': {'admin': {'require-mfa-enrollment': True}}})
        self.commit('API 코드 변경')
        self.expected = git(self.repository, 'rev-parse', 'HEAD')
        git(self.repository, 'push', '-q', str(self.remote), 'HEAD:refs/heads/' + self.inputs['target_branch'])
        # 빌드 실행기의 생성 결과를 재현한다. 게시 실행기는 이 코드를 실행하지 않는다.
        self.write(CLIENT_PATH, '// 새 계약\n')
        self.patch = self.root / 'generated.patch'
        self.pr = {'number': 42,
                   'head': {'ref': self.inputs['target_branch'], 'sha': self.expected,
                            'repo': {'full_name': 'owner/gallery'}},
                   'base': {'ref': 'main', 'sha': self.baseline,
                            'repo': {'full_name': 'owner/gallery'}}}

    def write(self, path, value):
        file = self.repository / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value if isinstance(value, str) else json.dumps(value))

    def commit(self, message):
        git(self.repository, 'add', '.')
        git(self.repository, 'commit', '-qm', message)

    def generate(self):
        with redirect_stdout(io.StringIO()):
            return workflow.generate_patch(self.repository, self.baseline, self.inputs, self.patch)

    def reset_publisher(self):
        git(self.repository, 'reset', '--hard', self.expected)

    def publish_commit(self):
        with redirect_stdout(io.StringIO()):
            return workflow.commit_patch(self.repository, self.baseline, self.expected, self.inputs, self.patch)

    def replace_patch(self):
        git(self.repository, 'add', '.')
        self.patch.write_text(git(self.repository, 'diff', '--cached', '--binary') + '\n')
        self.reset_publisher()

    def test_폼_입력으로_생성한_기록을_같은_브랜치에_게시하고_main은_보존한다(self):
        self.inputs['reason'] = '인용 " 및 줄바꿈\n$(touch /tmp/실행금지) `명령어` ::warning::문자열'
        review = self.generate()
        self.reset_publisher()
        head = self.publish_commit()
        self.assertEqual(self.inputs['reason'], review['reason'])
        self.assertEqual(self.expected, git(self.repository, 'rev-parse', head + '^'))
        workflow.push_commit(self.repository, str(self.remote), self.inputs['target_branch'], self.expected)
        self.assertEqual(head, git(self.remote, 'rev-parse', 'refs/heads/' + self.inputs['target_branch']))
        self.assertEqual(self.baseline, git(self.remote, 'rev-parse', 'refs/heads/main'))
        self.assertEqual('// 새 계약\n', (self.repository / CLIENT_PATH).read_text())

    def test_다른_작업자가_원격을_바꾸면_게시를_거절하고_해당_변경을_보존한다(self):
        self.generate()
        self.reset_publisher()
        self.publish_commit()
        git(self.remote, 'update-ref', 'refs/heads/' + self.inputs['target_branch'], self.baseline)
        with self.assertRaisesRegex(RuntimeError, 'stale info'):
            workflow.push_commit(self.repository, str(self.remote), self.inputs['target_branch'], self.expected)
        self.assertEqual(self.baseline, git(self.remote, 'rev-parse', 'refs/heads/' + self.inputs['target_branch']))

    def test_산출물에_워크플로_변경을_끼워넣으면_거절한다(self):
        self.generate()
        self.write('.github/workflows/unexpected.yml', 'name: unexpected\n')
        self.replace_patch()
        with self.assertRaisesRegex(ValueError, '생성 파일 외의 변경'):
            self.publish_commit()
        self.assertEqual(self.expected, git(self.repository, 'rev-parse', 'HEAD'))

    def test_산출물의_검토_근거를_변조하면_거절한다(self):
        review = self.generate()
        review['recovery'] = '입력하지 않은 복구 방법'
        self.write(RETIREMENT_PATH, review)
        self.replace_patch()
        with self.assertRaisesRegex(ValueError, '검토 근거가 입력과 다릅니다'):
            self.publish_commit()

    def test_산출물의_폐기_대상을_줄이면_거절한다(self):
        review = self.generate()
        review['removals'].pop()
        self.write(RETIREMENT_PATH, review)
        self.replace_patch()
        with self.assertRaisesRegex(ValueError, '폐기 대상이 실제 변경과 다릅니다'):
            self.publish_commit()

    def test_산출물의_symlink를_게시하지_않는다(self):
        self.generate()
        path = self.repository / CLIENT_PATH
        path.unlink()
        os.symlink('/tmp/외부파일', path)
        self.replace_patch()
        with self.assertRaisesRegex(ValueError, '일반 파일이어야'):
            self.publish_commit()

    def test_게시_실행기에서_대상_브랜치의_Git_hook을_실행하지_않는다(self):
        self.generate()
        self.reset_publisher()
        marker = self.root / 'hook-ran'
        hook = self.repository / '.git/hooks/pre-commit'
        hook.write_text('#!/bin/sh\ntouch "' + str(marker) + '"\nexit 1\n')
        hook.chmod(0o755)
        self.publish_commit()
        self.assertFalse(marker.exists())

    def test_게시_전_다른_소스의_SQL_비호환_변경도_검사한다(self):
        self.reset_publisher()
        self.write('bootstrap/src/main/resources/db/migration/V9999__invalid.sql', 'DROP TABLE admin_user;\n')
        self.commit('보호 SQL 변경')
        self.expected = git(self.repository, 'rev-parse', 'HEAD')
        self.generate()
        self.reset_publisher()
        with self.assertRaisesRegex((ValueError, RuntimeError), 'DROP|migration|호환'):
            self.publish_commit()

    def test_PR이_없으면_게시할_작업을_준비하지_않는다(self):
        with self.assertRaisesRegex(ValueError, '열린 PR'):
            workflow.inspect_pull_request('owner/gallery', self.inputs, self.baseline, lambda _: [])

    def test_같은_이름의_fork_브랜치는_거절한다(self):
        self.pr['head']['repo']['full_name'] = 'outsider/gallery'
        with self.assertRaisesRegex(ValueError, '열린 PR'):
            workflow.inspect_pull_request('owner/gallery', self.inputs, self.baseline, lambda _: [self.pr])

    def test_main이_갱신되면_이전_기준으로_게시하지_않는다(self):
        self.pr['base']['sha'] = 'a' * 40
        with self.assertRaisesRegex(ValueError, 'main이 변경'):
            workflow.inspect_pull_request('owner/gallery', self.inputs, self.baseline, lambda _: [self.pr])

    def test_대상_PR의_고정_SHA를_선택한다(self):
        self.assertEqual((self.inputs['target_branch'], self.expected, 42),
                         workflow.inspect_pull_request('owner/gallery', self.inputs, self.baseline, lambda _: [self.pr]))

    def test_main_태그_옵션_및_query_삽입을_대상으로_받지_않는다(self):
        for branch in ('main', 'gitops-production', '--all', 'codex/work-a&state=closed', 'codex/work-a\nhead=b'):
            inputs = dict(self.inputs, target_branch=branch)
            with self.subTest(branch=branch), self.assertRaises(ValueError):
                workflow.validate_inputs(inputs)

    def test_실제_CLI가_GitHub_이벤트의_입력을_사용해_대기_없이_기록을_생성한다(self):
        event = self.root / 'event.json'
        event.write_text(json.dumps({'inputs': self.inputs}))
        environment = dict(os.environ, GITHUB_EVENT_PATH=str(event),
                           GITHUB_REF='refs/heads/main', GITHUB_REPOSITORY='owner/gallery')
        result = subprocess.run([sys.executable, workflow.__file__, 'prepare',
                                 '--repository', str(self.repository), '--baseline', self.baseline,
                                 '--patch', str(self.patch)], env=environment,
                                text=True, capture_output=True, timeout=10)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue(self.patch.is_file())
        self.assertEqual(self.inputs['reason'], json.loads((self.repository / RETIREMENT_PATH).read_text())['reason'])

    def test_실제_CLI는_main_외의_실행_브랜치를_거절한다(self):
        event = self.root / 'event.json'
        event.write_text(json.dumps({'inputs': self.inputs}))
        environment = dict(os.environ, GITHUB_EVENT_PATH=str(event),
                           GITHUB_REF='refs/heads/codex/work-untrusted', GITHUB_REPOSITORY='owner/gallery')
        result = subprocess.run([sys.executable, workflow.__file__, 'prepare',
                                 '--repository', str(self.repository), '--baseline', self.baseline,
                                 '--patch', str(self.patch)], env=environment,
                                text=True, capture_output=True, timeout=10)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('실행 브랜치는 main', result.stderr)
        self.assertFalse(self.patch.exists())

    def test_빈_검토_근거는_대기하지_않고_거절한다(self):
        self.inputs['reason'] = '  \n '
        with self.assertRaisesRegex(ValueError, 'reason'):
            self.generate()
        self.assertFalse(self.patch.exists())

    def test_최신_main이_반영되지_않은_브랜치의_누락을_폐기로_오인하지_않는다(self):
        self.reset_publisher()
        git(self.repository, 'checkout', '--detach', self.baseline)
        self.write('README.md', 'main에 추가된 변경\n')
        self.commit('main 추가 변경')
        latest_main = git(self.repository, 'rev-parse', 'HEAD')
        git(self.repository, 'checkout', '--detach', self.expected)
        with self.assertRaisesRegex(ValueError, '최신 main을 먼저'):
            workflow.generate_patch(self.repository, latest_main, self.inputs, self.patch)
        self.assertFalse(self.patch.exists())

    def test_폐기할_대상이_없으면_산출물을_만들지_않는다(self):
        git(self.repository, 'reset', '--hard', self.baseline)
        with self.assertRaisesRegex(ValueError, '폐기할 API.*없습니다'):
            self.generate()
        self.assertFalse(self.patch.exists())
