"""Arm recovery only for the packaged application's primary instance."""
import subprocess
import os


def guard(root, recovered):
    helper = root / "_internal" / "ReaderGuard.exe"
    try:
        return subprocess.Popen([str(helper),str(os.getpid()),*(["recovered"] if recovered else [])],
                                cwd=str(root),creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:
        # Portable copies can lack the helper. Keep ordinary reading available.
        return None
