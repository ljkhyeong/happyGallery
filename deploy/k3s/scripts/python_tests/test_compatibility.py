"""이전 구현의 40개 회귀 테스트에서 수집한 계약 판정과 실제 Git 동작을 검증한다."""
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rolling_release as rolling
import renovate_policy as policy
from openapi_compatibility import OpenapiCompatibility
from ops_common import git

VECTORS = json.loads(Path(__file__).with_name('compatibility_vectors.json').read_text())


class CompatibilityTest(unittest.TestCase):
    def test_인프라_digest_고정은_CI와_새벽에만_운영_허용(self):
        base = Path(__file__).resolve().parents[2] / 'base'
        for name in rolling.PROTECTED_WORKLOADS:
            with self.subTest(name=name):
                old = rolling.documents(base / (name + '.yaml'))
                # 운영 이미지의 기존 digest와 무관하게 최초 고정 상황을 구성한다.
                container = rolling.workload(old, name)['spec']['template']['spec']['containers'][0]
                container['image'] = container['image'].partition('@')[0]
                fresh = copy.deepcopy(old)
                spec = rolling.workload(fresh, name)['spec']['template']['spec']
                spec['containers'][0]['image'] += '@sha256:' + 'a' * 64
                self.assertFalse(rolling.protected_changes(old, fresh, [name]))
                for hour, blocked in [(14, True), (15, False), (20, False), (21, True)]:
                    now = datetime(2026, 12, 20, hour, tzinfo=timezone.utc)
                    self.assertEqual(blocked, bool(rolling.protected_changes(old, fresh, [name], deployment_time=now)))
                spec['containers'][0]['command'] = ['other']
                self.assertTrue(rolling.protected_changes(old, fresh, [name]))

    def test_저장소와_버전_계열과_배포판을_고정한다(self):
        digest = '@sha256:' + 'a' * 64
        old = 'redis:7.4.9-alpine' + digest
        new_digest = '@sha256:' + 'b' * 64
        self.assertTrue(policy.allowed_image('redis', old, 'redis:7.4.9-alpine' + new_digest))
        self.assertTrue(policy.allowed_image('redis', old, 'redis:7.4.10-alpine' + new_digest))
        self.assertTrue(policy.allowed_image('alertmanager', 'prom/alertmanager:v0.32.1',
                                             'prom/alertmanager:v0.32.2' + digest))
        for tag in ('other/redis:7.4.10-alpine', 'redis:7.5.0-alpine', 'redis:8.4.9-alpine',
                    'redis:7.4.8-alpine', 'redis:7.4.10', 'redis:latest', 'redis:7.4.10-rc'):
            self.assertFalse(policy.allowed_image('redis', old, tag + new_digest), tag)
        for suffix in ('', '@sha256:abc', digest + 'f'):
            self.assertFalse(policy.allowed_image('redis', old, 'redis:7.4.10-alpine' + suffix))

    def test_보안_PR은_패치_한_줄만_허용한다(self):
        old = 'spec:\n  image: mysql:8.4.9\n  replicas: 1'
        new = old.replace('8.4.9', '8.4.10@sha256:' + 'b' * 64)
        policy.image_patch('mysql', old, new)
        for invalid in (new.replace('8.4.10', '8.4.9'), new.replace('8.4.10', '8.5.0'),
                        new.replace('replicas: 1', 'replicas: 0')):
            with self.assertRaises(ValueError):
                policy.image_patch('mysql', old, invalid)

    def test_Grafana_저장소_변경은_CI에서_거부하고_리소스_조정은_허용한다(self):
        base = Path(__file__).resolve().parents[2] / 'base'
        def blob(repo, revision, path):
            text = (base / Path(path).name).read_text()
            if path.endswith('/grafana.yaml') and revision == 'new':
                return text.replace('grafana/grafana:', 'other/grafana:')
            return text
        with patch.object(rolling, 'git_blob', blob):
            with self.assertRaisesRegex(ValueError, 'grafana 변경은 별도 전환 필요: .*image'):
                rolling.check_protected_sources('.', 'old', 'new')
        docs = rolling.documents(base / 'grafana.yaml')
        fresh = copy.deepcopy(docs)
        rolling.workload(fresh, 'grafana')['spec']['template']['spec']['containers'][0]['resources'] = {}
        self.assertEqual([], rolling.protected_changes(docs, fresh, ['grafana']))


    def test_openapi_기존_요청_응답_순환참조_판정을_유지한다(self):
        for index, vector in enumerate(VECTORS['openapi']):
            with self.subTest(index=index):
                errors = OpenapiCompatibility(vector['old'], vector['new']).differences()
                self.assertEqual(bool(vector['errors']), bool(errors), vector)

    def test_SQL_보호설정_초기화_검토해시의_기존_판정을_유지한다(self):
        for index, vector in enumerate(VECTORS['source']):
            with self.subTest(index=index):
                def blob(repo, revision, path):
                    value = vector['blobs'].get(revision + ':' + path)
                    if value is None:
                        raise RuntimeError('Git 파일을 읽을 수 없습니다: ' + path)
                    return value
                def optional(repo, revision, path):
                    return vector['blobs'].get(revision + ':' + path)
                with patch.object(rolling, 'git_blob', blob), patch.object(rolling, 'git_blob_if_present', optional), patch.object(rolling, 'git_diff_statuses', return_value=vector['statuses']):
                    if vector['failed']:
                        with self.assertRaises((ValueError, RuntimeError, KeyError, TypeError)):
                            rolling.validate_source_compatibility('.', 'old', 'new', vector['paths'])
                    else:
                        self.assertEqual(vector.get('result'), rolling.validate_source_compatibility('.', 'old', 'new', vector['paths']))

    def test_SQL_문자열과_주석이_파괴적인_명령을_숨기지_못한다(self):
        for sql in ["ALTER TABLE t ADD x INT NULL; DROP TABLE users", "/*! DROP TABLE users */", '/* unfinished']:
            with self.subTest(sql=sql):
                try:
                    statements = rolling.sql_statements(sql)
                    self.assertFalse(all(rolling.expand_statement(statement) for statement in statements))
                except ValueError:
                    pass
        self.assertEqual(["CREATE TABLE t (x VARCHAR(10) DEFAULT ';')"], rolling.sql_statements("-- start\nCREATE TABLE t (x VARCHAR(10) DEFAULT ';');"))

    def test_기반_서비스의_이미지_변경과_probe_삭제를_차단한다(self):
        original = {'spec': {'template': {'spec': {'containers': [{'image': 'mysql:8.4', 'readinessProbe': {'periodSeconds': 3}, 'resources': {'limits': {'memory': '1Gi'}}}]}}}}
        modified = copy.deepcopy(original)
        modified['spec']['template']['spec']['containers'][0]['resources'] = {}
        self.assertEqual(rolling.workload_contract(original), rolling.workload_contract(modified))
        for field in ('image', 'readinessProbe'):
            changed = copy.deepcopy(original)
            changed['spec']['template']['spec']['containers'][0].pop(field)
            self.assertNotEqual(rolling.workload_contract(original), rolling.workload_contract(changed))

    def test_사용자_스테이징을_보존하면서_새_migration을_검사한다(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[4] / 'tools'))
        from check_working_compatibility import check
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            git(root, 'init', '-q')
            git(root, 'config', 'user.name', '검증')
            git(root, 'config', 'user.email', 'test@example.invalid')
            (root / 'README').write_text('base')
            git(root, 'add', '.')
            git(root, 'commit', '-qm', '기준')
            base = git(root, 'rev-parse', 'HEAD')
            (root / 'staged').write_text('보존')
            git(root, 'add', 'staged')
            before = git(root, 'write-tree')
            path = root / 'bootstrap/src/main/resources/db/migration/V2__new.sql'
            path.parent.mkdir(parents=True)
            path.write_text('DROP TABLE samples;')
            with self.assertRaises(ValueError):
                check(root, base)
            self.assertEqual(before, git(root, 'write-tree'))
            path.write_text('CREATE TABLE samples (id BIGINT);')
            check(root, base)
            self.assertEqual(before, git(root, 'write-tree'))
