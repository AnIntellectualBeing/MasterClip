"""A buyer's report (1.6.2): an FFmpeg error on screen, and a problem report that held only
network noise, so nobody could see what FFmpeg had said."""

import logging
import shutil
import subprocess

import pytest

from clipstudio import automation_api, logs
from clipstudio.design import Design
from clipstudio.jobs import JobStore
from clipstudio.media import MediaError, ffmpeg_failure, find_tool, parse_probe_output, probe_media


def make_video(path, size="640x360", seconds=3):
    subprocess.run([
        find_tool("ffmpeg"), "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=s={size}:r=30:d={seconds}",
        "-f", "lavfi", "-i", f"sine=r=48000:d={seconds}",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    ], check=True)
    return path


def rotated(source, path):
    subprocess.run([find_tool("ffmpeg"), "-y", "-v", "error", "-display_rotation", "90",
                    "-i", str(source), "-c", "copy", str(path)], check=True)
    return path


@pytest.mark.parametrize("extra", [
    {"side_data_list": [{"side_data_type": "Display Matrix", "rotation": -90}]},
    {"side_data_list": [{"rotation": 270}]},
    {"tags": {"rotate": "90"}},
])
def test_sideways_video_reports_the_size_ffmpeg_will_really_see(extra):
    info = parse_probe_output({"format": {"duration": "5"},
                               "streams": [{"codec_type": "video", "width": 1280, "height": 720, **extra}]})
    assert (info.width, info.height) == (720, 1280)


def test_upside_down_video_keeps_its_size():
    info = parse_probe_output({"format": {"duration": "5"}, "streams": [
        {"codec_type": "video", "width": 1280, "height": 720, "side_data_list": [{"rotation": 180}]}]})
    assert (info.width, info.height) == (1280, 720)


@pytest.mark.parametrize("design", [{}, {"layout": "stack", "cam_roi": [0.0, 0.0, 0.3, 0.3]}])
def test_sideways_phone_video_renders(tmp_path, design):
    from clipstudio.render import render_clip

    source = rotated(make_video(tmp_path / "a.mp4"), tmp_path / "phone.mp4")
    out = render_clip(source, 0.2, 1.4, tmp_path / "out.mp4", Design(**design), [], "Title")
    assert probe_media(out).width == 1080


def test_joining_parts_works_in_a_folder_with_an_apostrophe(tmp_path):
    from clipstudio import sources

    folder = tmp_path / "Ravi's clips"
    folder.mkdir()
    part = make_video(folder / "a.mp4", seconds=1)
    sources._concat([part, part], folder / "joined.mp4", None, folder)
    assert probe_media(folder / "joined.mp4").duration > 1.5


def test_long_video_in_a_folder_with_an_apostrophe(tmp_path):
    from clipstudio import longform

    folder = tmp_path / "O'Brien"
    folder.mkdir()
    source = make_video(folder / "a.mp4", seconds=6)
    out = folder / "long.mp4"
    longform.make_compilation(source, [longform.Moment(0.5, 2.0, "One")], out, Design(aspect="16:9", resolution=720),
                              "Best bits", intro=True)
    assert probe_media(out).duration > 3


def test_ffmpeg_failure_is_short_on_screen_and_complete_in_the_log(caplog):
    noise = "[Parsed_ass_8 @ 0000] Using font provider directwrite\n" * 40
    stderr = noise + ("[Parsed_crop_3 @ 0001] Invalid too big or non positive size for width '1280'\n"
                      "[fc#0 @ 0002] Error reinitializing filters!\nConversion failed!\n")
    with caplog.at_level(logging.ERROR):
        message = str(ffmpeg_failure("FFmpeg render failed", stderr, -22))
    assert message.startswith("FFmpeg render failed")
    assert "Invalid too big" in message and len(message) < 400
    assert "Conversion failed!" in caplog.text


@pytest.mark.parametrize("stderr,word", [
    ("av_interleaved_write_frame(): No space left on device", "disk is full"),
    ("[libx264 @ 0] malloc of size 123 failed\nCannot allocate memory", "memory"),
    ("[mov @ 0] moov atom not found", "damaged"),
])
def test_common_ffmpeg_failures_are_explained(stderr, word):
    assert word in str(ffmpeg_failure("FFmpeg render failed", stderr, 1))


def test_ffmpeg_that_dies_silently_says_its_exit_code():
    assert "3221225477" in str(ffmpeg_failure("FFmpeg render failed", "", 3221225477))


def test_a_failed_job_is_written_to_the_log_once(tmp_path, caplog):
    store = JobStore(tmp_path)
    job = store.create("A video")
    with caplog.at_level(logging.ERROR):
        store.update(job["id"], status="failed", error="FFmpeg render failed: boom")
        store.update(job["id"], progress=0)
    assert caplog.text.count("FFmpeg render failed: boom") == 1


