"""변경 로그 증분 보관, 원격 응답 유실, 회전과 복원 실패를 검사한다."""
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import binlog_archive as logs


class ArchiveTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'cursor.json'
        self.source = '12345678-0000-0000-0000-123456789abc'
        self.name = 'binlog.000001'
        self.data = {self.name: logs.MAGIC + b'prior'}
        self.remote = self.root / self.source
        self.remote.mkdir()
        self.recipient = 'test'

    def list(self, name):
        return logs.parts(p.name for p in (self.remote / name).glob('*.age'))

    def verify(self, name, part, digest):
        self.assertEqual(logs.sha((self.remote / name / part).read_bytes()), digest)

    def save(self, name, offset, block):
        path = self.remote / name
        path.mkdir(exist_ok=True)
        (path / f'{offset}-{offset+len(block)}-{logs.sha(block)}.age').write_bytes(block)

    def archive(self):
        def read(name, start, length):
            return self.data[name][start:start + length]
        with patch.object(logs, 'read_bytes', side_effect=read):
            logs.archive(self.source, {k: len(v) for k, v in self.data.items()}, self, self.state)

    def test_응답유실_재개와_로그_회전(self):
        self.save(self.name, 0, self.data[self.name])
        self.archive()
        self.data[self.name] += b'after'
        self.data['binlog.000002'] = logs.MAGIC + b'next'
        self.archive()
        self.archive()
        self.assertEqual([(0, 9), (9, 14)], [s[:2] for s in self.list(self.name)])
        self.assertEqual(1, len(self.list('binlog.000002')))

    def test_미전송_만료와_덮어쓰기_차단(self):
        self.archive()
        self.data[self.name] = logs.MAGIC + b'other'
        with self.assertRaisesRegex(ValueError, '원본 로그 변경'):
            self.archive()
        self.data = {'binlog.000003': logs.MAGIC}
        with self.assertRaisesRegex(ValueError, '로그 만료'):
            self.archive()

    def test_조각_누락과_중복_차단(self):
        self.archive()
        self.save(self.name, 10, b'after')
        with self.assertRaisesRegex(ValueError, '구간'):
            self.archive()
        self.save(self.name, 9, b'after')
        with self.assertRaisesRegex(ValueError, '구간'):
            self.archive()

    @unittest.skipUnless(shutil.which('age-keygen') and shutil.which('age'), 'age 필요')
    def test_실제_암호화_복호화와_변조_검출(self):
        key = self.root / 'identity'
        logs.run('age-keygen', '-o', key)
        recipient = logs.run('age-keygen', '-y', key).decode().strip()
        (self.root / 'backup-recipient.txt').write_text(recipient)
        (self.root / 'cd-backup.env').write_text('RCLONE_BIN=fake\nRCLONE_CONFIG=file\nRCLONE_BACKUP_REMOTE=r:b/p')
        real = logs.run

        def local(*args, **kwargs):
            if args[0] != 'fake':
                return real(*args, **kwargs)
            if 'copyto' in args:
                destination = self.remote / self.name / Path(args[-1]).name
                destination.parent.mkdir(exist_ok=True)
                shutil.copyfile(args[-2], destination)
            else:
                return (self.remote / self.name / Path(args[-1]).name).read_bytes()

        with patch.object(logs, 'CONFIG', self.root), patch.object(logs, 'STATE', self.root), \
             patch.object(logs, 'run', side_effect=local):
            remote = logs.Remote(self.source)
            remote.save(self.name, 0, self.data[self.name])
            remote.save(self.name, 9, b'after')
        folder = self.remote / self.name
        self.assertEqual(self.data[self.name] + b'after', b''.join(logs.unpack(folder, key, 14)))
        with self.assertRaisesRegex(ValueError, '최종 위치'):
            list(logs.unpack(folder, key, 15))
        next(folder.iterdir()).write_bytes(b'invalid')
        with self.assertRaisesRegex(ValueError, '체크섬'):
            list(logs.unpack(folder, key, 14))
