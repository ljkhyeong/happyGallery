"""배포 재시도가 끝난 뒤 마지막 정상 GitOps 트리로 한 번만 복구한다."""
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import quote

from gitops_release import BRANCH, manifest_digest, validate
from ops_common import atomic_write, git, json_text, locked, run
from schema_guard import barrier_check, require_unchanged_schema

KUBE = '/usr/local/libexec/happygallery-kubectl'
REPO = '/opt/happygallery'
ORIGIN = 'https://github.com/ljkhyeong/happyGallery.git'
REF = 'refs/heads/' + BRANCH
JOBS = {'refund_recovery', 'payment_confirm_recovery', 'payment_attempt_expiry'}
GUARD = '/var/lib/happygallery/media/.deployment-in-progress'


def kube(*args):
    return run(KUBE, *args).stdout.strip()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_text())


# 전환 파일이 있는 호스트만 중앙 저장소를 사용한다.
CENTRAL = Path('/etc/happygallery/central-gitops').is_file()
CACHE = Path.home() / '.local/state/happygallery/central/repo.git'
URL = 'git@github.com:ljkhyeong/gitops.git'
PREFIX = 'apps/happygallery/'


def fetch_central():
    git(CACHE, 'fetch', '--no-tags', '--no-write-fetch-head', URL, 'refs/heads/main:refs/heads/main')
    return git(CACHE, 'rev-parse', 'refs/heads/main')


def central_source(app):
    source = app['spec']['source']
    require(source['repoURL'] == URL and source['path'] == PREFIX + 'production', '중앙 배포 경로 불일치')
    return source['targetRevision']


def current_app():
    return json.loads(kube('-n', 'argocd', 'get', 'application', 'happygallery', '-o', 'json'))


def desired():
    if CENTRAL:
        target = central_source(current_app())
        if target == 'main':
            return fetch_central()
        require(re.fullmatch('[a-f0-9]{40}', target), '복구 리비전 오류')
        return target
    return git(REPO, 'ls-remote', '--exit-code', 'origin', REF).split()[0]


def same_app(expected, actual):
    # 예약만 게시한 후속 커밋은 배포의 변경으로 취급하지 않는다.
    if expected == actual:
        return True
    if not all(re.fullmatch('[a-f0-9]{40}', sha or '') for sha in (expected, actual)):
        return False
    if CENTRAL:
        if run('git', '-C', CACHE, 'merge-base', '--is-ancestor', expected, actual, check=False).returncode:
            return False
        return not git(CACHE, 'diff', '--name-only', expected, actual, '--', PREFIX + 'production')
    if run('git', '-C', REPO, 'cat-file', '-e', actual, check=False).returncode:
        git(REPO, 'fetch', '--no-tags', '--no-write-fetch-head', 'origin', REF)
    if run('git', '-C', REPO, 'merge-base', '--is-ancestor', expected, actual, check=False).returncode:
        return False
    paths = git(REPO, 'diff', '--no-renames', '--name-only', expected, actual).splitlines()
    return all(path.startswith('schedule/') for path in paths)


def failed_pair(app):
    status = app['status']
    operation = status.get('operationState', {})
    if app.get('operation') or operation.get('phase') not in ('Failed', 'Error') or not operation.get('finishedAt'):
        return None
    automated = app['spec']['syncPolicy'].get('automated')
    if automated is None or automated.get('enabled') is False:
        return None
    if CENTRAL:
        if central_source(app) != 'main':
            return None
    elif app['spec']['source']['targetRevision'] != BRANCH:
        return None
    failed = operation['syncResult']['revision']
    previous = status['history'][-1]['revision']
    require(all(re.fullmatch('[a-f0-9]{40}', sha) for sha in (failed, previous)), '잘못된 GitOps revision')
    require(same_app(failed, status['sync']['revision']) and failed != previous, '실패 대상과 현재 배포 대상이 다릅니다.')
    return failed, previous


def release_at(revision):
    if CENTRAL:
        require(re.fullmatch('[a-f0-9]{40}', revision), '중앙 리비전 오류')
        return validate(json.loads(git(CACHE, 'show', revision + ':' + PREFIX + 'production/release.json')))
    return validate(json.loads(git(REPO, 'show', revision + ':production/release.json')))


def normalized(path, release):
    require(manifest_digest(path) == release['manifest_sha256'], '보관한 배포 설정이 Git과 다릅니다.')
    text = path.read_text()
    for component in ('app', 'frontend'):
        image = f"ghcr.io/ljkhyeong/happygallery-{component}:{release['source_sha']}@{release[component + '_digest']}"
        require(image in text, '배포 이미지 식별자가 다릅니다.')
        text = text.replace(image, '__' + component + '__')
    return text.replace('happygallery@' + release['source_sha'], 'happygallery@__release__')


