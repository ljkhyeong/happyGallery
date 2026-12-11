"""GitOps 생성·Unix socket·진행 상태와 게시 이력을 외부 서비스 없이 검증한다."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gitops_control as control
import gitops_release as release
import publish_gitops as publication
from ops_common import documents, git

SHA = 'a' * 40
DIGEST = 'sha256:' + 'b' * 64


class GitopsFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='hg-gitops-', dir='/tmp')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.release = {'source_sha': SHA, 'app_digest': DIGEST, 'frontend_digest': DIGEST,
                        'manifest_sha256': 'c' * 64, 'acme_email': 'ops@example.org'}

    def test_Node_hook이_socket으로_요청하고_호스트_실패를_반영한다(self):
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        path = str(self.root / 'control.sock')
        try:
            server.bind(path)
        except PermissionError:
            self.skipTest('현재 실행 환경에서 Unix socket bind가 금지됐습니다. CI에서 실행합니다.')
        server.listen(1)
        server.settimeout(10)
        container = release.hook('prepare', self.release)['spec']['template']['spec']['containers'][0]
        script = container['command'][-1].replace('/control/control.sock', path)
        for ok in (True, False):
            requests = []
            def receive():
                client, _ = server.accept()
                with client, client.makefile('rb') as stream:
                    requests.append(json.loads(stream.readline()))
                    client.sendall(json.dumps({'ok': ok, 'message': '호스트 검사 결과'}).encode())
            worker = threading.Thread(target=receive, daemon=True)
            worker.start()
            result = subprocess.run(['node', '-e', script], capture_output=True, text=True, timeout=15,
                                    env={**os.environ, 'GITOPS_REQUEST': container['env'][0]['value']})
            worker.join(10)
            self.assertFalse(worker.is_alive())
            self.assertEqual(ok, result.returncode == 0, result.stderr)
            self.assertIn('호스트 검사 결과', result.stdout)
            self.assertEqual([{**self.release, 'phase': 'prepare'}], requests)

    def test_진행중_요청은_재사용하고_다른_release는_차단한다(self):
        state = self.root / '.local/state/happygallery'
        scripts = state / 'cd/gitops-source/deploy/k3s/scripts'
        scripts.mkdir(parents=True)
        (scripts / 'deploy-registry-images.sh').write_text('set -eu\nmkdir -p "$HAPPYGALLERY_RELEASE_DIR"\necho candidate > "$HAPPYGALLERY_RELEASE_DIR/gitops-active"\n')
        (scripts / 'rollout.sh').write_text('set -eu\necho "$2" >> "$HAPPYGALLERY_RELEASE_DIR/phases"\nif [ "$2" = complete ]; then rm "$HAPPYGALLERY_RELEASE_DIR/gitops-active"; fi\n')
        calls = []
        def command(*args):
            calls.append(args)
            if args[0] == 'remote':
                return 'https://github.com/ljkhyeong/happyGallery.git'
            if args[0] == 'show':
                return json.dumps(self.release)
            return SHA if 'rev-parse' in args else ''
        with patch.dict(os.environ, {'HOME': str(self.root)}), patch.object(control, 'git', command):
            control.handle('prepare', self.release)
            calls.clear()
            control.handle('prepare', self.release)
            self.assertFalse(any(args[0] == 'fetch' for args in calls))
            with self.assertRaises(ValueError):
                control.handle('prepare', {**self.release, 'source_sha': 'e' * 40})
            control.handle('failed', self.release)
            self.assertTrue((state / 'releases/gitops-active').is_file())
            control.handle('complete', self.release)
            self.assertFalse((state / 'releases/gitops-active').exists())
            self.assertEqual(['resume', 'failed', 'complete'], (state / 'releases/phases').read_text().splitlines())

    def test_Git의_희망상태가_다르면_준비를_시작하지_않는다(self):
        def command(*args):
            if args[0] == 'remote':
                return 'https://github.com/ljkhyeong/happyGallery.git'
            if args[0] == 'show':
                return json.dumps({**self.release, 'source_sha': 'e' * 40})
            if args[0] != 'fetch':
                self.fail('다른 release의 소스를 실행하면 안 됩니다.')
            return ''
        with patch.dict(os.environ, {'HOME': str(self.root)}), patch.object(control, 'git', command), patch.object(control, 'execute') as execute:
            with self.assertRaises(ValueError):
                control.handle('prepare', self.release)
            execute.assert_not_called()

    def test_구버전_배포스크립트도_호스트의_DB_롤백제한을_우회하지_못한다(self):
        checkout = self.root / '.local/state/happygallery/cd/gitops-source'
        checkout.mkdir(parents=True)
        def command(*args):
            if args[0] == 'remote':
                return 'https://github.com/ljkhyeong/happyGallery.git'
            if args[0] == 'show':
                return json.dumps(self.release)
            return SHA if 'rev-parse' in args else ''
        with patch.dict(os.environ, {'HOME': str(self.root)}), patch.object(control, 'git', command), \
             patch.object(control, 'barrier_check', side_effect=ValueError('선행 호환 버전 미포함')), \
             patch.object(control, 'execute') as execute:
            with self.assertRaisesRegex(ValueError, '선행 호환'):
                control.handle('prepare', self.release)
            execute.assert_not_called()

    def test_생성_manifest는_서버해시와_같고_PVC삭제를_방지한다(self):
        env = {'GITHUB_SHA': SHA, 'APP_REGISTRY_DIGEST': DIGEST, 'FRONTEND_REGISTRY_DIGEST': DIGEST, 'ACME_EMAIL': 'ops@example.org'}
        generated = release.generate(self.root, env)
        docs = documents(self.root / 'manifests.yaml')
        self.assertFalse(any(doc['kind'] == 'Secret' for doc in docs))
        for doc in docs:
            annotations = doc['metadata'].get('annotations', {})
            if doc['kind'] in ('Namespace', 'PersistentVolumeClaim', 'StorageClass', 'ClusterIssuer', 'StatefulSet'):
                self.assertEqual('Prune=false,Delete=false', annotations['argocd.argoproj.io/sync-options'])
            annotations.pop('argocd.argoproj.io/sync-options', None)
            annotations.pop('argocd.argoproj.io/sync-wave', None)
            if not annotations:
                doc['metadata'].pop('annotations', None)
        import yaml
        path = self.root / 'unannotated.yaml'
        path.write_text(yaml.safe_dump_all(docs[::-1], sort_keys=True, allow_unicode=True))
        self.assertEqual(generated['manifest_sha256'], release.manifest_digest(path))
        self.assertEqual(['PreSync', 'PostSync', 'SyncFail'], [doc['metadata']['annotations']['argocd.argoproj.io/hook'] for doc in documents(self.root / 'hooks.yaml')])

    def test_게시가_소스와_배포이력을_보존하고_오래된_main을_거절한다(self):
        remote, source = self.root / 'remote.git', self.root / 'source'
        git(self.root, 'init', '--bare', '-q', str(remote))
        git(self.root, 'init', '-q', '-b', 'main', str(source))
        git(source, 'config', 'user.name', '검사')
        git(source, 'config', 'user.email', 'test@example.org')
        git(source, 'remote', 'add', 'origin', str(remote))
        def commit(content):
            (source / 'source.txt').write_text(content)
            git(source, 'add', 'source.txt')
            git(source, 'commit', '-qm', content)
            git(source, 'push', '-q', 'origin', 'main')
            return git(source, 'rev-parse', 'HEAD')
        first = commit('first')
        output = self.root / 'release'
        output.mkdir()
        for name in ('manifests.yaml', 'hooks.yaml', 'release.json'):
            (output / name).write_text(name)
        command = publication.git
        with patch.object(publication, 'git', lambda *args, **kwargs: command('-C', str(source), *args, **kwargs)):
            publication.publish(output, first)
            previous = git(source, 'ls-remote', 'origin', 'refs/heads/gitops-production').split()[0]
            self.assertEqual(['production/hooks.yaml', 'production/manifests.yaml', 'production/release.json'], git(source, 'ls-tree', '-r', '--name-only', previous).splitlines())
            second = commit('second')
            with self.assertRaises(ValueError):
                publication.publish(output, first)
            publication.publish(output, second)
            current = git(source, 'ls-remote', 'origin', 'refs/heads/gitops-production').split()[0]
            git(source, 'merge-base', '--is-ancestor', previous, current)
            git(source, 'merge-base', '--is-ancestor', second, current)
            self.assertNotEqual(previous, current)
