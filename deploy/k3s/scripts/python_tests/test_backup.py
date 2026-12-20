"""원격 복구 묶음의 게시 순서·무결성·캐시·보존 정책을 파일 기반 rclone 대역으로 검사한다."""
from datetime import datetime, timedelta, timezone
import hashlib
import os
from pathlib import Path
import pwd
import shutil
import sys
import unittest
from test_shell import ShellTest, DIGEST, TAG


class BackupTest(ShellTest):
    def setUp(self):
        super().setUp()
        self.local = self.root / 'local'
        self.remote = self.root / 'remote/bucket/happygallery'
        self.local.mkdir()
        self.remote.mkdir(parents=True)
        self.log = self.root / 'calls'
        config = self.root / 'rclone.conf'
        self.private(config, '[teststore]\ntype = alias\n')
        fake = self.executable('rclone', '''import os, shutil, sys
from pathlib import Path
a = sys.argv[1:]
i = next(i for i, value in enumerate(a) if value in ('copy', 'copyto', 'check', 'lsf', 'delete'))
command, args = a[i], a[i+1:]
with open(os.environ['TEST_LOG'], 'a') as log: log.write(command + '\\n')
if os.environ.get('TEST_FAIL') == command: sys.exit('전송 오류 대역')
def mapped(value):
    return Path(os.environ['TEST_REMOTE']) / value.removeprefix('teststore:') if value.startswith('teststore:') else Path(value)
names = Path(args[args.index('--files-from-raw') + 1]).read_text().splitlines() if '--files-from-raw' in args else []
def copied(source, target):
    if not source.is_file(): sys.exit('파일 누락')
    if '--immutable' in args and target.exists() and source.read_bytes() != target.read_bytes(): sys.exit('immutable conflict')
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
if command == 'copyto': copied(mapped(args[0]), mapped(args[1]))
elif command in ('copy', 'check'):
    for name in names:
        source, target = mapped(args[0])/name, mapped(args[1])/name
        if command == 'copy': copied(source, target)
        elif not source.is_file() or not target.is_file() or source.read_bytes() != target.read_bytes(): sys.exit('checksum mismatch')
elif command == 'lsf': print('\\n'.join(p.name for p in mapped(args[0]).iterdir() if p.is_file()))
elif command == 'delete':
    for name in names: (mapped(args[0])/name).unlink(missing_ok=True)
''')
        flock = self.root / 'flock'
        flock.write_text('#!/bin/sh\nexit 0\n')
        flock.chmod(0o700)
        self.env.update(RCLONE_BIN=str(fake), RCLONE_CONFIG=str(config), RCLONE_BACKUP_REMOTE='teststore:bucket/happygallery',
                        BACKUP_DIR=str(self.local), BACKUP_RETENTION_DAYS='30', TEST_LOG=str(self.log), TEST_REMOTE=str(self.root / 'remote'))
        self.name = self.bundle(datetime.now(timezone.utc))

    def private(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        path.chmod(0o600)

    def checked(self, path, content):
        self.private(path, content)
        self.private(Path(str(path) + '.sha256'), hashlib.sha256(content.encode()).hexdigest() + '  ' + path.name + '\n')

    def bundle(self, date):
        stamp = date.strftime('%Y%m%dT%H%M%SZ')
        prefix = 'happygallery-' + stamp
        self.checked(self.local / (prefix + '.sql.gz.age'), 'encrypted DB fixture')
        self.checked(self.local / (prefix + '.media.tar.gz.age'), 'encrypted media fixture')
        release = self.local / 'releases' / TAG
        for name, content in [('metadata.env', f'IMAGE_TAG={TAG}\nAPP_IMAGE_DIGEST={DIGEST}\nFRONTEND_IMAGE_DIGEST={DIGEST}\n'),
                              ('manifests.yaml', 'kind: Deployment\n'), ('runtime-images.env', 'MYSQL_IMAGE=mysql:8.4\n'), ('images.tar', 'image fixture')]:
            self.checked(release / name, content)
        name = prefix + '.recovery.env'
        self.checked(self.local / name, f'BACKUP_CREATED_AT={stamp}\nDATABASE_BACKUP={prefix}.sql.gz.age\nMEDIA_BACKUP={prefix}.media.tar.gz.age\nRELEASE_DIR=releases/{TAG}\nIMAGE_TAG={TAG}\nAPP_IMAGE_DIGEST={DIGEST}\nFRONTEND_IMAGE_DIGEST={DIGEST}\n')
        return name

    def upload(self, name=None):
        result = self.run_script('rclone-backup.sh', 'upload', self.local / (name or self.name))
        self.assertEqual(0, result.returncode, result.stderr)

    def prepare(self, *options):
        config = self.root / 'cd-backup.env'
        self.private(config, ''.join(f'{key}={self.env[key]}\n' for key in ('RCLONE_BIN', 'RCLONE_CONFIG', 'RCLONE_BACKUP_REMOTE')))
        return self.run_script('prepare-cd-backup.sh', config, self.root / 'cache', *options)

    def test_복구본을_검증한_뒤_완료표식을_게시하고_전체를_복원한다(self):
        self.upload()
        self.assertEqual(['copy', 'check', 'copyto', 'check'], self.log.read_text().splitlines())
        destination = self.root / 'restored'
        result = self.run_script('rclone-backup.sh', 'download', self.name, destination)
        self.assertEqual(0, result.returncode, result.stderr)
        files = [p for p in self.local.rglob('*') if p.is_file()]
        self.assertEqual(14, len(files))
        for path in files:
            restored = destination / path.relative_to(self.local)
            self.assertEqual(path.read_bytes(), restored.read_bytes())
            self.assertEqual(0, restored.stat().st_mode & 0o077)

    def test_검증실패는_완료표식과_검증캐시를_게시하지_않는다(self):
        self.env.update(TEST_FAIL='check', RCLONE_VERIFIED_CACHE_DIR=str(self.root / 'cache'), RCLONE_VERIFIED_CACHE_USER=pwd.getpwuid(os.getuid()).pw_name)
        result = self.run_script('rclone-backup.sh', 'upload', self.local / self.name)
        self.assertNotEqual(0, result.returncode)
        self.assertFalse((self.remote / self.name).exists())
        self.assertFalse((self.root / 'cache').exists())
        del self.env['TEST_FAIL']
        self.upload()
        self.assertTrue((self.remote / self.name).is_file())

    def test_손상된_로컬백업은_전송하지_않고_원격충돌은_덮어쓰지_않는다(self):
        payload = self.name.replace('.recovery.env', '.sql.gz.age')
        (self.local / payload).write_text('corrupt')
        result = self.run_script('rclone-backup.sh', 'upload', self.local / self.name)
        self.assertNotEqual(0, result.returncode)
        self.assertFalse(self.log.exists())
        self.checked(self.local / payload, 'fixed')
        self.private(self.remote / payload, 'different existing backup')
        result = self.run_script('rclone-backup.sh', 'upload', self.local / self.name)
        self.assertNotEqual(0, result.returncode)
        self.assertEqual('different existing backup', (self.remote / payload).read_text())

    def test_배포는_현재_버전과_DB와_키가_일치하는_최근_묶음만_재사용한다(self):
        meta = self.local / self.name
        fields = 'FIELD_ENCRYPTION_KEY_ID=v1\nKEY_ROTATION_PHASE=none\nFLYWAY_SCHEMA_VERSION=42\n'
        for key in ('ENCRYPT_KEY', 'HMAC_KEY', 'PREVIOUS_ENCRYPT_KEYS', 'PREVIOUS_HMAC_KEYS',
                    'GUEST_TOKEN_HMAC_SECRET', 'GUEST_TOKEN_PREVIOUS_HMAC_SECRET'):
            fields += key + '_SHA256=' + hashlib.sha256(b'fixture').hexdigest() + '\n'
        self.checked(meta, meta.read_text() + fields)
        self.upload()
        current = self.local / 'releases' / TAG
        self.env['KUBECTL_BIN'] = str(self.executable('kubectl', """import os, sys
arg = sys.argv[-1]
if 'SELECT version' in arg: print(os.environ.get('SCHEMA', '42'))
elif 'FIELD_ENCRYPTION_KEY_ID' in arg: print('djE=')
elif 'key-rotation-phase' in arg: print('none')
elif 'GUEST_TOKEN_PREVIOUS_HMAC_SECRET' in arg and os.getenv('ROTATED'): print('bmV3')
else: print('Zml4dHVyZQ==')
"""))
        result = self.prepare(current, 'recent')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertNotEqual(0, self.prepare(current, '9999999999').returncode)
        self.env['SCHEMA'] = '43'
        self.assertIn('스키마', self.prepare(current, 'recent').stderr)
        self.env.update(SCHEMA='42', ROTATED='yes')
        self.assertIn('GUEST_TOKEN_PREVIOUS_HMAC_SECRET', self.prepare(current, 'recent').stderr)
        self.private(current / 'metadata.env', 'IMAGE_TAG=' + 'e' * 40 + '\n')
        self.assertIn('IMAGE_TAG', self.prepare(current, 'recent').stderr)

    def test_30분_초과_백업은_다운로드_전에_재사용을_거절한다(self):
        self.upload(self.bundle(datetime.now(timezone.utc) - timedelta(minutes=31)))
        self.log.write_text('')
        result = self.prepare(self.local, 'recent')
        self.assertNotEqual(0, result.returncode)
        self.assertNotIn('copy', self.log.read_text())

    def test_CD는_최근_복구본을_받고_캐시도_매번_검증한다(self):
        self.upload()
        for _ in range(2):
            result = self.prepare()
            self.assertEqual(0, result.returncode, result.stderr)
        path = Path(result.stdout.strip())
        self.assertTrue(path.is_file())
        path.with_name(self.name.replace('.recovery.env', '.media.tar.gz.age')).write_text('corrupt')
        self.assertNotEqual(0, self.prepare().returncode)

    def test_검증캐시는_다운로드를_생략하고_다른_remote를_거절한다(self):
        self.env.update(RCLONE_VERIFIED_CACHE_DIR=str(self.root / 'cache'), RCLONE_VERIFIED_CACHE_USER=pwd.getpwuid(os.getuid()).pw_name)
        self.upload()
        self.log.write_text('')
        result = self.prepare()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(['lsf', 'lsf'], self.log.read_text().splitlines())
        marker = next((self.root / 'cache').glob('*/.verified-remote'))
        marker.write_text('teststore:other/prefix\n')
        result = self.prepare()
        self.assertNotEqual(0, result.returncode)
        self.assertIn('원격 백업 경로가 다릅니다', result.stderr)

    def test_오래되거나_미래인_복구본은_캐시시각과_관계없이_거절한다(self):
        for offset in (timedelta(hours=-49), timedelta(hours=1)):
            for path in self.remote.iterdir():
                if path.is_dir(): shutil.rmtree(path)
                else: path.unlink()
            name = self.bundle(datetime.now(timezone.utc) + offset)
            self.upload(name)
            result = self.prepare()
            self.assertNotEqual(0, result.returncode)
            self.assertIn('48시간보다 오래됐거나 미래', result.stderr)

    def test_손상된_원격묶음은_완료표식을_캐시에_만들지_않는다(self):
        self.upload()
        (self.remote / self.name.replace('.recovery.env', '.media.tar.gz.age')).write_text('corrupt')
        self.assertNotEqual(0, self.prepare().returncode)
        self.assertEqual([], list((self.root / 'cache').glob('*/*.recovery.env')))

    def test_보존정리는_오래된_완료표식을_먼저_지우고_release는_보존한다(self):
        old = self.bundle(datetime.now(timezone.utc) - timedelta(days=40))
        self.upload(old)
        self.upload()
        result = self.run_script('rclone-backup.sh', 'prune')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertFalse((self.remote / old).exists())
        self.assertFalse((self.remote / old.replace('.recovery.env', '.sql.gz.age')).exists())
        self.assertTrue((self.remote / self.name).is_file())
        self.assertTrue((self.remote / 'releases' / TAG / 'images.tar').is_file())


class DailyBackupTest(ShellTest):
    def test_배포_중_정기_백업을_유예하고_종료_후_한번만_실행한다(self):
        self.env['HOME'] = str(self.root)
        state = self.root / '.local/state/happygallery/releases'
        state.mkdir(parents=True)
        active = state / 'gitops-active'
        active.touch()
        self.executable('sleep', f'from pathlib import Path\nPath({str(active)!r}).unlink()')
        log = self.root / 'calls'
        self.executable('sudo', f"""import sys
from pathlib import Path
assert not Path({str(active)!r}).exists()
with open({str(log)!r}, 'a') as f:
    print(' '.join(sys.argv[1:]), file=f)
""")
        result = self.run_script('daily-backup.sh')
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertEqual(['-n /usr/bin/systemctl start --wait happygallery-backup.service'], log.read_text().splitlines())
