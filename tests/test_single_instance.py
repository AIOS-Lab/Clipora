import sys
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from core.single_instance import ERROR_ALREADY_EXISTS, SingleInstanceGuard  # noqa: E402


class FakeKernel32:
    def __init__(self, last_error=0):
        self.last_error = last_error
        self.create_calls = []
        self.closed_handles = []
        self.next_handle = 100

    def CreateMutexW(self, security_attributes, initial_owner, name):
        self.create_calls.append((security_attributes, initial_owner, name))
        handle = self.next_handle
        self.next_handle += 1
        return handle

    def GetLastError(self):
        return self.last_error

    def CloseHandle(self, handle):
        self.closed_handles.append(handle)
        return True


class SingleInstanceGuardTests(unittest.TestCase):
    def test_acquire_holds_mutex_until_release(self):
        kernel32 = FakeKernel32()
        guard = SingleInstanceGuard("Local\\TestClipboardGuard", kernel32=kernel32, enabled=True)

        self.assertTrue(guard.acquire())
        self.assertEqual(kernel32.create_calls[-1][2], "Local\\TestClipboardGuard")
        self.assertEqual(kernel32.closed_handles, [])

        guard.release()

        self.assertEqual(kernel32.closed_handles, [100])

    def test_duplicate_instance_is_rejected_and_temp_handle_closed(self):
        kernel32 = FakeKernel32(last_error=ERROR_ALREADY_EXISTS)
        guard = SingleInstanceGuard("Local\\TestClipboardGuard", kernel32=kernel32, enabled=True)

        self.assertFalse(guard.acquire())
        self.assertEqual(kernel32.closed_handles, [100])

    def test_disabled_guard_is_noop_for_non_windows_hosts(self):
        kernel32 = FakeKernel32(last_error=ERROR_ALREADY_EXISTS)
        guard = SingleInstanceGuard("Local\\TestClipboardGuard", kernel32=kernel32, enabled=False)

        self.assertTrue(guard.acquire())
        self.assertEqual(kernel32.create_calls, [])


if __name__ == "__main__":
    unittest.main()