def candidate(state, failed, previous):
    releases = state / 'releases'
    active = Path((releases / 'gitops-active').read_text().strip()).resolve(strict=True)
    current = Path((active / 'previous-release').read_text().strip()).resolve(strict=True)
    require((releases / 'current').resolve(strict=True) in (current, active), '다른 버전으로 이미 전환됨')
    require(active.parent == current.parent == releases.resolve() and active != current, '활성 배포와 정상 버전을 구분할 수 없습니다.')
    require(time.time() - (active / 'gitops-state.sh').stat().st_mtime < 48 * 3600, '복구 가능 시간 초과')
    old, new = release_at(previous), release_at(failed)
    require(new == read(state / 'cd/gitops-request.json'), '진행 중인 요청과 다릅니다.')
    require(old['source_sha'] != new['source_sha'], '같은 버전의 복구 반복 금지')
    git(CACHE if CENTRAL else REPO, 'merge-base', '--is-ancestor', previous, failed)
    require_unchanged_schema(REPO, old['source_sha'], new['source_sha'])
    barrier_check(REPO, old['source_sha'], releases)
    require(normalized(current / 'manifests.yaml', old) == normalized(active / 'manifests.yaml', new),
            '실행 이미지 외에 운영 설정도 변경되었습니다.')
    owner = (active / 'batch-owner').read_text().strip()
    require(re.fullmatch(r'[0-9a-zA-Z-]+', owner), '배치 잠금 소유자 누락')
    return dict(target=old, failed=failed, previous=previous, owner=owner, active=str(active), baseline=str(current))


def pin_previous(state, failed, previous):
    # 공용 main에 쓰지 않고 앱 하나만 고정한다. 예약 앱의 소스는 그대로 둔다.
    require(same_app(failed, fetch_central()), '새 배포가 게시되어 복구 중단')
    require(not git(CACHE, 'diff', '--name-only', previous, failed, '--', PREFIX + 'images.json'),
            '기반 이미지가 변경되어 자동 복구 중단')
    data = candidate(state, failed, previous)
    app = current_app()
    require(failed_pair(app) == (failed, previous), '복구 직전 배포 상태 변경')
    require(same_app(failed, fetch_central()), '복구 중 새 배포 게시')
    patch = [{'op': 'test', 'path': '/metadata/resourceVersion', 'value': app['metadata']['resourceVersion']},
             {'op': 'test', 'path': '/spec/source/targetRevision', 'value': 'main'},
             {'op': 'replace', 'path': '/spec/source/targetRevision', 'value': previous}]
    atomic_write(state / 'cd/recovery.json', json_text(dict(data, commit=previous)))
    kube('-n', 'argocd', 'patch', 'application', 'happygallery', '--type=json', '-p', json_text(patch))
    return previous


def publish(state, failed, previous):
    if CENTRAL:
        return pin_previous(state, failed, previous)
    require(git(REPO, 'remote', 'get-url', 'origin') == ORIGIN, 'origin 불일치')
    require(git(REPO, 'remote', 'get-url', '--push', 'origin') == ORIGIN, '게시 원격 불일치')
    git(REPO, 'fetch', '--no-tags', 'origin', REF)
    parent = desired()
    require(same_app(failed, parent), '새 배포가 게시되어 복구 중단')
    data = candidate(state, failed, previous)
    # 이전 정상 앱만 복원하고 현재 예약과 그 밖의 경로는 유지한다.
    entries = [line for line in git(REPO, 'ls-tree', parent).splitlines() if not line.endswith('\tproduction')]
    entries.append(git(REPO, 'ls-tree', previous, '--', 'production'))
    tree = git(REPO, 'mktree', input='\n'.join(entries) + '\n')
    commit = git(REPO, '-c', 'user.name=happyGallery recovery', '-c', 'user.email=recovery@localhost',
                 'commit-tree', tree, '-p', parent, input=f'Fix: 실패한 배포 {failed}을 {previous} 상태로 복구\n')
    # 응답 유실 시에도 실제 원격 HEAD를 검사하기 전에는 후속 배포를 허용하지 않는다.
    atomic_write(state / 'cd/recovery.json', json_text(dict(data, commit=commit)))
    git(REPO, 'push', 'origin', commit + ':' + REF)
    return commit


def healthy_pods(release):
    for name in ('app', 'worker', 'frontend', 'frontend-assets'):
        component = 'frontend' if name.startswith('frontend') else 'app'
        expected = f"ghcr.io/ljkhyeong/happygallery-{component}:{release['source_sha']}@{release[component + '_digest']}"
        kube('-n', 'happygallery', 'rollout', 'status', 'deployment/' + name, '--timeout=60s')
        pods = json.loads(kube('-n', 'happygallery', 'get', 'pods', '-l', 'app.kubernetes.io/name=' + name, '-o', 'json'))['items']
        require(len(pods) == 1 and not pods[0]['metadata'].get('deletionTimestamp'), name + ' Pod 혼재 또는 누락')
        pod = pods[0]
        require(pod['spec']['containers'][0]['image'] == expected and
                any(c['type'] == 'Ready' and c['status'] == 'True' for c in pod['status']['conditions']),
                name + ' 이미지 또는 준비 상태 불일치')


