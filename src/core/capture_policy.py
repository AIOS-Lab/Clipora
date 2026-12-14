from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from ntpath import basename


DEFAULT_EXCLUDED_PROCESSES = ("ImeService.exe", "voiceinput.exe")
MONITOR_EXCLUSION_FORMAT = "ExcludeClipboardContentFromMonitorProcessing"
HISTORY_FORMAT = "CanIncludeInClipboardHistory"
CLOUD_FORMAT = "CanUploadToCloudClipboard"


@dataclass(frozen=True)
class CaptureDecision:
    capture: bool
    allow_auto_analysis: bool


class CapturePolicy:
    def __init__(self, excluded_processes: Iterable[str] = DEFAULT_EXCLUDED_PROCESSES):
        self._excluded_processes = frozenset(
            basename(process.strip()).casefold() for process in excluded_processes if process.strip()
        )

    def excludes_owner(self, owner_process: str | None) -> bool:
        return bool(owner_process and basename(owner_process).casefold() in self._excluded_processes)

    def decide(self, owner_process: str | None, formats: Mapping[str, bytes]) -> CaptureDecision:
        if (
            self.excludes_owner(owner_process)
            or MONITOR_EXCLUSION_FORMAT in formats
            or self._disables(formats, HISTORY_FORMAT)
        ):
            return CaptureDecision(capture=False, allow_auto_analysis=False)
        return CaptureDecision(capture=True, allow_auto_analysis=not self._disables(formats, CLOUD_FORMAT))

    @staticmethod
    def _disables(formats: Mapping[str, bytes], name: str) -> bool:
        value = formats.get(name)
        return value is not None and (len(value) < 4 or int.from_bytes(value[:4], "little") == 0)
