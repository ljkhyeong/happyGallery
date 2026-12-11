"""렌더링된 운영 manifest와 배포 스크립트의 기존 안전 조건을 검사한다."""
import json
from pathlib import Path
import re
import sys
from ops_common import dig, documents


def require(condition, message):
    if not condition:
        raise ValueError(message)


def select(docs, kind, name):
    return next((doc for doc in docs if doc.get('kind') == kind and dig(doc, 'metadata', 'name') == name), None)


def explicit_env(container):
    return {entry['name']: entry.get('value') for entry in container.get('env', [])}


def runtime(manifest, refs, inventory):
    references = [line.split('\t') for line in Path(refs).read_text().splitlines()]
    rows = [line.split('\t') for line in Path(inventory).read_text().splitlines()]
    require(len({row[0] for row in references}) == len(references), 'runtime image 참조 key가 중복됐습니다.')
    require([row[:2] for row in rows] == references, 'runtime image inventory가 참조와 다릅니다.')
    require(all(len(row) == 3 and re.fullmatch('sha256:[a-f0-9]{64}', row[2]) for row in rows), 'runtime image inventory digest가 올바르지 않습니다.')
    images = [container['image'] for doc in documents(manifest) if doc['kind'] in ('Deployment', 'StatefulSet') and dig(doc, 'metadata', 'name') not in ('app', 'worker', 'frontend', 'frontend-assets') for container in dig(doc, 'spec', 'template', 'spec', 'containers') or []]
    require(sorted(row[1] for row in references) == sorted(images), 'manifest parser가 runtime workload image를 빠뜨렸습니다.')


