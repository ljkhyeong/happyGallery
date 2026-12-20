"""Shell·CI에서 사용하는 짧은 JSON·백업 메타데이터 검사를 모은 CLI."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
import sys
from ops_common import dig, documents, json_text


def stamp(value):
    return datetime.strptime(value, '%Y%m%dT%H%M%SZ').replace(tzinfo=timezone.utc)


def command(name, args):
    if name == 'background-mode':
        mode = json.loads((Path(__file__).resolve().parents[1] / 'background-mode.json').read_text())
        if not isinstance(mode, dict) or mode.keys() != {'enabled'} or type(mode['enabled']) is not bool:
            raise ValueError('background-mode.json에는 enabled boolean 하나만 지정합니다.')
        print('true' if mode['enabled'] else 'false')
    elif name in ('worker-replicas', 'release-workloads', 'api-background'):
        docs = documents(args[0])
        workers = [doc for doc in docs if doc.get('kind') == 'Deployment' and dig(doc, 'metadata', 'name') == 'worker']
        if len(workers) > 1:
            raise ValueError('Worker Deployment가 중복됐습니다.')
        replicas = dig(workers[0], 'spec', 'replicas') if workers else 0
        if type(replicas) is not int or replicas not in (0, 1):
            raise ValueError('Worker는 0 또는 1 replica여야 합니다.')
        if name == 'worker-replicas':
            print(replicas)
        elif name == 'api-background':
            print('false' if replicas else 'true')
        else:
            print('app frontend' + (' worker' if replicas else ''))
    elif name == 'realpath':
        print(Path(args[0]).resolve(strict=True))
    elif name == 'manifest-digest':
        from gitops_release import manifest_digest
        print(manifest_digest(args[0]))
    elif name == 'workload-image':
        from rolling_release import workload
        print(dig(workload(documents(args[0]), args[1]), 'spec', 'template', 'spec', 'containers', 0, 'image'))
    elif name == 'json-array':
        if not isinstance(json.loads(Path(args[0]).read_text()), list):
            raise ValueError('JSON 배열이 아닙니다.')
    elif name == 'json-unauthorized':
        body = json.loads(Path(args[0]).read_text())
        if not isinstance(body, dict) or body.get('code') != 'UNAUTHORIZED':
            raise ValueError('UNAUTHORIZED JSON 오류가 아닙니다.')
    elif name == 'registry-digest':
        refs = [value for value in json.load(sys.stdin) if value.startswith(args[0] + '@')]
        if len(refs) != 1:
            raise ValueError('registry digest가 모호합니다.')
        print(refs[0].split('@', 1)[1])
    elif name == 'check-registry-image':
        image = json.loads(Path(args[0]).read_text())[0]
        if image.get('Architecture') != 'amd64' or image.get('Os') != 'linux':
            raise ValueError('amd64 Linux 이미지가 아닙니다.')
        labels = dig(image, 'Config', 'Labels') or {}
        if labels.get('org.opencontainers.image.revision') != args[1] or labels.get('org.opencontainers.image.source') != 'https://github.com/ljkhyeong/happyGallery':
            raise ValueError('이미지 commit/source label이 다릅니다.')
        if args[2] not in image.get('RepoDigests', []):
            raise ValueError('다운로드한 registry digest가 다릅니다.')
    elif name == 'unchanged-schema':
        from schema_guard import require_unchanged_schema
        require_unchanged_schema('.', *args)
    elif name == 'backup-window':
        created, earliest = stamp(args[0]), int(args[1])
        now = datetime.now(timezone.utc)
        if not earliest <= created.timestamp() <= now.timestamp():
            raise ValueError('배포용 백업 생성 시각이 허용 범위를 벗어났습니다.')
    elif name == 'backup-latest':
        names = re.findall(r'^happygallery-\d{8}T\d{6}Z\.recovery\.env$', Path(args[0]).read_text(), re.M)
        if not names:
            raise ValueError('R2에 완성된 복구 묶음이 없습니다.')
        latest = max(names)
        age = (datetime.now(timezone.utc) - stamp(latest[13:-13])).total_seconds()
        if not -300 <= age <= 48 * 3600:
            raise ValueError('R2 백업이 48시간보다 오래됐거나 미래 시각입니다.')
        print(latest)
    elif name == 'backup-prune-cache':
        root, current = Path(args[0]), args[1]
        names = sorted((path.name for path in root.iterdir() if re.fullmatch(r'\d{8}T\d{6}Z', path.name)), reverse=True)
        keep = [current, *[name for name in names if name != current][:1]]
        for name in set(names) - set(keep):
            path = root / name
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
    elif name == 'backup-expired':
        days, work = args[0], Path(args[1])
        if not re.fullmatch('[0-9]+', days) or int(days) < 7:
            raise ValueError('보존 기간은 최소 7일인 정수여야 합니다.')
        cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))
        files = (work / 'remote-files').read_text().splitlines()
        markers = [name for name in files if re.fullmatch(r'happygallery-\d{8}T\d{6}Z\.recovery\.env', name)]
        if not markers or stamp(max(markers)[13:-13]) < cutoff:
            raise ValueError('최근 완료된 R2 복구 묶음이 없어 보존 정리를 중단합니다.')
        expired = []
        for name in files:
            match = re.fullmatch(r'happygallery-(\d{8}T\d{6}Z)\.(?:sql\.gz\.age|media\.tar\.gz\.age|recovery\.env)(?:\.sha256)?', name)
            if match and stamp(match[1]) < cutoff:
                expired.append(name)
        for key, marker in [('expired-markers', True), ('expired-payloads', False)]:
            (work / key).write_text('\n'.join(name for name in expired if name.endswith('.recovery.env') == marker))
    elif name == 'silence-payload':
        now = datetime.now(timezone.utc)
        print(json_text({'matchers': [{'name': 'alertname', 'value': 'AppDown', 'isRegex': False, 'isEqual': True}],
            'startsAt': now.isoformat(), 'endsAt': (now + timedelta(minutes=45)).isoformat(),
            'createdBy': 'happygallery-backup.service', 'comment': 'DB와 미디어의 일관 백업을 위한 계획 app 중단'}))
    elif name == 'silence-id':
        value = json.load(sys.stdin).get('silenceID')
        if not isinstance(value, str) or not re.fullmatch('[0-9a-f-]{36}', value):
            raise ValueError('유효한 silence ID가 아닙니다.')
        print(value, end='')
    else:
        raise ValueError('알 수 없는 명령: ' + name)


if __name__ == '__main__':
    try:
        command(sys.argv[1], sys.argv[2:])
    except Exception as error:
        sys.exit(str(error))
