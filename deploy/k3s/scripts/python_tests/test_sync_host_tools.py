"""배포 완료 시 운영 도구 선택, 잠금 및 이전 버전 복구를 검사한다."""
import fcntl
import io
import json
import os
from pathlib import Path
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gitops_control as control
import sync_host_tools as tools
from ops_common import run


class HostToolsTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.apply = self.enterContext(patch.object(tools, 'apply_schedule'))
        self.files = tools.collect(Path(__file__).resolve().parents[2])
        self.current = self.root / 'current'
        self.releases = self.root / 'releases'

    def test_자동_예약은_유효한_간격과_한국_시각만_허용한다(self):
        valid = 'binlog_interval_minutes: 10\ndaily_backup_time: "04:15"'
        self.assertEqual(tools.schedule(valid)['binlog_interval_minutes'], 10)
        for value in ('2', '7', 'true', '10.0', '"{{ lookup }}"'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                tools.schedule(valid.replace('10', value))
        for value in ('24:00', '03:60', '12:10 UTC', '03:00\\nExecStart=other'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                tools.schedule(valid.replace('04:15', value))
        for key in ('packages', 'binlog_interval_minutes', 'command'):
            with self.assertRaises(ValueError):
                tools.schedule(valid + '\n' + key + ': 5')

    def test_예약_실패_시_두_링크를_보존하고_재시도한다(self):
        first = self.publish('A')
        second = self.publish('B')
        self.apply.assert_called_once()
        changed = dict(self.files, **{tools.SETTINGS: self.files[tools.SETTINGS] + '\n# revise'})
        with patch.object(tools, 'live_digest', return_value=tools.digest(changed)):
            self.apply.side_effect = RuntimeError('failed')
            with self.assertRaises(RuntimeError):
                tools.install(self.root, 'app', changed)
            self.assertEqual(second, self.current.resolve())
            self.assertEqual(first, (self.root / 'previous').resolve())
            self.apply.side_effect = None
            tools.install(self.root, 'app', changed)
            self.assertEqual(second, (self.root / 'previous').resolve())
            self.assertEqual(tools.digest(changed), self.current.resolve().name)

    def publish(self, tag):
        files = dict(self.files)
        files['scripts/cache-verified-backup.sh'] += '\n# ' + tag
        with patch.object(tools, 'live_digest', return_value=tools.digest(files)):
            tools.install(self.root, 'app', files)
        return self.current.resolve(strict=True)

    def test_프론트와_배포_전용_수정은_설치를_생략하고_백업_의존성은_설치한다(self):
        checkout = self.root / 'checkout'
        directory = checkout / 'deploy/k3s'
        shutil.copytree(Path(__file__).resolve().parents[2], directory)
        with patch.object(tools, 'live_digest', return_value=tools.digest(self.files)):
            tools.install(self.root, 'app', self.files)
        (checkout / 'frontend').mkdir()
        (checkout / 'frontend/index.html').write_text('new')
        (directory / 'scripts/rollout.sh').write_text('new')
        with patch.object(control, 'TOOLS', Path(tools.__file__)), patch.object(tools, 'ROOT', self.root), \
             patch.object(control, 'run') as sudo:
            sudo.return_value.returncode = 0
            sudo.return_value.stderr = ''
            release = {'source_sha': 'a' * 40, 'app_digest': 'sha256:' + 'b' * 64}
            control.update_tools(checkout, release, io.StringIO())
            sudo.assert_not_called()
            (directory / 'scripts/cache-verified-backup.sh').write_text('echo changed')
            control.update_tools(checkout, release, io.StringIO())
            sudo.assert_called_once()

    def test_이전_버전과_사용중인_버전은_보존하고_잠금_해제_후_정리한다(self):
        first = self.publish('A')
        fd = os.open(first, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
            second = self.publish('B')
            third = self.publish('C')
            self.assertEqual({first, second, third}, set(self.releases.iterdir()))
            self.assertEqual(second, (self.root / 'previous').resolve())
        finally:
            os.close(fd)
        self.assertEqual(second, self.publish('B'))
        self.assertEqual({second, third}, set(self.releases.iterdir()))
        self.assertEqual(third, (self.root / 'previous').resolve())

    def test_적용된_이미지와_CI_해시가_모두_같아야_전환한다(self):
        app = {'metadata': {'annotations': {tools.ANNOTATION: tools.digest(self.files)}},
               'spec': {'template': {'spec': {'containers': [{'image': 'app:v1'}]}}}}
        with patch.object(tools.subprocess, 'check_output', return_value=json.dumps(app)):
            with self.assertRaisesRegex(ValueError, '이미지'):
                tools.install(self.root, 'app:v2', self.files)
            self.assertFalse(self.current.exists())
            tools.install(self.root, 'app:v1', self.files)
        self.assertEqual(self.files, tools.collect(self.current / 'deploy/k3s'))

    def test_변조_누락_또는_배포_변경_시_현재_버전을_유지한다(self):
        old = self.publish('A')
        with patch.object(tools, 'live_digest', return_value='0' * 64):
            with self.assertRaises(ValueError):
                tools.install(self.root, 'app', self.files)
        with patch.object(tools, 'live_digest', side_effect=[tools.digest(self.files), '0' * 64]):
            with self.assertRaises(ValueError):
                tools.install(self.root, 'app', self.files)
        self.files.pop('scripts/common.sh')
        with self.assertRaises(ValueError):
            tools.install(self.root, 'app', self.files)
        self.assertEqual(old, self.current.resolve())


class BackupServiceTest(unittest.TestCase):
    def test_백업_중_전환해도_기존_버전으로_정리하고_실패하면_정리를_생략한다(self):
        unit = Path(__file__).resolve().parents[2] / 'systemd/happygallery-backup.service.example'
        command = next(line.split('=', 1)[1] for line in unit.read_text().splitlines()
                       if line.startswith('ExecStart='))
        args = shlex.split(command)
        if not Path(args[0]).exists():
            args[0] = 'flock'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            current = root / 'current'
            for version in ('old', 'new'):
                scripts = root / version / 'deploy/k3s/scripts'
                scripts.mkdir(parents=True)
                (scripts / 'prune-backups.sh').write_text('echo ' + version)
            current.symlink_to(root / 'old')
            (current / 'deploy/k3s/scripts/backup-mysql.sh').write_text('ln -sfn new ../current')
            result = run(*args, cwd=current)
            self.assertEqual(current.resolve(), (root / 'new').resolve())
            self.assertEqual(result.stdout.strip(), 'old')
            (current / 'deploy/k3s/scripts/backup-mysql.sh').write_text('exit 1')
            result = run(*args, cwd=current, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
