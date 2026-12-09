"""공개 목록 변경을 감지하고 접수된 IndexNow 묶음만 원자적으로 기록한다."""
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import sys
import time
from urllib.parse import urlsplit
from ops_common import atomic_write, fingerprint, json_text, locked, time_limit

HOST = 'happy-gallery.com'
ORIGIN = 'https://' + HOST
ENDPOINT = 'https://api.indexnow.org/indexnow'
SOURCES = ('products', 'classes', 'events', 'notices')
BATCH_SIZE = 10000
PAGE_PATH = re.compile(r'/(?:|business-info|group-classes|(?:products|classes|events|notices)(?:/[1-9][0-9]*)?)')


def request(url, body=None):
    uri = urlsplit(url)
    if uri.scheme != 'https' or uri.username or uri.password:
        raise ValueError('HTTPS 요청만 허용합니다.')
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    client = http.client.HTTPSConnection(uri.hostname, uri.port or 443, timeout=3, context=context)
    started = time.monotonic()
    try:
        with time_limit(20):
            return exchange(client, uri, body, started)
    finally:
        client.close()


def exchange(client, uri, body, started):
    headers = {'Cache-Control': 'no-cache'}
    payload = None
    if body is not None:
        headers['Content-Type'] = 'application/json; charset=utf-8'
        payload = json_text(body).encode()
    client.connect()
    client.sock.settimeout(min(10, max(0.01, 20 - (time.monotonic() - started))))
    client.request('POST' if body is not None else 'GET', uri.path + ('?' + uri.query if uri.query else ''), payload, headers)
    response = client.getresponse()
    content = bytearray()
    while True:
        remaining = 20 - (time.monotonic() - started)
        if remaining <= 0:
            raise TimeoutError('HTTP 전체 요청 시간이 초과됐습니다.')
        if client.sock:
            client.sock.settimeout(min(10, remaining))
        chunk = response.read1(65536)
        if not chunk:
            break
        content.extend(chunk)
        if len(content) > 16 * 1024 * 1024:
            raise ValueError('HTTP 응답이 16MiB를 초과했습니다.')
    return response.status, content.decode('utf-8')


def snapshot():
    pages, catalogs = {}, {}
    for source in SOURCES:
        status, body = request(f'{ORIGIN}/api/v1/{source}')
        if status != 200:
            raise ValueError(f'{source} 조회 실패 (HTTP {status}).')
        rows = json.loads(body)
        if not isinstance(rows, list):
            raise ValueError(f'{source} 목록 형식이 올바르지 않습니다.')
        entries = {}
        for row in rows:
            if not isinstance(row, dict) or type(row.get('id')) is not int or row['id'] <= 0:
                raise ValueError(f'{source} 항목 형식이 올바르지 않습니다.')
            if source == 'notices':
                if type(row.get('version')) is not int:
                    raise ValueError('공지 version이 없습니다.')
                row = {key: value for key, value in row.items() if key != 'viewCount'}
            entries[f'/{source}/{row["id"]}'] = fingerprint(row)
        if len(entries) != len(rows):
            raise ValueError(f'{source}에 중복 ID가 있습니다.')
        pages.update(entries)
        pages['/' + source] = fingerprint(entries)
        catalogs[source] = entries
    status, body = request(f'{ORIGIN}/api/v1/workshop')
    if status != 200:
        raise ValueError(f'공방 정보 조회 실패 (HTTP {status}).')
    workshop = json.loads(body)
    if not isinstance(workshop, dict) or not isinstance(workshop.get('name'), str) or not workshop['name'].strip():
        raise ValueError('공방 정보 형식이 올바르지 않습니다.')
    workshop_hash = fingerprint({key: value for key, value in workshop.items() if key not in ('version', 'updatedAt')})
    pages['/business-info'] = pages['/group-classes'] = workshop_hash
    pages['/'] = fingerprint({**catalogs, 'workshop': workshop_hash})
    return pages


def read_state(path):
    path = Path(path)
    if not path.exists():
        return None
    state = json.loads(path.read_text())
    pages = state.get('pages') if isinstance(state, dict) and state.get('version') == 1 else None
    if not isinstance(pages, dict) or not all(PAGE_PATH.fullmatch(url) and isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value) for url, value in pages.items()):
        raise ValueError('IndexNow 상태 파일 형식이 올바르지 않습니다.')
    return pages


def write_state(path, pages):
    atomic_write(path, json_text({'version': 1, 'pages': pages}))


def sync(directory, key):
    if not re.fullmatch('[a-zA-Z0-9-]{8,128}', key):
        raise ValueError('INDEXNOW_KEY는 영문·숫자·하이픈 8~128자여야 합니다.')
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    with locked(directory / 'sync.lock'):
        path = directory / 'pages.json'
        previous, current = read_state(path), snapshot()
        changed = sorted(url for url in previous.keys() | current.keys() if previous.get(url) != current.get(url)) if previous is not None else []
        if previous is not None and not changed:
            print('[indexnow] 변경 없음')
            return
        status, body = request(f'{ORIGIN}/{key}.txt')
        if status != 200 or body.strip() != key:
            raise ValueError('공개 키 파일을 확인할 수 없습니다. 프런트엔드 설정과 배포를 확인하세요.')
        if previous is None:
            write_state(path, current)
            print(f'[indexnow] 비교 기준 저장: {len(current)}개 URL, 외부 제출 없음')
            return
        for offset in range(0, len(changed), BATCH_SIZE):
            batch = changed[offset:offset + BATCH_SIZE]
            status, _ = request(ENDPOINT, {'host': HOST, 'key': key, 'keyLocation': f'{ORIGIN}/{key}.txt', 'urlList': [ORIGIN + url for url in batch]})
            if status not in (200, 202):
                raise ValueError(f'IndexNow 제출 실패 (HTTP {status}). 다음 실행에서 재시도합니다.')
            for url in batch:
                if url in current:
                    previous[url] = current[url]
                else:
                    previous.pop(url, None)
            write_state(path, previous)
            print(f'[indexnow] {len(batch)}개 URL 접수 (HTTP {status}, 검색 반영 여부는 검색엔진에서 결정)')


if __name__ == '__main__':
    try:
        enabled = os.environ.get('INDEXNOW_ENABLED', 'false')
        if enabled not in ('true', 'false'):
            raise ValueError('INDEXNOW_ENABLED는 true 또는 false여야 합니다.')
        if enabled == 'false':
            print('[indexnow] 비활성')
        else:
            if len(sys.argv) != 2:
                raise ValueError('사용법: notify_indexnow.py <상태 디렉터리>')
            sync(sys.argv[1], os.environ.get('INDEXNOW_KEY', ''))
    except ValueError as error:
        sys.exit('[indexnow] ' + str(error))
    except Exception as error:
        sys.exit(f'[indexnow] 실행 실패 ({type(error).__name__}). 기존 비교 기준을 유지합니다.')
