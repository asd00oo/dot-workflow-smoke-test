"""Bounded visual sampling, retained-frame OCR and embedded subtitle extraction."""
import re
import shutil

from .media import MediaError, ff, run, stamp


def spread(rows, n):
    if len(rows) <= n:
        return rows
    if n < 2:
        return rows[:n]
    return [rows[round(i*(len(rows)-1)/(n-1))] for i in range(n)]


def choose(rows, n):
    if len(rows) <= n:
        return rows
    priority = [r for i, r in enumerate(rows) if i == 0 or "scene" in r["reasons"]]
    priority_pts = {r["pts"] for r in priority}
    other = [r for r in rows if r["pts"] not in priority_pts]
    return sorted(spread(priority, n) + spread(other, max(0, n-len(priority))), key=lambda r: r["pts"])


def frames(src, folder, tmp, interval, limit, scene_threshold):
    from PIL import Image, ImageChops, ImageStat

    streams = src.streams("video")
    if not streams:
        raise MediaError("No video stream (cover art is excluded).")
    vid = [*src.inputs(), "-map", f"0:{streams[0]['index']}", "-an", "-sn"]
    selector = f"select='isnan(prev_t)+gt(floor((t+1e-8)/{interval}),floor((prev_t+1e-8)/{interval}))'"
    scan_size = "scale=w='min(160,iw)':h='min(120,ih)':force_original_aspect_ratio=decrease"
    scan = ff([*vid, "-vf", f"{scan_size},scdet=t={scene_threshold},metadata=mode=print:key=lavfi.scd.time,{selector},showinfo",
               "-fps_mode", "passthrough", "-f", "null", "-"], level="info")
    candidates = {}
    fmt = r"\[Parsed_(showinfo|metadata)_[^\]]+\]\s+(?:n|frame):\s*\d+\s+pts:\s*(-?\d+)\s+pts_time:([-\d.eE+]+)"
    for kind, ticks, seconds in re.findall(fmt, scan.stderr.decode("utf-8", "replace")):
        t = src.start + float(seconds)
        if not src.start-1e-6 <= t < src.end:
            continue
        key = int(ticks)
        row = candidates.setdefault(key, {"pts": key, "start_s": stamp(t), "reasons": []})
        reason = "interval" if kind == "showinfo" else "scene"
        if reason not in row["reasons"]:
            row["reasons"].append(reason)
    ordered = [candidates[k] for k in sorted(candidates)]
    if not ordered:
        raise MediaError("No video frame in the selected interval.")
    selected = choose(ordered, 3*limit)
    expr = "+".join(f"eq(pts,{r['pts']})" for r in selected)
    scale = "scale=w='min(640,iw)':h='min(480,ih)':force_original_aspect_ratio=decrease"
    ff([*vid, "-vf", f"select='{expr}',{scale}", "-fps_mode", "passthrough", "-q:v", "3",
        "-threads", "1", tmp/"frame-%04d.jpg"])
    files = sorted(tmp.glob("frame-*.jpg"))
    if len(files) != len(selected):
        raise MediaError("Frame extraction did not reproduce the scanned presentation timestamps.")
    unique, previous = [], None
    for r, path in zip(selected, files):
        with Image.open(path) as img:
            thumb = img.convert("RGB").resize((32, 24), Image.Resampling.BOX)
        if previous is not None and max(ImageStat.Stat(ImageChops.difference(previous, thumb)).mean) < 4:
            continue
        previous = thumb
        unique.append(dict(r, temp=path))
    kept = choose(unique, limit)
    for i, r in enumerate(kept, 1):
        r["file"] = f"frame-{i:03}.jpg"
        shutil.copyfile(r.pop("temp"), folder/r["file"])
    cuts = [r["start_s"] for r in ordered if "scene" in r["reasons"]]
    return {"frames": kept, "scene_cuts_s": cuts[:240], "scene_cut_count": len(cuts),
            "candidate_count": len(ordered), "extracted_for_dedup": len(selected), "deduplicated": len(selected)-len(unique),
            "interval_s": interval, "frame_limit": limit, "scene_threshold": scene_threshold,
            "confidence": "frame PTS measured; scene cuts and thumbnail similarity are heuristic"}


def ocr_frames(rows, folder, lang):
    results = []
    for frame in rows:
        r = run(["tesseract", folder/frame["file"], "stdout", "-l", lang, "--psm", "11"], timeout=30)
        txt = r.stdout.decode("utf-8", "replace").strip()
        results.append({"start_s": frame["start_s"], "frame": frame["file"], "text": txt[:2000],
                        "truncated": len(txt) > 2000})
    return results


def srt_seconds(s):
    h, m, sec = s.replace(",", ".").split(":")
    return int(h)*3600 + int(m)*60 + float(sec)


def srt_clock(t):
    ms = round(t*1000)
    seconds, ms = divmod(ms, 1000)
    minutes, s = divmod(seconds, 60)
    h, m = divmod(minutes, 60)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def subtitles(src, folder):
    tracks = src.streams("subtitle")
    text_codecs = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text", "sami", "microdvd", "hdmv_text_subtitle"}
    sub = next((s for s in tracks if s["codec_name"] in text_codecs), None)
    if not tracks:
        return {"status": "not_applicable", "reason": "No subtitle stream.", "cues": []}
    if sub is None:
        return {"status": "unavailable", "reason": "Only bitmap/unsupported subtitle tracks; supply a text track.", "cues": []}
    # Demux from the beginning so a cue already active at --start survives the crop.
    res = ff(["-protocol_whitelist", "file,pipe", "-i", src.path, "-map", f"0:{sub['index']}",
              "-t", f"{src.end:.9f}", "-c:s", "srt", "-f", "srt", "-"])
    text = res.stdout.decode("utf-8-sig").replace("\r\n", "\n")
    cues, blocks = [], []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = block.splitlines()
        if len(lines) < 3:
            continue
        match = re.match(r"(\d+:\d+:\d+,\d+)\s+-->\s+(\d+:\d+:\d+,\d+)", lines[1])
        if not match:
            raise MediaError("Unrecognized FFmpeg SRT timing.")
        a, b = map(srt_seconds, match.groups())
        a, b = max(a, src.start), min(b, src.end)
        if a < b:
            content = "\n".join(lines[2:])
            cues.append({"start_s": stamp(a), "end_s": stamp(b), "text": content})
            blocks.append(f"{len(cues)}\n{srt_clock(a)} --> {srt_clock(b)}\n{content}\n")
    (folder/"subtitles.srt").write_text("\n".join(blocks), encoding="utf-8")
    return {"status": "ok", "stream_index": sub["index"], "cues": cues, "file": "subtitles.srt"}


def timeline(frames, start, end, cues, asr, activity):
    rows = []
    def overlaps(items, a, b):
        return [i for i, r in enumerate(items) if r["start_s"] < b and a < r["end_s"]]
    anchors = [(f["start_s"], f["file"]) for f in frames]
    if not anchors or start < anchors[0][0]:
        anchors.insert(0, (start, None))
    for i, (a, file) in enumerate(anchors):
        b = anchors[i+1][0] if i+1 < len(anchors) else end
        rows.append({"start_s": a, "end_s": b, "frame": file,
                     "subtitle_indices": overlaps(cues, a, b), "speech_segment_indices": overlaps(asr, a, b),
                     "activity_interval_indices": overlaps(activity, a, b)})
    return rows
