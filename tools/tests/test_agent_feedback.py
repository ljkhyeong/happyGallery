"""전체 diff·검사 선택·훅 재시도 제한을 검증한다."""
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent_feedback import AgentFeedback, CheckFailed


class RecordingFeedback(AgentFeedback):
    def __init__(self, root):
        super().__init__(root)
        self.commands, self.fail = [], False

    def run(self, *command, **options):
        self.commands.append((command, options))
        if self.fail and ':application:architectureTest' in command:
            raise CheckFailed('의존 방향 위반')


class FeedbackTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.feedback = RecordingFeedback(self.root)
        self.feedback.git('init', '-q')
        self.feedback.git('config', 'user.email', 'test@example.invalid')
        self.feedback.git('config', 'user.name', '검증')
        self.write('.gitignore', '.gradle/\n__pycache__/\n')
        self.write('README.md', '기존 문서\n')
        self.write('domain/src/main/java/Model.java', 'class Model {}\n')
        self.commit()
        self.base = self.feedback.git('rev-parse', 'HEAD').strip()

    def write(self, path, content):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)

    def commit(self):
        self.feedback.git('add', '.')
        self.feedback.git('commit', '-qm', '검증 준비')

    def event(self, name, **extra):
        return {'session_id': 'test', 'hook_event_name': name, 'permission_mode': 'default', **extra}

    def architecture_runs(self):
        return sum(':application:architectureTest' in command for command, _ in self.feedback.commands)

    def test_문서변경은_구조검사를_실행하지_않는다(self):
        self.write('notes.md', '문서')
        self.feedback.final(self.base)
        self.assertEqual(0, self.architecture_runs())
        self.assertFalse(any(any(str(arg).endswith('check_working_compatibility.py') for arg in cmd) for cmd, _ in self.feedback.commands))

    def test_새_migration도_배포호환성을_검사한다(self):
        self.write('bootstrap/src/main/resources/db/migration/V2__new.sql', 'DROP TABLE samples;')
        self.feedback.final(self.base)
        self.assertTrue(any(any(str(arg).endswith('check_working_compatibility.py') for arg in cmd) for cmd, _ in self.feedback.commands))

    def test_중간커밋_스테이징_미추적_삭제를_모두_diff에_포함한다(self):
        self.write('committed.md', '중간 커밋\n')
        self.commit()
        self.write('staged.md', '스테이징\n')
        self.feedback.git('add', 'staged.md')
        self.write('README.md', '수정 문서\n')
        self.write('새 파일.md', '새 파일\n')
        (self.root / 'domain/src/main/java/Model.java').unlink()
        self.assertEqual(['README.md', 'committed.md', 'domain/src/main/java/Model.java', 'staged.md', '새 파일.md'], self.feedback.changed_paths(self.base))
        self.feedback.final(self.base)
        review = (self.root / '.gradle/agent-feedback/review.diff').read_text()
        for text in ('중간', '스테이징', '수정', '새', 'deleted file mode'):
            self.assertIn(text, review)
        self.assertEqual(1, self.architecture_runs())

    def test_Java_compile은_모듈과_소스셋별로_묶는다(self):
        self.feedback.local(['domain/src/main/java/A.java', 'domain/src/main/java/B.java', 'application/src/test/java/A.java', 'application/src/testFixtures/java/F.java'])
        commands = [cmd for cmd, _ in self.feedback.commands if cmd[0] == './gradlew']
        self.assertEqual([('./gradlew', '--console=plain', ':domain:compileJava', ':application:compileTestJava', ':application:compileTestFixturesJava')], commands)

    def test_운영_Java_변경은_구조검사로_컴파일_중복을_피한다(self):
        self.write('domain/src/main/java/Model.java', 'class Model { int n; }\n')
        self.feedback.final(self.base)
        self.assertEqual(1, self.architecture_runs())
        self.assertFalse(any(any('compileJava' in str(arg) for arg in cmd) for cmd, _ in self.feedback.commands))

    def test_새_Python파일의_문법오류를_검출한다(self):
        self.write('bad.py', 'def invalid(\n')
        with self.assertRaises(CheckFailed):
            self.feedback.local(['bad.py'])

    def test_프론트_생성파일은_lint에서_제외한다(self):
        self.assertFalse(self.feedback.frontend_lint('frontend/src/generated/api/client.ts'))
        self.assertTrue(self.feedback.frontend_lint('frontend/src/features/page.tsx'))
        self.assertTrue(self.feedback.frontend_lint('frontend/tests/unit/example.mjs'))

    def test_계획모드에서는_훅이_실행되지_않는다(self):
        self.assertEqual({}, self.feedback.hook(self.event('Stop', permission_mode='plan')))
        self.assertFalse((self.root / '.gradle').exists())

    def test_기존변경은_첫_파일수정_검사에서_반복하지_않는다(self):
        state = {}
        self.write('notes.md', '기존 작업')
        self.feedback.handle_event(self.event('UserPromptSubmit'), state)
        self.feedback.commands.clear()
        self.assertEqual({}, self.feedback.handle_event(self.event('PostToolUse'), state))
        self.assertEqual([], self.feedback.commands)
        self.write('notes.md', '새 수정')
        self.assertIn('hookSpecificOutput', self.feedback.handle_event(self.event('PostToolUse'), state))

    def failed_state(self):
        state = {}
        self.feedback.handle_event(self.event('UserPromptSubmit'), state)
        self.write('domain/src/main/java/Model.java', 'class Model { int n; }')
        self.feedback.fail = True
        self.assertEqual('block', self.feedback.handle_event(self.event('Stop'), state)['decision'])
        return state

    def test_같은_종료실패는_한번만_수정요청한다(self):
        state = self.failed_state()
        runs = self.architecture_runs()
        self.assertIn('자동 재시도를 멈춥니다', self.feedback.handle_event(self.event('Stop'), state)['systemMessage'])
        self.assertEqual(runs, self.architecture_runs())
        self.assertTrue(state['finished'])

    def test_수정후_실패해도_재시도는_한번으로_제한한다(self):
        state = self.failed_state()
        self.write('domain/src/main/java/Model.java', 'class Model { int fixed; }')
        self.assertIn('한 번으로 제한', self.feedback.handle_event(self.event('Stop'), state)['systemMessage'])
        self.assertTrue(state['finished'])

    def test_검사_수정후_성공하면_실패기록을_지운다(self):
        state = self.failed_state()
        self.write('domain/src/main/java/Model.java', 'class Model { int fixed; }')
        self.feedback.fail = False
        self.assertEqual({}, self.feedback.handle_event(self.event('Stop'), state))
        self.assertNotIn('failed_signature', state)
        self.assertNotIn('failure', state)

    def test_다음_사용자요청은_새_기준으로_시작한다(self):
        state = {}
        self.feedback.handle_event(self.event('UserPromptSubmit'), state)
        self.feedback.handle_event(self.event('Stop'), state)
        self.write('notes.md', '새 작업')
        self.commit()
        self.feedback.handle_event(self.event('UserPromptSubmit'), state)
        self.assertEqual(self.feedback.git('rev-parse', 'HEAD').strip(), state['base'])
        self.assertFalse(state['finished'])
