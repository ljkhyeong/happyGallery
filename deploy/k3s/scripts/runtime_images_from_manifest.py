"""복구 manifest와 메타데이터에서 동일한 runtime 이미지 inventory를 만든다."""
from pathlib import Path
import re
import sys
from ops_common import dig, documents

TARGETS = {'MYSQL': ('StatefulSet', 'mysql', 'mysql'), 'REDIS': ('Deployment', 'redis', 'redis'),
           'PROMETHEUS': ('Deployment', 'prometheus', 'prometheus'),
           'ALERTMANAGER': ('Deployment', 'alertmanager', 'alertmanager'), 'GRAFANA': ('Deployment', 'grafana', 'grafana')}


def references(manifest):
    docs, result = documents(manifest), []
    for key, (kind, name, container) in TARGETS.items():
        matches = [doc for doc in docs if doc.get('kind') == kind and dig(doc, 'metadata', 'name') == name]
        if len(matches) != 1:
            raise ValueError(f'{kind}/{name}가 release manifest에 정확히 하나 있어야 합니다.')
        containers = dig(matches[0], 'spec', 'template', 'spec', 'containers')
        if not isinstance(containers, list):
            raise ValueError(f'{kind}/{name}의 containers가 올바르지 않습니다.')
        matches = [value for value in containers if value.get('name') == container]
        if len(matches) != 1:
            raise ValueError(f'{kind}/{name}의 {container} container가 정확히 하나 있어야 합니다.')
        image = matches[0].get('image')
        safe = isinstance(image, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/:@-]*', image)
        tag = re.search(r':([A-Za-z0-9_][A-Za-z0-9_.-]{0,127})$', image.split('@')[0].split('/')[-1]) if safe else None
        if not safe or not (re.search(r'@sha256:[a-f0-9]{64}$', image) or '@' not in image and tag) or tag and tag[1] == 'latest':
            raise ValueError(f'{kind}/{name}의 image 참조가 고정된 tag 또는 sha256 digest가 아닙니다.')
        result.append((key, image))
    return result


def inventory(manifest, metadata):
    values = {}
    for number, line in enumerate(Path(metadata).read_text().splitlines(), 1):
        if not line or line.lstrip().startswith('#'):
            continue
        match = re.fullmatch(r'([A-Z][A-Z0-9_]*)=([^\r\n]*)', line)
        if not match or match[1] in values:
            raise ValueError(f'runtime image metadata 형식 또는 중복 키 오류({number}행).')
        values[match[1]] = match[2]
    expected = {key + suffix for key in TARGETS for suffix in ('_IMAGE', '_IMAGE_DIGEST')}
    if values.keys() != expected:
        raise ValueError('runtime image metadata 키가 누락됐거나 알 수 없는 키가 있습니다.')
    result = []
    for key, image in references(manifest):
        digest = values[key + '_IMAGE_DIGEST']
        if values[key + '_IMAGE'] != image:
            raise ValueError(f'{key} 이미지가 release manifest와 runtime metadata에서 다릅니다.')
        if not re.fullmatch('sha256:[a-f0-9]{64}', digest):
            raise ValueError(f'{key} runtime 이미지 digest가 올바르지 않습니다.')
        result.append((key, image, digest))
    return result


if __name__ == '__main__':
    try:
        mode, *args = sys.argv[1:]
        if mode == '--references' and len(args) == 1:
            rows = references(*args)
        elif mode == '--inventory' and len(args) == 2:
            rows = inventory(*args)
        else:
            raise ValueError('사용법: --references <manifest> | --inventory <manifest> <runtime-images.env>')
        for row in rows:
            print('\t'.join(row))
    except Exception as error:
        sys.exit(str(error))
