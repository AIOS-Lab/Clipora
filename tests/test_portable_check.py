import json
from pathlib import Path
import subprocess
import sys


def test_isolated_package_check(tmp_path):
    src = Path(__file__).resolve().parents[1] / 'src'
    assert (src / 'core/portable_check.py').exists()
    report = tmp_path / 'check.json'
    run = subprocess.run([sys.executable, str(src / 'main.py'), '--self-check', str(report)], cwd=tmp_path, timeout=45)
    result = json.loads(report.read_text(encoding='utf-8'))
    assert run.returncode == 0, result
    assert result['history'] and result['assistant'] and result['capture']
    assert result['quick_paste'] and result['ocr'] and result['recording']
    assert result.get('video_roundtrip'), result
    assert not (tmp_path / 'data').exists()
