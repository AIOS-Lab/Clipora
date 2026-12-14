import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from core.release import VERSION


def generate(path):
    match = re.fullmatch(r'(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?', VERSION)
    if not match:
        raise ValueError(VERSION)
    numbers = tuple(map(int, match.groups('65535')))
    file_version = '.'.join(map(str, numbers))
    template = Path(__file__).with_name('clipora_version.txt').read_text(encoding='utf-8')
    path.write_text(template.format(numbers=numbers, flags=2 if match[4] else 0,
                                    version=VERSION, file_version=file_version), encoding='utf-8')
    return file_version


if __name__ == '__main__':
    print(VERSION)
    if len(sys.argv) > 1:
        print(generate(Path(sys.argv[1])))
