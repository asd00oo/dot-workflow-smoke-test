"""Create public, non-personal listening controls. Requires FFmpeg with flite."""

import argparse
import json
from pathlib import Path
import subprocess
import wave

import numpy as np

RATE = 16000
PASSAGES = [
    ("develop", "harbor", "slt", "The sun came out over the water.", "The boats were already on their way."),
    ("holdout", "library", "rms", "A small book was left on the table.", "The last page was still open."),
]


def speech(text, voice):
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"flite=text='{text}':voice={voice}",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    return np.frombuffer(result.stdout, dtype="<f4")


def wav(path, x):
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        w.writeframes(np.round(np.clip(x, -0.999, 0.999) * 32767).astype("<i2").tobytes())


def build(dest):
    dest.mkdir(parents=True, exist_ok=False)
    specs = []
    rng = np.random.default_rng(4151)
    for split, group, voice, first, second in PASSAGES:
        a, b = speech(first, voice), speech(second, voice)
        join = np.zeros(round(0.62 * RATE))
        tail = np.zeros(round(1.1 * RATE))
        clean = np.concatenate((a, join, b, tail))
        ref = f"{group}-reference.wav"
        wav(dest / ref, clean)

        def add(name, x, side, category, start=None, end=None):
            name = f"{group}-{name}.wav"
            wav(dest / name, x)
            specs.append(
                {
                    "group": group,
                    "split": split,
                    "a": ref,
                    "b": name,
                    "truth": {
                        "origin": "edit_control",
                        "side": side,
                        "category": category,
                        "start_s": start,
                        "end_s": end,
                        "preference": None,
                    },
                }
            )

        add("same", clean, "none", "none")
        extension = 0.26 if split == "develop" else 0.32
        changed = np.concatenate((a, join, np.zeros(round(extension * RATE)), b, tail))
        add("pause", changed, "B", "pause", len(a) / RATE, (len(a) + len(join)) / RATE + extension)
        start = len(clean) - len(tail)
        t = np.arange(round(0.75 * RATE)) / RATE
        x = clean.copy()
        freq = 1160 if split == "develop" else 740
        x[start : start + len(t)] += (
            0.14 * np.exp(-3 * t) * np.minimum(1, t / 0.010) * np.sin(2 * np.pi * freq * t)
        )
        add("tail", x, "B", "electronic", start / RATE, (start + len(t)) / RATE)
        if split == "develop":
            n = round(0.44 * RATE)
            noise = rng.normal(size=n)
            noise = np.convolve(noise, np.ones(6) / 6, mode="same") * np.hanning(n) * 0.14
            x = clean.copy()
            start = len(a) + round(0.08 * RATE)
            x[start : start + n] += noise
            add("air", x, "B", "breath_wind", start / RATE, (start + n) / RATE)
        else:
            start = len(a) + len(join)
            n = min(round(0.85 * RATE), len(b))
            x = clean.copy()
            time = np.arange(n) / RATE
            x[start : start + n] *= 1 - np.hanning(n) * (0.55 - 0.55 * np.cos(2 * np.pi * 110 * time))
            add("metal", x, "B", "metallic", start / RATE, (start + n) / RATE)
    (dest / "manifest.json").write_text(json.dumps({"trials": specs}, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    build(parser.parse_args().new_directory)
