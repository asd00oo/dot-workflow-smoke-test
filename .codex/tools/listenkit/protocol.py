"""The model receives only neutral instructions and anonymous PCM."""

import base64
import hashlib
import io
import json
import math
from pathlib import Path
import wave

RATE = 16000
CATEGORIES = (
    "naturalness",
    "electronic",
    "metallic",
    "breath_wind",
    "pause",
    "prosody",
    "transition",
    "timbre",
    "fatigue",
    "latin_pronunciation",
    "other",
    "none",
    "unknown",
)
CONFIDENCE = ("low", "medium", "high")
FORMAT = {
    "side": "A, B, none or unknown (side with clearest issue)",
    "category": "one of " + ", ".join(CATEGORIES),
    "start_s": "seconds relative to the affected recording, or null",
    "end_s": "seconds relative to the affected recording, or null",
    "confidence": "low, medium or high (your own assessment)",
    "evidence": "short audible basis or what you could not judge",
    "action": "one specific adjustment or what a listener should check",
    "preference": "A, B, equal or unknown (single recording: unknown)",
}
GUIDE = (
    "Review the audible delivery, voice and recording for a listener. Do not transcribe. "
    "Report the clearest local issue. Include only what you can actually hear. An issue may be "
    "absent; use none for no audible issue and unknown when uncertain. Prefer unknown for "
    "specialist pronunciation, semantic stress or listening fatigue without sufficient evidence. "
    "Never infer a cause from how the audio was made. Return one JSON object, exactly these keys: "
    + json.dumps(FORMAT)
    + "."
)


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def wav_bytes(pcm):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        w.writeframes(pcm)
    return out.getvalue()


def stimulus(clips):
    if len(clips) == 1:
        side, pcm = next(iter(clips.items()))
        return wav_bytes(pcm), f"This is recording {side}. Times start at zero. " + GUIDE
    width = math.ceil(max(len(pcm) for pcm in clips.values()) / (2 * RATE))
    # Equal slots conceal source durations. Never include filenames, labels, reports or prior opinions.
    padded = [clips[s].ljust(width * RATE * 2, b"\0") for s in ("A", "B")]
    audio = wav_bytes(padded[0] + bytes(RATE * 2) + padded[1])
    prompt = (
        f"You hear two anonymous recordings of the same passage in one file. A starts at 0 s; "
        f"B starts at {width + 1} s. Each slot lasts {width} s, with a silent separator. "
        "Ignore padding. Use seconds from the start of the affected recording, including for B. "
        "The two recordings may be identical. " + GUIDE
    )
    return audio, prompt


def parse_reply(content, lengths):
    if not isinstance(content, str):
        raise ValueError("Model returned no text")
    s = content.strip()
    if s.startswith("```") and s.endswith("```"):
        s = s.split("\n", 1)[-1][:-3].strip()
    row = json.loads(s)
    if not isinstance(row, dict) or set(row) != set(FORMAT):
        raise ValueError("Model reply does not match the evidence fields")
    side, cat = row["side"], row["category"]
    if side not in (*lengths, "none", "unknown") or cat not in CATEGORIES:
        raise ValueError("Invalid issue side or category")
    if (side in ("none", "unknown") or cat in ("none", "unknown")) and side != cat:
        raise ValueError("Uncertain or absent issue must be explicit")
    allowed = ("A", "B", "equal", "unknown") if len(lengths) == 2 else ("unknown",)
    if row["preference"] not in allowed or row["confidence"] not in CONFIDENCE:
        raise ValueError("Invalid preference or confidence")
    if not all(isinstance(row[k], str) and row[k].strip() for k in ("evidence", "action")):
        raise ValueError("Missing audible basis or action")
    a, b = row["start_s"], row["end_s"]
    if a is None and b is None:
        return row
    if side not in lengths or any(type(v) not in (float, int) or not math.isfinite(v) for v in (a, b)):
        raise ValueError("Invalid time or side")
    if not 0 <= a < b <= lengths[side] + 0.001:
        raise ValueError("Claimed interval falls outside the source audio")
    return row


def audio_content(data):
    return {
        "type": "input_audio",
        "input_audio": {"format": "wav", "data": base64.b64encode(data).decode("ascii")},
    }
