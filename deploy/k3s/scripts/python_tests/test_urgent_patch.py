"""긴급 PR의 이미지 고정과 검사한 커밋의 병합 경계를 확인한다."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import urgent_patch as urgent

BASE = 'a' * 40
HEAD = 'b' * 40
BRANCH = 'codex/work-critical-redis-' + BASE[:12]
REPO = {'full_name': urgent.REPOSITORY}
BOT = 'patch[bot]'
IMAGE = 'redis:7.4.12-alpine@sha256:' + 'c' * 64


class UrgentPatchTest(unittest.TestCase):
    def setUp(self):
        self.api = Mock()
        self.api.main_sha.return_value = BASE
        self.run = dict(head_branch=BRANCH, head_sha=HEAD, event='pull_request', conclusion='success',
                        path='.github/workflows/ci.yml', head_repository=REPO)
        self.pr = dict(user=dict(login=BOT), number=9, draft=False, head=dict(repo=REPO, sha=HEAD, ref=BRANCH),
                       base=dict(repo=REPO, sha=BASE))

    def test_고정한_이미지_한_줄만_변경하고_기존_PR을_중복_생성하지_않는다(self):
        plan = dict(images={'redis': IMAGE}, revision='revision')
        revision = {'object': {'sha': 'revision'}}
        self.api.api.side_effect = [revision, [], {'sha': 'tree'}, {'sha': HEAD}, [], {}, {}, revision, [self.pr]]
        with patch.object(urgent, 'git', return_value='base-tree'), \
             patch.object(Path, 'read_text', return_value='  image: redis:7.4.9-alpine\n'):
            urgent.create(self.api, plan, BASE)
            urgent.create(self.api, plan, BASE)
        writes = [call.args for call in self.api.api.call_args_list if len(call.args) > 1]
        self.assertEqual(['git/trees', 'git/commits', 'git/refs', 'pulls'], [args[0] for args in writes])
        entry, = writes[0][2]['tree']
        self.assertEqual('  image: ' + IMAGE + '\n', entry['content'])
        self.assertEqual(BRANCH, writes[-1][2]['head'])

    def test_CI_이후_커밋_변경과_다른_작성자는_병합하지_않는다(self):
        self.api.api.return_value = [self.pr]
        for run, author in ((dict(self.run, head_sha=BASE), BOT), (self.run, 'other[bot]')):
            with self.assertRaises(ValueError):
                urgent.merge(self.api, run, author)
        self.assertTrue(all(len(call.args) == 1 for call in self.api.api.call_args_list))

    def test_고정_이미지를_재검사한_커밋만_병합한다(self):
        self.api.api.side_effect = [[self.pr], {'merged': True}]
        with patch.object(urgent, 'git', side_effect=[BASE, BASE, '']), patch.object(urgent, 'review') as review:
            urgent.merge(self.api, self.run, BOT)
        review.assert_called_once_with(self.pr, urgent=True)
        self.api.api.assert_called_with('pulls/9/merge', 'PUT', {'sha': HEAD, 'merge_method': 'merge'})
