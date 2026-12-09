"""IndexNow 제출·재시도·체크포인트를 실제 임시 상태 파일로 검사한다."""
import copy
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notify_indexnow as indexnow
from ops_common import locked


class IndexNowTest(unittest.TestCase):
    KEY = 'local-test-indexnow-key'

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.state = Path(self.directory.name) / 'pages.json'
        self.catalogs = {'products': [{'id': 1, 'name': '도자기 컵', 'price': 30000}],
                         'classes': [{'id': 2, 'name': '도자기 수업'}],
                         'events': [{'id': 3, 'title': '행사'}],
                         'notices': [{'id': 4, 'title': '휴무', 'viewCount': 0, 'version': 0}]}
        self.workshop = {'name': '해피갤러리', 'addressLine1': '충주시', 'version': 1, 'updatedAt': 'first'}
        self.requests, self.statuses, self.responses = [], [], {}
        self.network = patch.object(indexnow, 'request', self.request)
        self.network.start()
        self.addCleanup(self.network.stop)

    def request(self, url, body=None):
        path = urlsplit(url).path
        self.requests.append((path, body))
        if body is not None:
            status = self.statuses.pop(0) if self.statuses else 200
            if isinstance(status, Exception):
                raise status
            return status, ''
        if path in self.responses:
            return self.responses[path]
        if path == '/' + self.KEY + '.txt':
            return 200, self.KEY
        if path == '/api/v1/workshop':
            return 200, json.dumps(self.workshop)
        return 200, json.dumps(self.catalogs[path.removeprefix('/api/v1/')])

    def sync(self):
        with redirect_stdout(StringIO()):
            indexnow.sync(self.directory.name, self.KEY)

    def baseline(self):
        self.sync()
        self.requests.clear()

    def submitted(self):
        return [urlsplit(url).path for _, body in self.requests if body for url in body['urlList']]

    def test_첫_실행은_키를_확인하고_비교기준만_저장한다(self):
        self.sync()
        self.assertEqual(11, len(indexnow.read_state(self.state)))
        self.assertEqual([], self.submitted())
        self.assertEqual(0o600, self.state.stat().st_mode & 0o777)

    def test_추가_수정_삭제는_상세_목록_홈을_제출한다(self):
        self.baseline()
        self.catalogs['products'][0]['price'] += 1
        self.catalogs['classes'].append({'id': 5, 'name': '신규'})
        self.catalogs['events'] = []
        self.sync()
        self.assertEqual({'/', '/products', '/products/1', '/classes', '/classes/5', '/events', '/events/3'}, set(self.submitted()))
        self.requests.clear()
        self.sync()
        self.assertEqual([], self.submitted())

    def test_목록_정렬_조회수_메타정보만_바뀌면_제출하지_않는다(self):
        self.catalogs['products'].append({'name': '접시', 'id': 5})
        self.baseline()
        self.catalogs['products'].reverse()
        self.catalogs['notices'][0]['viewCount'] += 5
        self.workshop.update(version=2, updatedAt='changed')
        self.sync()
        self.assertEqual([], self.submitted())

    def test_공방정보_변경은_관련_페이지를_제출한다(self):
        self.baseline()
        self.workshop['name'] = '새 공방'
        self.sync()
        self.assertEqual({'/', '/business-info', '/group-classes'}, set(self.submitted()))

    def test_실패한_API는_삭제로_오인하지_않는다(self):
        self.baseline()
        before = self.state.read_bytes()
        for body in ('null', '{}', '[{"id":0}]', '[{"id":1},{"id":1}]'):
            self.responses['/api/v1/products'] = (200, body)
            with self.assertRaises(ValueError):
                self.sync()
        self.responses['/api/v1/products'] = (503, 'unavailable')
        with self.assertRaises(ValueError):
            self.sync()
        self.assertEqual(before, self.state.read_bytes())
        self.assertEqual([], self.submitted())

    def test_공지_version_누락은_상태를_보존한다(self):
        self.baseline()
        before = self.state.read_bytes()
        del self.catalogs['notices'][0]['version']
        with self.assertRaises(ValueError):
            self.sync()
        self.assertEqual(before, self.state.read_bytes())

    def test_공방_응답이_잘못되면_미제출_변경을_보존한다(self):
        self.baseline()
        before = self.state.read_bytes()
        self.catalogs['products'][0]['price'] += 1
        for body in ('null', '{}', '{"name":""}'):
            self.responses['/api/v1/workshop'] = (200, body)
            with self.assertRaises(ValueError):
                self.sync()
        self.assertEqual(before, self.state.read_bytes())
        self.assertEqual([], self.submitted())

    def test_키_파일_오류는_최초_상태도_만들지_않는다(self):
        for status, body in ((404, ''), (200, 'wrong')):
            self.responses['/' + self.KEY + '.txt'] = status, body
            with self.assertRaises(ValueError):
                self.sync()
            self.assertFalse(self.state.exists())
        for key in ('', '../invalid', 'short'):
            with self.assertRaises(ValueError):
                indexnow.sync(self.directory.name, key)

    def test_제출거부와_timeout은_재시도하고_202는_성공처리한다(self):
        self.baseline()
        before = self.state.read_bytes()
        self.catalogs['products'][0]['price'] += 1
        for response in (429, TimeoutError('timeout')):
            self.statuses.append(response)
            with self.assertRaises((ValueError, TimeoutError)):
                self.sync()
            self.assertEqual(before, self.state.read_bytes())
        self.statuses.append(202)
        self.sync()
        self.assertNotEqual(before, self.state.read_bytes())
        self.requests.clear()
        self.sync()
        self.assertEqual([], self.submitted())

    def test_성공한_묶음만_먼저_저장한다(self):
        self.baseline()
        self.catalogs['products'][0]['price'] += 1
        self.statuses.extend([202, 429])
        with patch.object(indexnow, 'BATCH_SIZE', 1), self.assertRaises(ValueError):
            self.sync()
        accepted = self.submitted()[0]
        self.requests.clear()
        self.sync()
        self.assertNotIn(accepted, self.submitted())
        self.assertEqual({'/products', '/products/1'}, set(self.submitted()))

    def test_손상된_상태나_동시실행은_요청하지_않는다(self):
        self.state.write_text('{"version":1,"pages":{"/private":"bad"}}')
        with self.assertRaises(ValueError):
            self.sync()
        self.assertEqual([], self.requests)
        self.state.unlink()
        with locked(Path(self.directory.name) / 'sync.lock'), self.assertRaises(BlockingIOError):
            self.sync()
        self.assertEqual([], self.requests)

    def test_비활성_CLI는_키와_상태경로가_필요없다(self):
        result = subprocess.run([sys.executable, str(Path(indexnow.__file__))], capture_output=True, text=True,
                                env={**os.environ, 'INDEXNOW_ENABLED': 'false'})
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse(self.state.exists())