def rendered(manifest, alerts, system, funnel):
    docs = documents(manifest)
    require(all(isinstance(doc, dict) and doc.get('apiVersion') and doc.get('kind') for doc in docs), 'apiVersion/kind가 없는 문서가 있습니다.')
    require(not any(doc['kind'] == 'Secret' for doc in docs), '평문 Secret manifest를 만들 수 없습니다.')
    require(dig(select(docs, 'ConfigMap', 'prometheus-alerts'), 'data', 'alerts.yml') == Path(alerts).read_text(), 'k3s Prometheus 경보가 canonical 원본과 다릅니다.')
    for name, path in [('system.json', system), ('funnel.json', funnel)]:
        require(dig(select(docs, 'ConfigMap', 'grafana-dashboards'), 'data', name) == Path(path).read_text(), 'k3s Grafana 대시보드가 canonical 원본과 다릅니다.')
    headers = [key for doc in docs if doc['kind'] == 'Middleware' for key in (dig(doc, 'spec', 'headers', 'customResponseHeaders') or {})]
    require(not any(key.lower().startswith('content-security-policy') for key in headers), 'CSP는 frontend SSR 서버 한 곳에서만 설정해야 합니다.')
    ingresses = [doc for doc in docs if doc['kind'] == 'Ingress']
    rules = [rule for doc in ingresses for rule in dig(doc, 'spec', 'rules') or []]
    paths = [path for rule in rules for path in dig(rule, 'http', 'paths') or []]
    require(not any(path['path'].startswith('/actuator') for path in paths), 'Ingress가 Actuator를 외부에 노출합니다.')
    app_paths = [path for path in paths if dig(path, 'backend', 'service', 'name') == 'app']
    require(app_paths and all(dig(path, 'backend', 'service', 'port', 'name') == 'http' for path in app_paths), 'Ingress의 app backend는 8080 http port만 사용해야 합니다.')
    services = [doc for doc in docs if doc['kind'] == 'Service']
    require(not any(dig(doc, 'spec', 'type') in ('NodePort', 'LoadBalancer') for doc in services), '직접 공개 Service가 있습니다.')
    for name, port in [('app', 8080), ('app-management', 8081)]:
        require([entry['port'] for entry in dig(select(docs, 'Service', name), 'spec', 'ports') or []] == [port], f'{name} Service는 {port}만 제공해야 합니다.')
    for name in ('app', 'frontend'):
        container = dig(select(docs, 'Deployment', name), 'spec', 'template', 'spec', 'containers', 0)
        require(container is not None and re.search('@sha256:[a-f0-9]{64}$', container.get('image', '')), 'app/frontend 이미지는 sha256 digest로 고정해야 합니다.')
    require(len({rule['host'] for rule in rules if rule.get('host')}) == 1, 'Ingress 공개 host는 하나여야 합니다.')
    frontend = dig(select(docs, 'Deployment', 'frontend'), 'spec', 'template', 'spec', 'containers', 0)
    require(explicit_env(frontend).get('INTERNAL_API_ORIGIN') == 'http://app:8080', 'frontend SSR의 내부 API가 명시적 env로 고정되지 않았습니다.')
    indexnow = next((entry for entry in frontend.get('env', []) if entry['name'] == 'INDEXNOW_KEY'), None)
    require(dig(indexnow, 'valueFrom', 'secretKeyRef') == {'name': 'happygallery-app', 'key': 'INDEXNOW_KEY', 'optional': True} and not frontend.get('envFrom'), 'frontend IndexNow 키는 선택적 Secret 키 하나만 참조해야 합니다.')
    for name, storage in [('app-media', '5Gi'), ('prometheus-data', '5Gi'), ('alertmanager-data', '1Gi'), ('grafana-data', '2Gi')]:
        pvc = select(docs, 'PersistentVolumeClaim', name)
        require(dig(pvc, 'spec', 'storageClassName') == 'local-path-retain' and dig(pvc, 'spec', 'accessModes') == ['ReadWriteOnce'] and dig(pvc, 'spec', 'resources', 'requests', 'storage') == storage, f'{name} PVC가 local-path-retain {storage} ReadWriteOnce가 아닙니다.')
    app = select(docs, 'Deployment', 'app')
    container = dig(app, 'spec', 'template', 'spec', 'containers', 0)
    expected = {'HAPPYGALLERY_RUNTIME_MODE': 'production', 'SPRING_PROFILES_ACTIVE': 'prod', 'RATE_LIMIT_ENABLED': 'true', 'SESSION_SECURE_COOKIE': 'true', 'MANAGEMENT_PORT': '8081', 'FORWARD_HEADERS_STRATEGY': 'native', 'ACTUATOR_HEALTH_SHOW_DETAILS': 'never'}
    require(all(explicit_env(container).get(key) == value for key, value in expected.items()), 'app의 운영 profile과 보안 불변식이 명시적 env로 고정되지 않았습니다.')
    data = select(docs, 'ConfigMap', 'app-config')['data']
    require(all(re.fullmatch('[1-9][0-9]*', str(data.get(key, ''))) for key in ('GUEST_TOKEN_EXPIRY_HOURS', 'GUEST_TOKEN_RECOVERY_EXPIRY_HOURS')), '비회원 토큰 TTL은 양의 정수 시간이어야 합니다.')
    mount = next((entry for entry in container.get('volumeMounts', []) if entry['name'] == 'media'), None)
    volume = next((entry for entry in dig(app, 'spec', 'template', 'spec', 'volumes') or [] if entry['name'] == 'media'), None)
    require(dig(mount, 'mountPath') == '/var/lib/happygallery/media' and dig(volume, 'persistentVolumeClaim', 'claimName') == 'app-media', 'app-media PVC가 app의 미디어 저장 경로에 연결되지 않았습니다.')
    for name in ('redis', 'prometheus', 'alertmanager', 'grafana'):
        doc = select(docs, 'Deployment', name)
        require(dig(doc, 'spec', 'replicas') == 1 and dig(doc, 'spec', 'strategy', 'type') == 'Recreate', '상태를 가진 단일 인스턴스 Deployment는 Recreate 전략이어야 합니다.')
    grafana_env = explicit_env(dig(select(docs, 'Deployment', 'grafana'), 'spec', 'template', 'spec', 'containers', 0))
    require(all(grafana_env.get(key) == value for key, value in {'GF_AUTH_ANONYMOUS_ENABLED': 'true', 'GF_AUTH_ANONYMOUS_ORG_ROLE': 'Viewer', 'GF_AUTH_DISABLE_LOGIN_FORM': 'true'}.items()), 'Grafana는 cluster 내부 Viewer 전용이어야 합니다.')
    require(not any(dig(doc, 'metadata', 'namespace') for doc in docs if doc['kind'] in ('Namespace', 'StorageClass', 'ClusterIssuer')), 'cluster-scoped 리소스에 namespace가 있습니다.')
    policies = {doc['metadata']['name']: doc for doc in docs if doc['kind'] == 'NetworkPolicy'}
    for name in ('allow-ingress-to-app', 'allow-ingress-to-frontend', 'allow-acme-http01-solver'):
        peers = [peer for rule in policies[name]['spec']['ingress'] for peer in rule.get('from', []) if dig(peer, 'namespaceSelector', 'matchLabels', 'kubernetes.io/metadata.name') == 'kube-system']
        require(peers and all(dig(peer, 'podSelector', 'matchLabels', 'app.kubernetes.io/name') == 'traefik' for peer in peers), f'{name}이 kube-system 전체 Pod를 허용합니다.')
    frontend_rules = [rule for rule in policies['allow-ingress-to-app']['spec']['ingress'] if any(dig(peer, 'podSelector', 'matchLabels', 'app.kubernetes.io/name') == 'frontend' for peer in rule.get('from', []))]
    require(len(frontend_rules) == 1 and len(frontend_rules[0].get('from', [])) == 1 and not frontend_rules[0]['from'][0].get('namespaceSelector') and frontend_rules[0].get('ports') == [{'protocol': 'TCP', 'port': 8080}], 'app ingress는 frontend Pod의 TCP 8080 접근만 명시적으로 허용해야 합니다.')
    for name, expected_names, port in [('allow-app-to-mysql', ['app', 'worker', 'key-rotation'], 3306), ('allow-app-to-redis', ['app', 'worker', 'key-rotation'], 6379), ('allow-grafana-to-prometheus', ['grafana'], 9090)]:
        ingress = policies[name]['spec'].get('ingress', [])
        names = [dig(peer, 'podSelector', 'matchLabels', 'app.kubernetes.io/name') for rule in ingress for peer in rule.get('from', [])]
        if name == 'allow-grafana-to-prometheus':
            names = list(dict.fromkeys(names))
        require(sorted(item for item in names if item) == sorted(expected_names), f'{name} 허용 Pod가 다릅니다.')
        require({entry['port'] for rule in ingress for entry in rule.get('ports', [])} == {port}, f'{name} 허용 포트가 다릅니다.')
    worker = select(docs, 'Deployment', 'worker')
    if worker:
        replicas = dig(worker, 'spec', 'replicas')
        require(type(replicas) is int and replicas in (0, 1), 'Worker replica는 0 또는 1이어야 합니다.')
        worker_container = dig(worker, 'spec', 'template', 'spec', 'containers', 0)
        worker_env = explicit_env(worker_container)
        require(worker_container['image'] == container['image'], 'API/Worker는 같은 app digest여야 합니다.')
        require(explicit_env(container).get('APP_BACKGROUND_ENABLED') == ('false' if replicas else 'true'), 'API/Worker 실행 역할이 서로 맞지 않습니다.')
        require(worker_env.get('APP_BACKGROUND_ENABLED') == 'true' and worker_env.get('SERVER_PORT') == '-1', 'Worker는 업무 배치와 관리 포트만 실행해야 합니다.')
        require(worker_env.get('SPRING_FLYWAY_ENABLED') == 'false', 'Flyway는 API가 먼저 수행해야 합니다.')
        require(worker_env.get('DB_HIKARI_MAXIMUM_POOL_SIZE') == '4', 'Worker DB 커넥션 예산이 다릅니다.')
        require(dig(worker, 'spec', 'strategy', 'type') == 'Recreate', 'Worker는 Recreate로 교체합니다.')
        require(dig(worker, 'spec', 'template', 'spec', 'automountServiceAccountToken') is False, 'Worker는 API token을 받지 않습니다.')
        require(worker_container.get('ports') == [{'name': 'management', 'containerPort': 8081}], 'Worker에 업무 HTTP 포트가 있습니다.')
    print(f'YAML 문서 {len(docs)}개 파싱 완료')


