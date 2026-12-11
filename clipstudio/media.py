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


_FFMPEG_ZIPS = (
    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip",
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip",
)
_TOOLS = ("ffmpeg", "ffprobe")
_found: dict[str, str] = {}
_fetch_lock = __import__("threading").Lock()
# What the one-time FFmpeg download is doing, for the banner in the window.
ffmpeg_state = {"state": "unknown", "progress": 0.0, "error": ""}


def user_bin() -> Path:
    """A folder this user can always write to (Program Files can't be written by the app)."""
    import os

    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) / "Clip Studio" if base else Path.home() / ".clipstudio"
    return root / "bin"


def _works(exe) -> bool:
    try:
        done = subprocess.run([str(exe), "-version"], capture_output=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return done.returncode == 0 and b"version" in done.stdout[:200].lower()
    except (OSError, subprocess.SubprocessError):
        return False


def download_ffmpeg(dest=None) -> Path:
    """Fetch ffmpeg.exe + ffprobe.exe once (about 100 MB download) into `dest` (default: user_bin()).
    Used when the bundled copy is missing (antivirus quarantine, source-folder install)."""
    import urllib.request, zipfile

    dest = Path(dest or user_bin())
    dest.mkdir(parents=True, exist_ok=True)
    zip_path = dest / "ffmpeg-download.zip"
    last = None
    ffmpeg_state.update(state="downloading", progress=0.0, error="")

    def hook(blocks, size, total):
        if total > 0:
            ffmpeg_state["progress"] = round(min(0.99, blocks * size / total), 3)

    for url in _FFMPEG_ZIPS:  # two sources: either site can drop the connection
        try:
            urllib.request.urlretrieve(url, zip_path, reporthook=hook)
            with zipfile.ZipFile(zip_path) as z:
                for member in z.namelist():
                    name = Path(member).name
                    if name in ("ffmpeg.exe", "ffprobe.exe") and "/bin/" in member:
                        part = dest / (name + ".new")
                        part.write_bytes(z.read(member))
                        part.replace(dest / name)
            if all(_works(dest / f"{t}.exe") for t in _TOOLS):
                break
            last = RuntimeError("the downloaded FFmpeg didn't start")
        except Exception as e:
            last = e
        finally:
            zip_path.unlink(missing_ok=True)
    if not all((dest / f"{t}.exe").is_file() for t in _TOOLS):
        ffmpeg_state.update(state="failed", error=str(last or "no ffmpeg.exe in the file")[:200])
        raise MediaError(f"Could not download FFmpeg ({last or 'no ffmpeg.exe in the file'}).")
    ffmpeg_state.update(state="ok", progress=1.0)
    return dest


def _winget_ffmpeg(name: str) -> str | None:
    """winget installs FFmpeg but a running app / old terminal doesn't see the new PATH; look where it puts it."""
    import glob, os

    base = os.environ.get("LOCALAPPDATA")
    if not base:
        return None
    hits = glob.glob(os.path.join(base, "Microsoft", "WinGet", "Links", f"{name}.exe"))
    hits += glob.glob(os.path.join(base, "Microsoft", "WinGet", "Packages", "Gyan.FFmpeg*", "**", "bin", f"{name}.exe"),
                      recursive=True)
    return hits[0] if hits else None


def _locate(name: str) -> str | None:
    from .paths import bundled

    mine = user_bin() / f"{name}.exe"
    for found in (bundled(name), str(mine) if mine.is_file() else None, shutil.which(name), _winget_ffmpeg(name)):
        if found and Path(found).is_file():
            return found
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg

            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass
    return None


def tools_ready() -> bool:
    return all(_locate(t) for t in _TOOLS)


def ensure_ffmpeg() -> bool:
    """At app start: if FFmpeg is missing, get it now (in the background) instead of failing the
    buyer's first clip. Returns True when both tools are there."""
    if tools_ready():
        ffmpeg_state.update(state="ok", progress=1.0)
        return True
    with _fetch_lock:
        if tools_ready():
            ffmpeg_state.update(state="ok", progress=1.0)
            return True
        try:
            download_ffmpeg()
        except Exception as e:
            logging.getLogger("clipstudio.ffmpeg").error("FFmpeg download failed: %s", e)
            return False
    _found.clear()
    return tools_ready()


def find_tool(name: str) -> str:
    cached = _found.get(name)
    if cached and Path(cached).is_file():
        return cached
    found = _locate(name)
    if not found and name in _TOOLS and ensure_ffmpeg():
        found = _locate(name)
    if found:
        _found[name] = found
        return found
    raise MediaError(
        "MasterClip couldn't find FFmpeg (the video tool it needs) and couldn't download it. "
        "Check your internet and press Try again. If your antivirus removed it, allow MasterClip "
        "there, or reinstall with the latest MasterClipSetup.exe. "
        "Still stuck? Email anintellectualcompany.contact@gmail.com."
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
