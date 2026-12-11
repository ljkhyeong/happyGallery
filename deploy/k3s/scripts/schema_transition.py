"""Flyway 이력·데이터·실행 버전을 확인하고 단계별 DB 전환을 허용한다."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import zlib
from ops_common import atomic_write, dig, documents, git, json_text, run
import rolling_release as rolling
from schema_guard import BARRIERS, PLAN, SHA, ancestor, barrier_check

MIGRATIONS = 'bootstrap/src/main/resources/db/migration/'
REVIEWS = 'deploy/k3s/migration-reviews/'
IDENTIFIER = r'[A-Za-z_][A-Za-z0-9_]*'
REASONS = ('reason', 'scope', 'compatibility', 'recovery', 'verification')


def checksum(sql):
    # Flyway ChecksumCalculator와 동일하게 BOM·CR/LF를 제외한 UTF-8 signed CRC32다.
    text = re.sub(r'\r\n|\r|\n', '', sql.removeprefix('\ufeff'))
    value = zlib.crc32(text.encode('utf-8'))
    return value if value < 2**31 else value - 2**32


def migration(path):
    match = re.fullmatch(re.escape(MIGRATIONS) + r'V([0-9]+(?:[._][0-9]+)*)__[^/]+\.sql', path)
    if not match:
        raise ValueError('지원하지 않는 versioned SQL migration 경로입니다.')
    parts = [int(x) for x in re.split(r'[._]', match[1])]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return '.'.join(map(str, parts))


def operations(stage, sql):
    result = []
    for statement in rolling.sql_statements(sql):
        if stage == 'backfill':
            match = re.fullmatch(rf'UPDATE\s+({IDENTIFIER})\s+SET\s+({IDENTIFIER})\s*=\s*({IDENTIFIER})\s+WHERE\s+\2\s+IS\s+NULL', statement, re.I)
            if match and match[2].lower() != match[3].lower():
                result.append(('backfill', *match.groups()))
                continue
        elif stage == 'contract':
            match = re.fullmatch(rf'ALTER\s+TABLE\s+({IDENTIFIER})\s+DROP\s+COLUMN\s+({IDENTIFIER})', statement, re.I)
            if match:
                result.append(('drop', *match.groups()))
                continue
            match = re.fullmatch(rf'ALTER\s+TABLE\s+({IDENTIFIER})\s+MODIFY\s+(?:COLUMN\s+)?({IDENTIFIER})\s+((?:VARCHAR\([0-9]+\)|BIGINT|INT|SMALLINT|TINYINT|DECIMAL\([0-9]+,\s*[0-9]+\)|DATETIME(?:\([0-6]\))?)(?:\s+UNSIGNED)?)\s+NOT\s+NULL', statement, re.I)
            if match:
                result.append(('not_null', *match.groups()))
                continue
        raise ValueError('단계별 허용 범위 밖 SQL입니다. 백필은 NULL 대상 컬럼 복사, 축소는 컬럼 삭제·NOT NULL만 지원합니다.')
    if not result:
        raise ValueError('비어 있는 migration입니다.')
    return result


def check_query(check):
    if not isinstance(check, dict):
        raise ValueError('데이터 검증 조건은 객체여야 합니다.')
    kind = check.get('kind')
    fields = {'no_nulls': ('table', 'column'), 'columns_equal': ('table', 'left', 'right'), 'empty_table': ('table',)}.get(kind)
    if not fields or set(check) != {'kind', *fields}:
        raise ValueError('지원하지 않는 데이터 검증 조건입니다.')
    if any(not isinstance(check[k], str) or not re.fullmatch(IDENTIFIER, check[k]) for k in fields):
        raise ValueError('데이터 검증 식별자가 올바르지 않습니다.')
    if kind == 'no_nulls':
        predicate = f"`{check['column']}` IS NULL"
    elif kind == 'columns_equal':
        if check['left'].lower() == check['right'].lower():
            raise ValueError('같은 컬럼끼리 비교할 수 없습니다.')
        predicate = f"NOT (BINARY `{check['left']}` <=> BINARY `{check['right']}`)"
    else:
        predicate = 'TRUE'
    return f"SELECT COUNT(*) FROM `{check['table']}` WHERE {predicate};"


def review(repository, revision, path):
    sql = rolling.git_blob(repository, revision, path)
    text = rolling.git_blob_if_present(repository, revision, REVIEWS + Path(path).stem + '.json')
    if text is None:
        return None
    value = json.loads(text)
    if 'phase' not in value:
        return None
    expected = {'migration', 'sha256', 'phase', 'requires', 'compatible_source', 'checks', *REASONS}
    if set(value) != expected or value['phase'] not in ('backfill', 'contract'):
        raise ValueError('DB 전환 검토 필드·단계가 올바르지 않습니다: ' + path)
    migration(path)
    if value['migration'] != path or value['sha256'] != hashlib.sha256(sql.encode()).hexdigest():
        raise ValueError('DB 전환 SQL 경로·해시 불일치: ' + path)
    if any(not isinstance(value[k], str) or not value[k].strip() for k in REASONS):
        raise ValueError('DB 전환 검토 근거가 누락됐습니다: ' + path)
    dependencies = value['requires']
    if not isinstance(dependencies, list) or not dependencies or any(not isinstance(p, str) for p in dependencies) or len(dependencies) != len(set(dependencies)):
        raise ValueError('선행 migration 경로를 중복 없이 지정하세요.')
    for dependency in dependencies:
        migration(dependency)
        if dependency == path:
            raise ValueError('자신을 선행 migration으로 지정할 수 없습니다.')
        rolling.git_blob(repository, revision, dependency)
    if not isinstance(value['compatible_source'], str) or not re.fullmatch(SHA, value['compatible_source']):
        raise ValueError('compatible_source에 선행 호환 commit SHA를 지정하세요.')
    if not isinstance(value['checks'], list) or not value['checks']:
        raise ValueError('데이터 검증 조건이 필요합니다.')
    for check in value['checks']:
        check_query(check)
    ops = operations(value['phase'], sql)
    removed = {(op[1], op[2]) for op in ops if op[0] == 'drop'}
    for op in ops:
        if op[0] == 'drop':
            covered = any(c['table'] == op[1] and (c['kind'] == 'empty_table' or c['kind'] == 'columns_equal' and op[2] in (c['left'], c['right']) and any((op[1], col) not in removed for col in (c['left'], c['right']))) for c in value['checks'])
            if not covered:
                raise ValueError('삭제 컬럼의 값 이전 또는 빈 테이블 검증이 필요합니다.')
        elif op[0] == 'not_null' and {'kind': 'no_nulls', 'table': op[1], 'column': op[2]} not in value['checks']:
            raise ValueError('NOT NULL 대상의 NULL 검증이 필요합니다.')
    return value


def validate_predecessor(repository, old, value):
    ancestor(repository, value['compatible_source'], old)
    for dependency in value['requires']:
        if rolling.git_blob_if_present(repository, old, dependency) is None:
            raise ValueError('선행 migration은 이전 배포 소스에 있어야 합니다: ' + dependency)


def reviews(repository, revision):
    result = []
    for path in git(repository, 'ls-tree', '-r', '--name-only', revision, '--', REVIEWS).splitlines():
        value = json.loads(rolling.git_blob(repository, revision, path))
        if 'phase' in value:
            item = review(repository, revision, value['migration'])
            if item is None or path != REVIEWS + Path(item['migration']).stem + '.json':
                raise ValueError('DB 전환 검토 경로가 다릅니다.')
            result.append(item)
    return result


def kube(*args, input=None):
    prefix = [os.environ['KUBECTL_BIN']] if os.environ.get('KUBECTL_BIN') else (['kubectl'] if shutil.which('kubectl') else ['k3s', 'kubectl'])
    return run(*prefix, '-n', os.environ.get('NAMESPACE', 'happygallery'), *args, input=input).stdout


def query(sql):
    try:
        return kube('exec', '-i', 'mysql-0', '--', 'sh', '-ec',
                    'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" exec mysql --user=root --database=happygallery --batch --raw --skip-column-names',
                    input='SET SESSION MAX_EXECUTION_TIME=10000; START TRANSACTION READ ONLY;\n' + sql + '\nCOMMIT;').strip()
    except RuntimeError:
        raise ValueError('운영 DB 검증에 실패했습니다. DB 연결·스키마·검증 제한 시간을 확인하세요.') from None


def history():
    text = query("SELECT JSON_OBJECT('version', version, 'script', script, 'checksum', checksum, 'success', success, 'type', type) FROM flyway_schema_history ORDER BY installed_rank;")
    rows = [json.loads(line) for line in text.splitlines()]
    if not rows or any(row.get('success') != 1 for row in rows):
        raise ValueError('Flyway 적용 이력이 없거나 실패한 migration이 있습니다.')
    return rows


def applied(repository, revision, path, rows, required=True):
    version = migration(path)
    matched = [r for r in rows if r.get('version') is not None and migration(MIGRATIONS + 'V' + r['version'] + '__version.sql') == version]
    if not matched and not required:
        return False
    if len(matched) != 1 or matched[0].get('success') != 1 or matched[0].get('type') != 'SQL' or matched[0].get('script') != Path(path).name or matched[0].get('checksum') != checksum(rolling.git_blob(repository, revision, path)):
        raise ValueError('Flyway SQL의 적용 성공·파일명·체크섬 불일치: ' + path)
    return True


def data_checks(checks):
    for check in checks:
        if query(check_query(check)) != '0':
            raise ValueError('DB 전환 데이터 검증 실패: ' + check['table'] + ' / ' + check['kind'])


def before_checks(repository, revision, value):
    data_checks(value['checks'])
    for op in operations(value['phase'], rolling.git_blob(repository, revision, value['migration'])):
        if op[0] == 'not_null':
            # MODIFY가 기존 타입·기본값·문자셋·주석을 바꾸는 용도로 사용되지 않게 제한한다.
            sql = f"SELECT JSON_OBJECT('type', c.COLUMN_TYPE, 'default', c.COLUMN_DEFAULT, 'extra', c.EXTRA, 'comment', c.COLUMN_COMMENT, 'collation', c.COLLATION_NAME, 'table_collation', t.TABLE_COLLATION) FROM information_schema.columns c JOIN information_schema.tables t ON c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME WHERE c.TABLE_SCHEMA=DATABASE() AND c.TABLE_NAME='{op[1]}' AND c.COLUMN_NAME='{op[2]}';"
            column = json.loads(query(sql))
            normalize = lambda text: re.sub(r'\s+', '', text).lower()
            if normalize(column['type']) != normalize(op[3]) or column['default'] is not None or column['extra'] or column['comment'] or column['collation'] not in (None, column['table_collation']):
                raise ValueError('NOT NULL 전환의 타입·기본값·추가 속성·주석·collation이 바뀝니다. 별도 설계가 필요합니다.')


def post_checks(repository, revision, value):
    if value['phase'] == 'backfill':
        data_checks([{'kind': 'columns_equal', 'table': op[1], 'left': op[2], 'right': op[3]}
                     for op in operations(value['phase'], rolling.git_blob(repository, revision, value['migration']))])


def live_consumers(repository, floor):
    objects = json.loads(kube('get', 'deployments,statefulsets,daemonsets,jobs,cronjobs,pods', '-o', 'json'))['items']
    found = False
    for obj in objects:
        if obj['kind'] == 'Pod':
            if dig(obj, 'status', 'phase') in ('Succeeded', 'Failed'):
                continue
            spec = obj['spec']
        elif obj['kind'] == 'CronJob':
            spec = dig(obj, 'spec', 'jobTemplate', 'spec', 'template', 'spec')
        else:
            if obj['kind'] == 'Job' and dig(obj, 'status', 'completionTime'):
                continue
            spec = dig(obj, 'spec', 'template', 'spec')
        for container in spec.get('containers', []) + spec.get('initContainers', []):
            image = container.get('image', '')
            shared = any(dig(x, 'configMapRef', 'name') == 'app-config' or dig(x, 'secretRef', 'name') == 'happygallery-app' for x in container.get('envFrom', []))
            db_env = any(x.get('name') in ('DB_URL', 'SPRING_DATASOURCE_URL') for x in container.get('env', []))
            if not (re.search(r'(?:^|/)happygallery-app[:@]', image) or shared or db_env):
                continue
            found = True
            match = re.fullmatch(r'.*happygallery-(?:app|frontend):(' + SHA + r')@sha256:[a-f0-9]{64}', image)
            if not match:
                raise ValueError('DB 사용 workload의 source SHA/digest가 없습니다: ' + obj['metadata']['name'])
            ancestor(repository, floor, match[1])
    if not found:
        raise ValueError('DB 사용 workload를 확인할 수 없습니다.')


def prepare(repository, previous, candidate, release_dir, state_root):
    refs = []
    for manifest in (previous, candidate):
        app = next(d for d in documents(manifest) if d.get('kind') == 'Deployment' and d['metadata']['name'] == 'app')
        image = dig(app, 'spec', 'template', 'spec', 'containers', 0, 'image')
        match = re.search(r':(' + SHA + r')@sha256:[a-f0-9]{64}$', image)
        if not match:
            raise ValueError('DB 전환 비교 이미지의 source SHA/digest가 없습니다.')
        refs.append(match[1])
    old, new = refs
    barriers = barrier_check(repository, new, state_root)
    values = reviews(repository, new)
    if not values:
        return
    rows, pending = history(), []
    for value in values:
        path = value['migration']
        ancestor(repository, value['compatible_source'], new)
        item = {key: value[key] for key in ('migration', 'sha256', 'compatible_source')}
        if applied(repository, new, path, rows, required=False):
            if item not in barriers:
                barriers.append(item)
            continue
        validate_predecessor(repository, old, value)
        for dependency in value['requires']:
            applied(repository, new, dependency, rows)
        live_consumers(repository, value['compatible_source'])
        before_checks(repository, new, value)
        pending.append(value)
        if item not in barriers:
            barriers.append(item)
    if pending:
        atomic_write(Path(release_dir) / PLAN, json_text({'source': new, 'reviews': pending}))
    # 부분 적용·응답 유실에도 구버전으로 돌아가지 않게 workload 적용 전에 기록한다.
    atomic_write(Path(state_root) / BARRIERS, json_text(barriers))


def first_deploy(repository, revision):
    # app Deployment가 사라진 기존 DB를 첫 설치로 오인해 선행 검사를 건너뛰지 않는다.
    if reviews(repository, revision) and query('SELECT COUNT(*) FROM information_schema.tables WHERE TABLE_SCHEMA=DATABASE();') != '0':
        raise ValueError('기존 DB의 단계별 전환에는 current release 기록과 실행 버전이 필요합니다. 복구 절차로 기준을 복원하세요.')


def verify(repository, release_dir, resume=False):
    path = Path(release_dir) / PLAN
    if not path.exists():
        return
    plan = json.loads(path.read_text())
    rows = history()
    for value in plan['reviews']:
        if value != review(repository, plan['source'], value['migration']):
            raise ValueError('준비한 DB 전환 계획과 Git 소스가 다릅니다.')
        if applied(repository, plan['source'], value['migration'], rows, required=not resume):
            post_checks(repository, plan['source'], value)
        elif resume:
            for dependency in value['requires']:
                applied(repository, plan['source'], dependency, rows)
            live_consumers(repository, value['compatible_source'])
            before_checks(repository, plan['source'], value)


if __name__ == '__main__':
    try:
        command, *args = sys.argv[1:]
        if command == 'prepare':
            prepare(*args)
        elif command == 'verify':
            verify(*args)
        elif command == 'resume':
            verify(*args, resume=True)
        elif command == 'rollback':
            barrier_check(*args)
        elif command == 'first-deploy':
            first_deploy(*args)
        else:
            raise ValueError('알 수 없는 DB 전환 명령입니다.')
    except Exception as error:
        sys.exit('DB 전환 차단: ' + str(error))
