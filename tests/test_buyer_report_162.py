"""A buyer's report (1.6.0): YouTube asked for a sign-in, and the app crashed at start with
"Access is denied" on the posting queue."""

import os

import pytest

from clipstudio import files, paths, sources, ytauth
from clipstudio.posting import Poster

COOKIES = "\n".join([
    "# Netscape HTTP Cookie File",
    "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t2000000000\tLOGIN_INFO\tabc",
    ".google.com\tTRUE\t/\tTRUE\t2000000000\tSID\tdef",
    ".bank.example\tTRUE\t/\tTRUE\t2000000000\tsession\tsecret",
    "evilyoutube.com\tTRUE\t/\tTRUE\t2000000000\tSID\tno",
]) + "\n"


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLIPSTUDIO_LOGS", str(tmp_path))
    return tmp_path


def test_a_briefly_locked_file_is_saved_after_waiting(tmp_path, monkeypatch):
    real, calls = os.replace, []

    def locked_twice(source, target):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")
        real(source, target)

    monkeypatch.setattr(files.os, "replace", locked_twice)
    files.write_text(tmp_path / "queue.json", "[]")
    assert (tmp_path / "queue.json").read_text() == "[]" and len(calls) == 3
    assert list(tmp_path.glob("*.tmp")) == []


def test_a_file_that_stays_locked_keeps_the_old_content(tmp_path, monkeypatch):
    (tmp_path / "q.json").write_text("old")

    def locked(source, target):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(files, "WAITS", (0, 0))
    monkeypatch.setattr(files.os, "replace", locked)
    with pytest.raises(PermissionError):
        files.write_text(tmp_path / "q.json", "new")
    assert (tmp_path / "q.json").read_text() == "old" and list(tmp_path.glob("*.tmp")) == []


def test_starting_with_nothing_stuck_does_not_rewrite_the_queue(tmp_path, monkeypatch):
    poster = Poster(tmp_path)
    monkeypatch.setattr(poster, "_save_queue", lambda items: pytest.fail("rewrote an unchanged queue"))
    poster.recover()


def test_sign_in_is_off_by_default(home):
    assert ytauth.mode() == "off" and ytauth.args() == []
    assert "--cookies" not in paths.ytdlp_base()


def test_imported_cookies_keep_only_youtube_and_google_and_reach_the_downloader(home):
    ytauth.use_cookies(COOKIES)
    saved = (home / "youtube-cookies.txt").read_text()
    assert "LOGIN_INFO" in saved and "bank.example" not in saved and "evilyoutube" not in saved
    command = paths.ytdlp_base()
    copy = command[command.index("--cookies") + 1]
    assert copy != str(home / "youtube-cookies.txt") and "LOGIN_INFO" in open(copy).read()
    ytauth.turn_off()
    assert ytauth.args() == [] and not (home / "youtube-cookies.txt").exists() and not os.path.exists(copy)


@pytest.mark.parametrize("text", ["", "hello", ".youtube.com\tTRUE\t/\tTRUE\t0\tPREF\tx"])
def test_a_file_without_a_youtube_sign_in_is_refused(home, text):
    with pytest.raises(ValueError):
        ytauth.use_cookies(text)
    assert ytauth.mode() == "off"


def test_firefox_sign_in(home, monkeypatch):
    monkeypatch.setattr(ytauth, "has_firefox", lambda: False)
    with pytest.raises(ValueError):
        ytauth.use_firefox()
    monkeypatch.setattr(ytauth, "has_firefox", lambda: True)
    ytauth.use_firefox()
    assert ytauth.args() == ["--cookies-from-browser", "firefox"]


def test_the_sign_in_check_message_says_where_to_fix_it():
    log = "ERROR: [youtube] abc: Sign in to confirm you're not a bot. Use --cookies-from-browser"
    message = sources.friendly_error(log, "x")
    assert "sign-in check" in message and "YouTube sign-in" in message
