"""1.6.5: streams that just ended, FFmpeg for the downloader, and Any AI (OpenAI-style APIs)."""

import json
import subprocess

import pytest

from clipstudio import boost, sources, vault
from clipstudio.media import MediaError, find_tool


def _video(path, seconds=4):
    subprocess.run([find_tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=320x240:r=30:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=r=44100:d={seconds}", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-f", "mp4", "-movflags", "frag_keyframe+empty_moov",
                    str(path)], check=True)
    return path


# ---- post_live --------------------------------------------------------------------------
def _post_live_meta():
    return {"live_status": "post_live", "duration": None, "http_headers": {"User-Agent": "x"}, "formats": [
        {"format_id": "399", "url": "https://rr.googlevideo.com/videoplayback?id=1&itag=399", "vcodec": "av01", "height": 1080,
         "target_duration": 5, "protocol": "http_dash_segments"},
        {"format_id": "137", "url": "https://rr.googlevideo.com/videoplayback?id=1&itag=137", "vcodec": "avc1.640028",
         "height": 1080, "target_duration": 5, "protocol": "http_dash_segments",
         "fragments": [{"url": "u", "fragment_count": 120}] * 3},
        {"format_id": "140", "url": "https://rr.googlevideo.com/videoplayback?id=1&itag=140", "vcodec": "none",
         "acodec": "mp4a.40.2", "target_duration": 5, "protocol": "http_dash_segments"},
        {"format_id": "270", "url": "https://manifest.googlevideo.com/x.m3u8", "vcodec": "avc1", "height": 1080},
    ]}


def test_post_live_picks_h264_and_aac_pieces():
    video, audio = sources._segment_formats(_post_live_meta())
    assert video["format_id"] == "137" and audio["format_id"] == "140"


def test_piece_url_sets_sq_once():
    url = sources._piece_url("https://h/videoplayback?a=1&sq=4", 9)
    assert url.endswith("sq=9") and url.count("sq=") == 1


def test_post_live_length_comes_from_the_pieces():
    assert sources.stream_duration(_post_live_meta()) == 600.0


def test_segment_download_joins_pieces(tmp_path, monkeypatch):
    import requests

    piece = _video(tmp_path / "piece.mp4", 2).read_bytes()
    asked = []

    class Reply:
        status_code, content, headers = 200, piece, {}

        def close(self):
            pass

    def fake_get(self, url, **kw):
        asked.append(url)
        return Reply()

    monkeypatch.setattr(requests.Session, "get", fake_get)
    out = tmp_path / "source.mp4"
    start = sources.segment_download(_post_live_meta(), 12.0, 22.0, out, workers=2)
    assert start == 10.0  # piece 2 (5 s pieces)
    assert out.is_file() and out.stat().st_size > 0
    assert sorted({u.split("sq=")[1] for u in asked}) == ["2", "3", "4"]


def test_ended_live_request_takes_the_last_minutes(tmp_path, monkeypatch):
    meta = {"live_status": "was_live", "is_live": False, "duration": 7200, "title": "t", "formats": []}
    monkeypatch.setattr(sources, "fetch_metadata", lambda *a, **k: meta)
    monkeypatch.setattr(sources, "validate_url", lambda u: u)
    got = {}

    def fake_section(url, folder, start, end, *a, **k):
        got["range"] = (start, end)
        (folder / "source.mp4").write_bytes(b"x")

    monkeypatch.setattr(sources, "_section_download", fake_section)
    sources.import_url("https://youtube.com/watch?v=x", tmp_path, 300, None, lambda *a: None)
    assert got["range"] == (6900, 7200)


def test_keep_clipping_an_ended_stream_clips_the_past_stream(monkeypatch):
    from clipstudio import app

    calls = {}
    monkeypatch.setattr(app, "fetch_metadata", None, raising=False)
    import clipstudio.sources as s

    monkeypatch.setattr(s, "fetch_metadata", lambda *a, **k: {"is_live": False, "live_status": "was_live"})
    monkeypatch.setattr(app, "analyze", lambda ident, options: calls.setdefault("analyze", ident))
    monkeypatch.setattr(s, "validate_url", lambda u: u)
    monkeypatch.setattr(app, "validate_url", lambda u: u)
    options = app.SourceRequest(source_type="url", source="https://www.youtube.com/watch?v=x")
    job = app.start_live_job(options, None)
    for _ in range(100):
        if "analyze" in calls:
            break
        __import__("time").sleep(0.05)
    assert calls.get("analyze") == job["id"]
    saved = app.store.get(job["id"])
    assert saved["live"] is None and saved["section"]["hot"] is True
    assert any("ended" in w for w in saved.get("warnings") or [])


