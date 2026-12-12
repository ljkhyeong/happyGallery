"""해시로 검토한 계약 폐기만 이번 소스 전환에 적용한다."""
import copy
import json
import re
import yaml
from ops_common import StrictLoader, fingerprint, git

RETIREMENT_PATH = 'deploy/k3s/contract-retirement.json'
OPENAPI_PATH = 'docs/PRD/0004_API_계약/openapi3.json'
APPLICATION_PATHS = {
    'bootstrap/src/main/resources/application.yml',
    'bootstrap/src/main/resources/application-prod.yml',
}
MISSING = object()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('계약 폐기 검토 키 중복: ' + key)
        result[key] = value
    return result


def node(document, path):
    for part in path:
        if not isinstance(document, dict) or part not in document:
            return MISSING
        document = document[part]
    return document


def read_document(text, path):
    return json.loads(text) if path == OPENAPI_PATH else yaml.load(text, Loader=StrictLoader)


def reviewed_removals(repository, old, new, paths, read, optional):
    if RETIREMENT_PATH not in paths:
        return None, {}, 0
    current = optional(repository, new, RETIREMENT_PATH)
    previous = optional(repository, old, RETIREMENT_PATH)
    if current is None:
        raise ValueError('계약 폐기 검토 기록은 삭제할 수 없습니다.')
    review = json.loads(current, object_pairs_hook=unique_object)
    expected = {'id', 'baseline', 'reason', 'scope', 'compatibility', 'recovery', 'verification', 'removals'}
    if not isinstance(review, dict) or set(review) != expected:
        raise ValueError('계약 폐기 검토 기록의 필드가 올바르지 않습니다.')
    identifier = review['id']
    if not isinstance(identifier, str) or not re.fullmatch(r'\d{8}-[a-z0-9-]{1,40}', identifier):
        raise ValueError('계약 폐기 검토 id 형식이 올바르지 않습니다.')
    if previous and json.loads(previous, object_pairs_hook=unique_object).get('id') == identifier:
        raise ValueError('기존 계약 폐기 검토 id의 내용은 수정할 수 없습니다.')
    baseline = review['baseline']
    if not isinstance(baseline, str) or not re.fullmatch(r'[a-f0-9]{40}', baseline):
        raise ValueError('계약 폐기 기준 커밋 SHA가 올바르지 않습니다.')
    if git(repository, 'rev-parse', baseline + '^{commit}') != baseline:
        raise ValueError('계약 폐기 기준은 commit이어야 합니다.')
    for field in ('reason', 'scope', 'compatibility', 'recovery', 'verification'):
        if not isinstance(review[field], str) or not review[field].strip():
            raise ValueError('계약 폐기 검토 근거 누락: ' + field)
    if not isinstance(review['removals'], list) or not review['removals']:
        raise ValueError('계약 폐기 검토 대상이 비어 있습니다.')

    documents, adjusted, seen, applied = {}, {}, set(), 0

    def document(revision, file):
        key = revision, file
        if key not in documents:
            documents[key] = read_document(read(repository, revision, file), file)
        return documents[key]

    for removal in review['removals']:
        if not isinstance(removal, dict) or set(removal) != {'file', 'path', 'sha256'}:
            raise ValueError('계약 폐기 항목의 필드가 올바르지 않습니다.')
        file, path, sha256 = removal['file'], removal['path'], removal['sha256']
        if file not in APPLICATION_PATHS | {OPENAPI_PATH}:
            raise ValueError('계약 폐기로 허용할 수 없는 파일입니다.')
        if not isinstance(path, list) or len(path) < 2 or not all(isinstance(part, str) and part for part in path):
            raise ValueError('계약 폐기 항목 경로가 올바르지 않습니다.')
        if file == OPENAPI_PATH and not (
                len(path) == 2 and path[0] == 'paths' and path[1].startswith('/api/v1/')
                or len(path) == 3 and path[:2] == ['components', 'schemas']):
            raise ValueError('OpenAPI 폐기는 전체 API 경로 또는 전용 schema만 허용합니다.')
        if any(other_file == file and (tuple(path[:len(other)]) == other or other[:len(path)] == tuple(path))
               for other_file, other in seen):
            raise ValueError('계약 폐기 항목이 중복되거나 겹칩니다.')
        seen.add((file, tuple(path)))
        if not isinstance(sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', sha256):
            raise ValueError('계약 폐기 항목 SHA-256 형식이 올바르지 않습니다.')
        reviewed = node(document(baseline, file), path)
        if reviewed is MISSING or fingerprint(reviewed) != sha256:
            raise ValueError('계약 폐기 기준 항목 해시 불일치: ' + file + ': ' + '/'.join(path))
        if node(document(new, file), path) is not MISSING:
            raise ValueError('계약 폐기 검토 항목이 후보 소스에 남아 있습니다: ' + file + ': ' + '/'.join(path))
        left = document(old, file)
        before = node(left, path)
        if before is not MISSING and fingerprint(before) != sha256:
            raise ValueError('비교 기준의 계약 폐기 항목 해시 불일치: ' + file + ': ' + '/'.join(path))
        if file not in adjusted:
            adjusted[file] = copy.deepcopy(left)
        if before is not MISSING:
            node(adjusted[file], path[:-1]).pop(path[-1])
            applied += 1

    retired_refs = {'#/' + '/'.join(part.replace('~', '~0').replace('/', '~1') for part in path)
                    for file, path in seen if file == OPENAPI_PATH and path[:2] == ('components', 'schemas')}

    def validate_references(value):
        if isinstance(value, dict):
            if value.get('$ref') in retired_refs:
                raise ValueError('폐기 schema를 참조하는 계약이 남아 있습니다: ' + value['$ref'])
            for child in value.values():
                validate_references(child)
        elif isinstance(value, list):
            for child in value:
                validate_references(child)

    if OPENAPI_PATH in adjusted:
        validate_references(document(new, OPENAPI_PATH))
    return identifier, adjusted, applied
