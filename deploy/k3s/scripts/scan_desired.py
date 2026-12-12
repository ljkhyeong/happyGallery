"""GitOps에 선언된 앱 digest와 인프라 이미지 참조를 재빌드 없이 검사한다."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from gitops_release import BRANCH, validate
from ops_common import git
from runtime_images_from_manifest import references
from trivy_issues import redact


def targets():
    revision = git('.', 'rev-parse', f'refs/remotes/origin/{BRANCH}')
    release = validate(json.loads(git('.', 'show', revision + ':production/release.json')))
    images = {'gitops-' + name: f'ghcr.io/ljkhyeong/happygallery-{name}@' + release[name + '_digest']
              for name in ('app', 'frontend')}
    with tempfile.TemporaryDirectory() as directory:
        manifest = Path(directory) / 'manifests.yaml'
        manifest.write_text(git('.', 'show', revision + ':production/manifests.yaml'))
        images.update({'infra-' + key.lower(): ref for key, ref in references(manifest)})
    return revision, images


def scan(folder):
    revision, images = targets()
    folder.mkdir(exist_ok=True)
    outcomes = {}
    for name, image in images.items():
        report = folder / f'raw-{name}.json'
        print(f'{name} 검사 {image}', flush=True)
        result = subprocess.run(['trivy', 'image', '--image-src', 'remote', '--timeout', '4m',
                                 '--scanners', 'vuln,secret', '--severity', 'HIGH,CRITICAL',
                                 '--exit-code', '10', '--exit-on-eol', '10', '--format', 'json',
                                 '--output', str(report), image])
        try:
            redact(report)
            if not report.is_file():
                outcomes[name] = 'error'
                continue
            report.rename(folder / f'trivy-{name}.json')
        except (ValueError, KeyError, TypeError, AttributeError):
            outcomes[name] = 'error'
            continue
        outcomes[name] = {0: 'success', 10: 'failure'}.get(result.returncode, 'error')
    status = {'schema': 1, 'run_id': os.environ['GITHUB_RUN_ID'], 'source_sha': os.environ['GITHUB_SHA'],
              'revision': revision, 'outcomes': outcomes}
    (folder / 'trivy-scan-status.json').write_text(json.dumps(status))
    return int(any(value != 'success' for value in outcomes.values()))


if __name__ == '__main__':
    sys.exit(scan(Path(sys.argv[1])))