NOISE = """2026-11-30 20:19:02,462 ERROR asyncio: Exception in callback _ProactorBasePipeTransport._call_connection_lost()
handle: <Handle _ProactorBasePipeTransport._call_connection_lost()>
Traceback (most recent call last):
  File "asyncio\\events.py", line 89, in _run
  File "asyncio\\proactor_events.py", line 165, in _call_connection_lost
ConnectionResetError: [WinError 10054] An existing connection was forcibly closed by the remote host
"""


def test_connection_noise_is_removed_from_a_report():
    text = "2026-11-30 20:00:00,000 ERROR clipstudio: real problem\n" + NOISE * 5 + \
           "2026-11-30 20:20:00,000 INFO clipstudio: after\n"
    clean = logs.strip_noise(text)
    assert "real problem" in clean and "after" in clean
    assert "_call_connection_lost" not in clean and "10054" not in clean


def test_connection_noise_is_not_logged_any_more():
    logs.quiet_connection_noise()
    logger = logging.getLogger("asyncio")

    def record(message, error):
        return logger.makeRecord("asyncio", logging.ERROR, __file__, 1, message, (), (type(error), error, None))

    noise = record("Exception in callback _ProactorBasePipeTransport._call_connection_lost()", ConnectionResetError())
    other = record("Task exception was never retrieved", ValueError("real"))
    assert not logger.filter(noise)
    assert logger.filter(other)


def test_report_shows_the_last_problem_first(tmp_path, monkeypatch):
    from clipstudio import app

    store = JobStore(tmp_path)
    job = store.create("A video")
    store.update(job["id"], status="failed", error="FFmpeg render failed: boom")
    (tmp_path / "app.log").write_text("2026-11-30 20:00:00,000 ERROR x: older line\n" + NOISE * 30, encoding="utf-8")
    monkeypatch.setattr(app, "store", store)
    monkeypatch.setenv("CLIPSTUDIO_LOGS", str(tmp_path))
    text = automation_api.report_info()["logs"]
    assert text.startswith("--- last problem")
    assert "boom" in text and "older line" in text and "10054" not in text


def test_live_window_copy_works_when_the_picture_height_is_odd(tmp_path):
    from clipstudio.live import cut_window

    source = tmp_path / "odd.mkv"
    subprocess.run([find_tool("ffmpeg"), "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x359:d=2",
                    "-c:v", "libx264", "-pix_fmt", "yuv444p", str(source)], check=True)
    assert probe_media(cut_window(source, 0, 1, tmp_path / "w.mp4")).height % 2 == 0


def test_queue_thumbnail_uses_the_bundled_ffmpeg(monkeypatch, tmp_path):
    from clipstudio import posting

    seen = []
    monkeypatch.setattr("clipstudio.media.find_tool", lambda name: r"C:\app\bin\ffmpeg.exe")
    monkeypatch.setattr(posting.subprocess, "run", lambda cmd, **kw: seen.append(cmd))
    posting._still(tmp_path / "a.mp4", tmp_path / "a.jpg")
    assert seen[0][0] == r"C:\app\bin\ffmpeg.exe"


def test_long_video_part_falls_back_to_the_cpu_when_the_graphics_chip_fails(tmp_path, monkeypatch):
    from clipstudio import encoders, longform

    clip = make_video(tmp_path / "a.mp4", seconds=1)
    real = longform._run
    tried = []

    def flaky(command, *args, **kwargs):
        tried.append(command)
        if "h264_nvenc" in command:
            raise MediaError("FFmpeg render failed: driver")
        return real(command, *args, **kwargs)

    monkeypatch.setenv("CLIPSTUDIO_ENCODER", "nvenc")
    monkeypatch.setattr(encoders, "_broken", set())
    monkeypatch.setattr(longform, "_run", flaky)
    longform._reuse_part(clip, tmp_path / "part.mkv", 640, 360)
    assert len(tried) == 2 and "libx264" in tried[1]


def test_live_recorder_retries_on_the_cpu_when_the_graphics_chip_fails_at_start(monkeypatch):
    from clipstudio import encoders
    from clipstudio.live import retry_without_hardware

    monkeypatch.setattr(encoders, "_broken", set())
    monkeypatch.setenv("CLIPSTUDIO_ENCODER", "qsv")

    class Fake:
        starts = 0
        proc = type("P", (), {"returncode": 1})()

        def start(self):
            self.starts += 1

        def written(self):
            return 0.0

    recorder = Fake()
    assert retry_without_hardware(recorder) and recorder.starts == 1
    assert not retry_without_hardware(recorder)  # already on the CPU: a real failure
