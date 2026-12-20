"""롤링 배포의 SQL·OpenAPI·설정·워크로드 호환성 검사."""
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import yaml
from ops_common import StrictLoader, dig, documents, git, run
from openapi_compatibility import OpenapiCompatibility
from contract_retirement import RETIREMENT_PATH, reviewed_removals
from renovate_policy import INFRA_IMAGES, allowed_image

PROTECTED_WORKLOADS = tuple(INFRA_IMAGES)
KST = timezone(timedelta(hours=9))
SCHEMA_RESET_PATH = 'deploy/k3s/schema-reset.json'
COMPATIBILITY_PATHS = [SCHEMA_RESET_PATH, RETIREMENT_PATH, 'deploy/k3s/migration-reviews',
    'bootstrap/src/main/resources/db/migration',
    'bootstrap/src/main/java/com/personal/happygallery/bootstrap/migration',
    'bootstrap/src/main/resources/application.yml', 'bootstrap/src/main/resources/application-prod.yml',
    'docs/PRD/0004_API_계약/openapi3.json']
PROTECTED_CONFIG_KEYS = set('DB_URL REDIS_HOST REDIS_PORT MEDIA_STORAGE_PATH RATE_LIMIT_KEY_PREFIX SPRING_PROFILES_ACTIVE HAPPYGALLERY_RUNTIME_MODE RATE_LIMIT_ENABLED SESSION_SECURE_COOKIE FORWARD_HEADERS_STRATEGY MANAGEMENT_PORT ACTUATOR_HEALTH_SHOW_DETAILS MANAGEMENT_ENDPOINT_HEALTH_PROBES_ENABLED'.split())
PROTECTED_APPLICATION_PATHS = 'spring.datasource.url spring.datasource.username spring.datasource.password spring.data.redis.host spring.data.redis.port spring.data.redis.password spring.session spring.security spring.profiles spring.config spring.flyway server.servlet.session app.runtime-mode app.key-rotation app.field-encryption app.admin app.guest-token.hmac-secret app.guest-token.previous-hmac-secret app.media.storage-path app.rate-limit.enabled app.rate-limit.key-prefix'.split()
SQL_QUOTED_TOKEN = re.compile(r"'(?:''|\\.|[^'\\])*'|\"(?:\"\"|\\.|[^\"\\])*\"|`(?:``|[^`])*`", re.S)


def workload(docs, name):
    for doc in docs:
        if doc.get('kind') in ('Deployment', 'StatefulSet') and dig(doc, 'metadata', 'name') == name:
            return doc
    raise ValueError(f'기존 workload 기록이 없습니다: {name}')


def git_blob(repository, revision, path):
    # SQL 원문 SHA-256 검증에서 CRLF를 LF로 바꾸지 않는다.
    return run('git', '-C', str(repository), 'show', f'{revision}:{path}', text=False).stdout.decode('utf-8')


def git_blob_if_present(repository, revision, path):
    if run('git', '-C', str(repository), 'cat-file', '-e', f'{revision}:{path}', check=False).returncode:
        return None
    return git_blob(repository, revision, path)


def git_diff_paths(repository, old, new):
    return sorted(set(git(repository, '-c', 'core.quotePath=false', 'diff', '--name-only', '--no-renames', old, new, '--', *COMPATIBILITY_PATHS).splitlines()))


def git_diff_statuses(repository, old, new):
    text = git(repository, '-c', 'core.quotePath=false', 'diff', '--name-status', '--no-renames', old, new, '--', *COMPATIBILITY_PATHS)
    return {path: status for status, path in (line.split('\t', 1) for line in text.splitlines())}


