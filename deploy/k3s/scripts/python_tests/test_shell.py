"""운영 Shell의 HTTP 인증 경계·containerd·복구를 가짜 CLI로 검증한다."""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import yaml
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import runtime_images_from_manifest as runtime
SCRIPTS = Path(__file__).resolve().parents[1]
DIGEST = 'sha256:' + 'a' * 64
TAG = 'a' * 40


class ShellTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.env = {**os.environ, 'PATH': str(self.root) + ':' + os.environ['PATH']}

    def executable(self, name, body):
        path = self.root / name
        path.write_text('#!' + sys.executable + '\n' + body)
        path.chmod(0o755)
        return path

    def run_script(self, name, *args):
        return subprocess.run(['bash', str(SCRIPTS / name), *map(str, args)], env=self.env,
                              capture_output=True, text=True, timeout=30)


class ContainerdTest(ShellTest):
    def test_이미지_조회는_정규화_중복_대량출력_생성기실패를_처리한다(self):
        listing = self.root / 'listing'
        k3s = self.executable('k3s', '''import os, sys
from pathlib import Path
sys.stdout.write(Path(os.environ['TEST_LISTING']).read_text())
sys.exit(int(os.environ.get('TEST_EXIT', '0')))
''')
        self.env.update(K3S_BIN=str(k3s), TEST_LISTING=str(listing))
        row = lambda image: image + ' manifest ' + DIGEST + ' 1MiB linux/amd64 -\n'
        for rows, exit_code, expected in [
            (row('docker.io/library/mysql:8.4'), 0, 0),
            (row('docker.io/library/mysql:8.4') + row('mysql:8.4'), 0, 0),
            (row('mysql:8.4') + row('example.invalid/other:1') * 20000, 0, 0),
            (row('mysql:8.40'), 0, 1),
            (row('mysql:8.4'), 23, 23)]:
            with self.subTest(expected=expected, rows=len(rows)):
                listing.write_text('REF TYPE DIGEST SIZE PLATFORMS LABELS\n' + rows)
                self.env['TEST_EXIT'] = str(exit_code)
                result = subprocess.run(['bash', '-c', 'set -o pipefail; . "$1"; digest=$(containerd_image_digest mysql:8.4); printf "%s\\n" "$digest"', 'test', str(SCRIPTS / 'common.sh')],
                                        env=self.env, capture_output=True, text=True, timeout=15)
                self.assertEqual(expected, result.returncode, result.stderr)
                self.assertEqual(DIGEST + '\n' if expected == 0 else '', result.stdout)