def rotation(path):
    job = documents(path)[0]
    require(job.get('kind') == 'Job', '데이터 키 회전 Job YAML을 추출하지 못했습니다.')
    template = job['spec']['template']
    require(dig(template, 'metadata', 'labels', 'app.kubernetes.io/name') == 'key-rotation', '데이터 키 회전 Job label이 올바르지 않습니다.')
    container = template['spec']['containers'][0]
    require(re.search('@sha256:[a-f0-9]{64}$', container['image']), '데이터 키 회전 Job 이미지가 digest로 고정되지 않았습니다.')
    env = {entry['name']: entry for entry in container['env']}
    require(all(env.get(name, {}).get('value') == '0' for name in ('SERVER_PORT', 'MANAGEMENT_PORT')), '데이터 키 회전 Job 포트는 0이어야 합니다.')
    require('SPRING_MAIN_WEB_APPLICATION_TYPE' not in env, '데이터 키 회전 Job은 servlet 보안 context를 유지해야 합니다.')
    require(env.get('KEY_ROTATION_ENABLED', {}).get('value') == 'true', '데이터 키 회전 Job의 실행 플래그가 true가 아닙니다.')
    keys = 'FIELD_ENCRYPTION_KEY_ID ENCRYPT_KEY HMAC_KEY PREVIOUS_ENCRYPT_KEYS PREVIOUS_HMAC_KEYS GUEST_TOKEN_HMAC_SECRET GUEST_TOKEN_PREVIOUS_HMAC_SECRET KEY_ROTATION_SOURCE_KEY_ID'.split()
    require(all(dig(env.get(key), 'valueFrom', 'secretKeyRef', 'name') == 'happygallery-data-key-rotation' for key in keys), '데이터 키 회전 Job의 키 Secret 참조가 누락됐습니다.')


