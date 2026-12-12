"""생성 명령의 실제 입력·출력과 기존 계약 검사 연동을 검증한다."""
from contextlib import redirect_stdout
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_contract_retirement as generator
import rolling_release as rolling
from contract_retirement import OPENAPI_PATH, RETIREMENT_PATH
from ops_common import git

APPLICATION_PATH = 'bootstrap/src/main/resources/application.yml'
SCRIPT = Path(generator.__file__).resolve()
ANSWERS = ['이전 API 호출 중단 확인', '새 API로 전환 완료', '이전 이미지로 복구', '통합 테스트 통과']


class PrepareContractRetirementTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        git(self.root, 'init', '-q')
        git(self.root, 'config', 'user.name', '검증')
        git(self.root, 'config', 'user.email', 'test@example.invalid')
        self.original_api = {
            'paths': {
                '/api/v1/legacy': {'post': {'responses': {'201': {'description': 'ok'}}}},
                '/api/v1/current': {'get': {'responses': {'200': {'description': 'ok'}}}},
            },
            'components': {'schemas': {'LegacyRequest': {'type': 'object'}}},
        }
        self.original_config = {'app': {'admin': {'setup': {'token': '${ADMIN_SETUP_TOKEN:}'},
                                                'require-mfa-enrollment': True},
                                        'payment': {'unused': True}}}
        self.write(OPENAPI_PATH, self.original_api)
        self.write(APPLICATION_PATH, self.original_config)
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', '기준')
        self.base = git(self.root, 'rev-parse', 'HEAD')
        self.fresh_api = copy.deepcopy(self.original_api)
        del self.fresh_api['paths']['/api/v1/legacy']
        del self.fresh_api['components']['schemas']['LegacyRequest']
        self.fresh_config = copy.deepcopy(self.original_config)
        del self.fresh_config['app']['admin']['setup']
        del self.fresh_config['app']['payment']['unused']
        self.candidate()

    def write(self, path, value):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value, ensure_ascii=False))

    def candidate(self):
        self.write(OPENAPI_PATH, self.fresh_api)
        self.write(APPLICATION_PATH, self.fresh_config)

    def prepare(self, prompt=None, overwrite=False):
        responses = iter(ANSWERS)
        with redirect_stdout(io.StringIO()):
            return generator.prepare(self.root, self.base, 'legacy-api',
                                     prompt or (lambda question: next(responses)), overwrite)

    def test_경로와_해시를_직접_입력하지_않고_기존_검사에_맞는_기록을_만든다(self):
        review = self.prepare()
        self.assertEqual(self.base, review['baseline'])
        self.assertRegex(review['id'], r'^\d{8}-legacy-api$')
        self.assertEqual([
            (OPENAPI_PATH, ['paths', '/api/v1/legacy']),
            (OPENAPI_PATH, ['components', 'schemas', 'LegacyRequest']),
            (APPLICATION_PATH, ['app', 'admin', 'setup']),
        ], [(item['file'], item['path']) for item in review['removals']])
        self.assertEqual(ANSWERS, [review[field] for field in generator.QUESTIONS])
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', '생성 기록')
        self.assertIsNone(rolling.check_source(self.root, self.base, git(self.root, 'rev-parse', 'HEAD')))

    def test_실제_CLI에서_네_질문에_답하면_JSON을_저장한다(self):
        result = subprocess.run([sys.executable, str(SCRIPT), '--base', self.base, '--name', 'legacy-api'],
                                cwd=self.root, env=os.environ.copy(), input='\n'.join(ANSWERS) + '\n',
                                text=True, capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('폐기할 항목 3개', result.stdout)
        self.assertEqual(ANSWERS[0], json.loads((self.root / RETIREMENT_PATH).read_text())['reason'])

    def test_작성_중인_기록은_기본적으로_덮어쓰지_않는다(self):
        self.write(RETIREMENT_PATH, {'reason': '작성 중인 근거'})
        before = (self.root / RETIREMENT_PATH).read_bytes()
        with self.assertRaisesRegex(ValueError, '작성 중인 검토 기록'):
            self.prepare()
        self.assertEqual(before, (self.root / RETIREMENT_PATH).read_bytes())

    def test_명시한_경우에만_작성_중인_기록을_교체한다(self):
        self.write(RETIREMENT_PATH, {'reason': '작성 중인 근거'})
        self.prepare(overwrite=True)
        self.assertEqual(self.base, json.loads((self.root / RETIREMENT_PATH).read_text())['baseline'])

    def test_입력을_취소하면_기존_파일을_보존한다(self):
        self.write(RETIREMENT_PATH, {'reason': '작성 중인 근거'})
        before = (self.root / RETIREMENT_PATH).read_bytes()
        answers = iter(ANSWERS[:2])

        def canceled(question):
            answer = next(answers, None)
            if answer is None:
                raise EOFError()
            return answer

        with self.assertRaises(EOFError):
            self.prepare(canceled, overwrite=True)
        self.assertEqual(before, (self.root / RETIREMENT_PATH).read_bytes())

    def test_폐기_대상이_없으면_기록을_만들지_않는다(self):
        self.write(OPENAPI_PATH, self.original_api)
        self.write(APPLICATION_PATH, self.original_config)
        with self.assertRaisesRegex(ValueError, '폐기할 API.*없습니다'):
            self.prepare()
        self.assertFalse((self.root / RETIREMENT_PATH).exists())

    def test_전체_파일_삭제는_예외_기록으로_감추지_않는다(self):
        (self.root / APPLICATION_PATH).unlink()
        with self.assertRaisesRegex(ValueError, '파일 전체 삭제'):
            self.prepare()
        self.assertFalse((self.root / RETIREMENT_PATH).exists())

    def test_남은_schema_참조가_있으면_기록을_저장하지_않는다(self):
        self.fresh_api['components']['schemas']['Broken'] = {'$ref': '#/components/schemas/LegacyRequest'}
        self.candidate()
        with self.assertRaisesRegex(ValueError, '폐기 schema를 참조'):
            self.prepare()
        self.assertFalse((self.root / RETIREMENT_PATH).exists())

    def test_삭제_외의_MFA_설정_변경은_자동_허용하지_않는다(self):
        self.fresh_config['app']['admin']['require-mfa-enrollment'] = False
        self.candidate()
        with self.assertRaisesRegex(ValueError, 'app.admin.require-mfa-enrollment'):
            self.prepare()
        self.assertFalse((self.root / RETIREMENT_PATH).exists())

    def test_삭제_외의_API_응답_변경은_자동_허용하지_않는다(self):
        del self.fresh_api['paths']['/api/v1/current']['get']['responses']['200']
        self.candidate()
        with self.assertRaisesRegex(ValueError, '검토한 삭제 외의 비호환 변경'):
            self.prepare()
        self.assertFalse((self.root / RETIREMENT_PATH).exists())

    def test_검토_입력_중_대상이_바뀌면_이전_범위로_저장하지_않는다(self):
        responses = iter(ANSWERS)

        def changed(question):
            self.fresh_api['paths'].pop('/api/v1/current', None)
            self.candidate()
            return next(responses)

        with self.assertRaisesRegex(ValueError, '입력 중 폐기 대상이 변경'):
            self.prepare(changed)
        self.assertFalse((self.root / RETIREMENT_PATH).exists())
