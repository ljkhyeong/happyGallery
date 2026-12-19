"""Gradle 실행 결과와 재시도 경계를 검증한다."""
import unittest
from unittest.mock import patch

from tools import ci_gradle


LIMIT = """* What went wrong:
A problem occurred configuring root project 'happygallery'.
    > Could not GET 'https://repo.maven.apache.org/maven2/org/example.pom'. Received status code 429 from server: Too Many Requests
"""


class GradleRetryTest(unittest.TestCase):
    def execute(self, log, codes):
        with patch.object(ci_gradle.subprocess, 'Popen') as start, patch.object(
                ci_gradle.time, 'sleep') as sleep, patch('builtins.print'):
            process = start.return_value.__enter__.return_value
            process.stdout = log.splitlines(True)
            process.wait.side_effect = codes
            result = ci_gradle.run([':application:check'])
            return result, start.call_count, sleep.call_count

    def test_요청_제한은_한번만_대기하고_최종_결과를_전달한다(self):
        for code in (0, 1):
            self.assertEqual(self.execute(LIMIT, [1, code]), (code, 2, 1))

    def test_의존성_준비_중_요청_제한도_재시도한다(self):
        log = '> Task :application:resolveCiDependencies FAILED\n' + LIMIT
        self.assertEqual(self.execute(log, [1, 0]), (0, 2, 1))

    def test_테스트_컴파일_중_의존성_요청_제한도_재시도한다(self):
        log = '> Task :domain:jar\n> Task :application:compileTestJava FAILED\n' + LIMIT
        self.assertEqual(self.execute(log, [1, 0]), (0, 2, 1))

    def test_테스트_실패와_다른_오류는_재실행하지_않는다(self):
        for log in ('> Task :application:test FAILED\n' + LIMIT, LIMIT.replace('429', '403'),
                    LIMIT.replace('repo.maven.apache.org', 'example.org'), 'Compilation failed'):
            self.assertEqual(self.execute(log, [1]), (1, 1, 0))
