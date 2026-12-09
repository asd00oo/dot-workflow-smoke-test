"""Bounded PCM measurements. Candidate labels describe acoustic evidence only."""
import json
import math
import re

import numpy as np

from .media import MediaError, ff, number, pcm_input, stamp

FRAME_S = 0.020
EVENT_LIMIT = 240


def db(value):
    return round(20 * math.log10(value), 2) if value > 0 else None


def runs(values):
    if len(values):
        edges = np.flatnonzero(values[1:] != values[:-1]) + 1
        for a, b in zip(np.r_[0, edges], np.r_[edges, len(values)]):
            yield int(a), int(b), values[a]


def scan(pcm, rate):
    """Summarize 20 ms frames in batches without duplicating the native PCM array."""
    step = max(1, round(rate * FRAME_S))
    frames = (len(pcm) + step - 1) // step
    features = {k: np.zeros(frames) for k in ("rms", "peak", "zcr", "jump", "slope", "jump_at", "clipped")}
    channel_energy = np.zeros(pcm.shape[1])
    previous = np.zeros(pcm.shape[1], dtype=np.float32)
    prior_rails = np.zeros((2, pcm.shape[1]), dtype=np.int8)
    for first in range(0, frames, 64):
        part = pcm[first * step:(first + 64) * step]
        if not np.isfinite(part).all():
            raise MediaError("Decoder returned non-finite audio samples.")
        count = (len(part) + step - 1) // step
        valid = np.minimum(step, len(part) - np.arange(count) * step)
        padded = np.pad(part, ((0, count * step - len(part)), (0, 0)), mode="edge")
        block = padded.reshape(count, step, -1)
        squares = np.square(block, dtype=np.float64).sum(axis=1)
        squares[-1] -= np.square(part[-1], dtype=np.float64) * (step - valid[-1])
        channel_energy += squares.sum(axis=0)
        power = squares / valid[:, None]
        ch = np.argmax(power, axis=1)
        dominant = block[np.arange(count), :, ch]
        ix = slice(first, first + count)
        features["rms"][ix] = np.sqrt(power.max(axis=1))
        features["peak"][ix] = np.abs(block).max(axis=(1, 2))
        features["zcr"][ix] = np.count_nonzero(np.diff(np.signbit(dominant), axis=1), axis=1) / valid
        delta = np.abs(np.diff(padded, axis=0, prepend=previous[None, :])).reshape(count, step, -1)
        if first == 0:
            delta[0, 0] = 0  # A selected window has no known preceding sample.
        previous = part[-1]
        features["jump"][ix] = delta.max(axis=(1, 2))
        features["jump_at"][ix] = np.argmax(delta.max(axis=2), axis=1)
        features["slope"][ix] = np.sqrt(np.square(delta).sum(axis=1).max(axis=1) / valid)
        rails = (part >= 0.999).astype(np.int8) - (part <= -0.999).astype(np.int8)
        extended = np.concatenate([prior_rails, rails])
        triple = (rails != 0) & (rails == extended[:-2]) & (rails == extended[1:-1])
        flagged = np.pad(triple.any(axis=1), (0, count * step - len(part)))
        features["clipped"][ix] = flagged.reshape(count, step).any(axis=1)
        prior_rails = extended[-2:]
    return features, step, channel_energy


def loudness(pcm_path, rate, channels, duration, layout):
    # FFmpeg's loudnorm reports BS.1770 input measurements before any processing.
    if channels > 2 and not layout:
        raise MediaError("Unknown multichannel layout prevents verified loudness weighting.")
    res = ff([*pcm_input(pcm_path, rate, channels, layout), "-af", "loudnorm=print_format=json",
              "-f", "null", "-"], level="info")
    matches = re.findall(r'\{\s*"input_i".*?\}', res.stderr.decode("utf-8", "replace"), re.S)
    if not matches:
        raise MediaError("FFmpeg loudnorm returned no measurements.")
    values = json.loads(matches[-1])
    return {"integrated_lufs": number(values["input_i"]) if duration >= .4 else None,
            "true_peak_dbtp": number(values["input_tp"]),
            "loudness_range_lu": number(values["input_lra"]) if duration >= 3 and number(values["input_i"]) is not None else None}