def schema_reset_id(repository, old, new, paths):
    if SCHEMA_RESET_PATH not in paths:
        return None
    text = git_blob_if_present(repository, new, SCHEMA_RESET_PATH)
    if text is None:
        return None
    marker = json.loads(text)
    identifier, baseline = marker['id'], marker['baseline']
    if not re.fullmatch(r'\d{8}-[a-z0-9-]{1,40}', str(identifier)):
        raise ValueError(f'스키마 초기화 id 형식 오류: {identifier}')
    if not re.fullmatch(r'bootstrap/src/main/resources/db/migration/V1__[^/]+\.sql', str(baseline)) or git_blob_if_present(repository, new, baseline) is None:
        raise ValueError(f'스키마 초기화 기준선이 없습니다: {baseline}')
    previous = git_blob_if_present(repository, old, SCHEMA_RESET_PATH)
    if previous and json.loads(previous)['id'] == identifier:
        raise ValueError(f'이미 배포한 스키마 초기화 표식은 수정할 수 없습니다: {identifier}')
    return identifier


def sql_statements(sql):
    statements, current, offset = [], '', 0
    while offset < len(sql):
        comment = re.match(r'--(?=\s|$)[^\n]*|\#[^\n]*|/\*(?![!+]).*?\*/', sql[offset:], re.S)
        quoted = SQL_QUOTED_TOKEN.match(sql, offset)
        if comment:
            current += ' '
            offset += comment.end()
        elif sql.startswith('/*', offset):
            raise ValueError('실행형 SQL 주석 또는 닫히지 않은 주석은 자동 판정할 수 없습니다.')
        elif quoted:
            current += quoted.group()
            offset = quoted.end()
        elif sql[offset] == ';':
            if current.strip():
                statements.append(current.strip())
            current = ''
            offset += 1
        else:
            current += sql[offset]
            offset += 1
    if current.strip():
        statements.append(current.strip())
    return statements


def expand_statement(statement):
    identifier = r'(?:[A-Za-z0-9_]+|`[^`]+`)'
    column = rf'ALTER\s+TABLE\s+{identifier}\s+ADD\s+(?:COLUMN\s+)?{identifier}\s+[A-Z]+(?:\([0-9, ]+\))?(?:\s+UNSIGNED)?\s+NULL(?:\s+DEFAULT\s+NULL)?'
    if re.fullmatch(column, statement, re.I):
        return True
    start = re.match(rf'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?{identifier}\s*\(', statement, re.I)
    if not start:
        return False
    offset, depth = start.end(), 1
    while offset < len(statement) and depth:
        quoted = SQL_QUOTED_TOKEN.match(statement, offset)
        if quoted:
            offset = quoted.end()
            continue
        if statement[offset] == '(':
            depth += 1
        if statement[offset] == ')':
            depth -= 1
        offset += 1
    return depth == 0 and re.fullmatch(r'(?:\s+(?:ENGINE\s*=\s*\w+|(?:DEFAULT\s+)?CHARSET\s*=\s*\w+|(?:DEFAULT\s+)?CHARACTER\s+SET\s*=?\s*\w+|COLLATE\s*=\s*\w+))*\s*', statement[offset:], re.I) is not None


def reviewed_data_correction(repository, revision, path, sql, statements):
    identifier, literal = r'[A-Za-z_][A-Za-z0-9_]*', r"'(?:''|[^'\\])*'"
    update = rf'UPDATE\s+{identifier}\s+SET\s+{identifier}\s*=\s*{literal}\s+WHERE\s+{identifier}\s*=\s*{literal}'
    if not statements or not all(re.fullmatch(update, statement, re.I) for statement in statements):
        return False
    review_path = f'deploy/k3s/migration-reviews/{Path(path).stem}.json'
    review = json.loads(git_blob(repository, revision, review_path))
    if review.get('sha256') != hashlib.sha256(sql.encode()).hexdigest():
        raise ValueError(f'migration 검토 SQL 해시 불일치: {path}')
    if review.get('migration') != path:
        raise ValueError(f'migration 검토 대상 불일치: {path}')
    for field in ('reason', 'scope', 'compatibility', 'recovery', 'verification'):
        if not isinstance(review.get(field), str) or not review[field].strip():
            raise ValueError(f'migration 검토 근거 누락: {review_path}: {field}')
    return True


