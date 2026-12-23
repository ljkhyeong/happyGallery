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
import ci_compatibility as ci
import gitops_control as control
import gitops_release as release
import sync_host_tools as tools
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
        with patch.dict(os.environ, {'HOME': str(self.root)}), patch.object(control, 'git', command), \
             patch.object(control, 'update_tools') as update:
            control.handle('prepare', self.release)
            calls.clear()
            control.handle('prepare', self.release)
            self.assertFalse(any(args[0] == 'fetch' for args in calls))
            with self.assertRaises(ValueError):
                control.handle('prepare', {**self.release, 'source_sha': 'e' * 40})
            request = state / 'cd/recovery-request.json'
            self.assertFalse(request.exists())
            control.handle('failed', self.release)
            self.assertEqual(self.release, json.loads(request.read_text()))
            self.assertTrue((state / 'releases/gitops-active').is_file())
            update.assert_not_called()
            with patch.object(control, 'execute', side_effect=ValueError('검증 실패')):
                with self.assertRaisesRegex(ValueError, '검증 실패'):
                    control.handle('complete', self.release)
            update.assert_not_called()
            control.handle('complete', self.release)
            update.assert_called_once()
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
        app = next(doc for doc in docs if doc['kind'] == 'Deployment' and doc['metadata']['name'] == 'app')
        self.assertEqual(tools.digest(tools.collect(Path(__file__).resolve().parents[2])),
                         app['metadata']['annotations'].pop(tools.ANNOTATION))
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

class GitopsPublicationTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='hg-publication-', dir='/tmp')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.remote, self.source = self.root / 'remote.git', self.root / 'source'
        git(self.root, 'init', '--bare', '-q', str(self.remote))
        git(self.root, 'init', '-q', '-b', 'main', str(self.source))
        git(self.source, 'config', 'user.name', '검사')
        git(self.source, 'config', 'user.email', 'test@example.org')
        git(self.source, 'remote', 'add', 'origin', str(self.remote))
        self.output = self.root / 'release'
        self.output.mkdir()
        for name in ('manifests.yaml', 'hooks.yaml', 'release.json'):
            (self.output / name).write_text(name)
        self.original_git = publication.git
        patched = patch.object(publication, 'git', self.command)
        patched.start()
        self.addCleanup(patched.stop)

    def command(self, *args, **kwargs):
        return self.original_git('-C', str(self.source), *args, **kwargs)

    def commit(self, content):
        (self.source / 'source.txt').write_text(content)
        git(self.source, 'add', 'source.txt')
        git(self.source, 'commit', '-qm', content)
        git(self.source, 'push', '-q', 'origin', 'main')
        return git(self.source, 'rev-parse', 'HEAD')

    def desired(self):
        rows = git(self.source, 'ls-remote', 'origin', 'refs/heads/gitops-production').split()
        return rows[0] if rows else None

    def cli(self, sha, *args, ref='refs/heads/main'):
        return subprocess.run([sys.executable, str(Path(publication.__file__).resolve()), *args],
                              cwd=self.source, capture_output=True, text=True,
                              env={**os.environ, 'GITHUB_REF': ref, 'GITHUB_SHA': sha,
                                   'GITHUB_OUTPUT': str(self.root / 'output'),
                                   'GITHUB_STEP_SUMMARY': str(self.root / 'summary')})

    def test_최신_게시만_소스와_배포이력을_보존하고_오래된_main은_생략한다(self):
        first = self.commit('first')
        self.assertTrue(publication.publish(self.output, first))
        previous = self.desired()
        self.assertEqual(['production/hooks.yaml', 'production/manifests.yaml', 'production/release.json'],
                         git(self.source, 'ls-tree', '-r', '--name-only', previous).splitlines())
        second = self.commit('second')
        self.assertFalse(publication.publish(self.output, first))
        self.assertEqual(previous, self.desired())
        self.assertTrue(publication.publish(self.output, second))
        current = self.desired()
        git(self.source, 'merge-base', '--is-ancestor', previous, current)
        git(self.source, 'merge-base', '--is-ancestor', second, current)
        self.assertNotEqual(previous, current)

    def test_앱과_예약을_함께_게시한_뒤_한쪽만_바꾸면_다른_트리를_유지한다(self):
        source = self.source / 'deploy/k3s'
        for name in publication.SCHEDULE_FILES:
            file = source / name
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_text(name)
        git(self.source, 'add', 'deploy')
        first = self.commit('both')
        self.assertTrue(publication.publish(self.output, first, schedule=True))
        initial = self.desired()
        self.assertEqual(set(publication.SCHEDULE_FILES), set(publication.schedule_files(initial, 'schedule')))
        path = source / 'host-settings.yml'
        path.write_text('different')
        git(self.source, 'add', 'deploy')
        second = self.commit('schedule')
        with patch.object(ci, 'has_release', return_value=True):
            self.assertEqual((True, True), ci.publication_scope('push', second, ['deploy/k3s/host-settings.yml']))
            self.assertEqual((False, True), ci.publication_scope('push', second, ['app.java']))
            self.assertTrue(publication.publish(None, second, schedule=True))
            scheduled = self.desired()
            self.assertEqual((True, False), ci.publication_scope('push', second, ['README.md']))
            self.assertEqual((True, True), ci.publication_scope('push', first, []))
        self.assertEqual('different', git(self.source, 'show', scheduled + ':schedule/host-settings.yml'))
        self.assertEqual(git(self.source, 'rev-parse', initial + ':production'),
                         git(self.source, 'rev-parse', scheduled + ':production'))
        (self.output / 'release.json').write_text('next')
        third = self.commit('app')
        self.assertTrue(publication.publish(self.output, third))
        self.assertEqual(git(self.source, 'rev-parse', scheduled + ':schedule'),
                         git(self.source, 'rev-parse', self.desired() + ':schedule'))

    def test_게시_직전_다른_실행이_갱신한_GitOps를_덮어쓰지_않는다(self):
        first = self.commit('first')
        publication.publish(self.output, first)
        previous = self.desired()
        second = self.commit('second')
        concurrent = git(self.source, 'commit-tree', previous + '^{tree}', '-p', previous, '-m', 'concurrent')

        def race(*args, **kwargs):
            if args[0] == 'push':
                git(self.source, 'push', 'origin', concurrent + ':refs/heads/gitops-production')
            return self.command(*args, **kwargs)

        with patch.object(publication, 'git', race), self.assertRaises(RuntimeError):
            publication.publish(self.output, second)
        self.assertEqual(concurrent, self.desired())

    def test_commit_생성_중_main이_바뀌면_push하지_않는다(self):
        first = self.commit('first')
        publication.publish(self.output, first)
        previous = self.desired()
        second = self.commit('second')

        def changed(*args, **kwargs):
            result = self.command(*args, **kwargs)
            if args[0] == 'commit-tree':
                self.commit('third')
            return result

        with patch.object(publication, 'git', changed):
            self.assertFalse(publication.publish(self.output, second))
        self.assertEqual(previous, self.desired())

    def test_비어있거나_잘못된_main_응답은_생략으로_처리하지_않는다(self):
        for response in ('', 'broken refs/heads/main', SHA + ' refs/heads/other'):
            with self.subTest(response=response), patch.object(publication, 'git', return_value=response):
                with self.assertRaisesRegex(ValueError, '원격 main'):
                    publication.current_source(SHA)

    def test_원격_조회와_push_실패는_실패로_전달한다(self):
        sha = self.commit('first')
        with patch.object(publication, 'git', side_effect=RuntimeError('원격 인증 실패')):
            with self.assertRaisesRegex(RuntimeError, '인증 실패'):
                publication.publish(self.output, sha)

        def rejected(*args, **kwargs):
            if args[0] == 'push':
                raise RuntimeError('게시 권한 없음')
            return self.command(*args, **kwargs)

        with patch.object(publication, 'git', rejected):
            with self.assertRaisesRegex(RuntimeError, '게시 권한'):
                publication.publish(self.output, sha)
        self.assertIsNone(self.desired())

    def test_CLI는_대체된_실행을_정상_생략하고_Actions_출력에_남긴다(self):
        first = self.commit('first')
        self.commit('second')
        for args, name in [(('--check-source',), 'current'), ((str(self.output),), 'promoted')]:
            with self.subTest(mode=name):
                result = self.cli(first, *args)
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertIn(name + '=false', (self.root / 'output').read_text())
                self.assertIn('게시 생략', (self.root / 'summary').read_text())
                self.assertIsNone(self.desired())

    def test_CLI의_게시완료_출력은_실제_GitOps_갱신과_일치한다(self):
        sha = self.commit('first')
        result = self.cli(sha, str(self.output))
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual('promoted=true\n', (self.root / 'output').read_text())
        self.assertIn('GitOps 게시 완료', (self.root / 'summary').read_text())
        self.assertIsNotNone(self.desired())

    def test_CLI의_조회실패와_main_외_실행은_성공으로_보고하지_않는다(self):
        sha = self.commit('first')
        result = self.cli(sha, '--check-source', ref='refs/pull/1/merge')
        self.assertNotEqual(0, result.returncode)
        git(self.source, 'remote', 'set-url', 'origin', str(self.root / 'missing.git'))
        result = self.cli(sha, '--check-source')
        self.assertNotEqual(0, result.returncode)
        self.assertFalse((self.root / 'output').exists())
