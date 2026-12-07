"""Single-instance guard: only one AI Ticker (CLI or desktop app) may run at a time,
otherwise two processes would fight over the Uno's COM port and double-notify.

On Windows this is a named mutex. A lock *file* is not enough: apps installed as
MSIX packages (e.g. a terminal inside one) get a private, redirected copy of
%APPDATA%, so two copies of the ticker could each see "their own" lock file."""

from __future__ import annotations

import os
from pathlib import Path

try:
    import msvcrt
except ImportError:  # not Windows
    msvcrt = None

MUTEX_NAME = "Local\\AITicker.SingleInstance"
ERROR_ALREADY_EXISTS = 183


def _create_mutex():
    """Returns (handle, already_existed), or (None, False) if mutexes aren't available."""
    if os.name != "nt":
        return None, False
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    existed = ctypes.get_last_error() == ERROR_ALREADY_EXISTS
    return handle, existed


def _close(handle) -> None:
    if handle and os.name == "nt":
        import ctypes
        ctypes.WinDLL("kernel32").CloseHandle(handle)


class InstanceLock:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._fh = None
        self._mutex = None

    def acquire(self) -> bool:
        handle, existed = _create_mutex()
        if existed:
            _close(handle)
            return False
        self._mutex = handle
        if not self._acquire_file():
            self.release()
            return False
        return True

    def _acquire_file(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+")
        if msvcrt:
            try:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                fh.close()
                return False
        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        self._fh = fh
        return True

    def release(self) -> None:
        _close(self._mutex)
        self._mutex = None
        if self._fh:
            try:
                if msvcrt:
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            self._fh.close()
            self._fh = None