def speech_activity(pcm_path, rate, channels, channel, origin, duration):
    import webrtcvad
    detector = webrtcvad.Vad(2)
    data = ff([*pcm_input(pcm_path, rate, channels), "-af", f"pan=mono|c0=c{channel}",
               "-ar", "16000", "-f", "s16le", "-"]).stdout
    width = 640  # 20 ms, 16 kHz, int16 mono
    decisions = [detector.is_speech(data[i:i+width].ljust(width, b"\x00"), 16000)
                 for i in range(0, len(data), width)]
    rows = [{"kind": "speech" if flag else "non_speech", "start_s": stamp(origin+a*.02),
             "end_s": stamp(origin+min(b*.02, duration))} for a, b, flag in runs(np.array(decisions))]
    return {"engine": "WebRTC VAD", "mode": 2, "frame_s": .02, "channel": channel+1,
            "speech_duration_s": stamp(sum(r["end_s"]-r["start_s"] for r in rows if r["kind"] == "speech")),
            "intervals": rows[:EVENT_LIMIT], "interval_count": len(rows),
            "confidence": "uncalibrated voice activity; final incomplete frame zero-padded"}


def analyze(pcm, rate, origin, gate_db, at_media_end):
    f, step, energy = scan(pcm, rate)
    length = len(pcm) / rate
    rms_db = 20 * np.log10(np.maximum(f["rms"], 1e-12))
    active = rms_db >= gate_db
    noisy = active & (rms_db < -21) & (f["zcr"] > .14) & (f["zcr"] < .73)
    kinds = np.where(active, "speech_candidate", "silence").astype(object)
    for a, b, flag in runs(noisy):
        if flag and .06 <= (b-a)*step/rate <= 1.5:
            kinds[a:b] = "breath_candidate"

    def time(frame):
        return stamp(origin + min(frame * step / rate, length))

    intervals, pauses = [], []
    for a, b, kind in runs(kinds):
        begin, end = time(a), time(b)
        row = {"kind": kind, "start_s": begin, "end_s": end, "duration_s": stamp(end-begin)}
        if kind == "silence" and a > 0 and b < len(kinds) and end-begin >= .12 - 1e-6:
            pauses.append(dict(row, kind="pause"))
        if kind == "breath_candidate":
            selected = np.linspace(a, b-1, min(b-a, 12), dtype=int)
            row["envelope_dbfs"] = [[time(i), db(f["rms"][i])] for i in selected]
        intervals.append(row)

    events = []
    for a, b, flag in runs(f["clipped"] > 0):
        if flag:
            events.append({"kind": "clipping_candidate", "start_s": time(a), "end_s": time(b)})
    jumpy = (f["jump"] > .22) & (f["jump"] > 10 * f["slope"])
    for a, b, flag in runs(jumpy):
        if flag:
            i = a + np.argmax(f["jump"][a:b])
            t = stamp(origin + (i*step + f["jump_at"][i]) / rate)
            events.append({"kind": "click_or_splice_candidate", "start_s": t, "end_s": stamp(t + 1/rate)})
    # Low-frequency, sudden short energy bursts can be plosives or impacts.
    rise = np.diff(rms_db, prepend=rms_db[0])
    burst = (rise > 13) & (rms_db > -18) & (f["zcr"] < .08)
    for i in np.flatnonzero(burst):
        events.append({"kind": "plosive_candidate", "start_s": time(i), "end_s": time(i+1)})
    if at_media_end and active[-1] and np.abs(pcm[-1]).max() > .02:
        events.append({"kind": "abrupt_tail_candidate", "start_s": time(len(active)-1), "end_s": time(len(active))})
    events.sort(key=lambda e: e["start_s"])
    peak, rms = f["peak"].max(), math.sqrt(energy.sum() / pcm.size)
    active_db = rms_db[active]
    high, low = np.percentile(active_db, [95, 10]) if len(active_db) else (0, 0)
    tail = length - min((np.flatnonzero(active)[-1] + 1) * step/rate, length) if active.any() else length
    report = {"duration_s": stamp(length), "sample_rate_hz": rate, "channels": pcm.shape[1],
              "sample_peak_dbfs": db(peak), "rms_dbfs": db(rms),
              "crest_db": db(peak/rms) if rms else None,
              "active_rms_p95_p10_db": round(float(high-low), 2) if len(active_db) else None,
              "frame_s": step/rate, "gate_dbfs": gate_db,
              "activity_duration_s": stamp(sum(r["duration_s"] for r in intervals if r["kind"] != "silence")),
              "trailing_quiet_s": stamp(tail), "tail_at_source_end": bool(at_media_end),
              "intervals": intervals[:EVENT_LIMIT], "interval_count": len(intervals),
              "pauses": pauses[:EVENT_LIMIT], "pause_count": len(pauses),
              "events": events[:EVENT_LIMIT], "event_count": len(events),
              "confidence": {"levels": "measured on decoded PCM", "activity_and_events": "heuristic, uncalibrated"}}
    return report, int(np.argmax(energy))