def batches_ok(since):
    query = 'min by (exported_job) (happygallery_batch_last_success_seconds{application="happygallery",background_enabled!="false"})'
    namespace = 'monitoring' if Path('/etc/happygallery/shared-monitoring').is_file() else 'happygallery'
    url = f'/api/v1/namespaces/{namespace}/services/prometheus:9090/proxy/api/v1/query?query=' + quote(query)
    rows = json.loads(kube('get', '--raw', url))['data']['result']
    return JOBS <= {row['metric'].get('exported_job') for row in rows if float(row['value'][1]) > since}


def recover_phase(state, phase, release):
    marker = state / 'cd/recovery.json'
    data = read(marker)
    releases = state / 'releases'
    active = releases / 'gitops-active'
    require(data['target'] == release and same_app(data['commit'], desired()), '복구 요청 또는 GitOps HEAD 불일치')
    require(Path(active.read_text().strip()).resolve(strict=True) == Path(data['active']), '복구 대상 변경')
    barrier_check(REPO, release['source_sha'], releases)
    require(manifest_digest(Path(data['baseline']) / 'manifests.yaml') == release['manifest_sha256'], '정상 버전 기록 변경')
    if phase != 'complete':
        return
    healthy_pods(release)
    scripts = state / 'cd/gitops-source/deploy/k3s/scripts'
    run('sh', str(scripts / 'verify.sh'), 'happy-gallery.com', env={'KUBECTL_BIN': KUBE})
    require(same_app(data['commit'], desired()), '검사 도중 배포 대상 변경')
    if 'resumed' not in data:
        kube('-n', 'happygallery', 'exec', 'deployment/app', '--', 'sh', '-ec',
             'cd "$1"; test "$(cat owner)" = "$2"; rm owner; cd ..; rmdir "$1"', 'sh', GUARD, data['owner'])
        data['resumed'] = time.time()
        atomic_write(marker, json_text(data))
    for _ in range(18):
        if batches_ok(data['resumed']):
            break
        time.sleep(10)
    else:
        raise ValueError('배치 재개 후 3분 내 결제·환불 배치 성공 미확인')
    healthy_pods(release)
    require(same_app(data['commit'], desired()), '복구 중 새 버전 게시')
    link = releases / ('.current-' + data['commit'])
    link.unlink(missing_ok=True)
    link.symlink_to(data['baseline'])
    link.replace(releases / 'current')
    run(sys.executable, str(scripts / 'update_release_images.py'), '/etc/happygallery/release.env',
        release['source_sha'], release['app_digest'], release['frontend_digest'],
        env={'HAPPYGALLERY_GITOPS_PHASE': 'prepare'})
    git(REPO, '-C', str(state / 'cd/gitops-source'), 'checkout', '--detach', release['source_sha'])
    atomic_write(state / 'cd/gitops-request.json', json_text(release))
    active.unlink()
    marker.replace(state / 'cd/recovered.json')


def monitor(state, app, notify):
    cd = state / 'cd'
    status = app['status']
    operation = status.get('operationState', {})
    pending = cd / 'recovery.json'
    done = cd / 'recovered.json'
    if pending.exists():
        data = read(pending)
        if not same_app(data['commit'], desired()):
            notify(data['commit'], '복구 게시 확인 실패', '원격 버전과 복구 요청이 다릅니다. 운영자 확인 필요')
        elif (same_app(data['commit'], operation.get('syncResult', {}).get('revision'))
              and operation.get('phase') in ('Failed', 'Error') and operation.get('finishedAt')):
            notify(data['commit'], '자동 복구 실패', '추가 롤백을 중단했습니다. 배치 잠금과 실행 기록 확인 필요')
        elif time.time() - pending.stat().st_mtime > 1800:
            notify(data['commit'], '자동 복구 지연', '30분 내 복구 검증이 끝나지 않았습니다.')
        else:
            notify(data['commit'], '배포 실패 · 자동 복구 시작', f"실패 {data['failed']} → 정상 기록 {data['previous']}")
        return
    if (done.exists() and (not CENTRAL or central_source(app) != 'main') and same_app(read(done)['commit'], status['sync']['revision'])
            and same_app(operation.get('syncResult', {}).get('revision'), status['sync']['revision'])):
        data = read(done)
        if (operation.get('phase') == 'Succeeded' and status['sync']['status'] == 'Synced'
                and status['health']['status'] == 'Healthy'):
            notify(data['commit'], '자동 복구 완료', '공개 경로와 결제·환불 배치 3종 정상 확인')
        elif operation.get('phase') in ('Failed', 'Error'):
            notify(data['commit'], '복구 동기화 실패', '복구 후 Argo CD 상태 확인 필요')
        return
    try:
        pair = failed_pair(app)
    except (KeyError, IndexError, ValueError, TypeError):
        notify(status['sync']['revision'], '자동 복구 보류', '마지막 정상 배포와 실패 이력을 확인할 수 없습니다.')
        return
    if not pair:
        return
    failed, previous = pair
    if not (state / 'releases/gitops-active').exists():
        notify(failed, '배포 실패', '진행 중인 이미지 전환이 없어 자동 롤백을 생략했습니다.')
        return
    try:
        commit = publish(state, failed, previous)
    except (ValueError, OSError, RuntimeError, KeyError) as error:
        print('자동 복구 보류:', type(error).__name__, file=sys.stderr)
        notify(failed, '자동 복구 보류', '호환성·배포 기록 또는 Git 권한 확인 필요')
        return
    notify(commit, '배포 실패 · 자동 복구 시작', f'실패 {failed} → 정상 기록 {previous}')


