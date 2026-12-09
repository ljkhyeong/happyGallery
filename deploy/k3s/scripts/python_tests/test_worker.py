"""역할 전환의 manifest·잠금·유지보수 중지 조건을 실제 CLI 경계에서 검사한다."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gitops_release
from ops_common import documents
from test_shell import ShellTest, SCRIPTS, TAG, DIGEST


class WorkerRenderTest(unittest.TestCase):
    def test_합본과_분리모드를_같은_source_설정으로_렌더링한다(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            deploy = root / 'deploy/k3s'
            shutil.copytree(SCRIPTS.parent, deploy, ignore=shutil.ignore_patterns('__pycache__'))
            env = {**os.environ, 'PUBLIC_HOST': 'happy-gallery.com', 'ACME_EMAIL': 'ops@example.org',
                   'APP_IMAGE': 'localhost/happygallery-app:' + TAG, 'FRONTEND_IMAGE': 'localhost/happygallery-frontend:' + TAG,
                   'APP_IMAGE_DIGEST': DIGEST, 'FRONTEND_IMAGE_DIGEST': DIGEST, 'IMAGE_TAG': TAG}
            for enabled in (False, True):
                with self.subTest(enabled=enabled):
                    (deploy / 'background-mode.json').write_text(json.dumps({'enabled': enabled}))
                    output = root / 'rendered.yaml'
                    result = subprocess.run(['bash', str(deploy / 'scripts/render-manifests.sh'), str(output)], env=env, capture_output=True, text=True)
                    self.assertEqual(0, result.returncode, result.stderr)
                    docs = documents(output)
                    workloads = {doc['metadata']['name']: doc for doc in docs if doc['kind'] == 'Deployment'}
                    api = workloads['app']['spec']['template']['spec']['containers'][0]
                    worker = workloads['worker']['spec']['template']['spec']['containers'][0]
                    api_env = {row['name']: row.get('value') for row in api['env']}
                    worker_env = {row['name']: row.get('value') for row in worker['env']}
                    self.assertEqual('false' if enabled else 'true', api_env['APP_BACKGROUND_ENABLED'])
                    self.assertEqual(int(enabled), workloads['worker']['spec']['replicas'])
                    self.assertEqual(api['image'], worker['image'])
                    self.assertEqual('-1', worker_env['SERVER_PORT'])
                    self.assertEqual('false', worker_env['SPRING_FLYWAY_ENABLED'])
                    self.assertEqual('4', worker_env['DB_HIKARI_MAXIMUM_POOL_SIZE'])
                    prometheus = next(doc for doc in docs if doc['kind'] == 'ConfigMap' and doc['metadata']['name'] == 'prometheus-config')
                    import yaml
                    config = yaml.safe_load(prometheus['data']['prometheus.yml'])
                    target = next(row for row in config['scrape_configs'] if row['job_name'] == 'happygallery-worker')
                    self.assertEqual(['worker-management:8081'] if enabled else [], target['static_configs'][0]['targets'])
                    generated = root / 'gitops'
                    result = subprocess.run([sys.executable, str(deploy / 'scripts/gitops_release.py'), str(generated)],
                                            env={**env, 'GITHUB_SHA': TAG, 'APP_REGISTRY_DIGEST': DIGEST, 'FRONTEND_REGISTRY_DIGEST': DIGEST},
                                            capture_output=True, text=True)
                    self.assertEqual(0, result.returncode, result.stderr)
                    deployments = {doc['metadata']['name']: doc for doc in documents(generated / 'manifests.yaml') if doc['kind'] == 'Deployment'}
                    api_wave = int(deployments['app']['metadata']['annotations']['argocd.argoproj.io/sync-wave'])
                    worker_wave = int(deployments['worker']['metadata']['annotations']['argocd.argoproj.io/sync-wave'])
                    self.assertEqual(enabled, worker_wave > api_wave)
                    # 새 Worker를 기존 다섯 runtime 이미지와 혼동하지 않는다.
                    from runtime_images_from_manifest import references
                    self.assertEqual(5, len(references(output)))

    def test_잘못된_전환설정은_출력을_게시하지_않는다(self):
        with tempfile.TemporaryDirectory() as folder:
            deploy = Path(folder) / 'deploy/k3s'
            shutil.copytree(SCRIPTS.parent, deploy, ignore=shutil.ignore_patterns('__pycache__'))
            (deploy / 'background-mode.json').write_text('{"enabled":"true"}')
            result = subprocess.run([sys.executable, str(deploy / 'scripts/ops_commands.py'), 'background-mode'], capture_output=True, text=True)
            self.assertNotEqual(0, result.returncode)


class WorkerSafetyTest(ShellTest):
    def setUp(self):
        super().setUp()
        self.log = self.root / 'calls'
        fake = self.executable('kubectl', '''import json, os, sys
from pathlib import Path
a = sys.argv[1:]
with open(os.environ['WORKER_TEST_LOG'], 'a') as log: log.write(json.dumps(a) + '\\n')
text = ' '.join(a)
if 'get deployment worker' in text:
    if os.environ.get('WORKER_QUERY_ERROR'): sys.exit(7)
    if '.spec.replicas' in text: print(os.environ.get('WORKER_REPLICAS', '0'), end='')
    elif '.spec.template' in text: print('new-template', end='')
    else: print('deployment.apps/worker', end='')
elif 'get deployment app' in text: print(os.environ.get('API_BACKGROUND', 'false'), end='')
elif 'get pods' in text: pass
elif 'wait --for=delete' in text and os.environ.get('WORKER_DELETE_ERROR'): sys.exit(17)
''')
        self.env.update(KUBECTL_BIN=str(fake), WORKER_TEST_LOG=str(self.log))

    def shell(self, text, *args):
        return subprocess.run(['bash', '-c', 'set -eu; . "$1"; ' + text, str(SCRIPTS / 'common.sh'), str(SCRIPTS / 'common.sh'), *map(str, args)],
                              env=self.env, capture_output=True, text=True, timeout=15)

    def test_활성_Worker나_조회실패가_있으면_유지보수_쓰기를_차단한다(self):
        for extra in ({'WORKER_REPLICAS': '1'}, {'WORKER_QUERY_ERROR': 'true'}):
            with self.subTest(extra=extra):
                self.env.update(extra)
                marker = self.root / 'write-started'
                result = self.shell('require_worker_stopped; touch "$2"', marker)
                self.assertNotEqual(0, result.returncode)
                self.assertFalse(marker.exists())
                for key in extra:
                    self.env.pop(key)
        result = self.shell('require_worker_stopped; touch "$2"', self.root / 'write-started')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertTrue((self.root / 'write-started').exists())

    def test_역할이_다른_release로의_image_only_전환은_차단한다(self):
        (self.root / 'manifests.yaml').write_text('kind: Deployment\nmetadata: {name: worker}\nspec: {replicas: 1}\n')
        self.env['API_BACKGROUND'] = 'true'
        marker = self.root / 'mutation'
        result = self.shell('prepare_worker_release "$2" "$3"; touch "$4"', self.root, 'app@' + DIGEST, marker)
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(marker.exists())
        self.assertIn('API/Worker 역할이 다른 release', result.stderr)

    def test_같은_분리모드의_복구는_Worker도_동일한_app_digest로_재개한다(self):
        (self.root / 'manifests.yaml').write_text('kind: Deployment\nmetadata: {name: worker}\nspec: {replicas: 1}\n')
        image = 'localhost/happygallery-app:' + TAG + '@' + DIGEST
        result = self.shell('prepare_worker_release "$2" "$3"; finish_worker_release', self.root, image)
        self.assertEqual(0, result.returncode, result.stderr)
        calls = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertTrue(any('worker=' + image in call and '--dry-run=server' not in call for call in calls))
        self.assertTrue(any('deployment/worker' in call and '--replicas=1' in call for call in calls))

    def test_구_Worker_종료실패는_배포잠금을_풀지_않는다(self):
        (self.root / 'previous-worker-template.json').write_text('old-template')
        (self.root / 'previous-worker-pods.txt').write_text('pod/old-worker\n')
        self.env['WORKER_DELETE_ERROR'] = 'true'
        result = self.shell('. "$2"; release_dir="$3"; rolling_wait_old_pods; touch "$4"', SCRIPTS / 'rolling-support.sh', self.root, self.root / 'resume')
        self.assertNotEqual(0, result.returncode)
        self.assertFalse((self.root / 'resume').exists())

    def test_동일_template라도_비활성화된_Worker는_종료를_기다린다(self):
        (self.root / 'previous-worker-template.json').write_text('new-template')
        (self.root / 'previous-worker-pods.txt').write_text('pod/old-worker\n')
        result = self.shell('. "$2"; release_dir="$3"; rolling_wait_old_pods', SCRIPTS / 'rolling-support.sh', self.root)
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn('pod/old-worker', self.log.read_text())
