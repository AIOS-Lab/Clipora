import hashlib
import sys
import zipfile
from pathlib import Path


def package(folder, setup):
    names = ('Clipora.exe', 'portable_mode.flag')
    if {file.name for file in folder.iterdir()} != {*names, 'data'} or any((folder / 'data').iterdir()):
        raise ValueError('便携目录包含额外文件或个人数据，请使用全新目录构建。')
    if (folder / names[1]).stat().st_size or not (folder / names[0]).stat().st_size or not setup.stat().st_size:
        raise ValueError('程序或便携标记异常。')
    portable = setup.with_name('Clipora-Portable.zip')
    with zipfile.ZipFile(portable, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for name in names:
            archive.write(folder / name, name)
    with setup.with_name('SHA256SUMS.txt').open('x', encoding='utf-8', newline='\n') as manifest:
        for artifact in (setup, portable):
            with artifact.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            manifest.write(f'{digest}  {artifact.name}\n')


if __name__ == '__main__':
    package(Path(sys.argv[1]), Path(sys.argv[2]))
