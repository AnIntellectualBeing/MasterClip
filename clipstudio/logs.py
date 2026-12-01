"""Keep app.log readable: the report a buyer sends is only its last few lines."""

from __future__ import annotations

import logging
import re

_NOISE = "_call_connection_lost"
_RECORD = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d|=== )")


class _ConnectionNoise(logging.Filter):
    """Windows reports every browser connection that closes abruptly as an asyncio error."""

    def filter(self, record):
        error = record.exc_info[1] if record.exc_info else None
        return not (isinstance(error, ConnectionError) and _NOISE in record.getMessage())


_filter = _ConnectionNoise()


def quiet_connection_noise():
    logging.getLogger("asyncio").addFilter(_filter)  # adding the same filter twice does nothing


def strip_noise(text: str) -> str:
    """Remove those blocks from log text written by an older version."""
    keep, skipping = [], False
    for line in text.splitlines():
        if _RECORD.match(line):
            skipping = _NOISE in line
        elif line.startswith(("handle: <Handle _Proactor", "ERROR:asyncio")) and _NOISE in line:
            skipping = True
        if not skipping:
            keep.append(line)
    return "\n".join(keep)