def validate_expand_migrations(repository, revision, paths, statuses, old=None):
    errors = []
    for path in paths:
        if not re.match(r'bootstrap/src/(?:main/resources/db/migration|main/java/.+/migration)/', path):
            continue
        try:
            if statuses.get(path) != 'A':
                raise ValueError(f'적용 이력이 있는 migration 수정·삭제: {path}')
            if not path.endswith('.sql'):
                raise ValueError(f'Java migration은 별도 전환 검토가 필요합니다: {path}')
            sql = git_blob(repository, revision, path)
            statements = sql_statements(sql)
            unsupported = [i + 1 for i, statement in enumerate(statements) if not expand_statement(statement)]
            if unsupported:
                from schema_transition import review, validate_predecessor
                transition = review(repository, revision, path)
                if transition:
                    validate_predecessor(repository, old, transition)
                    continue
            if unsupported and reviewed_data_correction(repository, revision, path, sql, statements):
                continue
            if not statements or unsupported:
                raise ValueError(f'migration 별도 검토 필요: {path} (문장 {unsupported}). 자동 허용: nullable 컬럼·새 테이블 추가; 조건부 데이터 보정은 SQL 해시와 검토 근거 필요')
        except (ValueError, RuntimeError, KeyError) as error:
            errors.append(f'{path}: {error}')
    if errors:
        raise ValueError('\n'.join(errors))


def validate_additive_openapi(repository, old, new, paths, reviewed=None):
    path = 'docs/PRD/0004_API_계약/openapi3.json'
    if path not in paths:
        return
    left = reviewed[path] if reviewed and path in reviewed else json.loads(git_blob(repository, old, path))
    errors = OpenapiCompatibility(left, json.loads(git_blob(repository, new, path))).differences()
    if errors:
        raise ValueError('OpenAPI 비호환 변경:\n' + '\n'.join(errors))


def changed_fields(old, fresh, path=''):
    if old == fresh and type(old) is type(fresh):
        return []
    if isinstance(old, dict) and isinstance(fresh, dict):
        result = []
        for key in dict.fromkeys([*old, *fresh]):
            child = f'{path}.{key}' if path else key
            result.extend(changed_fields(old[key], fresh[key], child) if key in old and key in fresh else [child])
        return result
    if isinstance(old, list) and isinstance(fresh, list) and len(old) == len(fresh):
        return [field for i, (left, right) in enumerate(zip(old, fresh)) for field in changed_fields(left, right, f'{path}[{i}]')]
    return [path]


def protected_application_changes(old, fresh):
    return [field for field in changed_fields(old, fresh)
            if any(field == prefix or field.startswith(prefix + '.') or prefix.startswith(field + '.')
                   for prefix in PROTECTED_APPLICATION_PATHS)]


