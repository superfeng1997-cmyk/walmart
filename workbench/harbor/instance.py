"""Single active local server per data directory, with a port for reopening it."""

import errno
import os
from contextlib import contextmanager


class LaunchLock:
    def __init__(self, file):
        self.file = file

    def acquire(self):
        # Windows byte-range locks also prevent reads. Only lock byte 0, leaving
        # the port at offset 1 readable while Uvicorn owns the file descriptor.
        if os.name == "nt":
            import ctypes
            import msvcrt

            # LockFile reports ERROR_LOCK_VIOLATION directly. Some C runtimes
            # return a failed _locking call with no usable errno.
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = ctypes.c_void_p(msvcrt.get_osfhandle(self.file.fileno()))
            if not kernel.LockFile(handle, 0, 0, 1, 0):
                error = ctypes.get_last_error()
                if error == 33:  # ERROR_LOCK_VIOLATION
                    return False
                raise ctypes.WinError(error)
        else:
            import fcntl

            try:
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                    raise
                return False
        self.publish(0)
        return True

    def publish(self, port):
        self.file.seek(1)
        self.file.write(f"{port:05d}".encode("ascii"))

    def port(self):
        self.file.seek(1)
        value = self.file.read(5)
        if len(value) == 5 and value.isdigit() and 0 < int(value) <= 65535:
            return int(value)
        return None


@contextmanager
def launch_lock():
    from .db import database_path

    directory = database_path().parent
    directory.mkdir(mode=0o700, exist_ok=True, parents=True)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(directory / "harbor.lock", flags, 0o600)
    # Closing releases the OS lock even on a crash. Never unlink a live lock file.
    with os.fdopen(fd, "r+b", buffering=0) as file:
        yield LaunchLock(file)
