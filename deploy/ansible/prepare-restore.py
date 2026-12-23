"""신뢰한 백업의 복원 대상만 새 클러스터에 생성한다. 기존 리소스는 덮어쓰지 않는다."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import yaml

TARGETS = {
    'StorageClass': {'local-path-retain'},
    'PersistentVolumeClaim': {'app-media'},
    'ConfigMap': {'app-config'},
    'Service': {'mysql', 'redis', 'app', 'frontend'},
    'StatefulSet': {'mysql'},
    'Deployment': {'redis', 'app', 'frontend', 'worker'},
}


def resources(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != Path(str(path) + '.sha256').read_text().split()[0]:
        raise ValueError('복구 manifest 체크섬 불일치')
    selected = {}
    for doc in yaml.safe_load_all(data):
        if not doc:
            continue
        kind, meta = doc['kind'], doc['metadata']
        name = meta['name']
        if name not in TARGETS.get(kind, ()):
            continue
        if (kind, name) in selected or meta.get('namespace', 'happygallery') != 'happygallery':
            raise ValueError('복구 대상 중복 또는 namespace 불일치')
        if kind == 'Service' and doc['spec'].get('type', 'ClusterIP') != 'ClusterIP':
            raise ValueError('외부 공개 서비스는 생성할 수 없습니다.')
        if kind in ('Deployment', 'StatefulSet'):
            doc['spec']['replicas'] = int(name in ('redis', 'mysql'))
        selected[kind, name] = doc
    required = {(k, n) for k, names in TARGETS.items() for n in names if n != 'worker'}
    if not required.issubset(selected):
        raise ValueError('복구 대상 누락: ' + str(required - selected.keys()))
    return [selected[k, n] for k in TARGETS for n in sorted(TARGETS[k]) if (k, n) in selected]


def kube(*args, payload=None):
    return subprocess.run(['/usr/local/libexec/happygallery-kubectl', *args],
                          input=payload, text=True, stdout=subprocess.PIPE, check=True).stdout.strip()


def prepare(path):
    docs = resources(path)
    ns = ('-n', 'happygallery')
    if (kube('-n', 'argocd', 'get', 'application/happygallery', '--ignore-not-found', '-o', 'name')
            or kube(*ns, 'get', 'deploy,sts,pods,pvc,ingress,jobs,cronjobs', '-o', 'name')):
        raise ValueError('기존 배포나 데이터가 있는 클러스터입니다.')
    kube(*ns, 'get', 'secret', 'happygallery-mysql', 'happygallery-redis', 'happygallery-app', '-o', 'name')
    payload = json.dumps({'apiVersion': 'v1', 'kind': 'List', 'items': docs})
    kube(*ns, 'create', '--dry-run=server', '-f', '-', payload=payload)
    kube(*ns, 'create', '-f', '-', payload=payload)
    for target in ('statefulset/mysql', 'deployment/redis'):
        kube(*ns, 'rollout', 'status', target, '--timeout=8m')


if __name__ == '__main__':
    prepare(Path(sys.argv[1]))