def validate_source_compatibility(repository, old, new, paths):
    errors = []
    reset = schema_reset_id(repository, old, new, paths)
    retirement, reviewed, applied = None, {}, 0
    try:
        retirement, reviewed, applied = reviewed_removals(repository, old, new, paths, git_blob, git_blob_if_present)
    except (ValueError, RuntimeError, KeyError, TypeError) as error:
        errors.append(str(error))
    for path in (p for p in paths if p.endswith('.yml')):
        left, right = [yaml.load(git_blob(repository, revision, path), Loader=StrictLoader) for revision in (old, new)]
        left = reviewed.get(path, left)
        protected = protected_application_changes(left, right)
        if protected:
            errors.append(f'보호 설정 별도 전환 필요: {path}: {", ".join(protected)}')
    for review_path in (p for p in paths if p.startswith('deploy/k3s/migration-reviews/') and not reset):
        try:
            previous = git_blob_if_present(repository, old, review_path)
            if previous and 'phase' in json.loads(previous) and previous != git_blob_if_present(repository, new, review_path):
                raise ValueError('기존 DB 전환 검토 기록은 수정·삭제할 수 없습니다: ' + review_path)
            review = json.loads(git_blob(repository, new, review_path))
            path = review['migration']
            if not re.fullmatch(r'bootstrap/src/main/resources/db/migration/V[^/]+\.sql', path) or review_path != f'deploy/k3s/migration-reviews/{Path(path).stem}.json':
                raise ValueError(f'migration 검토 경로 불일치: {review_path}')
            sql = git_blob(repository, new, path)
            if 'phase' in review:
                from schema_transition import review as transition_review, validate_predecessor
                transition = transition_review(repository, new, path)
                if git_diff_statuses(repository, old, new).get(path) != 'A':
                    raise ValueError('DB 전환 검토 기록은 새 migration과 함께 추가해야 합니다.')
                validate_predecessor(repository, old, transition)
                continue
            if not reviewed_data_correction(repository, new, path, sql, sql_statements(sql)):
                raise ValueError(f'검토 기록으로 허용할 수 없는 SQL: {path}')
        except (ValueError, RuntimeError, KeyError, TypeError) as error:
            errors.append(str(error))
    if not reset:
        for validation in (lambda: validate_expand_migrations(repository, new, paths, git_diff_statuses(repository, old, new), old), lambda: validate_additive_openapi(repository, old, new, paths, reviewed)):
            try:
                validation()
            except (ValueError, RuntimeError) as error:
                errors.append(str(error))
    if errors:
        raise ValueError('\n'.join(errors))
    if retirement:
        print(f'검토한 계약 폐기 적용: {retirement} ({applied}개 항목, 일반 호환성 검사는 유지)')
    return reset


def validate_app_config(old, fresh):
    if old is None or fresh is None:
        raise ValueError('app-config가 이전 또는 후보 manifest에 없습니다.')
    left, right = old.get('data', {}), fresh.get('data', {})
    removed = left.keys() - right.keys()
    protected = [key for key in left.keys() | right.keys() if (key in PROTECTED_CONFIG_KEYS or re.search('PASSWORD|SECRET|ENCRYPT_KEY|HMAC_KEY', key)) and (key in left, left.get(key)) != (key in right, right.get(key))]
    errors = []
    if removed:
        errors.append('app-config 키 삭제: ' + ', '.join(sorted(removed)))
    if protected:
        errors.append('app-config 별도 전환 필요: ' + ', '.join(sorted(protected)))
    for key in ('binaryData', 'immutable'):
        if old.get(key) != fresh.get(key):
            errors.append(f'app-config.{key} 변경은 별도 검토가 필요합니다.')
    if errors:
        raise ValueError('\n'.join(errors))


def workload_contract(document):
    spec = copy.deepcopy(document['spec'])
    spec['template'].setdefault('metadata', {}).pop('annotations', None)
    for container in spec['template']['spec']['containers']:
        container.pop('resources', None)
        for key in ('startupProbe', 'readinessProbe', 'livenessProbe'):
            if key in container:
                container[key] = True
    return spec


def protected_changes(old, fresh, names, *, deployment_time=None):
    errors = []
    for name in names:
        left, right = workload(old, name), workload(fresh, name)
        changed = changed_fields(workload_contract(left), workload_contract(right))
        if changed == ['template.spec.containers[0].image']:
            before, after = (doc['spec']['template']['spec']['containers'][0] for doc in (left, right))
            if before.get('name') == name and allowed_image(name, before.get('image'), after.get('image')):
                if deployment_time is not None and deployment_time.astimezone(KST).hour >= 6:
                    errors.append(f'{name} 이미지 전환은 한국 시간 00~06시에만 시작할 수 있습니다.')
                print(f'[happygallery] {name} 이미지 전환 시 단일 인스턴스가 일시 중단될 수 있습니다.', file=sys.stderr)
                continue
        if changed:
            errors.append(f'{name} 변경은 별도 전환 필요: {", ".join(changed)}')
        elif left['spec'] != right['spec']:
            print(f'[happygallery] {name} 리소스·probe·주석 변경 허용: 단일 인스턴스 재시작 중 일시 중단될 수 있습니다.', file=sys.stderr)
    return errors


