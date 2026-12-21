"""검증된 이미지 digest로 Argo CD 선언과 배포 요청을 만든다."""
import os
from pathlib import Path
import re
import sys
import yaml
from ops_common import dig, documents, fingerprint, json_text, run

KEYS = {'source_sha', 'app_digest', 'frontend_digest', 'acme_email', 'manifest_sha256'}
BRANCH = 'gitops-production'


def manifest_digest(path):
    return fingerprint(sorted(documents(path), key=lambda doc: (doc['apiVersion'], doc['kind'], dig(doc, 'metadata', 'namespace') or '', doc['metadata']['name'])))


def validate(release):
    if not isinstance(release, dict) or release.keys() != KEYS:
        raise ValueError('GitOps release 필드가 다릅니다.')
    if not re.fullmatch('[a-f0-9]{40}', str(release['source_sha'])):
        raise ValueError('40자리 소스 SHA가 필요합니다.')
    for key in ('app_digest', 'frontend_digest'):
        if not re.fullmatch('sha256:[a-f0-9]{64}', str(release[key])):
            raise ValueError('잘못된 ' + key)
    if not re.fullmatch('[a-f0-9]{64}', str(release['manifest_sha256'])):
        raise ValueError('잘못된 manifest 해시')
    if not re.fullmatch(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}', str(release['acme_email'])):
        raise ValueError('잘못된 ACME 이메일')
    return release


def hook(phase, release):
    return {'apiVersion': 'batch/v1', 'kind': 'Job',
        'metadata': {'name': 'happygallery-gitops-' + phase, 'namespace': 'happygallery', 'annotations': {
            'argocd.argoproj.io/hook': {'prepare': 'PreSync', 'complete': 'PostSync', 'failed': 'SyncFail'}[phase],
            'argocd.argoproj.io/hook-delete-policy': 'BeforeHookCreation,HookSucceeded'}},
        'spec': {'backoffLimit': 0, 'activeDeadlineSeconds': 3300, 'template': {'spec': {
            'restartPolicy': 'Never', 'automountServiceAccountToken': False,
            'securityContext': {'runAsNonRoot': True, 'runAsUser': 101, 'runAsGroup': 101, 'seccompProfile': {'type': 'RuntimeDefault'}},
            'containers': [{'name': 'control', 'image': 'ghcr.io/ljkhyeong/happygallery-frontend@' + release['frontend_digest'],
                'imagePullPolicy': 'IfNotPresent', 'command': ['node', '-e', Path(__file__).with_name('gitops_hook.js').read_text()],
                'env': [{'name': 'GITOPS_REQUEST', 'value': json_text({**release, 'phase': phase})}],
                'resources': {'requests': {'cpu': '10m', 'memory': '32Mi'}, 'limits': {'cpu': '100m', 'memory': '64Mi'}},
                'securityContext': {'allowPrivilegeEscalation': False, 'readOnlyRootFilesystem': True, 'capabilities': {'drop': ['ALL']}},
                'volumeMounts': [{'name': 'control', 'mountPath': '/control', 'readOnly': True}]}],
            'volumes': [{'name': 'control', 'hostPath': {'path': '/run/happygallery-gitops', 'type': 'Directory'}}]}}}}


def generate(output, environment=None):
    environment = os.environ if environment is None else environment
    release = validate({'source_sha': environment['GITHUB_SHA'], 'app_digest': environment['APP_REGISTRY_DIGEST'],
                        'frontend_digest': environment['FRONTEND_REGISTRY_DIGEST'], 'acme_email': environment['ACME_EMAIL'], 'manifest_sha256': '0' * 64})
    render_env = {'PUBLIC_HOST': 'happy-gallery.com', 'ACME_EMAIL': release['acme_email'],
                  'APP_IMAGE': 'ghcr.io/ljkhyeong/happygallery-app:' + release['source_sha'],
                  'FRONTEND_IMAGE': 'ghcr.io/ljkhyeong/happygallery-frontend:' + release['source_sha'],
                  'APP_IMAGE_DIGEST': release['app_digest'], 'FRONTEND_IMAGE_DIGEST': release['frontend_digest'], 'IMAGE_TAG': release['source_sha']}
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    manifest = output / 'manifests.yaml'
    run('bash', str(Path(__file__).with_name('render-manifests.sh')), str(manifest), env=render_env)
    release['manifest_sha256'] = manifest_digest(manifest)
    docs = documents(manifest)
    for doc in docs:
        annotations = doc['metadata'].setdefault('annotations', {})
        if doc['kind'] == 'Deployment' and doc['metadata']['name'] == 'app':
            from sync_host_tools import ANNOTATION, SETTINGS, collect, digest
            files = collect(Path(__file__).resolve().parents[1])
            if SETTINGS not in files:
                raise ValueError('백업 예약 설정 누락')
            annotations[ANNOTATION] = digest(files)
        if doc['kind'] in ('Namespace', 'PersistentVolumeClaim', 'StorageClass', 'ClusterIssuer', 'StatefulSet'):
            annotations['argocd.argoproj.io/sync-options'] = 'Prune=false,Delete=false'
        wave = {'app': 0, 'frontend': 5}.get(doc['metadata']['name'], -10)
        if doc['kind'] == 'Deployment' and doc['metadata']['name'] == 'worker':
            wave = 1 if doc['spec']['replicas'] else -1
        annotations['argocd.argoproj.io/sync-wave'] = str(wave)
    manifest.write_text(yaml.safe_dump_all(docs, explicit_start=True, allow_unicode=True, sort_keys=False))
    (output / 'hooks.yaml').write_text(yaml.safe_dump_all([hook(phase, release) for phase in ('prepare', 'complete', 'failed')], explicit_start=True, allow_unicode=True, sort_keys=False))
    (output / 'release.json').write_text(json_text(release, pretty=True) + '\n')
    return release


if __name__ == '__main__':
    try:
        generate(sys.argv[1])
    except Exception as error:
        sys.exit(f'오류: {error}')
