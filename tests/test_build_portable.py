import sys
from pathlib import Path
import subprocess

import pytest


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows PowerShell')
def test_personal_build_rejects_existing_history_before_build(tmp_path):
    script = Path(__file__).resolve().parents[1] / 'scripts/build_portable.ps1'
    isolated = tmp_path / 'scripts/build_portable.ps1'
    isolated.parent.mkdir()
    isolated.write_bytes(script.read_bytes())
    script = isolated
    data = tmp_path / 'test-release/data'
    data.mkdir(parents=True)
    sentinel = data / 'clipboard.db'
    sentinel.write_bytes(b'protected')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-File', str(script), '-OutputRoot', str(tmp_path),
                             '-ReleaseDirName', 'test-release', '-HistoryRoot', str(tmp_path)], capture_output=True, timeout=12)
    assert result.returncode != 0
    assert b'Existing history' in result.stderr
    assert sentinel.read_bytes() == b'protected'


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows PowerShell')
@pytest.mark.parametrize('existing', ['data/clipboard.db', 'data/.settings.ini', 'old.log'])
def test_public_build_requires_clean_directory(tmp_path, existing):
    script = tmp_path / 'scripts/build_portable.ps1'
    script.parent.mkdir()
    script.write_bytes((Path(__file__).resolve().parents[1] / 'scripts/build_portable.ps1').read_bytes())
    sentinel = tmp_path / 'portable_release' / existing
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b'private')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-File', str(script), '-OutputRoot', str(tmp_path),
                             '-Python', sys.executable], capture_output=True, timeout=12)
    assert result.returncode != 0
    assert b'Public build requires an empty directory' in result.stderr
    assert sentinel.read_bytes() == b'private'


def test_public_release_uses_one_branded_binary_and_only_public_files(tmp_path):
    import zipfile
    root = Path(__file__).resolve().parents[1]
    portable = (root / 'scripts/build_portable.ps1').read_text(encoding='utf-8-sig')
    assert "'Clipora'" in portable and '--icon' in portable
    installer = (root / 'scripts/build_installer.ps1').read_text(encoding='utf-8-sig')
    assert 'build_portable.ps1' in installer and 'PyInstaller' not in installer
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location('release', root / 'scripts/package_release.py')
    release = module_from_spec(spec)
    spec.loader.exec_module(release)
    folder = tmp_path / 'portable'
    folder.mkdir()
    (folder / 'Clipora.exe').write_bytes(b'sample')
    (folder / 'portable_mode.flag').touch()
    (folder / 'data').mkdir()
    (folder / 'data/settings.ini').write_bytes(b'private')
    setup = tmp_path / 'Clipora-Setup.exe'
    setup.write_bytes(b'installer')
    with pytest.raises(ValueError):
        release.package(folder, setup)
    (folder / 'data/settings.ini').unlink()
    release.package(folder, setup)
    with zipfile.ZipFile(tmp_path / 'Clipora-Portable.zip') as archive:
        assert set(archive.namelist()) == {'Clipora.exe', 'portable_mode.flag'}
        assert archive.read('Clipora.exe') == b'sample'
    assert len((tmp_path / 'SHA256SUMS.txt').read_text().splitlines()) == 2
    assert b'\r' not in (tmp_path / 'SHA256SUMS.txt').read_bytes()