def spectrum(pcm, rate, channel):
    nfft = max(64, 2**int(round(math.log2(.024 * rate))))
    window = np.hanning(nfft)
    count = min(600, max(1, 1_200_000//nfft), max(1, math.ceil(len(pcm)/(nfft/4))))
    centers = (np.arange(count)+.5)*len(pcm)/count
    # Read only the windows to be plotted, even on long high-rate inputs.
    indices = centers.astype(int)[:, None] + np.arange(nfft) - nfft//2
    blocks = pcm[np.clip(indices, 0, len(pcm)-1), channel]
    blocks[(indices < 0) | (indices >= len(pcm))] = 0
    magnitude = np.abs(np.fft.rfft(blocks*window)) * 2/window.sum()
    freq = np.fft.rfftfreq(nfft, 1/rate)
    power = np.mean(np.square(magnitude[:, 1:]), axis=0)
    stats = {"channel": channel+1, "window": "Hann", "fft_size": nfft, "windows": count,
             "bin_width_hz": round(rate/nfft, 4),
             "dominant_bin_hz": round(float(freq[1+np.argmax(power)]), 2) if power.any() else None,
             "centroid_hz": round(float(power @ freq[1:]/power.sum()), 2) if power.any() else None}
    return stats, freq, magnitude


def plots(pcm, rate, origin, spectral, folder, prefix):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    duration = len(pcm) / rate
    bins = min(900, len(pcm))
    bounds = np.linspace(0, len(pcm), bins+1, dtype=int)
    lower = [pcm[a:b].min() for a, b in zip(bounds, bounds[1:])]
    upper = [pcm[a:b].max() for a, b in zip(bounds, bounds[1:])]
    x = origin + bounds / rate
    fig = Figure(figsize=(8, 2.6), layout="constrained")
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    ax.fill_between(x, np.r_[lower, lower[-1]], np.r_[upper, upper[-1]], step="post", color="#236d80")
    for envelope in (lower, upper):
        ax.step(x, np.r_[envelope, envelope[-1]], where="post", color="#236d80", linewidth=.65)
    ax.set(xlim=(origin, origin+duration), ylim=(-1.04*max(1, -min(lower)), 1.04*max(1, max(upper))),
           xlabel="Source time (s)", ylabel="Amplitude", title="Waveform | min/max across channels")
    wave = prefix+"waveform.png"
    fig.savefig(folder/wave, dpi=120)

    stats, freq, magnitude = spectral
    nfft = stats["fft_size"]
    fig = Figure(figsize=(8, 3.2), layout="constrained")
    FigureCanvasAgg(fig)
    ax = fig.subplots()
    keep = freq <= min(8000, rate/2)
    spacing = rate / nfft / 1000
    picture = ax.imshow(20*np.log10(np.maximum(magnitude[:, keep].T, 1e-6)), origin="lower", aspect="auto",
                        extent=[origin, origin+duration, -spacing/2, freq[keep][-1]/1000+spacing/2],
                        vmin=-90, vmax=0, interpolation="nearest", cmap="magma")
    ax.set(xlabel="Source time (s)", ylabel="Frequency (kHz)", ylim=(0, freq[keep][-1]/1000+spacing/2),
           title=f"Spectrogram | channel {stats['channel']} | Hann {nfft} samples")
    fig.colorbar(picture, ax=ax, label="dBFS (sinusoid amplitude)")
    spec = prefix+"spectrogram.png"
    fig.savefig(folder/spec, dpi=120)
    return [wave, spec]
