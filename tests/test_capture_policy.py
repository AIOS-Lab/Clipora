import sys
from ntpath import basename
from pathlib import Path

import pytest

SRC_DIR = Path(__file__).resolve().parents[1] / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.capture_policy import CapturePolicy, DEFAULT_EXCLUDED_PROCESSES  # noqa: E402


@pytest.mark.parametrize(
    ("formats", "expected"),
    [
        ({"ExcludeClipboardContentFromMonitorProcessing": b""}, (False, False)),
        ({"CanIncludeInClipboardHistory": bytes(4)}, (False, False)),
        ({"CanUploadToCloudClipboard": bytes(4)}, (True, False)),
        ({"CanUploadToCloudClipboard": b"\x01\x00\x00\x00"}, (True, True)),
        ({"CanIncludeInClipboardHistory": b"\x00\x01\x00\x00"}, (True, True)),
        ({"CanIncludeInClipboardHistory": b""}, (False, False)),
        ({"CanUploadToCloudClipboard": b""}, (True, False)),
        ({}, (True, True)),
    ],
)
def test_windows_formats_are_presence_or_little_endian_dword_flags(formats, expected):
    decision = CapturePolicy().decide(None, formats)
    assert (decision.capture, decision.allow_auto_analysis) == expected


@pytest.mark.parametrize("owner", ["ImeService.exe", r"C:\Chatterfly\VOICEINPUT.EXE"])
def test_default_exclusions_match_clipboard_owner_basename(owner):
    assert set(DEFAULT_EXCLUDED_PROCESSES) == {"ImeService.exe", "voiceinput.exe"}
    assert not CapturePolicy().decide(owner, {}).capture
    assert CapturePolicy([]).decide(owner, {}).capture
    assert CapturePolicy().decide(f"other-{basename(owner)}", {}).capture
