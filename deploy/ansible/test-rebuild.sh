#!/usr/bin/env bash
set -euo pipefail
[[ -f /.dockerenv && "$PWD" == /test && ! -e /etc/happygallery && ! -e /usr/local/bin/k3s ]]
cd deploy/ansible
play=(sudo -u ronaldo -H /venv/bin/ansible-playbook -c local site.yml --tags rebuild)
if "${play[@]}" -i inventory.yml >/tmp/wrong 2>&1; then exit 1; fi
grep -q 'rebuild-inventory.yml' /tmp/wrong || { cat /tmp/wrong; exit 1; }
# Docker에는 systemd와 외부 저장소가 없다. 설치 자료와 외부 서비스만 대체한다.
cat >/tmp/k3s <<'MOCK'
#!/bin/bash
echo "$*" >>/tmp/cluster-log
case "$*" in
  'secrets-encrypt status') echo 'Encryption Status: Enabled';;
  'kubectl get nodes --no-headers') echo 'node Ready';;
  *'get pods'*) echo 'traefik Running';;
  *'get crd'*) exit 1;;
  *'create namespace'*) echo 'namespace';;
  *'apply -f -') cat >/dev/null;;
  *'apply --server-side'*) test -f /tmp/allow-argocd;;
esac
MOCK
echo 'test "$INSTALL_K3S_SKIP_DOWNLOAD" = true' >/tmp/install.sh
touch /tmp/{cert-manager,argocd}.yaml
python3 - <<'PY'
import yaml, hashlib
from pathlib import Path
for name in ['preflight.yml', 'rebuild.yml']:
    p = Path(name)
    tasks = yaml.safe_load(p.read_text())
    if name == 'preflight.yml':
        tasks[0]['ansible.builtin.assert']['that'] = [v for v in tasks[0]['ansible.builtin.assert']['that'] if 'ansible_facts.' not in v]
        tasks[1]['block'] = [t for t in tasks[1]['block'] if 'ansible.builtin.apt' not in t]
    else:
        tasks = [t for t in tasks if 'ansible.builtin.systemd_service' not in t and 'ansible.builtin.git' not in t]
        for t in tasks:
            if 'ansible.builtin.get_url' in t:
                for f in t['loop']:
                    path = Path('/tmp', f['file'])
                    f.update(url=path.as_uri(), sha=hashlib.sha256(path.read_bytes()).hexdigest())
    p.write_text(yaml.safe_dump(tasks, allow_unicode=True))
PY
play+=(-i rebuild-inventory.yml)
mkdir -p /etc/rancher/k3s
if "${play[@]}" >/tmp/existing 2>&1; then exit 1; fi
grep -q '/etc/rancher/k3s' /tmp/existing || { cat /tmp/existing; exit 1; }
[[ ! -e /root/.happygallery-rebuilding ]]
rmdir /etc/rancher/k3s
if "${play[@]}" >/tmp/first 2>&1; then exit 1; fi
[[ -f /root/.happygallery-rebuilding && -f /tmp/cluster-log ]] || { tail -35 /tmp/first; exit 1; }
grep -q 'apply --server-side' /tmp/cluster-log
touch /tmp/allow-argocd
"${play[@]}"
[[ ! -e /root/.happygallery-rebuilding && ! -e /etc/systemd/system/happygallery-schedule.timer ]]
grep -q 'rollout status statefulset/argocd-application-controller' /tmp/cluster-log
! grep -q 'application.yaml' /tmp/cluster-log
test -f /opt/happygallery-install/deploy/k3s/scripts/backup-mysql.sh
test -x /usr/local/libexec/happygallery-kubectl
test "$(stat -c %a /etc/rancher/k3s/config.yaml)" = 600
/venv/bin/ansible-playbook -i rebuild-inventory.yml prepare-restore.yml --syntax-check
python3 - <<'PY'
import hashlib
import json
from pathlib import Path
import runpy
from unittest.mock import patch
module = runpy.run_path('prepare-restore.py')
path = Path('/tmp/manifests.yaml')
path.write_bytes(b'\n---\n'.join(p.read_bytes() for p in sorted(Path('../k3s/base').glob('[a-z]*.yaml'))))
Path(str(path) + '.sha256').write_text(hashlib.sha256(path.read_bytes()).hexdigest())
calls = []
def kubectl(*args, payload=None):
    calls.append((args, payload))
    return ''
with patch.dict(module['prepare'].__globals__, kube=kubectl):
    module['prepare'](path)
items = json.loads(next(data for args, data in calls if data and '--dry-run=server' not in args))['items']
assert not any(d['kind'] in ('Ingress', 'Job') for d in items)
assert {d['metadata']['name']: d['spec']['replicas'] for d in items if d['kind'] in ('StatefulSet', 'Deployment')} == {
    'app': 0, 'frontend': 0, 'worker': 0, 'mysql': 1, 'redis': 1}
with patch.dict(module['prepare'].__globals__, kube=lambda *a: 'application/happygallery'):
    try:
        module['prepare'](path)
    except ValueError:
        pass
    else:
        raise AssertionError('기존 배포 덮어쓰기 허용')
PY
