"""로컬 Unix socket의 배포 요청을 검증하고 기존 백업·락·검증 절차를 호출한다."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from datetime import datetime, timezone
from ops_common import atomic_write, git as repository_git, json_text, locked, run
from gitops_release import BRANCH, validate
import gitops_recovery as recovery
from schema_guard import barrier_check

REPOSITORY = '/opt/happygallery'
TOOLS = Path('/usr/local/lib/happygallery/sync_host_tools.py')


def git(*args):
    return repository_git(REPOSITORY, *args)


def request(text):
    value = json.loads(text)
    if value == {'phase': 'schedule'}:
        return 'schedule', None
    if not isinstance(value, dict) or value.get('phase') not in ('prepare', 'complete', 'failed'):
        raise ValueError('허용되지 않은 배포 단계입니다.')
    return value['phase'], validate({key: item for key, item in value.items() if key != 'phase'})


def apply_schedule():
    # 배포용 작업 트리와 FETCH_HEAD를 변경하지 않는다. 요청자가 설정이나 명령을 전달하지 못한다.
    if recovery.CENTRAL:
        revision = recovery.fetch_central()
        desired = repository_git(recovery.CACHE, 'show', revision + ':' + recovery.PREFIX + 'schedule/host-settings.yml')
    else:
        ref = 'refs/remotes/happygallery-schedule/desired'
        subprocess.run(['git', '-C', REPOSITORY, 'fetch', '--no-tags', '--no-write-fetch-head',
                        'https://github.com/ljkhyeong/happyGallery.git', f'+refs/heads/{BRANCH}:' + ref],
                       check=True, timeout=60, stdout=subprocess.DEVNULL)
        desired = git('show', ref + ':schedule/host-settings.yml')
    result = subprocess.run(['sudo', '-n', '--', '/usr/bin/python3', '-I',
                             '/usr/local/lib/happygallery/backup_schedule.py', '--apply'],
                            input=desired, text=True, capture_output=True, timeout=90)
    if result.returncode:
        raise ValueError(result.stderr.strip() or '백업 예약 적용에 실패했습니다.')
    return result.stdout.strip()


def execute(script, *args, environment, log):
    env = dict(os.environ)
    for key, value in environment.items():
        if value is None:
            env.pop(key, None)
        else:
            env[key] = str(value)
    if subprocess.run(['bash', str(script), *args], env=env, stdout=log, stderr=log).returncode:
        raise ValueError(f'배포 단계 실패. 서버 로그를 확인하세요: {log.name}')


def update_tools(checkout, release, log):
    # 설치하지 않은 호스트는 기존 systemd 경로를 유지한다.
    if not TOOLS.is_file():
        return
    from sync_host_tools import collect, digest, ROOT
    files = collect(checkout / 'deploy/k3s')
    version = digest(files)
    current = ROOT / 'current'
    if current.resolve() == ROOT / 'releases' / version and current.is_dir():
        if digest(collect(current / 'deploy/k3s')) != version:
            raise ValueError('현재 운영 도구 파일이 변경됐습니다.')
        print(f'운영 도구 변경 없음: {version}', file=log)
        return
    image = f"ghcr.io/ljkhyeong/happygallery-app:{release['source_sha']}@{release['app_digest']}"
    result = run('sudo', '-n', '--', '/usr/bin/python3', '-I', str(TOOLS),
                 input=json_text({'image': image, 'files': files}), check=False)
    if result.stderr:
        print(result.stderr.strip(), file=log)
    if result.returncode:
        raise ValueError(f'운영 도구 전환 실패. 서버 로그를 확인하세요: {log.name}')
    print(f'운영 도구 전환 완료: {version}', file=log)


def handle(phase, release):
    state = Path(os.environ['HOME']) / '.local/state/happygallery'
    cd_state, releases = state / 'cd', state / 'releases'
    cd_state.mkdir(parents=True, exist_ok=True)
    environment = {'HAPPYGALLERY_RELEASE_DIR': str(releases), 'KUBECTL_BIN': '/usr/local/libexec/happygallery-kubectl',
                   'GIT_TERMINAL_PROMPT': '0', 'GITOPS_MANIFEST_SHA256': release['manifest_sha256'],
                   'HAPPYGALLERY_ONLINE_BACKUP_BOOTSTRAP': None, 'VERIFIED_RECOVERY_BUNDLE_OVERRIDE': None}
    with locked(cd_state / '.lock'):
        record, active = cd_state / 'gitops-request.json', (releases / 'gitops-active').is_file()
        previous = json.loads(record.read_text()) if record.is_file() and (active or phase != 'prepare') else None
        if (cd_state / 'recovery.json').exists():
            from gitops_recovery import recover_phase
            with locked(releases / '.deploy.lock'):
                recover_phase(state, phase, release)
            if phase in ('complete', 'failed'):
                atomic_write(cd_state / 'recovery-request.json', json_text(release))
            return
        if active and previous != release:
            raise ValueError('진행 중인 다른 release를 먼저 완료하세요.')
        checkout = cd_state / 'gitops-source'
        if phase == 'prepare' and not active:
            if git('remote', 'get-url', 'origin') != 'https://github.com/ljkhyeong/happyGallery.git':
                raise ValueError('origin 저장소가 다릅니다.')
            if recovery.CENTRAL:
                git('fetch', '--no-tags', 'origin', '+refs/heads/main:refs/remotes/happygallery-gitops/main')
                desired = recovery.release_at(recovery.desired())
            else:
                git('fetch', '--no-tags', 'origin', '+refs/heads/main:refs/remotes/happygallery-gitops/main', f'+refs/heads/{BRANCH}:refs/remotes/happygallery-gitops/desired')
                desired = json.loads(git('show', 'refs/remotes/happygallery-gitops/desired:production/release.json'))
            if validate(desired) != release:
                raise ValueError('Git의 배포 요청과 다릅니다.')
            git('merge-base', '--is-ancestor', release['source_sha'], 'refs/remotes/happygallery-gitops/main')
            if checkout.is_dir():
                if git('-C', str(checkout), 'status', '--porcelain'):
                    raise ValueError('GitOps checkout이 수정됐습니다.')
                git('-C', str(checkout), 'checkout', '--detach', release['source_sha'])
            else:
                git('worktree', 'add', '--detach', str(checkout), release['source_sha'])
            atomic_write(record, json_text(release))
        elif previous != release:
            raise ValueError('준비한 요청 기록이 없습니다.')
        if phase == 'failed':
            # 훅이 끝나야 Argo CD가 최종 실패와 재시도 여부를 확정한다.
            atomic_write(cd_state / 'recovery-request.json', json_text(release))
        if git('-C', str(checkout), 'rev-parse', 'HEAD') != release['source_sha']:
            raise ValueError('배포 소스가 요청과 다릅니다.')
        if git('-C', str(checkout), 'status', '--porcelain'):
            raise ValueError('GitOps checkout이 수정됐습니다.')
        # 구버전 후보의 스크립트에도 적용되도록 설치된 호스트 코드에서 검사한다.
        barrier_check(REPOSITORY, release['source_sha'], releases)
        scripts = checkout / 'deploy/k3s/scripts'
        release_env = '/etc/happygallery/release.env'
        with os.fdopen(os.open(cd_state / 'gitops.log', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 'a') as log:
            print(f'{datetime.now(timezone.utc)} {phase} {release["source_sha"]}', file=log, flush=True)
            if phase == 'prepare' and not active:
                execute(scripts / 'deploy-registry-images.sh', release_env, release['source_sha'], release['app_digest'], release['frontend_digest'],
                        environment={**environment, 'HAPPYGALLERY_GITOPS_PHASE': 'prepare'}, log=log)
            elif active:
                releases.mkdir(parents=True, exist_ok=True)
                with locked(releases / '.deploy.lock'):
                    execute(scripts / 'rollout.sh', release_env, 'resume' if phase == 'prepare' else phase, environment=environment, log=log)
            elif phase != 'failed':
                metadata = dict(line.split('=', 1) for line in (releases / 'current/metadata.env').read_text().splitlines())
                expected = {'IMAGE_TAG': release['source_sha'], 'APP_IMAGE_DIGEST': release['app_digest'], 'FRONTEND_IMAGE_DIGEST': release['frontend_digest']}
                if any(metadata.get(key) != value for key, value in expected.items()):
                    raise ValueError('완료한 release 기록이 다릅니다.')
                manifest = releases / 'current/manifests.yaml'
                workload_names = run(sys.executable, str(scripts / 'ops_commands.py'), 'release-workloads', str(manifest)).stdout.split()
                for component in workload_names:
                    image = run(environment['KUBECTL_BIN'], '-n', 'happygallery', 'get', 'deployment', component, '-o', 'jsonpath={.spec.template.spec.containers[0].image}', env=environment).stdout
                    image_component = 'app' if component == 'worker' else component
                    expected_image = f'ghcr.io/ljkhyeong/happygallery-{image_component}:{release["source_sha"]}@{release[image_component + "_digest"]}'
                    if image != expected_image:
                        raise ValueError(f'{component} 실제 이미지가 완료한 release와 다릅니다.')
                execute(scripts / 'verify.sh', 'happy-gallery.com', environment=environment, log=log)
            if phase == 'complete':
                update_tools(checkout, release, log)


def main():
    os.umask(0o077)
    def expired(*_):
        raise TimeoutError('배포 요청 입력 시간이 초과됐습니다.')
    try:
        signal.signal(signal.SIGALRM, expired)
        signal.alarm(10)
        raw = sys.stdin.buffer.readline(4097)
        signal.alarm(0)
        if not raw or len(raw) > 4096 or not raw.endswith(b'\n'):
            raise ValueError('잘못된 요청 크기입니다.')
        phase, release = request(raw)
        if phase == 'schedule':
            print(json_text({'ok': True, 'message': apply_schedule()}))
            return
        handle(phase, release)
        print(json_text({'ok': True, 'message': f'{phase} 완료: {release["source_sha"]}'}))
    except Exception as error:
        signal.alarm(0)
        print(json_text({'ok': False, 'message': str(error)}))


if __name__ == '__main__':
    main()
