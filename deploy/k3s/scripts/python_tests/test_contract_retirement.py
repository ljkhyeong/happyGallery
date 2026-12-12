"""검토된 폐기 범위와 그 밖의 API·보안 설정 차단을 실제 Git으로 검증한다."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rolling_release as rolling
from contract_retirement import OPENAPI_PATH, RETIREMENT_PATH
from ops_common import fingerprint, git

APPLICATION_PATH = 'bootstrap/src/main/resources/application.yml'


class ContractRetirementTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        git(self.root, 'init', '-q')
        git(self.root, 'config', 'user.name', '검증')
        git(self.root, 'config', 'user.email', 'test@example.invalid')
        self.original_api = {
            'openapi': '3.1.0',
            'paths': {
                '/api/v1/admin/setup': {'post': {'responses': {'201': {'description': 'created'}}}},
                '/api/v1/admin/auth/mfa': {'get': {'responses': {'200': {'description': 'ok'}}}},
            },
            'components': {'schemas': {'AdminSetupRequest': {'type': 'object'}}},
        }
        self.original_config = {'app': {'admin': {'setup': {'token': '${ADMIN_SETUP_TOKEN:}'},
                                                'require-mfa-enrollment': True}}}
        self.write(OPENAPI_PATH, self.original_api)
        self.write(APPLICATION_PATH, self.original_config)
        self.base = self.commit()
        self.fresh_api = copy.deepcopy(self.original_api)
        del self.fresh_api['paths']['/api/v1/admin/setup']
        del self.fresh_api['components']['schemas']['AdminSetupRequest']
        self.fresh_config = copy.deepcopy(self.original_config)
        del self.fresh_config['app']['admin']['setup']
        self.review = {
            'id': '20261212-admin-setup', 'baseline': self.base,
            'reason': '최초 설정 API 폐기', 'scope': '전용 경로·schema·설정만 제거',
            'compatibility': '일반 로그인·MFA 유지', 'recovery': '이전 이미지 사용',
            'verification': '계약 폐기 회귀 검사',
            'removals': [
                {'file': OPENAPI_PATH, 'path': ['paths', '/api/v1/admin/setup'],
                 'sha256': fingerprint(self.original_api['paths']['/api/v1/admin/setup'])},
                {'file': OPENAPI_PATH, 'path': ['components', 'schemas', 'AdminSetupRequest'],
                 'sha256': fingerprint(self.original_api['components']['schemas']['AdminSetupRequest'])},
                {'file': APPLICATION_PATH, 'path': ['app', 'admin', 'setup'],
                 'sha256': fingerprint(self.original_config['app']['admin']['setup'])},
            ],
        }
        self.candidate()

    def write(self, path, value):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(value, ensure_ascii=False))

    def candidate(self):
        self.write(OPENAPI_PATH, self.fresh_api)
        self.write(APPLICATION_PATH, self.fresh_config)
        self.write(RETIREMENT_PATH, self.review)

    def commit(self):
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', '검증')
        return git(self.root, 'rev-parse', 'HEAD')

    def check(self, baseline=None):
        head = self.commit()
        return rolling.check_source(self.root, baseline or self.base, head)

    def test_해시가_일치하는_폐기와_일반_API_확장은_허용한다(self):
        self.fresh_api['paths']['/api/v1/notices'] = {'get': {'responses': {'200': {'description': 'ok'}}}}
        self.candidate()
        self.assertIsNone(self.check())

    def test_검토_기록이_없으면_기존_삭제_차단을_유지한다(self):
        (self.root / RETIREMENT_PATH).unlink()
        with self.assertRaisesRegex(ValueError, '보호 설정.*app.admin.setup'):
            self.check()

    def test_기준_항목_해시가_틀리면_폐기를_허용하지_않는다(self):
        self.review['removals'][0]['sha256'] = '0' * 64
        self.candidate()
        with self.assertRaisesRegex(ValueError, '해시 불일치'):
            self.check()

    def test_기록한_설정_외의_MFA_설정_변경은_계속_차단한다(self):
        self.fresh_config['app']['admin']['require-mfa-enrollment'] = False
        self.candidate()
        with self.assertRaisesRegex(ValueError, 'app.admin.require-mfa-enrollment'):
            self.check()

    def test_기록하지_않은_다른_API_삭제는_계속_차단한다(self):
        del self.fresh_api['paths']['/api/v1/admin/auth/mfa']
        self.candidate()
        with self.assertRaisesRegex(ValueError, '/api/v1/admin/auth/mfa'):
            self.check()

    def test_후보에_남아_있는_항목은_폐기로_처리하지_않는다(self):
        self.fresh_api = copy.deepcopy(self.original_api)
        self.candidate()
        with self.assertRaisesRegex(ValueError, '후보 소스에 남아'):
            self.check()

    def test_검토_대상의_상위_하위_중복을_차단한다(self):
        self.review['removals'].append(copy.deepcopy(self.review['removals'][0]))
        self.candidate()
        with self.assertRaisesRegex(ValueError, '중복되거나 겹칩니다'):
            self.check()

    def test_검토_근거가_비어_있으면_차단한다(self):
        self.review['verification'] = ''
        self.candidate()
        with self.assertRaisesRegex(ValueError, '검토 근거 누락'):
            self.check()

    def test_SQL이나_임의_파일은_계약_폐기_대상이_될_수_없다(self):
        self.review['removals'][0]['file'] = 'bootstrap/src/main/resources/db/migration/V1__baseline.sql'
        self.candidate()
        with self.assertRaisesRegex(ValueError, '허용할 수 없는 파일'):
            self.check()

    def test_폐기한_schema를_참조하는_새_계약을_차단한다(self):
        self.fresh_api['components']['schemas']['Broken'] = {'$ref': '#/components/schemas/AdminSetupRequest'}
        self.candidate()
        with self.assertRaisesRegex(ValueError, '폐기 schema를 참조'):
            self.check()

    def test_같은_전환_id의_내용을_고칠_수_없다(self):
        previous = self.commit()
        self.review['reason'] = '다른 근거'
        self.candidate()
        with self.assertRaisesRegex(ValueError, '기존 계약 폐기 검토 id'):
            self.check(previous)

    def test_검토_기록이_남아_있어도_다음_배포의_삭제를_허용하지_않는다(self):
        self.commit()
        self.write(OPENAPI_PATH, self.original_api)
        restored = self.commit()
        self.write(OPENAPI_PATH, self.fresh_api)
        with self.assertRaisesRegex(ValueError, 'OpenAPI 비호환 변경'):
            self.check(restored)

    def test_비교_기준_계약이_검토_기준과_달라지면_차단한다(self):
        changed_api = copy.deepcopy(self.original_api)
        changed_api['paths']['/api/v1/admin/setup']['post']['description'] = '검토 후 달라진 계약'
        self.write(OPENAPI_PATH, changed_api)
        (self.root / RETIREMENT_PATH).unlink()
        changed_base = self.commit()
        self.candidate()
        with self.assertRaisesRegex(ValueError, '비교 기준의.*해시 불일치'):
            self.check(changed_base)

    def test_이미_폐기된_소스에_검토_기록을_추가해도_검사한다(self):
        (self.root / RETIREMENT_PATH).unlink()
        already_removed = self.commit()
        self.write(RETIREMENT_PATH, self.review)
        self.assertIsNone(self.check(already_removed))

    def test_사용자_스테이징을_보존하며_미커밋_검토_기록을_검사한다(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'tools'))
        from check_working_compatibility import check
        (self.root / 'staged').write_text('보존')
        git(self.root, 'add', 'staged')
        before = git(self.root, 'write-tree')
        check(self.root, self.base)
        self.assertEqual(before, git(self.root, 'write-tree'))
