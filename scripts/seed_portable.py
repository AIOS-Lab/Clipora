import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core.portable_history import seed_history


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='向空白便携目录迁移现有历史与图片')
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('legacy', nargs='?')
    args = parser.parse_args()
    legacy = Path(args.legacy).resolve(strict=True) if args.legacy else None
    print('Verified history rows:', seed_history(args.source, args.destination, legacy))
