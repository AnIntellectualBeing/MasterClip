"""YouTube sign-in for the downloader, for when YouTube asks "confirm you're not a bot".

Off unless the buyer turns it on. Two ways: borrow the YouTube sign-in from Firefox, or import a
cookies.txt file. (Chrome and Edge lock their cookies on Windows, so they can't be borrowed.)
Only YouTube and Google cookies are kept, on this PC, in the app's data folder.
"""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path

from . import files, storage

_LOGIN_COOKIES = {"LOGIN_INFO", "SID", "__Secure-1PSID", "__Secure-3PSID"}
_HEADER = "# Netscape HTTP Cookie File\n"


def _folder() -> Path:
    return storage.config_path().parent


def _config() -> Path:
    return _folder() / "youtube.json"


def _saved() -> Path:
    return _folder() / "youtube-cookies.txt"


def _copies() -> Path:
    return _folder() / "youtube-session"


def mode() -> str:
    try:
        value = json.loads(files.read_text(_config())).get("mode")
    except (OSError, ValueError, AttributeError):
        return "off"
    if value == "firefox" or (value == "file" and _saved().is_file()):
        return value
    return "off"


def has_firefox() -> bool:
    roots = [Path(os.environ[name]) / "Mozilla" / "Firefox" / "Profiles"
             for name in ("APPDATA", "LOCALAPPDATA") if os.environ.get(name)]
    # The Microsoft Store version of Firefox keeps its profiles elsewhere.
    if os.environ.get("LOCALAPPDATA"):
        packages = Path(os.environ["LOCALAPPDATA"]) / "Packages"
        roots += list(packages.glob("Mozilla.Firefox_*/LocalCache/Roaming/Mozilla/Firefox/Profiles"))
    return any(next(root.glob("*/cookies.sqlite"), None) for root in roots)


def youtube_lines(text: str) -> list[str]:
    """The YouTube / Google cookie lines of a Netscape cookies.txt. ValueError if it can't sign in."""
    kept, signed_in = [], False
    for line in text.lstrip("﻿").splitlines():
        bare = line.removeprefix("#HttpOnly_")
        if bare.startswith("#"):
            continue
        parts = bare.split("\t")
        if len(parts) != 7:
            continue
        domain = parts[0].lstrip(".").lower()
        youtube = domain == "youtube.com" or domain.endswith(".youtube.com")
        if not (youtube or domain == "google.com" or domain.endswith(".google.com")):
            continue
        kept.append(line)
        signed_in = signed_in or (youtube and parts[5] in _LOGIN_COOKIES)
    if not kept:
        raise ValueError("That isn't a YouTube cookies.txt file. Export it in “Netscape” format from youtube.com.")
    if not signed_in:
        raise ValueError("That file has no YouTube sign-in in it. Sign in to YouTube first, then export it again.")
    return kept


def use_firefox() -> None:
    if not has_firefox():
        raise ValueError("Firefox wasn't found on this PC. Install Firefox, sign in to YouTube in it, then try again.")
    _forget_files()
    _set("firefox")


def use_cookies(text: str) -> None:
    lines = youtube_lines(text or "")
    _forget_files()
    _folder().mkdir(parents=True, exist_ok=True)
    files.write_text(_saved(), _HEADER + "\n".join(lines) + "\n")
    _set("file")


def turn_off() -> None:
    _forget_files()
    _set("off")


def _set(value: str) -> None:
    _folder().mkdir(parents=True, exist_ok=True)
    files.write_text(_config(), json.dumps({"mode": value}))


def _forget_files() -> None:
    _saved().unlink(missing_ok=True)
    shutil.rmtree(_copies(), ignore_errors=True)


def args() -> list[str]:
    """Extra yt-dlp options for the chosen sign-in."""
    chosen = mode()
    if chosen == "firefox":
        return ["--cookies-from-browser", "firefox"]
    if chosen != "file":
        return []
    # yt-dlp writes the cookie file back when it ends, and downloads run side by side: each gets a copy.
    try:
        folder = _copies()
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.txt"):
            if time.time() - old.stat().st_mtime > 86400:
                old.unlink(missing_ok=True)
        copy = folder / f"{uuid.uuid4().hex[:12]}.txt"
        shutil.copyfile(_saved(), copy)
    except OSError:
        return []
    return ["--cookies", str(copy)]