# ---- FFmpeg -----------------------------------------------------------------------------
def test_downloader_is_told_where_ffmpeg_is():
    cmd = sources.ytdlp_command("-f", "b")
    assert "--ffmpeg-location" in cmd


def test_missing_ffmpeg_message_is_friendly():
    text = sources.friendly_error("ERROR: You have requested merging of multiple formats but ffmpeg is not installed", "x")
    assert "FFmpeg" in text and "reopen" in text


def test_find_tool_downloads_when_missing(monkeypatch, tmp_path):
    from clipstudio import media

    monkeypatch.setattr(media, "_found", {})
    state = {"have": False}
    monkeypatch.setattr(media, "_locate", lambda name: str(tmp_path / f"{name}.exe") if state["have"] else None)

    def fake_download(dest=None):
        state["have"] = True
        for n in ("ffmpeg", "ffprobe"):
            (tmp_path / f"{n}.exe").write_bytes(b"x")

    monkeypatch.setattr(media, "download_ffmpeg", fake_download)
    assert media.find_tool("ffprobe").endswith("ffprobe.exe")


def test_find_tool_explains_when_it_cant_download(monkeypatch):
    from clipstudio import media

    monkeypatch.setattr(media, "_found", {})
    monkeypatch.setattr(media, "_locate", lambda name: None)

    def fail(dest=None):
        raise MediaError("offline")

    monkeypatch.setattr(media, "download_ffmpeg", fail)
    with pytest.raises(MediaError, match="couldn't find FFmpeg"):
        media.find_tool("ffmpeg")


# ---- Any AI -----------------------------------------------------------------------------
class FakeReply:
    def __init__(self, code, data):
        self.status_code, self._data = code, data
        self.text = json.dumps(data)

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, replies):
        self.replies, self.sent = list(replies), []

    def post(self, url, headers=None, json=None, timeout=None):
        self.sent.append((url, headers, json))
        return self.replies.pop(0)

    def get(self, url, headers=None, timeout=None):
        self.sent.append((url, headers, None))
        return self.replies.pop(0)


ANSWER = {"choices": [{"message": {"content": '{"moments": [{"id": "a", "score": 8, "title": "He jumped off the roof"}]}'}}]}


def test_compat_asks_chat_completions_with_bearer_key():
    session = FakeSession([FakeReply(200, ANSWER)])
    text = boost._ask_compat("p", "https://api.groq.com/openai/v1", "gsk_123456789", "llama-3.3-70b-versatile",
                             "Groq", session=session)
    url, headers, body = session.sent[0]
    assert url == "https://api.groq.com/openai/v1/chat/completions"
    assert headers["Authorization"] == "Bearer gsk_123456789"
    assert body["model"] == "llama-3.3-70b-versatile" and body["messages"][0]["role"] == "system"
    assert boost.parse_picks(text, {"a"})[0].score == 8


def test_compat_retries_without_json_mode():
    session = FakeSession([FakeReply(400, {"error": {"message": "response_format not supported"}}), FakeReply(200, ANSWER)])
    boost._ask_compat("p", "http://127.0.0.1:1234/v1", None, "m", session=session)
    assert "response_format" in session.sent[0][2] and "response_format" not in session.sent[1][2]
    assert "Authorization" not in session.sent[1][1]


@pytest.mark.parametrize("code,words", [(401, "didn't accept"), (402, "credit"), (404, "doesn't know"), (429, "slow down")])
def test_compat_errors_in_plain_words(code, words):
    session = FakeSession([FakeReply(code, {"error": {"message": "x"}})])
    with pytest.raises(boost.BoostError, match=words):
        boost._ask_compat("p", "https://api.openai.com/v1", "sk-1234567890", "gpt", session=session)


