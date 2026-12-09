"""실제 Git 이력과 운영 응답으로 DB 전환의 허용·차단·재시도·롤백 경계를 확인한다."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import yaml
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import rolling_release as rolling
import schema_transition as schema
from ops_common import git

SCRIPTS = Path(__file__).resolve().parents[1]
DIGEST = 'sha256:' + 'a' * 64
BASE = schema.MIGRATIONS + 'V1__base.sql'
EXPAND = schema.MIGRATIONS + 'V2__expand.sql'
CONTRACT = schema.MIGRATIONS + 'V3__contract.sql'
BACKFILL = schema.MIGRATIONS + 'V3__backfill.sql'


def row(path, sql, **overrides):
    return {'version': schema.migration(path), 'script': Path(path).name, 'checksum': schema.checksum(sql),
            'success': 1, 'type': 'SQL', **overrides}


def consumer(sha, name='app', kind='Pod', phase='Running'):
    spec = {'containers': [{'name': name, 'image': f'ghcr.io/ljkhyeong/happygallery-app:{sha}@{DIGEST}'}]}
    return {'kind': kind, 'metadata': {'name': name}, 'status': {'phase': phase},
            'spec': spec if kind == 'Pod' else {'template': {'spec': spec}}}


class TransitionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='hg-schema-test-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        git(self.root, 'init', '-q')
        git(self.root, 'config', 'user.name', '검증')
        git(self.root, 'config', 'user.email', 'test@example.invalid')
        self.write(BASE, 'CREATE TABLE samples (id BIGINT, old_name VARCHAR(20));')
        self.base = self.commit()
        self.write(EXPAND, 'ALTER TABLE samples ADD new_name VARCHAR(20) NULL;')
        self.write('app.txt', '두 컬럼 저장 또는 기존 컬럼 사용 제거 버전')
        self.floor = self.commit()
        self.value = self.definition()
        self.save_review(CONTRACT, 'ALTER TABLE samples DROP COLUMN old_name;', self.value)
        self.candidate = self.commit()
        self.state = self.root / 'state'
        self.release = self.state / 'candidate'
        self.release.mkdir(parents=True)
        self.previous_manifest = self.manifest(self.floor, 'previous.yaml')
        self.candidate_manifest = self.manifest(self.candidate, 'candidate.yaml')
        self.rows = [row(BASE, (self.root / BASE).read_text()), row(EXPAND, (self.root / EXPAND).read_text())]

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)

    def commit(self):
        git(self.root, 'add', '.')
        git(self.root, 'commit', '-qm', '검증 변경', '--allow-empty')
        return git(self.root, 'rev-parse', 'HEAD')

    def definition(self, **overrides):
        return {'phase': 'contract', 'requires': [EXPAND], 'compatible_source': self.floor,
                'checks': [{'kind': 'columns_equal', 'table': 'samples', 'left': 'old_name', 'right': 'new_name'}],
                **{key: '대상 데이터·구버전 호환·복구·검증의 구체적인 검토 근거' for key in schema.REASONS}, **overrides}

    def save_review(self, path, sql, value):
        value['migration'] = path
        value['sha256'] = hashlib.sha256(sql.encode()).hexdigest()
        self.write(path, sql)
        self.write(schema.REVIEWS + Path(path).stem + '.json', json.dumps(value, ensure_ascii=False))

    def manifest(self, sha, name):
        path = self.root / name
        path.write_text(yaml.safe_dump_all([consumer(sha, kind='Deployment')]))
        return path

    def prepare(self):
        schema.prepare(self.root, self.previous_manifest, self.candidate_manifest, self.release, self.state)

    def runtime(self, rows=None, objects=None, bad_data=False):
        rows = self.rows if rows is None else rows
        objects = [consumer(self.floor)] if objects is None else objects
        def query(sql):
            if 'flyway_schema_history' in sql:
                return '\n'.join(json.dumps(item) for item in rows)
            if sql.startswith('SELECT COUNT(*)'):
                return '1' if bad_data else '0'
            raise AssertionError('예상 밖 쿼리: ' + sql)
        return patch.object(schema, 'query', side_effect=query), patch.object(schema, 'kube', return_value=json.dumps({'items': objects}))

    def test_Flyway_CRC32는_BOM과_줄바꿈만_제외한다(self):
        self.assertEqual(-873187034, schema.checksum('123456789'))
        self.assertEqual(schema.checksum('SELECT 1;SELECT 2;'), schema.checksum('\ufeffSELECT 1;\r\nSELECT 2;\r'))
        self.assertNotEqual(schema.checksum('SELECT 1;'), schema.checksum('SELECT  1;'))
        self.assertEqual('2', schema.migration(schema.MIGRATIONS + 'V02_0__x.sql'))

    def test_선행_호환_배포가_있으면_축소_SQL을_CI에서_허용한다(self):
        self.assertIsNone(rolling.check_source(self.root, self.floor, self.candidate))

    def test_확장과_전환을_한꺼번에_건너뛰는_배포를_차단한다(self):
        with self.assertRaisesRegex(ValueError, '선행 호환'):
            rolling.check_source(self.root, self.base, self.candidate)
        missing = copy.deepcopy(self.value)
        missing['requires'] = [schema.MIGRATIONS + 'V4__later.sql']
        self.write(missing['requires'][0], 'CREATE TABLE later (id INT);')
        self.save_review(CONTRACT, (self.root / CONTRACT).read_text(), missing)
        with self.assertRaisesRegex(ValueError, '선행 migration'):
            rolling.check_source(self.root, self.floor, self.commit())

    def test_기존_전환_검토_기록을_수정하거나_삭제하지_못한다(self):
        path = self.root / (schema.REVIEWS + Path(CONTRACT).stem + '.json')
        for content in ('{}', None):
            with self.subTest(content=content):
                if content is None:
                    path.unlink()
                else:
                    path.write_text(content)
                with self.assertRaisesRegex(ValueError, '수정·삭제'):
                    rolling.check_source(self.root, self.candidate, self.commit())

    def test_검토_JSON은_파괴적_SQL과_검증쿼리_우회권한이_아니다(self):
        for sql in ('DROP TABLE samples;', 'DELETE FROM samples;', 'UPDATE samples SET new_name=old_name;',
                    'ALTER TABLE samples RENAME COLUMN old_name TO new_name;',
                    'ALTER TABLE samples DROP COLUMN old_name; /*! DROP TABLE users */'):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                schema.operations('contract', sql)
        for check in ({'kind': 'query', 'sql': 'SELECT evil()'}, {'kind': 'no_nulls', 'table': 'samples; DROP TABLE t', 'column': 'x'},
                      {'kind': 'columns_equal', 'table': 'samples', 'left': 'x', 'right': 'X'}):
            with self.subTest(check=check), self.assertRaises(ValueError):
                schema.check_query(check)
        self.assertIn('BINARY', schema.check_query(self.value['checks'][0]))

    def test_값을_남길_컬럼도_함께_삭제하는_전환을_차단한다(self):
        self.save_review(CONTRACT, 'ALTER TABLE samples DROP COLUMN old_name; ALTER TABLE samples DROP COLUMN new_name;', self.value)
        with self.assertRaisesRegex(ValueError, '값 이전'):
            schema.review(self.root, self.commit(), CONTRACT)

    def test_검토_해시가_다르면_차단한다(self):
        self.write(CONTRACT, 'ALTER TABLE samples DROP COLUMN new_name;')
        with self.assertRaisesRegex(ValueError, '해시'):
            schema.review(self.root, self.commit(), CONTRACT)

    def test_SQL_원문의_CRLF를_보존하여_해시를_검사한다(self):
        sql = '-- 검토\r\nALTER TABLE samples DROP COLUMN old_name;\r\n'
        self.save_review(CONTRACT, sql, self.value)
        revision = self.commit()
        self.assertEqual(sql, rolling.git_blob(self.root, revision, CONTRACT))
        self.assertEqual(self.value, schema.review(self.root, revision, CONTRACT))

    def test_더_높은_버전_성공도_선행_SQL_누락을_대신하지_못한다(self):
        rows = [self.rows[0], row(schema.MIGRATIONS + 'V99__other.sql', 'SELECT 1;')]
        a, b = self.runtime(rows=rows)
        with a, b, self.assertRaisesRegex(ValueError, '적용 성공'):
            self.prepare()
        self.assertFalse((self.state / schema.BARRIERS).exists())

    def test_선행_SQL의_체크섬_파일명_실패_중복을_검사한다(self):
        for override in ({'checksum': 0}, {'script': 'V2__wrong.sql'}, {'success': 0}, {'type': 'BASELINE'}):
            a, b = self.runtime(rows=[self.rows[0], {**self.rows[1], **override}])
            with self.subTest(override=override), a, b, self.assertRaises(ValueError):
                self.prepare()
        with self.assertRaises(ValueError):
            schema.applied(self.root, self.candidate, EXPAND, [*self.rows, self.rows[1]])

    def test_데이터_불일치이면_계획과_롤백제한을_기록하지_않는다(self):
        a, b = self.runtime(bad_data=True)
        with a, b, self.assertRaisesRegex(ValueError, '데이터 검증 실패'):
            self.prepare()
        self.assertFalse((self.release / schema.PLAN).exists())

    def test_종료중_구버전_Pod와_구버전_배치_템플릿도_차단한다(self):
        for obj in (consumer(self.base, 'terminating'), consumer(self.base, 'worker', kind='Deployment')):
            a, b = self.runtime(objects=[consumer(self.floor), obj])
            with self.subTest(name=obj['metadata']['name']), a, b, self.assertRaisesRegex(ValueError, '선행 호환'):
                self.prepare()
        done = consumer(self.base, phase='Succeeded')
        a, b = self.runtime(objects=[consumer(self.floor), done])
        with a, b:
            self.prepare()

    def test_SHA없는_DB_작업과_조회_실패는_차단한다(self):
        obj = consumer(self.floor, 'external')
        obj['spec']['containers'][0] = {'name': 'job', 'image': 'other:1', 'env': [{'name': 'DB_URL', 'value': 'jdbc:mysql://mysql/db'}]}
        a, b = self.runtime(objects=[consumer(self.floor), obj])
        with a, b, self.assertRaisesRegex(ValueError, 'source SHA'):
            self.prepare()
        with patch.object(schema, 'kube', side_effect=RuntimeError('secret output')), self.assertRaisesRegex(ValueError, '운영 DB 검증') as error:
            schema.query('SELECT 1;')
        self.assertNotIn('secret output', str(error.exception))

    def test_정상_준비는_적용전_롤백을_제한하고_부분실패에도_유지한다(self):
        a, b = self.runtime()
        with a, b:
            self.prepare()
        schema.barrier_check(self.root, self.floor, self.state)
        with self.assertRaisesRegex(ValueError, '선행 호환'):
            schema.barrier_check(self.root, self.base, self.state)
        self.assertEqual(0o600, (self.release / schema.PLAN).stat().st_mode & 0o777)
        (self.state / schema.BARRIERS).unlink()
        with self.assertRaises(ValueError):
            schema.barrier_check(self.root, self.base, self.state)

    def test_미적용_재시도는_선행조건을_다시_검사하고_완료는_적용이력을_요구한다(self):
        a, b = self.runtime()
        with a, b:
            self.prepare()
            schema.verify(self.root, self.release, resume=True)
            with self.assertRaisesRegex(ValueError, '적용 성공'):
                schema.verify(self.root, self.release)
        a, b = self.runtime(bad_data=True)
        with a, b, self.assertRaisesRegex(ValueError, '데이터 검증 실패'):
            schema.verify(self.root, self.release, resume=True)

    def test_축소_적용후_재시도는_삭제된_컬럼을_다시_조회하지_않는다(self):
        a, b = self.runtime()
        with a, b:
            self.prepare()
        rows = [*self.rows, row(CONTRACT, (self.root / CONTRACT).read_text())]
        a, b = self.runtime(rows=rows, bad_data=True)
        with a as query, b:
            schema.verify(self.root, self.release, resume=True)
            schema.verify(self.root, self.release)
        self.assertEqual(2, query.call_count)

    def test_백필은_NULL만_복사하고_완료후_값_일치를_검증한다(self):
        value = self.definition(phase='backfill', checks=[{'kind': 'no_nulls', 'table': 'samples', 'column': 'old_name'}])
        self.save_review(BACKFILL, 'UPDATE samples SET new_name=old_name WHERE new_name IS NULL;', value)
        revision = self.commit()
        self.assertEqual(value, schema.review(self.root, revision, BACKFILL))
        with patch.object(schema, 'query', return_value='1'), self.assertRaisesRegex(ValueError, '데이터 검증 실패'):
            schema.post_checks(self.root, revision, value)
        for sql in ('UPDATE samples SET new_name=old_name WHERE old_name IS NULL;', 'UPDATE samples SET new_name=old_name;', 'UPDATE samples SET new_name=UPPER(old_name) WHERE new_name IS NULL;'):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                schema.operations('backfill', sql)

    def test_NOT_NULL이_타입_기본값_문자정렬_등을_몰래_바꾸지_못한다(self):
        value = self.definition(checks=[{'kind': 'no_nulls', 'table': 'samples', 'column': 'new_name'}])
        self.save_review(CONTRACT, 'ALTER TABLE samples MODIFY COLUMN new_name VARCHAR(20) NOT NULL;', value)
        revision = self.commit()
        column = {'type': 'varchar(20)', 'default': None, 'extra': '', 'comment': '', 'collation': 'utf8mb4_0900_ai_ci', 'table_collation': 'utf8mb4_0900_ai_ci'}
        def verify(item):
            with patch.object(schema, 'query', side_effect=lambda sql: '0' if sql.startswith('SELECT COUNT') else json.dumps(item)):
                schema.before_checks(self.root, revision, value)
        verify(column)
        for change in ({'type': 'varchar(100)'}, {'default': 'x'}, {'extra': 'auto_increment'}, {'comment': '보존할 주석'}, {'collation': 'utf8mb4_bin'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify({**column, **change})

    def test_쿼리는_읽기전용이며_비밀번호를_호스트_인수에_싣지_않는다(self):
        with patch.object(schema, 'kube', return_value='0') as kube:
            self.assertEqual('0', schema.query('SELECT COUNT(*) FROM samples;'))
        args, kwargs = kube.call_args
        self.assertIn('START TRANSACTION READ ONLY', kwargs['input'])
        self.assertIn('MAX_EXECUTION_TIME=10000', kwargs['input'])
        self.assertIn('MYSQL_PWD="$MYSQL_ROOT_PASSWORD"', args[-1])

    def test_앱이_없는_기존_DB를_빈_DB_첫배포로_오인하지_않는다(self):
        with patch.object(schema, 'query', return_value='0'):
            schema.first_deploy(self.root, self.candidate)
        with patch.object(schema, 'query', return_value='4'), self.assertRaisesRegex(ValueError, 'current release'):
            schema.first_deploy(self.root, self.candidate)

    def test_데이터_검증_실패는_실제_롤링_preflight_호출을_중단한다(self):
        executable = self.root / 'kubectl'
        (self.root / 'rows.json').write_text('\n'.join(json.dumps(item) for item in self.rows))
        (self.root / 'objects.json').write_text(json.dumps({'items': [consumer(self.floor)]}))
        executable.write_text('#!' + sys.executable + '''
import os, sys
from pathlib import Path
if 'exec' in sys.argv:
    sql = sys.stdin.read()
    print(Path(os.environ['TEST_ROWS']).read_text() if 'flyway_schema_history' in sql else '1')
else:
    print(Path(os.environ['TEST_OBJECTS']).read_text())
''')
        executable.chmod(0o755)
        script = '''
set -eu
. "$TEST_SCRIPTS/common.sh"
SCRIPT_DIR=$TEST_SCRIPTS
. "$TEST_SCRIPTS/rolling-support.sh"
REPO_ROOT=$TEST_REPOSITORY
state_root=$TEST_STATE
release_dir=$TEST_RELEASE
manifest=$TEST_MANIFEST
IMAGE_TAG=$TEST_SHA
python3() {
    case "$1" in
        */rolling_release.py) return 0 ;;
        */ops_commands.py) printf '%s\\n' "$TEST_IMAGE" ;;
        *) command python3 "$@" ;;
    esac
}
kube() {
    case "$*" in
        *jsonpath*) printf '%s\\n' "$TEST_IMAGE" ;;
        *'get deployment app'*) printf 'deployment.apps/app\\n' ;;
        *'get nodes'*) printf 'node\\n' ;;
    esac
}
rolling_preflight
printf 'PRECHECK_BYPASSED\\n'
'''
        current = self.state / 'current'
        current.mkdir()
        (current / 'manifests.yaml').write_text(self.previous_manifest.read_text())
        environment = {**os.environ, 'TEST_SCRIPTS': str(SCRIPTS), 'TEST_REPOSITORY': str(self.root),
                       'TEST_STATE': str(self.state), 'TEST_RELEASE': str(self.release),
                       'TEST_MANIFEST': str(self.candidate_manifest), 'TEST_SHA': self.candidate,
                       'TEST_IMAGE': consumer(self.floor)['spec']['containers'][0]['image'],
                       'TEST_ROWS': str(self.root / 'rows.json'), 'TEST_OBJECTS': str(self.root / 'objects.json'),
                       'KUBECTL_BIN': str(executable)}
        result = subprocess.run(['bash', '-c', script], env=environment, capture_output=True, text=True, timeout=30)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('데이터 검증 실패', result.stderr)
        self.assertNotIn('PRECHECK_BYPASSED', result.stdout)


if __name__ == '__main__':
    unittest.main()
