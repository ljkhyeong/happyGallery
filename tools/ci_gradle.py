"""공용 CI에서 Gradle 설정·컴파일 중 발생한 Maven Central 요청 제한만 한 번 재시도한다."""
import random
import re
import subprocess
import sys
import time


RATE_LIMIT = re.compile(
    r"\s*> Could not (?:GET|HEAD) 'https://repo\.maven\.apache\.org/maven2/[^']+'\. "
    r"Received status code 429 from server:"
)


# 테스트나 알 수 없는 작업이 한 번이라도 실행되면 전체 명령을 반복하지 않는다.
PREPARATION = {
    'resolveCiDependencies', 'compileJava', 'processResources', 'classes', 'jar', 'compileTestFixturesJava',
    'processTestFixturesResources', 'testFixturesClasses', 'testFixturesJar', 'compileTestJava',
}


def run(tasks):
    command = ['./gradlew', '--no-daemon', '--console=plain', *tasks]
    for attempt in range(2):
        unsafe_to_retry = failure = limited = False
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, errors='replace') as process:
            for line in process.stdout:
                print(line, end='', flush=True)
                if line.startswith('> Task '):
                    task = line.split()[2].rsplit(':', 1)[-1]
                    if task not in PREPARATION:
                        unsafe_to_retry = True
                if line.strip() == '* What went wrong:':
                    failure = True
                if failure and RATE_LIMIT.match(line):
                    limited = True
            code = process.wait()
        if code != 1 or attempt or unsafe_to_retry or not limited:
            return code
        delay = random.randint(60, 75)
        print(f'Maven Central 요청 제한(429)으로 {delay}초 후 한 번 재시도합니다.', flush=True)
        time.sleep(delay)


if __name__ == '__main__':
    sys.exit(run(sys.argv[1:]))
