"""Compose independently callable measurements into a versioned evidence report."""
from pathlib import Path

from . import media, speech, video
from .media import MediaError, ff, pcm_input, stamp

EXPECTED = (MediaError, OSError, ImportError, ValueError, KeyError)


def optional(report, name, fn):
    try:
        return {"status": "ok", **fn()}
    except EXPECTED as exc:
        report["unfinished"].append({"feature": name, "status": "unavailable", "reason": str(exc)})
        return {"status": "unavailable", "reason": str(exc)}


def review_window(rows, origin, duration):
    events = [e for e in rows.get("events", []) if e["start_s"] < origin+duration]
    anchor = next((e for e in events if e["kind"] == "clipping_candidate"), next(iter(events), None))
    if not anchor:
        anchor = next((r for r in rows.get("intervals", [])
                       if r["kind"] != "silence" and r["start_s"] < origin+duration), None)
    at = anchor["start_s"]-origin if anchor else 0
    return max(0, at-.25), min(duration, at+1.25), anchor["kind"] if anchor else "window_start"


def review_clip(path, rate, channels, origin, window, folder, prefix, layout):
    a, b, reason = window
    name = prefix+"review.wav"
    ff([*pcm_input(path, rate, channels, layout), "-ss", f"{a:.9f}", "-t", f"{b-a:.9f}", "-c:a", "pcm_s16le", folder/name])
    return {"file": name, "start_s": stamp(origin+a), "end_s": stamp(origin+b), "reason": reason}


def analyze_audio(src, args, folder, tmp, report, prefix="", labels=None, make_review=True):
    from . import audio
    import numpy as np

    path = tmp/"native.f32"
    rate, channels = media.native_pcm(src, path)
    pcm = np.memmap(path, dtype="<f4", mode="r").reshape(-1, channels)
    duration = len(pcm)/rate
    is_end = src.duration is not None and abs(src.start+duration-src.duration) < max(.025, 2/rate) and src.end >= src.duration-1e-6
    result, ch = audio.analyze(pcm, rate, src.start, args.gate_dbfs, is_end)
    def section(name, fn):
        return optional(report, prefix+name, fn)
    layout = src.streams("audio")[0].get("channel_layout")
    result["channel_layout"] = layout
    spectral = audio.spectrum(pcm, rate, ch)
    result["spectrum"] = spectral[0]
    result["loudness"] = section("loudness", lambda: audio.loudness(path, rate, channels, duration, layout))
    result["speech_activity"] = (section("speech_activity", lambda: audio.speech_activity(path, rate, channels, ch, src.start, duration))
                                 if args.vad == "webrtc" else {"status": "not_requested"})
    if args.no_plots:
        result["plots"] = {"status": "not_requested"}
    else:
        result["plots"] = section("plots", lambda: {"files": audio.plots(pcm, rate, src.start, spectral, folder, prefix)})
    result["review"] = {"status": "not_requested"}
    if make_review:
        window = review_window(result, src.start, duration)
        result["review"] = section("review", lambda: review_clip(path, rate, channels, src.start, window, folder, prefix, layout))
    if args.model:
        result["transcript"] = section("transcription", lambda: speech.transcribe(path, rate, channels, src.start, duration, args, tmp))
    else:
        result["transcript"] = {"status": "not_requested", "reason": "Supply --model with a local whisper.cpp file."}
    if labels:
        from .reading import annotations
        result["annotations"] = section("annotations", lambda: annotations(labels, pcm, rate, src.start, src.duration))
    gold = [r for r in result.get("annotations", {}).get("intervals", []) if r["tier"] == "word"]
    if args.reference or (gold and args.model):
        def alignment():
            ref = Path(args.reference).read_text(encoding="utf-8-sig").strip() if args.reference else " ".join(w["label"] for w in gold)
            if result["transcript"]["status"] != "ok":
                # A fully matching manual word tier already locates the reference.
                if not gold:
                    raise MediaError("Reference alignment requires a transcript or supplied word labels.")
                if [speech.tokens(r["label"]) for r in gold] != [[t] for t in speech.tokens(ref)]:
                    raise MediaError("Manual word labels differ from the reference. Align with a transcript or correct the labels.")
                return {"reference": ref, "timing_basis": "supplied word labels", "wer": None,
                        "timed_reference_coverage": 1.0, "alignment": gold}
            return dict(speech.align_transcript(ref, result["transcript"], gold), timing_basis="ASR exact lexical matches")
        result["reference_alignment"] = section("reference_alignment", alignment)
    return result