def test_models_list_drops_non_chat_models_and_picks_preferred():
    session = FakeSession([FakeReply(200, {"data": [{"id": "gpt-4o-mini"}, {"id": "text-embedding-3-small"},
                                                     {"id": "whisper-1"}, {"id": "gpt-5-mini-2026-01-01"}]})])
    models = boost.compat_models("https://api.openai.com/v1", "k", session=session)
    assert models == ["gpt-4o-mini", "gpt-5-mini-2026-01-01"]
    assert boost.pick_model(models, boost.PROVIDERS["openai"][4]) == "gpt-5-mini-2026-01-01"


@pytest.mark.parametrize("url", ["http://example.com/v1", "ftp://x", "", "file:///c:/x"])
def test_only_https_or_this_pc(url):
    with pytest.raises(boost.BoostError):
        boost.check_base_url(url)


def test_base_url_tidy():
    assert boost.check_base_url("http://localhost:1234/v1/chat/completions/") == "http://localhost:1234/v1"


def test_booster_saves_and_uses_any_ai(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "_MEMORY", {})
    monkeypatch.setattr(boost, "compat_models", lambda base, key, session=None: ["deepseek-chat", "deepseek-reasoner"])
    b = boost.Booster(tmp_path)
    with pytest.raises(boost.BoostError, match="API key"):
        b.save_compat("deepseek")
    status = b.save_compat("deepseek", key="sk-abcdef123456")
    assert status["mode"] == "compat" and status["compat"]["model"] == "deepseek-chat"
    assert status["compat"]["has_key"] and "sk-abc" not in json.dumps(status)
    seen = {}

    def fake_ask(prompt, base, key, model, name, system=None):
        seen.update(base=base, key=key, model=model)
        return ANSWER["choices"][0]["message"]["content"]

    monkeypatch.setattr(boost, "_ask_compat", fake_ask)
    assert b.test() == "He jumped off the roof"
    assert seen == {"base": "https://api.deepseek.com/v1", "key": "sk-abcdef123456", "model": "deepseek-chat"}
    b.forget_key()
    assert b.settings()["mode"] == "off"


# ---- styled manual captions (MrBeast-style json3: shadow layer, zero-width padding, labels) ----
def _styled_event(t, d, lines, pen):
    segs = [{"utf8": "​", "pPenId": 1}, {"utf8": "​"}]
    for i, line in enumerate(lines):
        if i:
            segs.append({"utf8": "​\n​", "pPenId": 1})
        segs.append({"utf8": f"​ ​{line}​ ​", "pPenId": pen})
    return {"tStartMs": t, "dDurationMs": d, "wpWinPosId": 1, "segs": segs + [{"utf8": "​", "pPenId": 1}]}


def test_styled_manual_captions_keep_order_and_drop_doubles_and_tags():
    from clipstudio.ytcaptions import parse_json3

    events = []
    for pen in (3, 4):  # every line twice
        events.append(_styled_event(133, 1800, ["- [Mr. Beast] I've", "recreated every single set"], pen))
        events.append(_styled_event(3767, 3600, ["and whichever one of these 456", "people survives the longest,"], pen))
        events.append(_styled_event(9467, 1400, ["(contestants cheering)"], pen))
    text = " ".join(s["text"] for s in parse_json3({"events": events}))
    assert text == "I've recreated every single set and whichever one of these 456 people survives the longest,"
    words = [w for s in parse_json3({"events": events}) for w in s["words"]]
    assert [w["start"] for w in words] == sorted(w["start"] for w in words)


def test_post_live_sound_is_the_original_language():
    meta = _post_live_meta()
    meta["formats"].insert(0, {"format_id": "140-1", "url": "https://rr.googlevideo.com/videoplayback?itag=140&d=1",
                               "vcodec": "none", "acodec": "mp4a.40.2", "target_duration": 5, "tbr": 200,
                               "language": "hi", "language_preference": -1, "format_note": "Hindi, medium"})
    meta["formats"][-2]["format_note"] = "English original (default), medium"
    assert sources._segment_formats(meta)[1]["format_id"] == "140"