def scripts(directory):
    directory = Path(directory)
    checks = json.loads((directory.parent / 'script-checks.json').read_text())
    for check in checks:
        content = (directory / check['file']).read_text()
        matched = bool(re.search(check['value'], content, re.S)) if check['kind'] == 'regex' else check['value'] in content
        require(matched == check['present'], check['message'])
    create = (directory / 'create-secrets.sh').read_text()
    for key in 'FIELD_ENCRYPTION_KEY_ID ENCRYPT_KEY HMAC_KEY PREVIOUS_ENCRYPT_KEYS PREVIOUS_HMAC_KEYS GUEST_TOKEN_HMAC_SECRET GUEST_TOKEN_PREVIOUS_HMAC_SECRET'.split():
        require('guard_data_key_change ' + key in create, f'{key}의 일반 Secret 교체 차단이 없습니다.')
    finalize = (directory / 'finalize-data-key-rotation.sh').read_text()
    require('pending_admin_totp_secrets' in finalize and 'totp_secret_enc' in finalize, 'previous 키 finalize가 관리자 TOTP 암호문 키 전환을 검사하지 않습니다.')
    for name in ('backup-mysql.sh', 'backup-data-online.sh'):
        require(not re.search('scale deployment/app|check_mysql_database', (directory / name).read_text()), '온라인 백업이 app replica나 운영 테이블을 잠그는 검사를 변경합니다.')
    rollout = (directory / 'rolling-support.sh').read_text()
    require(re.search(r'ln -sfn "\$release_dir" "\$state_root/current"\n\s*"\$SCRIPT_DIR/verify\.sh"', rollout), '공개 점검 전에 현재 release 기록을 확정해야 합니다.')
    journal = 'journalctl -u happygallery-backup.service --since -40min --no-pager -o cat'
    require('sudo -n -- ' + journal in (directory / 'deploy.sh').read_text() and '/usr/bin/' + journal in (directory.parent / 'examples/cd-sudoers.example').read_text(), '백업 실패 journal 인수가 deploy.sh와 CD sudoers 예시에서 다릅니다.')
    verify = (directory / 'verify.sh').read_text()
    h1 = re.search(r"grep -Eq '([^']*해피갤러리[^']*)'", verify)
    require(h1 is not None and 'new RegExp("' + h1[1] + '")' in (directory / '../../../frontend/tests/e2e/ssr-root-document.spec.ts').read_text(), '홈 H1 점검 조건이 운영 verify.sh와 CI smoke에서 다릅니다.')
    for name in ('happygallery-backup.timer.example', 'happygallery-backup-watchdog.service.example', 'happygallery-backup-watchdog.timer.example'):
        require(not (directory.parent / 'systemd' / name).exists(), '배포 전용 정책에 사용하지 않는 systemd 예시가 남아 있습니다: ' + name)


def ddns(path):
    docs = documents(path)
    require(not any(doc['kind'] in ('Secret', 'Service', 'Ingress') for doc in docs), 'DDNS에 공개 서비스나 평문 Secret을 추가할 수 없습니다.')
    deployment = next(doc for doc in docs if doc['kind'] == 'Deployment')
    pod = deployment['spec']['template']['spec']
    container = pod['containers'][0]
    env = explicit_env(container)
    require(env.get('IP4_DOMAINS') == 'happy-gallery.com' and 'DOMAINS' not in env and 'IP6_DOMAINS' not in env and env.get('IP6_PROVIDER') == 'none' and env.get('PROXIED') == 'false' and env.get('DELETE_ON_STOP') == 'false', 'DDNS 관리 범위는 happy-gallery.com의 IPv4 DNS only여야 합니다.')
    require(env.get('CLOUDFLARE_API_TOKEN_FILE') == '/run/secrets/cloudflare/token' and 'CLOUDFLARE_API_TOKEN' not in env and any(dig(volume, 'secret', 'secretName') == 'cloudflare-ddns' for volume in pod['volumes']), 'DDNS API 토큰은 Secret 파일로만 주입해야 합니다.')
    require(re.search('@sha256:[a-f0-9]{64}$', container['image']), 'DDNS 이미지 digest가 고정되지 않았습니다.')
    require(not pod.get('hostNetwork') and pod.get('automountServiceAccountToken') is False, 'DDNS가 호스트 네트워크 또는 Kubernetes API 권한을 사용합니다.')
    require(next(doc for doc in docs if doc['kind'] == 'NetworkPolicy')['spec'].get('ingress') == [], 'DDNS 외부 수신 차단 정책이 없습니다.')


if __name__ == '__main__':
    try:
        {'runtime': runtime, 'rendered': rendered, 'rotation': rotation, 'scripts': scripts, 'ddns': ddns}[sys.argv[1]](*sys.argv[2:])
    except Exception as error:
        sys.exit(str(error))