def paired_reviews(data, origin, folder, tmp, report):
    window = review_window(data["a"], origin, min(data["a"]["duration_s"], data["b"]["duration_s"]))
    for key in ("a", "b"):
        row = data[key]
        row["review"] = optional(report, key+"-review", lambda: review_clip(
            tmp/key/"native.f32", row["sample_rate_hz"], row["channels"], origin, window, folder, key+"-", row["channel_layout"]))


def compare_audio(a, b, ta, tb):
    import numpy as np
    from .audio import db
    from .reading import paired_labels

    diff = {}
    for name in ("duration_s", "sample_peak_dbfs", "rms_dbfs", "active_rms_p95_p10_db", "pause_count"):
        vals = a.get(name), b.get(name)
        diff[name] = round(vals[1]-vals[0], 5) if None not in vals else None
    for name in ("integrated_lufs", "loudness_range_lu"):
        vals = a["loudness"].get(name), b["loudness"].get(name)
        diff[name] = round(vals[1]-vals[0], 3) if None not in vals else None
    signals = []
    for row, tmp in ((a, ta), (b, tb)):
        res = ff([*pcm_input(tmp/"native.f32", row["sample_rate_hz"], row["channels"], row.get("channel_layout")),
                  "-ac", "1", "-ar", "16000", "-f", "f32le", "-"])
        signals.append(np.frombuffer(res.stdout, dtype="<f4"))
    n = min(map(len, signals))
    if not n:
        raise MediaError("No overlapping samples for A/B comparison.")
    x, y = (s[:n].astype(np.float64) for s in signals)
    delta = y-x
    res = {"b_minus_a": diff, "overlap_s": stamp(n/16000), "mono_residual_rms_dbfs": db(np.sqrt(np.mean(delta**2))),
           "identical_mono_samples_in_overlap": bool(np.array_equal(x, y)),
           "mono_correlation": round(float(np.corrcoef(x, y)[0, 1]), 6) if n>1 and x.std()>0 and y.std()>0 else None,
           "basis": "16 kHz mono samples at equal window offsets; no time warping or gain matching"}
    if a.get("annotations", {}).get("status") == b.get("annotations", {}).get("status") == "ok":
        res["label_comparison"] = paired_labels(a["annotations"]["intervals"], b["annotations"]["intervals"])
    return res


def subtitle_report(src, folder, report):
    subs = optional(report, "subtitles", lambda: video.subtitles(src, folder))
    if subs["status"] == "unavailable" and not any(u["feature"] == "subtitles" for u in report["unfinished"]):
        report["unfinished"].append({"feature": "subtitles", "status": "unavailable", "reason": subs["reason"]})
    return subs


def visual_report(src, args, folder, tmp, report):
    visual = video.frames(src, folder, tmp, args.interval, args.max_frames, args.scene_threshold)
    result = {"visual": visual}
    if args.ocr:
        result["ocr"] = optional(report, "ocr", lambda: {"frames": video.ocr_frames(visual["frames"], folder, args.ocr)})
    else:
        result["ocr"] = {"status": "not_requested"}
    return result


def analyze_video(src, args, folder, tmp, report):
    if not src.streams("video"):
        raise MediaError("No video stream (cover art is excluded).")
    visual = optional(report, "visual", lambda: visual_report(src, args, folder, tmp, report))
    if visual["status"] == "ok":
        result = {k: v for k, v in visual.items() if k != "status"}
    else:
        result = {"visual": visual}
    subs = result["subtitles"] = subtitle_report(src, folder, report)
    if src.streams("audio"):
        result["audio_track"] = optional(report, "audio_track", lambda: media.extract(src, folder/"audio.wav"))
        result["audio"] = optional(report, "audio", lambda: analyze_audio(src, args, folder, tmp, report, labels=args.labels))
    else:
        result["audio"] = {"status": "not_applicable", "reason": "No audio stream."}
        if args.model or args.reference or args.labels:
            report["unfinished"].append({"feature": "speech", "status": "unavailable", "reason": "No audio stream."})
    a = result["audio"]
    result["timeline"] = video.timeline(result["visual"].get("frames", []), src.start, src.end, subs.get("cues", []),
                                        a.get("transcript", {}).get("segments", []), a.get("intervals", []))
    return result
