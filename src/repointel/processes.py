"""Commands that can be stopped together with everything they started."""

import os
import signal
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from typing import Any

GRACE = 5.0  # seconds a command gets to clean up after itself


def kill_tree(process: "subprocess.Popen[Any]") -> None:
    """Stop a command and what it started, as far as that can still be found."""
    if sys.platform == "win32":  # spelled this way so that mypy checks each branch
        taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run([str(taskkill), "/F", "/T", "/PID", str(process.pid)], capture_output=True)
    else:
        _kill_group(process.pid)
    process.wait()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _CREATE_SUSPENDED = 0x4
    _KILL_ON_JOB_CLOSE = 0x2000
    _EXTENDED_LIMITS = 9
    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]  # fmt: skip
    _kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    _kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    _resume = ctypes.WinDLL("ntdll").NtResumeProcess
    _resume.argtypes = [wintypes.HANDLE]

    class _Limits(ctypes.Structure):
        """JOBOBJECT_EXTENDED_LIMIT_INFORMATION"""

        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
            ("IoCounters", ctypes.c_uint64 * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class Group:
        """A command in a job object, which also holds processes whose parent has exited.

        Windows ends the job when this program ends, however that happens.
        """

        def __init__(self, arguments: list[str], **options: Any) -> None:
            self._job = _kernel.CreateJobObjectW(None, None)
            if not self._job:
                raise ctypes.WinError(ctypes.get_last_error())
            limits = _Limits(LimitFlags=_KILL_ON_JOB_CLOSE)
            size = ctypes.sizeof(limits)
            try:
                if not _kernel.SetInformationJobObject(
                    self._job, _EXTENDED_LIMITS, ctypes.byref(limits), size
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
                # Suspended, so that it can't start anything before it is in the job.
                self.process = subprocess.Popen(
                    arguments, creationflags=_CREATE_SUSPENDED, **options
                )
                handle = int(self.process._handle)  # type: ignore[attr-defined]
                if not _kernel.AssignProcessToJobObject(self._job, handle):
                    error = ctypes.WinError(ctypes.get_last_error())
                    self.process.kill()
                    raise error
                _resume(handle)
            except BaseException:
                _kernel.CloseHandle(self._job)
                raise

        def stop(self) -> None:
            """End whatever is left. Call it once."""
            _kernel.TerminateJobObject(self._job, 1)
            _kernel.CloseHandle(self._job)
            self.process.wait()

else:

    def _kill_group(group: int) -> None:
        # Everything in it may have ended, which macOS reports as a PermissionError.
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(group, signal.SIGKILL)

    class Group:
        """A command in a session of its own."""

        def __init__(self, arguments: list[str], **options: Any) -> None:
            self.process = subprocess.Popen(arguments, start_new_session=True, **options)

        def stop(self) -> None:
            """End whatever is left. Call it once."""
            # Test commands have their own sessions, which only the command knows and ends.
            if self.process.poll() is None:
                self.process.terminate()
                with suppress(subprocess.TimeoutExpired):
                    self.process.wait(GRACE)
            _kill_group(self.process.pid)
            self.process.wait()
