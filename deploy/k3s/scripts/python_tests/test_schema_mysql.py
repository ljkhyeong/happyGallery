"""운영과 같은 MySQL 이미지에서 검증 SQL·DDL·이력 조회를 확인한다. CI에서는 생략하지 않는다."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import schema_transition as schema
from ops_common import dig, documents

ROOT = Path(__file__).resolve().parents[4]


class MySQLTransitionTest(unittest.TestCase):
    @classmethod
    def docker(cls, *args, input=None):
        result = subprocess.run(['docker', *args], input=input, text=True, capture_output=True, timeout=180)
        if result.returncode:
            raise RuntimeError(result.stderr)
        return result.stdout.strip()

    @classmethod
    def setUpClass(cls):
        try:
            if not shutil.which('docker'):
                raise RuntimeError('Docker 실행 파일 없음')
            cls.docker('info', '--format', '{{.ServerVersion}}')
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            if os.environ.get('CI') == 'true':
                raise RuntimeError('CI에서는 MySQL 전환 검증에 Docker가 필요합니다.') from error
            raise unittest.SkipTest('Docker에 접근할 수 없어 실제 MySQL 검증을 생략합니다.') from error
        mysql = next(d for d in documents(ROOT / 'deploy/k3s/base/mysql.yaml') if d['kind'] == 'StatefulSet')
        image = dig(mysql, 'spec', 'template', 'spec', 'containers', 0, 'image')
        cls.container = cls.docker('run', '--detach', '--rm', '--network', 'none',
                                   '-e', 'MYSQL_ALLOW_EMPTY_PASSWORD=yes', '-e', 'MYSQL_DATABASE=happygallery', image)
        cls.addClassCleanup(lambda: cls.docker('rm', '--force', cls.container))
        for _ in range(90):
            try:
                # 초기화용 임시 서버는 skip-networking이다. 최종 서버가 뜬 뒤 검사한다.
                cls.docker('exec', cls.container, 'mysql', '--protocol=TCP', '--host=127.0.0.1',
                           '-uroot', '-NBe', 'SELECT 1;', 'happygallery')
                return
            except RuntimeError:
                time.sleep(1)
        raise RuntimeError('검증용 MySQL이 준비되지 않았습니다.')

    @classmethod
    def sql(cls, sql):
        return cls.docker('exec', '-i', cls.container, 'mysql', '-uroot', '-NBr', 'happygallery', input=sql)

    def kubectl(self, *args, input=None):
        if args[:3] != ('exec', '-i', 'mysql-0'):
            raise AssertionError('예상하지 않은 Kubernetes 호출입니다.')
        return self.docker('exec', '-i', self.container, *args[4:], input=input)

    def setUp(self):
        self.sql('DROP TABLE IF EXISTS samples; DROP TABLE IF EXISTS flyway_schema_history; '
                 'CREATE TABLE samples (old_name VARCHAR(20), new_name VARCHAR(20)); '
                 "INSERT INTO samples VALUES ('가', NULL), ('A', 'a');")
        self.patch = patch.object(schema, 'kube', self.kubectl)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_실제_MySQL에서_백필과_대소문자_NULL_검증후_축소한다(self):
        check = {'kind': 'columns_equal', 'table': 'samples', 'left': 'old_name', 'right': 'new_name'}
        with self.assertRaisesRegex(ValueError, '데이터 검증 실패'):
            schema.data_checks([check])
        self.sql('UPDATE samples SET new_name=old_name WHERE new_name IS NULL;')
        # 기본 collation에서는 A=a여도 데이터 이전 검증은 차이를 찾는다.
        with self.assertRaises(ValueError):
            schema.data_checks([check])
        self.sql('UPDATE samples SET new_name=old_name;')
        schema.data_checks([check])
        value = {'phase': 'contract', 'migration': 'test', 'checks': [{'kind': 'no_nulls', 'table': 'samples', 'column': 'new_name'}]}
        ddl = 'ALTER TABLE samples MODIFY COLUMN new_name VARCHAR(20) NOT NULL;'
        with patch.object(schema.rolling, 'git_blob', return_value=ddl):
            schema.before_checks('.', 'revision', value)
        self.sql(ddl + ' ALTER TABLE samples DROP COLUMN old_name;')
        self.assertEqual('2', schema.query('SELECT COUNT(*) FROM samples;'))
        with self.assertRaises(ValueError):
            schema.query("UPDATE samples SET new_name='changed';")
        self.assertEqual('2', self.sql("SELECT COUNT(*) FROM samples WHERE new_name <> 'changed';"))

    def test_실제_MySQL의_Flyway_이력형식과_체크섬을_검사한다(self):
        sql = 'ALTER TABLE samples ADD spare INT NULL;'
        path = schema.MIGRATIONS + 'V2__expand.sql'
        self.sql('CREATE TABLE flyway_schema_history (installed_rank INT PRIMARY KEY, version VARCHAR(50), '
                 'script VARCHAR(200), checksum INT, success BOOLEAN, type VARCHAR(20)); '
                 f"INSERT INTO flyway_schema_history VALUES (1, '2', 'V2__expand.sql', {schema.checksum(sql)}, 1, 'SQL');")
        with patch.object(schema.rolling, 'git_blob', return_value=sql):
            self.assertTrue(schema.applied('.', 'revision', path, schema.history()))
            self.sql('UPDATE flyway_schema_history SET checksum=0;')
            with self.assertRaisesRegex(ValueError, '체크섬'):
                schema.applied('.', 'revision', path, schema.history())
        self.sql('UPDATE flyway_schema_history SET success=0;')
        with self.assertRaisesRegex(ValueError, '실패한 migration'):
            schema.history()


if __name__ == '__main__':
    unittest.main()
