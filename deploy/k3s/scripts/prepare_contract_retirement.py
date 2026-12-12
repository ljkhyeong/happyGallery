"""폐기 항목·해시는 생성하고 검토 근거만 대화식으로 입력받는다."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from zoneinfo import ZoneInfo
from contract_retirement import (
    APPLICATION_PATHS, MISSING, OPENAPI_PATH, RETIREMENT_PATH,
    node, read_document, reviewed_removals,
)
from openapi_compatibility import OpenapiCompatibility
from ops_common import atomic_write, fingerprint, git
from rolling_release import git_blob, git_blob_if_present, protected_application_changes

QUESTIONS = {
    'reason': '폐기 이유: ',
    'compatibility': '기존 호출자·구버전 영향과 전환 방법: ',
    'recovery': '문제 발생 시 복구 방법: ',
    'verification': '실행한 검증과 결과: ',
}


def removed_settings(old, fresh, prefix=()):
    if not isinstance(old, dict) or not isinstance(fresh, dict):
        return []
    result = []
    for key, value in old.items():
        path = (*prefix, key)
        if key not in fresh:
            result.append(list(path))
        else:
            result.extend(removed_settings(value, fresh[key], path))
    return result


def collect_removals(repository, baseline):
    documents, removals = {}, []
    for file in (OPENAPI_PATH, *sorted(APPLICATION_PATHS)):
        original = git_blob_if_present(repository, baseline, file)
        if original is None:
            continue
        candidate = Path(repository) / file
        if not candidate.is_file():
            raise ValueError('파일 전체 삭제는 생성 대상이 아닙니다: ' + file)
        old, fresh = read_document(original, file), read_document(candidate.read_text(), file)
        documents[file] = old, fresh
        paths = []
        if file == OPENAPI_PATH:
            for parent in (['paths'], ['components', 'schemas']):
                left, right = node(old, parent), node(fresh, parent)
                left = {} if left is MISSING else left
                right = {} if right is MISSING else right
                if not isinstance(left, dict) or not isinstance(right, dict):
                    raise ValueError('OpenAPI 경로·schema는 객체여야 합니다.')
                paths.extend(parent + [name] for name in sorted(left.keys() - right.keys()))
        else:
            protected = set(protected_application_changes(old, fresh))
            paths = [path for path in removed_settings(old, fresh) if '.'.join(path) in protected]
        for path in paths:
            removals.append({'file': file, 'path': path, 'sha256': fingerprint(node(old, path))})
    return documents, removals


def validate_candidate(repository, review, documents):
    baseline = review['baseline']

    def read(repo, revision, file):
        return (Path(repo) / file).read_text() if revision == 'working' else git_blob(repo, revision, file)

    def optional(repo, revision, file):
        return json.dumps(review, ensure_ascii=False) if revision == 'working' else git_blob_if_present(repo, revision, file)

    _, adjusted, _ = reviewed_removals(
        repository, baseline, 'working', [RETIREMENT_PATH], read, optional)
    errors = []
    for file, (old, fresh) in documents.items():
        old = adjusted.get(file, old)
        if file == OPENAPI_PATH:
            errors.extend(OpenapiCompatibility(old, fresh).differences())
        else:
            errors.extend('보호 설정 별도 전환 필요: ' + file + ': ' + field
                          for field in protected_application_changes(old, fresh))
    if errors:
        raise ValueError('검토한 삭제 외의 비호환 변경이 있습니다:\n' + '\n'.join(errors))


def prepare(repository, base, name, prompt=input, overwrite=False):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,39}', name):
        raise ValueError('name은 영문 소문자·숫자·하이픈으로 1~40자 입력하세요.')
    baseline = git(repository, 'rev-parse', '--verify', base + '^{commit}')
    target = Path(repository) / RETIREMENT_PATH
    if target.exists() and not overwrite:
        committed = git_blob_if_present(repository, 'HEAD', RETIREMENT_PATH)
        if target.read_text() != committed:
            raise ValueError('작성 중인 검토 기록이 있습니다. 보존하거나 --overwrite로 명시적으로 교체하세요.')
    _, removals = collect_removals(repository, baseline)
    if not removals:
        raise ValueError('기준 버전과 비교해 폐기할 API·schema·보호 설정이 없습니다.')
    identifier = datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y%m%d-') + name
    previous = git_blob_if_present(repository, baseline, RETIREMENT_PATH)
    if previous and json.loads(previous).get('id') == identifier:
        raise ValueError('기존 전환과 id가 같습니다. 새 --name을 지정하세요.')
    print('기준 커밋: ' + baseline)
    print(f'폐기할 항목 {len(removals)}개:')
    for removal in removals:
        print('  - ' + removal['file'] + ': ' + ' / '.join(removal['path']))
    review = {
        'id': identifier,
        'baseline': baseline,
        'scope': f'아래 removals에 나열한 {len(removals)}개 API 경로·전용 schema·보호 설정을 폐기한다.',
    }
    for field, question in QUESTIONS.items():
        answer = ''
        while not answer:
            answer = prompt(question).strip()
            if not answer:
                print('검토 근거를 비워 둘 수 없습니다.')
        review[field] = answer
    review['removals'] = removals
    current_documents, current_removals = collect_removals(repository, baseline)
    if current_removals != removals:
        raise ValueError('입력 중 폐기 대상이 변경됐습니다. 변경 범위를 확인한 뒤 다시 실행하세요.')
    validate_candidate(repository, review, current_documents)
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(target, json.dumps(review, ensure_ascii=False, indent=2) + '\n', mode=0o644)
    print('검토 기록 저장: ' + RETIREMENT_PATH)
    print('생성한 diff를 검토하고 기존 호환성 검사와 CI를 실행하세요.')
    return review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', default='origin/main', help='기준 커밋/브랜치 (기본: origin/main)')
    parser.add_argument('--name', required=True, help='전환 이름. 서울 날짜를 앞에 자동으로 붙입니다.')
    parser.add_argument('--overwrite', action='store_true', help='작성 중인 검토 기록도 교체합니다.')
    args = parser.parse_args()
    try:
        prepare(git('.', 'rev-parse', '--show-toplevel'), args.base, args.name, overwrite=args.overwrite)
    except (ValueError, RuntimeError, EOFError, KeyboardInterrupt) as error:
        sys.exit('검토 기록을 저장하지 않았습니다: ' + (str(error) or '입력이 취소되었습니다.'))


if __name__ == '__main__':
    main()