def check_event(state, release, app, notify):
    cd = state / 'cd'
    pending, done = cd / 'recovery.json', cd / 'recovered.json'
    status = app['status']
    operation = status.get('operationState', {})
    revision = operation.get('syncResult', {}).get('revision')
    waiting = app.get('operation') or not operation.get('finishedAt')
    if pending.exists():
        data = read(pending)
        if time.time() - pending.stat().st_mtime > 1800:
            notify(data['commit'], '자동 복구 지연', '30분 내 복구 검증이 끝나지 않았습니다.')
            return True
        if waiting or not same_app(data['commit'], revision):
            return False
    elif waiting:
        return False
    elif done.exists() and (not CENTRAL or central_source(app) != 'main') and same_app(read(done)['commit'], revision):
        if operation.get('phase') == 'Succeeded' and (
                status['sync']['status'] != 'Synced' or status['health']['status'] != 'Healthy'):
            return False
    elif read(cd / 'gitops-request.json') != release or operation.get('phase') == 'Succeeded':
        return True
    elif CENTRAL and central_source(app) == 'main' and not same_app(revision, fetch_central()):
        notify(release['source_sha'], '자동 복구 보류', '중앙 배포본이 변경되었습니다.')
        return True
    elif not re.fullmatch('[a-f0-9]{40}', revision or '') or release_at(revision) != release:
        notify(release['source_sha'], '자동 복구 보류', '실패 요청과 Argo CD의 배포 기록이 다릅니다.')
        return True
    was_pending = pending.exists()
    monitor(state, app, notify)
    # 새 복구 커밋 게시 후에만 계속 확인한다. 복구 자체가 실패하면 반복하지 않는다.
    return was_pending or not pending.exists()


def process_request(state, notify):
    cd = state / 'cd'
    request = cd / 'recovery-request.json'
    deadline = time.monotonic() + 3600
    while request.exists():
        events = []
        finished = False
        # Argo CD 조회가 느려도 PreSync/PostSync의 잠금 획득을 방해하지 않는다.
        release = validate(read(request))
        try:
            app = json.loads(kube('-n', 'argocd', 'get', 'application', 'happygallery', '-o', 'json'))
            with locked(cd / '.lock'), locked(state / 'releases/.deploy.lock'):
                if read(request) != release:
                    continue
                finished = check_event(state, release, app, lambda *event: events.append(event))
                if finished:
                    request.unlink()
        except BlockingIOError:
            pass
        except (RuntimeError, KeyError, ValueError) as error:
            print('복구 상태 조회 재시도:', type(error).__name__, file=sys.stderr)
        for event in events:
            notify(*event)
        if finished:
            return
        if time.monotonic() >= deadline:
            notify(release['source_sha'], '자동 복구 지연', '동기화 종료를 확인하지 못했습니다. 운영자 확인 필요')
            with locked(cd / '.lock'):
                if read(request) == release:
                    request.unlink()
            return
        time.sleep(15)


def main():
    state = Path.home() / '.local/state/happygallery'
    cd = state / 'cd'

    def notify(revision, title, message):
        from alert_delivery import send_notification
        stamp = cd / 'recovery-notified'
        key = revision + ' ' + title
        if stamp.exists() and stamp.read_text() == key:
            return
        try:
            send_notification('/etc/happygallery/recovery-smtp.env', '/etc/happygallery/recovery-alert.env',
                              'happyGallery ' + title, f'{message}\nGitOps {revision}')
        except Exception:
            sys.exit('복구 알림 전송 실패. 알림 설정과 연결을 확인하세요.')
        atomic_write(stamp, key)

    process_request(state, notify)


if __name__ == '__main__':
    main()
