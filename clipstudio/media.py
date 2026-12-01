from __future__ import annotations
import json, logging, math, re, shutil, subprocess, tempfile, time
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path


class MediaError(RuntimeError):
    pass


@dataclass
class MediaInfo:
    path: str
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    format_name: str = ""


def find_tool(name: str) -> str:
    from .paths import bundled

    found = bundled(name) or shutil.which(name)
    if found:
        return found
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            pass
    raise MediaError(
        f"{name} was not found. Install FFmpeg and ensure {name} is on PATH."
    )


_FFMPEG_REASONS = (
    (("no space left", "not enough space", "disk full", "error number -28"),
     "your disk is full. Pick another Save folder or free some space"),
    (("cannot allocate memory", "out of memory", "malloc of size", "failed to allocate", "memory allocation"),
     "this PC ran out of memory. Close other apps, or pick a lower quality, and try again"),
    (("permission denied", "access is denied"),
     "MasterClip isn't allowed to save in this folder. Pick another Save folder"),
    (("moov atom not found",), "the video file is damaged or only half downloaded. Get the video again"),
)


def ffmpeg_failure(what: str, stderr: str, code: int | None = None) -> MediaError:
    """The error to raise when FFmpeg fails: one readable line for the screen, everything in app.log."""
    logging.getLogger("clipstudio.ffmpeg").error("%s (exit code %s)\n%s", what, code, (stderr or "").strip())
    low = (stderr or "").lower()
    for needles, reason in _FFMPEG_REASONS:
        if any(n in low for n in needles):
            return MediaError(f"{what}: {reason}.")
    lines = [re.sub(r"^(\[[^\]]*\]\s*)+", "", line.strip()) for line in (stderr or "").splitlines()
             if "Parsed_ass" not in line and "while decoding" not in line]  # chatter, not the cause
    # The first line that names a problem is the cause; later ones are FFmpeg shutting down.
    cause = next((line for line in lines
                  if re.search(r"(?i)error|invalid|fail|unable|could not|cannot|impossible|no such|abort", line)), "")
    cause = cause or next((line for line in reversed(lines) if line), "")
    if not cause:
        return MediaError(f"{what}: FFmpeg stopped without saying why (exit code {code}). "
                          "An antivirus can do this; allow MasterClip in it and try again.")
    cause = re.sub(r"https?://\S+", "[link]", cause)
    return MediaError(f"{what}: {cause[:220]}")


def concat_line(path) -> str:
    """One entry of an FFmpeg concat list; folder names like "Ravi's PC" must not end the quote."""
    escaped = Path(path).as_posix().replace("'", "'\\''")
    return f"file '{escaped}'\n"


def _sideways(stream: dict) -> bool:
    """Phone videos are stored lying down with a "turn me" flag; FFmpeg turns them while reading."""
    values = [d.get("rotation") for d in stream.get("side_data_list") or []]
    values.append((stream.get("tags") or {}).get("rotate"))
    for value in values:
        try:
            return abs(round(float(value))) % 180 == 90
        except (TypeError, ValueError):
            continue
    return False


def parse_probe_output(data: dict, path: str = "") -> MediaInfo:
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video:
        raise MediaError("Input does not contain a video stream.")
    try:
        duration = float(
            data.get("format", {}).get("duration") or video.get("duration")
        )
    except (TypeError, ValueError):
        raise MediaError("Could not determine video duration.")
    if not (duration > 0) or not math.isfinite(duration):
        raise MediaError("Media duration must be positive and finite.")
    rate = video.get("avg_frame_rate", "0/1")
    try:
        fps = float(Fraction(rate))
    except (ValueError, ZeroDivisionError):
        fps = 0
    width, height = int(video.get("width", 0)), int(video.get("height", 0))
    if _sideways(video):
        width, height = height, width
    return MediaInfo(
        path,
        duration,
        width,
        height,
        fps,
        any(s.get("codec_type") == "audio" for s in streams),
        data.get("format", {}).get("format_name", ""),
    )


def probe_media(path, timeout=30) -> MediaInfo:
    p = Path(path)
    if not p.is_file():
        raise MediaError(f"Media file not found: {p}")
    cmd = [
        find_tool("ffprobe"),
        "-v",
        "error",
        "-show_streams",
        "-show_format",
        "-of",
        "json",
        str(p),
    ]
    try:
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=True
        )
    except subprocess.TimeoutExpired as e:
        raise MediaError("Media probe timed out.") from e
    except subprocess.CalledProcessError as e:
        raise ffmpeg_failure("Unable to read media", e.stderr, e.returncode) from e
    try:
        return parse_probe_output(json.loads(result.stdout), str(p))
    except json.JSONDecodeError as e:
        raise MediaError("FFprobe returned invalid metadata.") from e


def extract_audio(
    path, output_wav, sample_rate=16000, timeout=600, cancel_event=None
) -> Path:
    if cancel_event and cancel_event.is_set():
        raise MediaError("Audio extraction cancelled.")
    out = Path(output_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        find_tool("ffmpeg"),
        "-nostdin",
        "-y",
        "-i",
        str(path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(sample_rate),
        "-f",
        "wav",
        str(out),
    ]
    with tempfile.TemporaryFile(mode="w+b") as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
        started = time.monotonic()
        try:
            while proc.poll() is None:
                if cancel_event and cancel_event.is_set():
                    raise MediaError("Audio extraction cancelled.")
                if time.monotonic() - started > timeout:
                    raise MediaError("Audio extraction timed out.")
                time.sleep(0.1)
            if proc.returncode:
                err.seek(0, 2)
                err.seek(max(0, err.tell() - 6000))
                raise ffmpeg_failure("Audio extraction failed", err.read().decode("utf-8", "replace"),
                                     proc.returncode)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            out.unlink(missing_ok=True)
            raise
    return out
