"""Local media I/O. Times are seconds on the container playback timeline."""
import json
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
import shutil
import subprocess

DEFAULT_WINDOW = 120.0
MAX_WINDOW = 600.0
PCM_BUDGET = 128 * 1024 * 1024


class MediaError(ValueError):
    pass


def run(args, *, timeout=180, loglevel=None):
    cmd = [str(a) for a in args]
    if loglevel:
        cmd[1:1] = ["-hide_banner", "-nostdin", "-loglevel", loglevel, "-n"]
    try:
        res = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except FileNotFoundError as exc:
        raise MediaError(f"Missing executable: {cmd[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaError(f"{cmd[0]} exceeded {timeout}s. Select a shorter interval.") from exc
    if res.returncode:
        detail = res.stderr.decode("utf-8", "replace").strip()[-1200:]
        raise MediaError(f"{Path(cmd[0]).name} exited {res.returncode}: {detail}")
    return res


def number(value):
    try:
        val = float(value)
    except (ValueError, TypeError):
        return None
    return val if math.isfinite(val) else None


def stamp(t):
    return round(float(t), 6)


def local_file(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise MediaError(f"Local file does not exist: {path.name}")
    return path


@dataclass
class Source:
    path: Path
    metadata: dict
    start: float
    end: float
    duration: float | None
    limited: bool

    @property
    def length(self):
        return self.end - self.start

    def streams(self, kind):
        return [s for s in self.metadata["streams"] if s["codec_type"] == kind
                and not s.get("disposition", {}).get("attached_pic")]

    def inputs(self):
        # Keep inter-stream offsets; reset the container origin at the seek point.
        return ["-ss", f"{self.start:.9f}", "-t", f"{self.length:.9f}",
                "-protocol_whitelist", "file,pipe", "-threads", "2", "-i", self.path]

    def info(self):
        keys = ("index", "codec_type", "codec_name", "channels", "channel_layout", "sample_rate", "width",
                "height", "avg_frame_rate", "start_time", "duration", "time_base")
        return {"file": self.path.name, "format": self.metadata["format"].get("format_name"),
                "duration_s": self.duration, "container_start_s": number(self.metadata["format"].get("start_time")),
                "streams": [{k: s[k] for k in keys if k in s} for s in self.metadata["streams"]],
                "window": {"start_s": self.start, "end_s": self.end, "capped": self.limited}}


def source(path, start=0, end=None, *, audio_budget=False):
    path = local_file(path)
    raw = run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
               "-show_streams", "-show_format", "-of", "json", path], timeout=30)
    meta = json.loads(raw.stdout)
    dur = number(meta["format"].get("duration"))
    origin = number(meta["format"].get("start_time")) or 0
    if dur is not None and origin > 0:
        # Matroska Segment Duration is an endpoint on its non-zero timestamp scale.
        if "matroska" in meta["format"].get("format_name", "").split(","):
            dur = stamp(dur-origin)
        elif "mov" in meta["format"].get("format_name", "").split(","):
            tracks = [s for s in meta["streams"] if s["codec_type"] in ("video", "audio", "subtitle")
                      and not s.get("disposition", {}).get("attached_pic")]
            if tracks and all(number(s.get("duration")) is not None for s in tracks):
                dur = stamp(max((number(s.get("start_time")) or 0)+float(s["duration"]) for s in tracks)-origin)
    if not math.isfinite(start) or start < 0 or (dur is not None and start >= dur):
        raise MediaError("Start must be a finite time inside the media.")
    if end is not None and (not math.isfinite(end) or end <= start):
        raise MediaError("End must be finite and later than start.")
    cap = MAX_WINDOW
    aud = next((s for s in meta["streams"] if s["codec_type"] == "audio"), None)
    if audio_budget and aud:
        cap = min(cap, PCM_BUDGET / (4 * int(aud["sample_rate"]) * int(aud["channels"])))
    requested = (start + min(DEFAULT_WINDOW, cap)) if end is None else end
    stop = min(requested, dur) if dur is not None else requested
    if stop - start > cap + 1e-6:
        raise MediaError(f"Window exceeds the {cap:.2f}s budget for this source. Specify a shorter range.")
    return Source(path, meta, start, stop, dur, end is None and (dur is None or stop < dur))


def ff(args, level="error", timeout=180):
    return run(["ffmpeg", "-filter_threads", "1", *args], loglevel=level, timeout=timeout)


def audio_args(src):
    streams = src.streams("audio")
    if not streams:
        raise MediaError("No audio stream.")
    return [*src.inputs(), "-map", f"0:{streams[0]['index']}", "-vn", "-sn", "-dn",
            "-af", f"aresample=async=1:first_pts=0,atrim=end={src.length:.9f}"]


def extract(src, path):
    args = audio_args(src)
    args[-1] += ",ashowinfo"
    res = ff([*args, "-threads", "1", "-map_metadata", "-1", path], level="info")
    frames = re.findall(r"ashowinfo[^\n]+?\bpts:(-?\d+) pts_time:[^\n]+?rate:(\d+) nb_samples:(\d+)",
                        res.stderr.decode("utf-8", "replace"))
    if not frames:
        path.unlink(missing_ok=True)
        raise MediaError("No decoded audio samples in the requested interval.")
    pts, rate, size = map(int, frames[-1])
    return {"file": path.name, "start_s": src.start, "end_s": stamp(min(src.end, src.start+(pts+size)/rate))}


def native_pcm(src, path):
    stream = src.streams("audio")[0]
    channels, rate = int(stream["channels"]), int(stream["sample_rate"])
    if src.length * rate * channels * 4 > PCM_BUDGET + 4 * channels:
        raise MediaError("PCM budget exceeded. Select a shorter audio interval.")
    ff([*audio_args(src), "-c:a", "pcm_f32le", "-f", "f32le", path])
    if path.stat().st_size == 0:
        raise MediaError("No audio samples in the requested interval.")
    return rate, channels


def pcm_input(path, rate, channels, layout=None):
    channel_layout = ["-channel_layout", layout] if layout and layout != "unknown" else []
    return ["-f", "f32le", "-ar", str(rate), "-ac", str(channels), *channel_layout, "-i", path]


def tools_available():
    import importlib.util
    return {"executables": {x: shutil.which(x) for x in ("ffmpeg", "ffprobe", "whisper-cli", "tesseract", "ffplay")},
            "python_modules": {x: importlib.util.find_spec(x) is not None for x in ("numpy", "matplotlib", "PIL", "webrtcvad")},
            "model_policy": "Only an explicitly selected local whisper.cpp model is loaded.",
            "platform": os.name}
