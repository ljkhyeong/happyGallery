"""파일 수정·작업 종료 검사를 CLI와 Codex 훅에서 공유한다."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy/k3s/scripts'))
import rolling_release
from ops_common import json_text


class CheckFailed(RuntimeError):
    pass


class AgentFeedback:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.messages = []

    def git(self, *args):
        process = subprocess.run(['git', '-C', str(self.root), *args], text=True, capture_output=True)
        if process.returncode:
            raise CheckFailed(process.stderr)
        return process.stdout

    def changed_paths(self, base):
        sources = (self.git('diff', '--name-only', '--no-renames', '-z', base, '--'),
                   self.git('diff', '--cached', '--name-only', '--no-renames', '-z', base, '--'),
                   self.git('ls-files', '--others', '--exclude-standard', '-z'))
        return sorted({path for text in sources for path in text.split('\0') if path})

    def snapshot(self, base):
        result = {}
        for path in self.changed_paths(base):
            file = self.root / path
            result[path] = os.readlink(file) if file.is_symlink() else hashlib.sha256(file.read_bytes()).hexdigest() if file.is_file() else 'deleted'
        return result

    def run(self, *command, directory=None, allowed=(0,)):
        folder = self.root / '.gradle/agent-feedback'
        folder.mkdir(parents=True, exist_ok=True)
        descriptor, path = tempfile.mkstemp(prefix='check-', suffix='.log', dir=folder)
        try:
            with os.fdopen(descriptor, 'w') as log:
                process = subprocess.run(command, cwd=directory or self.root, stdout=log, stderr=log)
            label = ' '.join(str(arg) for arg in command)
            if process.returncode not in allowed:
                detail = '\n'.join(Path(path).read_text(errors='replace').splitlines()[-35:])
                raise CheckFailed(f'실패: {label}\n로그: {path}\n{detail}')
            self.messages.append(f'통과: {label} (로그: {path})')
        except FileNotFoundError as error:
            raise CheckFailed(f'실행 환경 확인 필요: {error}') from error

    @staticmethod
    def frontend_lint(path):
        return bool(re.fullmatch(r'frontend/(src/(?!generated/).+\.tsx?|tests/.+\.(ts|mjs)|[^/]+\.config\.ts|server\.mjs)', path))

    @staticmethod
    def structural(paths):
        return any(re.fullmatch(r'[^/]+/src/main/.*\.java', path) or path.endswith(('LayerDependencyPolicyTest.java', '.gradle', '.gradle.kts')) or path.startswith('gradle/') or path in ('gradlew', 'gradle.properties') for path in paths)

    def local(self, paths, base='HEAD', compile=True):
        if not paths:
            return
        self.run('git', 'diff', '--check', base, '--', *paths)
        self.run('git', 'diff', '--cached', '--check', base, '--', *paths)
        untracked = set(self.git('ls-files', '--others', '--exclude-standard', '-z').split('\0'))
        files = [path for path in paths if (self.root / path).is_file() and not (self.root / path).is_symlink()]
        for path in files:
            if path in untracked:
                self.run('git', 'diff', '--no-index', '--check', '--', '/dev/null', path, allowed=(0, 1))
            if path.endswith('.py'):
                # py_compile 캐시를 만들지 않고 문법만 검사한다.
                try:
                    compile_source((self.root / path).read_text(), path, 'exec')
                except SyntaxError as error:
                    raise CheckFailed(f'{path}: {error}') from error
            if path.endswith('.sh'):
                self.run('bash', '-n', path)
            if path.endswith('.json'):
                try:
                    json.loads((self.root / path).read_text())
                except ValueError as error:
                    raise CheckFailed(f'{path}: {error}') from error
        lint = [path.removeprefix('frontend/') for path in files if self.frontend_lint(path)]
        if lint:
            self.run('./node_modules/.bin/eslint', '--max-warnings', '0', '--', *lint, directory=self.root / 'frontend')
        if compile:
            tasks = []
            for path in paths:
                match = re.fullmatch(r'([^/]+)/src/(main|test|testFixtures)/.*\.java', path)
                if match:
                    task = ':' + match[1] + ':' + {'main': 'compileJava', 'test': 'compileTestJava', 'testFixtures': 'compileTestFixturesJava'}[match[2]]
                    if task not in tasks:
                        tasks.append(task)
            if tasks:
                self.run('./gradlew', '--console=plain', *tasks)

    def final(self, base):
        paths = self.changed_paths(base)
        if not paths:
            self.messages.append('변경 없음')
            return
        review = self.root / '.gradle/agent-feedback/review.diff'
        review.parent.mkdir(parents=True, exist_ok=True)
        with review.open('w') as stream:
            stream.write(f'기준: {base}\n작업 트리 전체 변경\n')
            stream.write(self.git('diff', '--no-ext-diff', '--no-textconv', base, '--'))
            stream.write('\n스테이징 변경\n' + self.git('diff', '--cached', '--no-ext-diff', '--no-textconv', base, '--'))
            for path in self.git('ls-files', '--others', '--exclude-standard', '-z').split('\0'):
                if not path:
                    continue
                process = subprocess.run(['git', 'diff', '--no-index', '--', '/dev/null', path], cwd=self.root, text=True, capture_output=True)
                if process.returncode not in (0, 1):
                    raise CheckFailed('새 파일 diff 실패: ' + path)
                stream.write(process.stdout)
        self.messages.append(f'전체 diff 검토: {review} ({len(paths)}개 파일, 새 파일·스테이징 포함)')
        if any(path == prefix or path.startswith(prefix + '/') for path in paths for prefix in rolling_release.COMPATIBILITY_PATHS):
            self.run(sys.executable, str(Path(__file__).with_name('check_working_compatibility.py')), base)
        architecture = self.structural(paths)
        self.local(paths, base=base, compile=not architecture)
        if architecture:
            self.run('./gradlew', '--console=plain', ':application:architectureTest')
        if any(path.startswith('frontend/') and re.search(r'\.(tsx?|json|mjs)$', path) for path in paths):
            self.run('npm', 'run', 'typecheck', directory=self.root / 'frontend')
        if any(path.startswith('.agents/') or path in ('AGENTS.md', 'CLAUDE.md', 'tools/check_agent_skills.py') for path in paths):
            self.run(sys.executable, 'tools/check_agent_skills.py')
        if any(path.startswith('tools/agent_feedback') or path == '.codex/hooks.json' for path in paths):
            self.run(sys.executable, '-m', 'unittest', 'discover', '-s', 'tools/tests')
        self.messages.append('구조 검사 완료. 업무 정책·API 계약·동작 테스트와 전체 diff 의미 검토는 변경 범위에 맞게 별도로 확인한다.')

    def handle_event(self, event, state):
        name = event['hook_event_name']
        if not state or name == 'UserPromptSubmit' and state.get('finished'):
            state.clear()
            state.update(base=self.git('rev-parse', 'HEAD').strip(), finished=False)
            state['seen'] = self.snapshot(state['base']) if name == 'UserPromptSubmit' else {}
        if name == 'UserPromptSubmit':
            return {}
        current = self.snapshot(state['base'])
        if name == 'PostToolUse':
            previous = state.get('seen', {})
            paths = [path for path in current.keys() | previous.keys() if current.get(path) != previous.get(path)]
            state['seen'] = current
            if not paths:
                return {}
            try:
                self.local(paths, base=state['base'])
                context = '\n'.join(self.messages)
            except CheckFailed as error:
                context = f'파일 검사 미통과. 원인을 수정한 뒤 해당 검사만 다시 실행하세요.\n{error}'
            return {'hookSpecificOutput': {'hookEventName': name, 'additionalContext': context}}
        if name != 'Stop':
            return {}
        inputs = [current, [os.environ.get(key) for key in ('JAVA_HOME', 'GRADLE_USER_HOME', 'PATH')]]
        signature = hashlib.sha256((json_text(inputs) + self.git('diff', '--cached', state['base'], '--')).encode()).hexdigest()
        retrying = 'failed_signature' in state
        if retrying and state['failed_signature'] == signature:
            state['finished'] = True
            return {'systemMessage': '종료 검사 미통과 상태가 그대로입니다. 자동 재시도를 멈춥니다. 미확인 범위와 실패 이유를 최종 결과에 명시하세요.\n' + state['failure']}
        try:
            self.final(state['base'])
            state['finished'] = True
            state.pop('failed_signature', None)
            state.pop('failure', None)
            return {}
        except CheckFailed as error:
            state.update(failed_signature=signature, failure=str(error), finished=retrying)
            if retrying:
                return {'systemMessage': f'종료 재검사도 미통과했습니다. 자동 수정 요청은 한 번으로 제한합니다. 미확인 범위와 실패 이유를 최종 결과에 명시하세요.\n{error}'}
            return {'decision': 'block', 'reason': f'종료 검사 실패. 원인을 해결하고 필요한 검사만 다시 실행하세요.\n{error}'}

    def hook(self, event):
        if event.get('permission_mode') == 'plan':
            return {}
        folder = self.root / '.gradle/agent-feedback'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / (hashlib.sha256(event['session_id'].encode()).hexdigest() + '.json')
        with (folder / 'hook.lock').open('w') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            state = json.loads(path.read_text()) if path.exists() else {}
            result = self.handle_event(event, state)
            path.write_text(json_text(state))
            return result


from builtins import compile as compile_source

if __name__ == '__main__':
    mode, *args = sys.argv[1:] or ['']
    feedback = AgentFeedback(Path(__file__).resolve().parents[1])
    try:
        if mode == 'local' and args:
            feedback.local(args)
        elif mode == 'final':
            feedback.final(args[0] if args else 'HEAD')
        elif mode == 'hook':
            print(json_text(feedback.hook(json.load(sys.stdin))))
        else:
            raise CheckFailed('사용법: python3 tools/agent_feedback.py local <파일...> | final [작업 시작 SHA] | hook')
        if mode != 'hook':
            print('\n'.join(feedback.messages))
    except (CheckFailed, ValueError, KeyError, OSError) as error:
        if mode == 'hook':
            print(json_text({'systemMessage': f'검증 훅 실행 실패. 수동 local/final 검사가 필요합니다.\n{error}'}))
        else:
            sys.exit(str(error))
