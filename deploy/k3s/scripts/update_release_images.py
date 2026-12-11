"""release.env를 잠금·권한 검사 후 원자적으로 갱신한다."""
import os
from pathlib import Path
import re
import sys
from ops_common import atomic_write, locked


def update(arguments):
    check = arguments[:1] == ['--check']
    args = arguments[1:] if check else arguments
    if len(args) != (1 if check else 4):
        raise ValueError('사용법: update_release_images.py [--check] <release.env> [tag app-digest frontend-digest]')
    path = Path(args[0]).resolve(strict=True)
    owner = path.stat()
    if not path.is_file() or owner.st_mode & 0o077:
        raise ValueError('release.env는 일반 파일이며 권한을 600으로 제한해야 합니다.')
    if not os.access(path, os.W_OK) or not os.access(path.parent, os.W_OK):
        raise ValueError('release.env와 상위 디렉터리에 쓰기 권한이 필요합니다.')
    with locked(str(path) + '.lock'):
        original, keys = path.read_bytes().decode('utf-8'), set()
        for number, line in enumerate(original.splitlines(keepends=True), 1):
            if not line.strip() or line.lstrip().startswith('#'):
                continue
            match = re.fullmatch(r'([A-Z][A-Z0-9_]*)=([^\r\n]*)\n?', line)
            if not match:
                raise ValueError(f'release.env {number}행 형식이 올바르지 않습니다.')
            if match[1] in keys:
                raise ValueError(f'중복된 환경 변수: {match[1]}')
            keys.add(match[1])
        if check:
            print('release.env 자동 갱신 준비 OK')
            return
        tag, app, frontend = args[1:]
        if not re.fullmatch('[a-f0-9]{40}', tag):
            raise ValueError('IMAGE_TAG는 40자리 Git SHA여야 합니다.')
        if not all(re.fullmatch('sha256:[a-f0-9]{64}', value) for value in (app, frontend)):
            raise ValueError('이미지 digest 형식이 올바르지 않습니다.')
        registry = 'ghcr.io/ljkhyeong' if os.environ.get('HAPPYGALLERY_GITOPS_PHASE') == 'prepare' else 'localhost'
        values = {'IMAGE_TAG': tag, 'APP_IMAGE': f'{registry}/happygallery-app:{tag}', 'FRONTEND_IMAGE': f'{registry}/happygallery-frontend:{tag}', 'APP_IMAGE_DIGEST': app, 'FRONTEND_IMAGE_DIGEST': frontend}
        updated = ''.join(f'{line.split("=", 1)[0]}={values[line.split("=", 1)[0]]}\n' if line.split('=', 1)[0] in values else line for line in original.splitlines(keepends=True))
        if updated and not updated.endswith('\n'):
            updated += '\n'
        updated += ''.join(f'{key}={value}\n' for key, value in values.items() if key not in keys)
        if updated != original:
            atomic_write(str(path) + '.previous', original, owner.st_mode & 0o777, owner)
            atomic_write(path, updated, owner.st_mode & 0o777, owner)
        print(f'이미지 설정 자동 갱신 완료: {path}')


if __name__ == '__main__':
    try:
        update(sys.argv[1:])
    except BlockingIOError:
        sys.exit('다른 release.env 갱신이 진행 중입니다.')
    except (ValueError, OSError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else 'release.env 갱신 실패: ' + type(error).__name__)
