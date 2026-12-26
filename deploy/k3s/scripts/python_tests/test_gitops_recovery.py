"""실패한 배포를 임시 Git 원격에서 복구하고 배치 잠금 경계를 확인한다."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gitops_recovery as recovery
from ops_common import git


class RecoveryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.repo = self.root / 'repo'
        self.remote = self.root / 'remote'
        self.cd = self.root / 'cd'
        self.cd.mkdir()
        self.active = self.root / 'releases/new'
        self.active.mkdir(parents=True)
        self.current = self.root / 'releases/old'
        self.current.mkdir()
        (self.active.parent / 'current').symlink_to(self.current)
        (self.active / 'previous-release').write_text(str(self.current))
        git(self.root, 'init', '--bare', str(self.remote))
        git(self.root, 'init', '-b', 'main', str(self.repo))
        for key, value in [('user.name', 'test'), ('user.email', 'test@example.invalid'),
                           ('remote.origin.url', str(self.remote))]:
            git(self.repo, 'config', key, value)
        repo = patch.object(recovery, 'REPO', self.repo)
        repo.start()
        self.addCleanup(repo.stop)
        self.old, self.previous = self.release(self.current, 'a')
        self.new, self.failed = self.release(self.active, 'b')
        (self.cd / 'gitops-request.json').write_text(json.dumps(self.new))
        (self.active.parent / 'gitops-active').write_text(str(self.active))
        (self.active / 'gitops-state.sh').touch()
        (self.active / 'batch-owner').write_text('test-42')
        self.app = {'spec': {'source': {'targetRevision': recovery.BRANCH}, 'syncPolicy': {'automated': {}}},
                    'status': {'history': [{'revision': self.previous}], 'sync': {'revision': self.failed},
                               'operationState': {'phase': 'Failed', 'finishedAt': 'now',
                                                  'syncResult': {'revision': self.failed}}}}

    def release(self, folder, digit):
        git(self.repo, 'commit', '--allow-empty', '-m', digit)
        sha = git(self.repo, 'rev-parse', 'HEAD')
        digest = 'sha256:' + digit * 64
        manifest = folder / 'manifests.yaml'
        images = [f'ghcr.io/ljkhyeong/happygallery-{component}:{sha}@{digest}' for component in ('app', 'frontend')]
        manifest.write_text(f'apiVersion: v1\nkind: Test\nmetadata: {{name: app}}\nimages: {images}\n')
        release = dict(source_sha=sha, app_digest=digest, frontend_digest=digest, acme_email='test@example.org',
                       manifest_sha256=recovery.manifest_digest(manifest))
        directory = self.repo / 'production'
        directory.mkdir(exist_ok=True)
        (directory / 'release.json').write_text(json.dumps(release))
        git(self.repo, 'add', 'production')
        git(self.repo, 'commit', '-m', 'publish')
        git(self.repo, 'push', 'origin', 'HEAD:' + recovery.REF)
        return release, git(self.repo, 'rev-parse', 'HEAD')

    def test_실패_확정_전이나_자동동기화_중지시_복구하지_않는다(self):
        self.assertEqual((self.failed, self.previous), recovery.failed_pair(self.app))
        self.app['operation'] = {'sync': {}}
        self.assertIsNone(recovery.failed_pair(self.app))
        del self.app['operation']
        self.app['spec']['syncPolicy']['automated']['enabled'] = False
        self.assertIsNone(recovery.failed_pair(self.app))

    def test_배포_기록이_변경되면_복구를_차단한다(self):
        (self.current / 'manifests.yaml').write_text('---\n')
        with self.assertRaisesRegex(ValueError, '보관한'):
            recovery.candidate(self.root, self.failed, self.previous)

    def test_백업_재사용은_확인된_일반_배포에만_허용한다(self):
        from schema_guard import require_unchanged_schema
        before, after = self.old['source_sha'], self.new['source_sha']
        require_unchanged_schema(self.repo, before, after)
        for unknown in ('', 'f' * 40, 'HEAD'):
            with self.assertRaises((ValueError, RuntimeError)):
                require_unchanged_schema(self.repo, unknown, after)
        for name in ('bootstrap/src/main/java/com/personal/happygallery/bootstrap/migration/V3.java',
                     'deploy/k3s/schema-reset.json', 'deploy/k3s/migration-reviews/V3.json',
                     'deploy/k3s/contract-retirement.json'):
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            git(self.repo, 'add', name)
            git(self.repo, 'commit', '-m', 'transition')
            target = git(self.repo, 'rev-parse', 'HEAD')
            with self.assertRaisesRegex(ValueError, '신규 백업'):
                require_unchanged_schema(self.repo, after, target)
            after = target

    def test_실제_마이그레이션_변경은_자동복구하지_않는다(self):
        directory = self.repo / 'bootstrap/src/main/resources/db/migration'
        directory.mkdir(parents=True)
        (directory / 'V2__change.sql').write_text('ALTER TABLE orders ADD col INT;')
        git(self.repo, 'add', '.')
        new, failed = self.release(self.active, 'c')
        (self.cd / 'gitops-request.json').write_text(json.dumps(new))
        with self.assertRaisesRegex(ValueError, 'DB'):
            recovery.candidate(self.root, failed, self.previous)

    def test_이전_트리를_새_커밋으로_복구하고_중복_게시하지_않는다(self):
        notify = Mock()
        with patch.object(recovery, 'ORIGIN', str(self.remote)):
            recovery.monitor(self.root, self.app, notify)
            commit = recovery.desired()
            self.assertEqual(self.failed, git(self.repo, 'rev-parse', commit + '^'))
            self.assertEqual(self.old, recovery.release_at(commit))
            recovery.monitor(self.root, self.app, notify)
            self.assertEqual(commit, recovery.desired())
            self.assertEqual(notify.call_args_list[0], notify.call_args_list[1])
            with self.assertRaisesRegex(ValueError, '새 배포'):
                recovery.publish(self.root, self.failed, self.previous)

    def test_예약만_추가_게시되어도_앱_복구가_최신_예약을_보존한다(self):
        schedule = self.repo / 'schedule'
        schedule.mkdir()
        (schedule / 'host-settings.yml').write_text('daily_backup_time: "04:30"')
        git(self.repo, 'add', 'schedule')
        git(self.repo, 'commit', '-qm', 'schedule')
        latest = git(self.repo, 'rev-parse', 'HEAD')
        git(self.repo, 'push', 'origin', 'HEAD:' + recovery.REF)
        self.app['status']['sync']['revision'] = latest
        self.assertEqual((self.failed, self.previous), recovery.failed_pair(self.app))
        with patch.object(recovery, 'ORIGIN', str(self.remote)):
            commit = recovery.publish(self.root, self.failed, self.previous)
        self.assertEqual(latest, git(self.repo, 'rev-parse', commit + '^'))
        self.assertEqual(self.old, recovery.release_at(commit))
        self.assertEqual(git(self.repo, 'rev-parse', latest + ':schedule'),
                         git(self.repo, 'rev-parse', commit + ':schedule'))
        self.assertFalse(recovery.same_app(self.failed, commit))

    def test_실패_요청부터_이전_트리_재배포와_배치_재개_완료까지(self):
        import gitops_control
        home = self.root / 'home'
        (home / '.local/state').mkdir(parents=True)
        (home / '.local/state/happygallery').symlink_to(self.root)
        checkout = self.cd / 'gitops-source'
        git(self.repo, 'worktree', 'add', '--detach', str(checkout), self.new['source_sha'])
        request = self.cd / 'recovery-request.json'
        request.write_text(json.dumps(self.new))
        notifications, unlocked = [], []
        release_env = self.root / 'release.env'
        release_env.touch(mode=0o600)
        original_run = recovery.run

        def local_run(*args, **kwargs):
            if args[0] == 'sh':
                self.assertTrue(args[1].endswith('/verify.sh'))
                return
            self.assertEqual('/etc/happygallery/release.env', args[2])
            return original_run(sys.executable, Path(recovery.__file__).with_name('update_release_images.py'),
                                release_env, *args[3:], **kwargs)

        def cluster(*args):
            if 'application' in args:
                return json.dumps(self.app)
            if 'rollout' in args:
                return ''
            if 'pods' in args:
                name = args[args.index('-l') + 1].split('=')[1]
                component = 'frontend' if name.startswith('frontend') else 'app'
                image = (f"ghcr.io/ljkhyeong/happygallery-{component}:{self.old['source_sha']}"
                         f"@{self.old[component + '_digest']}")
                return json.dumps({'items': [{'metadata': {}, 'spec': {'containers': [{'image': image}]},
                                  'status': {'conditions': [{'type': 'Ready', 'status': 'True'}]}}]})
            if 'exec' in args:
                unlocked.append(args[-1])
                return ''
            self.assertIn('--raw', args)
            resumed = recovery.read(self.cd / 'recovery.json')['resumed']
            rows = [{'metric': {'exported_job': job}, 'value': [0, str(resumed + 1)]} for job in recovery.JOBS]
            return json.dumps({'data': {'result': rows}})

        def sync(_):
            commit = recovery.desired()
            self.assertEqual(self.old, recovery.release_at(commit))
            for phase in ('prepare', 'complete'):
                gitops_control.handle(phase, self.old)
            self.app['status'].update(sync=dict(status='Synced', revision=commit), health=dict(status='Healthy'),
                                       operationState=dict(phase='Succeeded', finishedAt='now',
                                                           syncResult=dict(revision=commit)))

        with patch.dict(os.environ, HOME=str(home)), patch.object(recovery, 'ORIGIN', str(self.remote)), \
             patch.object(recovery, 'run', side_effect=local_run), patch.object(recovery, 'kube', side_effect=cluster), \
             patch('time.sleep', side_effect=sync) as sleep:
            recovery.process_request(self.root, lambda _, title, message: notifications.append(title))
            sleep.assert_called_once()
        self.assertEqual(['배포 실패 · 자동 복구 시작', '자동 복구 완료'], notifications)
        self.assertEqual(['test-42'], unlocked)
        self.assertFalse(request.exists())
        self.assertEqual(self.old['source_sha'], git(checkout, 'rev-parse', 'HEAD'))
        self.assertIn('IMAGE_TAG=' + self.old['source_sha'], release_env.read_text())

    def test_혼합_Pod는_배치_잠금_해제_전에_거부한다(self):
        with patch.object(recovery, 'kube', side_effect=['', '{"items":[{},{}]}']):
            with self.assertRaisesRegex(ValueError, '혼재'):
                recovery.healthy_pods(self.old)

    def test_재개_이후_세_배치가_모두_성공해야_한다(self):
        rows = [{'metric': {'exported_job': job}, 'value': [99, '98']} for job in recovery.JOBS]
        with patch.object(recovery, 'kube', return_value=json.dumps({'data': {'result': rows}})):
            self.assertFalse(recovery.batches_ok(98))
            self.assertTrue(recovery.batches_ok(97))

    def test_공개_검사_실패시_잠금을_유지하고_배치_성공_후에만_완료한다(self):
        data = recovery.candidate(self.root, self.failed, self.previous)
        data['commit'] = 'd' * 40
        marker = self.cd / 'recovery.json'
        marker.write_text(json.dumps(data))
        current = self.active.parent / 'current'
        current.unlink()
        current.symlink_to(self.active)
        with patch.object(recovery, 'desired', return_value=data['commit']), \
             patch.object(recovery, 'healthy_pods'), patch.object(recovery, 'kube') as kube, \
             patch.object(recovery, 'run') as run, patch.object(recovery, 'git'), \
             patch.object(recovery, 'batches_ok', return_value=False) as batches, patch('time.sleep'):
            run.side_effect = RuntimeError('공개 경로 실패')
            with self.assertRaises(RuntimeError):
                recovery.recover_phase(self.root, 'complete', self.old)
            kube.assert_not_called()
            run.side_effect = None
            with self.assertRaisesRegex(ValueError, '배치 성공 미확인'):
                recovery.recover_phase(self.root, 'complete', self.old)
            self.assertTrue(marker.exists())
            batches.return_value = True
            recovery.recover_phase(self.root, 'complete', self.old)
            self.assertEqual(1, kube.call_count)
            self.assertFalse(marker.exists())
            self.assertEqual(self.current.resolve(), current.resolve())
            self.assertFalse((self.active.parent / 'gitops-active').exists())
            self.assertEqual(self.old, recovery.read(self.cd / 'gitops-request.json'))

    def test_복구_커밋의_전체_동기화와_상태확인_후에만_완료를_알린다(self):
        notify = Mock()
        (self.cd / 'recovered.json').write_text(json.dumps({'commit': self.failed}))
        status = self.app['status']
        status['operationState']['phase'] = 'Succeeded'
        status['sync']['status'] = 'Synced'
        status['health'] = {'status': 'Progressing'}
        recovery.monitor(self.root, self.app, notify)
        notify.assert_not_called()
        status['health']['status'] = 'Healthy'
        recovery.monitor(self.root, self.app, notify)
        self.assertEqual('자동 복구 완료', notify.call_args.args[1])

    def test_평상시에는_조회하지_않고_재시도_성공시_롤백하지_않는다(self):
        request = self.cd / 'recovery-request.json'
        running = dict(self.app, operation={'sync': {}})
        self.app['status']['operationState']['phase'] = 'Succeeded'
        with patch.object(recovery, 'kube', side_effect=[json.dumps(running), json.dumps(self.app)]) as kube, \
             patch.object(recovery, 'publish') as publish, patch('time.sleep'):
            recovery.process_request(self.root, Mock())
            kube.assert_not_called()
            request.write_text(json.dumps(self.new))
            recovery.process_request(self.root, Mock())
            self.assertEqual(2, kube.call_count)
            self.assertFalse(request.exists())
            publish.assert_not_called()

    def test_재시도_종료_후에만_해당_배포_복구를_요청한다(self):
        request = self.cd / 'recovery-request.json'
        running = dict(self.app, operation={'sync': {}})
        request.write_text(json.dumps(self.new))
        with patch.object(recovery, 'kube', side_effect=[json.dumps(running), json.dumps(self.app)]), \
             patch.object(recovery, 'publish', return_value='d' * 40) as publish, patch('time.sleep'):
            recovery.process_request(self.root, Mock())
            publish.assert_called_once_with(self.root, self.failed, self.previous)
            self.assertFalse(request.exists())


class CentralRecoveryTest(unittest.TestCase):
    def test_중앙_복구는_실패한_앱만_정상_커밋에_고정한다(self):
        failed, previous = 'b' * 40, 'a' * 40
        app = {'metadata': {'resourceVersion': '42'},
               'spec': {'source': {'targetRevision': 'main', 'repoURL': recovery.URL,
                                   'path': 'apps/happygallery/production'}, 'syncPolicy': {'automated': {}}},
               'status': {'history': [{'revision': previous}], 'sync': {'revision': failed},
                          'operationState': {'phase': 'Failed', 'finishedAt': 'now',
                                             'syncResult': {'revision': failed}}}}
        with tempfile.TemporaryDirectory() as root, patch.object(recovery, 'CENTRAL', True), \
                patch.object(recovery, 'fetch_central', return_value=failed), \
                patch.object(recovery, 'current_app', return_value=app), \
                patch.object(recovery, 'candidate', return_value={}), patch.object(recovery, 'git', return_value=''), \
                patch.object(recovery, 'kube') as kube:
            state = Path(root)
            (state / 'cd').mkdir()
            self.assertEqual(previous, recovery.publish(state, failed, previous))
            args = kube.call_args.args
            self.assertEqual(('patch', 'application', 'happygallery'), args[2:5])
            changes = json.loads(args[-1])
            self.assertEqual('42', changes[0]['value'])
            self.assertEqual([{'op': 'replace', 'path': '/spec/source/targetRevision', 'value': previous}],
                             [change for change in changes if change['op'] != 'test'])
            app['operation'] = {'sync': {}}
            with self.assertRaises(ValueError):
                recovery.publish(state, failed, previous)
            kube.assert_called_once()

    def test_중앙_예약만_변경되면_같은_앱으로_판단한다(self):
        with tempfile.TemporaryDirectory() as root, patch.object(recovery, 'CENTRAL', True), \
                patch.object(recovery, 'CACHE', root):
            git(root, 'init', '-b', 'main')
            git(root, 'config', 'user.name', 'test')
            git(root, 'config', 'user.email', 'test@example.invalid')
            commits = []
            for path in ['production', 'schedule', 'production']:
                file = Path(root) / recovery.PREFIX / path / 'test'
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(str(len(commits)))
                git(root, 'add', '.')
                git(root, 'commit', '-m', path)
                commits.append(git(root, 'rev-parse', 'HEAD'))
            self.assertTrue(recovery.same_app(commits[0], commits[1]))
            self.assertFalse(recovery.same_app(commits[0], commits[2]))
            self.assertFalse(recovery.same_app(commits[1], commits[0]))
