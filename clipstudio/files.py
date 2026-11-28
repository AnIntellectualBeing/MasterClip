"""Saving small settings files safely on Windows.

Windows refuses to replace a file while anything else has it open (another MasterClip window,
antivirus, a backup tool) with "Access is denied". That lasts a moment, so we wait and try again.
"""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

WAITS = (0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 1.0)  # about 4 seconds in all


def _patiently(action):
    for wait in WAITS:
        try:
            return action()
        except PermissionError:
            time.sleep(wait)
    return action()


def replace(source: Path, target: Path) -> None:
    _patiently(lambda: os.replace(source, target))


def read_text(path: Path) -> str:
    return _patiently(lambda: Path(path).read_text(encoding="utf-8"))


def write_text(path: Path, text: str) -> None:
    """All or nothing. Each writer gets its own scratch file, so two can't trip over one."""
    path = Path(path)
    scratch = path.with_name(f"{path.name}.{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp")
    try:
        scratch.write_text(text, encoding="utf-8")
        replace(scratch, path)
    finally:
        try:
            scratch.unlink(missing_ok=True)
        except OSError:
            pass
