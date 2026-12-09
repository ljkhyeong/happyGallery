"""프로젝트 스킬의 YAML·이름·참조와 Git 파일명을 검사한다."""
from pathlib import Path
import re
import sys
from urllib.parse import unquote
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy/k3s/scripts'))
from ops_common import StrictLoader, run
import yaml


def check(root):
    root = Path(root).resolve()
    skills = root / '.agents/skills'
    if not skills.is_dir():
        raise ValueError('스킬 폴더가 없습니다: .agents/skills')
    folders = sorted(path for path in skills.iterdir() if path.is_dir())
    errors = [] if folders else ['검사할 스킬이 없습니다.']
    for folder in folders:
        name = folder.name
        if [path.name for path in folder.iterdir() if path.name.lower() == 'skill.md'] != ['SKILL.md']:
            errors.append(f'{name}: 진입 파일은 SKILL.md 하나여야 합니다.')
            continue
        text = (folder / 'SKILL.md').read_text()
        header = re.match(r'---\r?\n(.*?)\r?\n---(?:\r?\n|$)', text, re.S)
        if not header:
            errors.append(f'{name}: YAML 머리말이 없습니다.')
            continue
        try:
            data = yaml.load(header[1], Loader=StrictLoader)
            if not isinstance(data, dict) or data.get('name') != name or not re.fullmatch('[a-z0-9]+(?:-[a-z0-9]+)*', name):
                errors.append(f'{name}: name은 스킬 폴더명과 같은 소문자·숫자·하이픈 이름이어야 합니다.')
            description = data.get('description') if isinstance(data, dict) else None
            if not isinstance(description, str) or not description.strip() or len(description) > 1024:
                errors.append(f'{name}: description은 1~1024자의 문자열이어야 합니다.')
            metadata = folder / 'agents/openai.yaml'
            if metadata.is_file():
                ui = yaml.load(metadata.read_text(), Loader=StrictLoader)
                interface = ui.get('interface') if isinstance(ui, dict) else None
                prompt = interface.get('default_prompt') if isinstance(interface, dict) else None
                if prompt and (not isinstance(prompt, str) or '$' + name not in prompt):
                    errors.append(f'{name}: UI default_prompt가 해당 스킬을 참조해야 합니다.')
        except (ValueError, yaml.YAMLError) as error:
            errors.append(f'{name}: YAML 오류 ({type(error).__name__})')
        for document in folder.rglob('*.md'):
            for link in re.findall(r'\]\(([^\s)]+)\)', document.read_text()):
                if link.startswith('#') or re.match('[a-z][a-z0-9+.-]*:', link, re.I):
                    continue
                if not (document.parent / unquote(link.split('#', 1)[0])).exists():
                    errors.append(f'{name}: 없는 참조 {link}')
    index = run('git', '-C', str(root), 'ls-files', '-z', '--', '.agents/skills', check=False)
    if not index.returncode:
        for path in index.stdout.split('\0'):
            if Path(path).name.lower() == 'skill.md' and Path(path).name != 'SKILL.md':
                errors.append('Git 파일명을 SKILL.md로 변경하세요: ' + path)
    if errors:
        raise ValueError('\n'.join(errors))
    return len(folders)


if __name__ == '__main__':
    try:
        count = check(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
        print(f'스킬 {count}개 검사 통과: YAML·이름·참조·Git 파일명')
    except Exception as error:
        sys.exit(str(error))
