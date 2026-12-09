"""Create small synthetic review inputs in a NEW directory. Python standard library."""
import argparse
import array
import math
from pathlib import Path
import random
import subprocess
import sys
import wave


def build(folder, video=False):
    folder.mkdir(parents=True)  # existing evidence is never overwritten
    rng = random.Random(427)
    rate = 16000
    a = array.array("h")
    for i in range(3*rate):
        t = i/rate
        v = 0.0
        if .30 <= t < .80 or 1.50 <= t < 2.10 or 2.40 <= t:
            v = .30 * math.cos(2*math.pi*200*t)
        elif 1.10 <= t < 1.32:
            v = .050 * rng.uniform(-1, 1)
        if 1.82 <= t < 1.86:
            v = 1.0
        if i == int(1.7*rate)+1:
            v = -.9
        a.append(round(v*32767))
    for name, samples in (("A", a), ("B", array.array("h", (round(s*.5) for s in a)))):
        if sys.byteorder != "little":
            samples.byteswap()
        with wave.open(str(folder/(name+".wav")), "wb") as out:
            out.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            out.writeframes(samples.tobytes())
    (folder/"reference.txt").write_text("māla mamma\n", encoding="utf-8")
    (folder/"labels.tsv").write_text(
        "tier\tlabel\tstart_s\tend_s\tclass\tid\n"
        "word\tmāla\t0.30\t0.80\t\tw1\nword\tmamma\t1.50\t2.10\t\tw2\n"
        "syllable\tmā\t0.30\t0.55\t\ts1\nsyllable\tla\t0.55\t0.80\t\ts2\n"
        "phone\taː\t0.33\t0.49\tlong_vowel\tp1\nphone\ta\t0.63\t0.71\tshort_vowel\tp2\n"
        "phone\tm\t1.50\t1.55\tsingleton\tp3\nphone\tmː\t1.80\t1.90\tgeminate\tp4\n"
        "breath\tnoise\t1.10\t1.32\t\tb1\nphrase\tfirst\t0.30\t0.80\t\tph1\n"
        "paragraph\tunit\t0.30\t2.10\t\tpar1\n", encoding="utf-8")
    if video:
        (folder/"cues.srt").write_text(
            "1\n00:00:00,200 --> 00:00:01,400\nFIRST\n\n2\n00:00:01,600 --> 00:00:02,800\nSECOND\n", encoding="utf-8")
        subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
                        "-f", "lavfi", "-i", "color=black:s=320x180:r=10:d=1.5",
                        "-f", "lavfi", "-i", "color=white:s=320x180:r=10:d=1.5",
                        "-i", str(folder/"A.wav"), "-i", str(folder/"cues.srt"),
                        "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                        "-map", "[v]", "-map", "2:a", "-map", "3:s", "-threads", "1",
                        "-c:v", "ffv1", "-c:a", "pcm_s16le", "-c:s", "srt", str(folder/"scene.mkv")], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--video", action="store_true")
    args = parser.parse_args()
    build(args.directory, args.video)