class VerifyTest(ShellTest):
    HOST = 'https://happy-gallery.com'

    def setUp(self):
        super().setUp()
        h = self.HOST
        self.responses = {
            'http://127.0.0.1:18081/actuator/health/readiness': [200, 'application/json', '{"status":"UP"}'],
            'http://127.0.0.1:19090/api/v1/targets?state=active': [200, 'application/json', '{"targets":[{"url":"app-management:8081","health":"up"}]}'],
            'http://127.0.0.1:19090/api/v1/alertmanagers': [200, 'application/json', '{"activeAlertmanagers":[{"url":"alertmanager:9093"}]}'],
            'http://happy-gallery.com/': [308, 'text/plain', ''],
            h + '/': [200, 'text/html', '<link rel="canonical" href="https://happy-gallery.com/"><h1>해피갤러리</h1><script nonce="verify-nonce"></script>'],
            h + '/robots.txt': [200, 'text/plain', 'Sitemap: ' + h + '/sitemap.xml\n'],
            h + '/sitemap.xml': [200, 'application/xml', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>' + h + '/</loc></url></urlset>'],
            h + '/__happygallery_verify_not_found__': [404, 'text/html', '<h1>Not Found</h1>'],
            h + '/api/v1/products': [200, 'application/json', '[]'],
            h + '/api/v1/definitely-not-a-route': [401, 'application/json', '{"code":"UNAUTHORIZED"}']}
        self.env.update(KUBECTL_BIN=str(self.executable('kubectl', '''import sys
command = ' '.join(sys.argv[1:])
if 'deployment worker' in command or 'app.kubernetes.io/name=worker' in command: pass
elif 'port-forward' in command: pass
elif '.status.phase' in command: print('Bound')
elif '.status.readyReplicas' in command: print('1')
elif '.spec.type' in command: print('ClusterIP')
elif 'get' in command: print('ready')
else: sys.exit('예상하지 않은 kubectl 호출')
''')), LOCAL_MANAGEMENT_PORT='18081', LOCAL_PROMETHEUS_PORT='19090', SKIP_PUBLIC_CHECK='false',
                        TEST_RESPONSES=str(self.root / 'responses.json'), TEST_FAILURE='none')
        self.executable('sleep', 'pass\n')
        self.executable('curl', '''import json, os, sys
from pathlib import Path
args = sys.argv[1:]
url = next(x for x in args if x.startswith(('http://', 'https://')))
mode = os.environ['TEST_FAILURE']
marker = Path(os.environ['TEST_RESPONSES'] + '.connected')
if mode != 'none' and url.endswith('/actuator/health/readiness') and (mode == 'always' or not marker.exists()):
    marker.touch()
    print("curl: (7) Couldn't connect to server", file=sys.stderr)
    sys.exit(7)
status, kind, body = json.loads(Path(os.environ['TEST_RESPONSES']).read_text())[url]
if '-D' in args:
    Path(args[args.index('-D') + 1]).write_bytes((f"HTTP/1.1 {status}\\r\\nContent-Type: {kind}\\r\\nContent-Security-Policy-Report-Only: script-src 'nonce-verify-nonce'\\r\\n\\r\\n").encode())
if '-o' in args: Path(args[args.index('-o') + 1]).write_text(body)
else: print(body, end='')
if '-w' in args: print(status, end='')
''')

    def verify(self):
        (self.root / 'responses.json').write_text(json.dumps(self.responses))
        return self.run_script('verify.sh', 'happy-gallery.com')

    def test_공개_API와_비공개_API_인증_경계를_검사한다(self):
        result = self.verify()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('API 경계 검증 완료', result.stdout)
        cases = [('/api/v1/products', [401, 'application/json', '{}']),
                 ('/api/v1/products', [200, 'application/json', '{}']),
                 ('/api/v1/definitely-not-a-route', [200, 'application/json', '{}']),
                 ('/api/v1/definitely-not-a-route', [401, 'text/html', '<h1>Denied</h1>']),
                 ('/api/v1/definitely-not-a-route', [401, 'application/json', '<html>']),
                 ('/api/v1/definitely-not-a-route', [401, 'application/json', '{"code":"NOT_FOUND"}'])]
        for path, response in cases:
            with self.subTest(path=path, response=response):
                previous = self.responses[self.HOST + path]
                self.responses[self.HOST + path] = response
                self.assertNotEqual(0, self.verify().returncode)
                self.responses[self.HOST + path] = previous

    def test_일시적인_forward연결오류는_숨기고_지속오류는_보고한다(self):
        self.env['TEST_FAILURE'] = 'once'
        result = self.verify()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotIn('curl: (7)', result.stderr)
        self.env['TEST_FAILURE'] = 'always'
        result = self.verify()
        self.assertNotEqual(0, result.returncode)
        self.assertIn('curl: (7)', result.stderr)


class RestoreTest(ShellTest):
    def setUp(self):
        super().setUp()
        self.release = self.root / 'release'
        self.release.mkdir()
        self.state = self.root / 'state.json'
        self.state.write_text('{}')
        self.env.update(TEST_STATE=str(self.state), TEST_CALLS=str(self.root / 'calls'))
        self.env['K3S_BIN'] = str(self.executable('k3s', '''import json, os, sys
from pathlib import Path
a = sys.argv[1:]
with open(os.environ['TEST_CALLS'], 'a') as log: log.write(json.dumps(a) + '\\n')
state = Path(os.environ['TEST_STATE'])
images = json.loads(state.read_text())
assert a[0] == 'ctr'
if a[1:3] == ['images', 'list']:
    if a[3:] == ['-q']: print('\\n'.join(images))
    else:
        print('REF TYPE DIGEST SIZE PLATFORMS LABELS')
        for name, digest in images.items(): print(name + ' manifest ' + digest + ' 1MiB linux/amd64 -')
elif a[1:3] == ['images', 'import']: images.update(json.loads(Path(a[3]).read_text()))
elif a[1:3] == ['images', 'tag']:
    assert a[4] not in images
    images[a[4]] = images[a[3]]
else: sys.exit('예상하지 않은 containerd 호출')
state.write_text(json.dumps(images))
'''))
        self.frontend_digest = 'sha256:' + 'b' * 64
        self.runtime_digest = 'sha256:' + 'c' * 64
        self.app = f'localhost/happygallery-app:{TAG}@{DIGEST}'
        self.frontend = f'localhost/happygallery-frontend:{TAG}@{self.frontend_digest}'
        self.app_cri, self.frontend_cri = f'localhost/happygallery-app@{DIGEST}', f'localhost/happygallery-frontend@{self.frontend_digest}'
        self.images = {self.app: DIGEST, self.frontend: self.frontend_digest}
        self.bundle('metadata.env', f'IMAGE_TAG={TAG}\nAPP_IMAGE=localhost/happygallery-app:{TAG}\nFRONTEND_IMAGE=localhost/happygallery-frontend:{TAG}\nAPP_IMAGE_DIGEST={DIGEST}\nFRONTEND_IMAGE_DIGEST={self.frontend_digest}\n')
        docs, metadata = [], []
        for key, (kind, name, container) in runtime.TARGETS.items():
            image = f'docker.io/example/{name}:1'
            stored = image
            if name == 'mysql':
                image = f'mysql:8.4.11@{self.runtime_digest}'
                stored = f'docker.io/library/mysql@{self.runtime_digest}'
            elif name == 'alertmanager':
                image = f'registry.example:5000/prom/alertmanager:v0.32.2@{self.runtime_digest}'
                stored = f'registry.example:5000/prom/alertmanager@{self.runtime_digest}'
            self.images[stored] = self.runtime_digest
            metadata.extend([f'{key}_IMAGE={image}', f'{key}_IMAGE_DIGEST={self.runtime_digest}'])
            docs.append({'kind': kind, 'metadata': {'name': name}, 'spec': {'template': {'spec': {'containers': [{'name': container, 'image': image}]}}}})
        self.bundle('manifests.yaml', yaml.safe_dump_all(docs))
        self.bundle('runtime-images.env', '\n'.join(metadata) + '\n')
        self.bundle('images.tar', json.dumps(self.images))

    def bundle(self, name, content):
        (self.release / name).write_text(content)
        (self.release / (name + '.sha256')).write_text(hashlib.sha256(content.encode()).hexdigest() + '  ' + name + '\n')

    def test_메타데이터와_캐시가_일치해도_선언_digest와_다르면_거부한다(self):
        wrong = 'sha256:' + 'd' * 64
        self.images[f'docker.io/library/mysql@{self.runtime_digest}'] = wrong
        self.bundle('images.tar', json.dumps(self.images))
        metadata = (self.release / 'runtime-images.env').read_text()
        self.bundle('runtime-images.env', metadata.replace('MYSQL_IMAGE_DIGEST=' + self.runtime_digest,
                                                          'MYSQL_IMAGE_DIGEST=' + wrong))
        result = self.run_script('prepare-restored-release-images.sh', self.release)
        self.assertNotEqual(0, result.returncode)
        self.assertIn('digest', result.stderr)

    def test_빈캐시에서_이미지를_복구하고_CRI별칭을_등록한다(self):
        result = self.run_script('prepare-restored-release-images.sh', self.release)
        self.assertEqual(0, result.returncode, result.stderr)
        images = json.loads(self.state.read_text())
        self.assertEqual(DIGEST, images.pop(self.app_cri))
        self.assertEqual(self.frontend_digest, images.pop(self.frontend_cri))
        self.assertEqual(self.images, images)
        result = self.run_script('prepare-restored-release-images.sh', self.release)
        self.assertEqual(0, result.returncode, result.stderr)
        calls = [json.loads(line) for line in (self.root / 'calls').read_text().splitlines()]
        self.assertEqual(1, sum(call[1:3] == ['images', 'import'] for call in calls))

    def test_기존별칭_충돌은_기존이미지를_덮어쓰지_않는다(self):
        for ref in (self.app, self.frontend, self.app_cri, self.frontend_cri):
            with self.subTest(ref=ref):
                initial = {ref: self.runtime_digest}
                self.state.write_text(json.dumps(initial))
                result = self.run_script('prepare-restored-release-images.sh', self.release)
                self.assertNotEqual(0, result.returncode)
                self.assertEqual(initial, json.loads(self.state.read_text()))

    def test_archive의_필수이미지_누락이나_digest불일치는_차단한다(self):
        for images in ({k: v for k, v in self.images.items() if k != self.frontend},
                       {**self.images, self.app: self.frontend_digest},
                       {**self.images, 'docker.io/example/redis:1': self.frontend_digest}):
            self.state.write_text('{}')
            self.bundle('images.tar', json.dumps(images))
            result = self.run_script('prepare-restored-release-images.sh', self.release)
            self.assertNotEqual(0, result.returncode)
            self.assertNotIn(self.app_cri, json.loads(self.state.read_text()))