def check_protected_sources(repository, old, new):
    errors = []
    for name in PROTECTED_WORKLOADS:
        path = f'deploy/k3s/base/{name}.yaml'
        before, after = (git_blob(repository, rev, path) for rev in (old, new))
        if before != after:
            docs = [[doc for doc in yaml.load_all(text, Loader=StrictLoader) if doc] for text in (before, after)]
            errors.extend(protected_changes(*docs, [name]))
    if errors:
        raise ValueError('\n'.join(errors))


def check_source(repository, old, new):
    for revision in (old, new):
        if not re.fullmatch('[a-f0-9]{40}', str(revision)):
            raise ValueError('40자리 commit SHA가 필요합니다.')
        git(repository, 'cat-file', '-e', f'{revision}^{{commit}}')
    paths = git_diff_paths(repository, old, new)
    return validate_source_compatibility(repository, old, new, paths) if paths else None


def check(repository, previous, candidate):
    old, fresh = documents(previous), documents(candidate)
    checked, errors, reset = set(), [], None
    names = ['app', 'frontend']
    if all(any(doc.get('kind') == 'Deployment' and dig(doc, 'metadata', 'name') == 'worker' for doc in docs) for docs in (old, fresh)):
        names.append('worker')
    for name in names:
        refs = [dig(workload(docs, name), 'spec', 'template', 'spec', 'containers', 0, 'image') for docs in (old, fresh)]
        matches = [re.search(r':([a-f0-9]{40})@sha256:[a-f0-9]{64}$', ref or '') for ref in refs]
        if not all(matches):
            raise ValueError(f'{name}의 40자리 commit SHA/digest 기록이 필요합니다.')
        revisions = tuple(match[1] for match in matches)
        if revisions in checked:
            continue
        checked.add(revisions)
        try:
            reset = check_source(repository, *revisions) or reset
        except (ValueError, RuntimeError) as error:
            errors.append(str(error))
    if reset and os.environ.get('HAPPYGALLERY_SCHEMA_RESET') != reset:
        errors.append(f'스키마 초기화 release입니다({reset}). 기준선은 빈 DB에만 적용됩니다. 운영자가 확인한 뒤 HAPPYGALLERY_SCHEMA_RESET={reset}를 지정해 다시 실행하세요.')
    errors.extend(protected_changes(old, fresh, PROTECTED_WORKLOADS, deployment_time=datetime.now(KST)))
    def config(docs):
        return next((d for d in docs if d.get('kind') == 'ConfigMap' and dig(d, 'metadata', 'name') == 'app-config'), None)
    try:
        validate_app_config(config(old), config(fresh))
    except ValueError as error:
        errors.append(str(error))
    if errors:
        raise ValueError('\n'.join(errors))
    if reset:
        print('SCHEMA_RESET=' + reset)


def extract_assets(manifest, phase):
    if phase not in ('storage', 'server', 'route'):
        raise ValueError(f'알 수 없는 단계: {phase}')
    for doc in documents(manifest):
        kind, name = doc.get('kind'), dig(doc, 'metadata', 'name')
        if (phase == 'storage' and kind == 'PersistentVolumeClaim' and name == 'frontend-assets' or
            phase == 'server' and kind in ('Deployment', 'Service', 'NetworkPolicy') and name in ('frontend-assets', 'allow-ingress-to-assets') or
            phase == 'route' and kind == 'Ingress' and name == 'happygallery-assets'):
            print(yaml.safe_dump(doc, allow_unicode=True, explicit_start=True, sort_keys=False), end='')


if __name__ == '__main__':
    try:
        command, *args = sys.argv[1:]
        {'check-source': check_source, 'check': check, 'assets': extract_assets}[command](*args)
    except Exception as error:
        sys.exit(f'오류: {error}')
