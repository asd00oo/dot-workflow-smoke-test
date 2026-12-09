import argparse
import json
import math
import os
from pathlib import Path
import tempfile

from . import media, pipeline, speech, video
from .media import MediaError


def main_parser():
    parser = argparse.ArgumentParser(description="Offline timestamped media evidence for agents")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="list local dependencies and model policy")
    commands = {"audio": "analyze an audio stream", "compare": "compare two audio streams",
                "clip": "extract or replay a selected audio interval", "video": "analyze a video timeline",
                "probe": "inspect stream metadata", "transcribe": "only run local speech recognition",
                "reading": "only measure supplied linguistic annotations", "frames": "only select representative frames",
                "subtitles": "only extract embedded text cues"}
    for name, help_text in commands.items():
        p = sub.add_parser(name, help=help_text)
        p.add_argument("input", type=Path)
        p.add_argument("--out", required=True, type=Path, help="parent for a fresh run directory")
        p.add_argument("--start", type=float, default=0, help="absolute source seconds")
        p.add_argument("--end", type=float, help="exclusive absolute source seconds (default window up to 120s)")
        p.add_argument("--purpose", default="", help="review question to record verbatim")
        if name == "clip":
            p.add_argument("--format", choices=("wav", "flac", "mp3"), default="wav")
            p.add_argument("--play", action="store_true", help="play the exported interval locally with ffplay")
            continue
        if name in ("audio", "compare", "video", "transcribe"):
            p.add_argument("--model", type=Path, required=name == "transcribe", help="existing local whisper.cpp GGML file")
            p.add_argument("--asr-bin", default="whisper-cli")
            p.add_argument("--language", default="auto", help="Whisper language code, e.g. la")
            p.add_argument("--threads", type=int, default=2, choices=range(1, 17), metavar="1..16")
            p.add_argument("--gpu", action="store_true", help="allow this whisper.cpp build to use its GPU backend")
            p.add_argument("--reference", type=Path, help="UTF-8 text corresponding to the selected interval")
        if name in ("audio", "compare", "video"):
            p.add_argument("--gate-dbfs", default=-48.0, type=float, help="20 ms multichannel RMS activity threshold")
            p.add_argument("--no-plots", action="store_true")
            p.add_argument("--vad", choices=("energy", "webrtc"), default="energy", help="optional WebRTC speech decisions")
        if name in ("audio", "compare", "video", "reading"):
            p.add_argument("--labels", type=Path, required=name == "reading", help="independent TSV interval annotations on input A")
        if name == "compare":
            p.add_argument("other", type=Path)
            p.add_argument("--labels-b", type=Path)
        if name in ("video", "frames"):
            p.add_argument("--interval", type=float, default=5.0, help="seconds between candidate frames")
            p.add_argument("--scene-threshold", type=float, default=10, help="FFmpeg scdet threshold, 0..100")
            p.add_argument("--max-frames", type=int, choices=range(1, 33), default=8, metavar="1..32")
            p.add_argument("--ocr", metavar="LANG", help="Tesseract installed language, e.g. eng")
    return parser


def measurement(val, unit):
    return f"{val} {unit}" if val is not None else "無可用測值"


def audio_summary(row):
    if "duration_s" not in row:
        return []
    level = row["loudness"]
    lines = [f"解碼 {row['duration_s']:.3f} 秒，{row['sample_rate_hz']} Hz，{row['channels']} 聲道。",
             f"峰值 {measurement(row['sample_peak_dbfs'], 'dBFS')}，整合響度 {measurement(level.get('integrated_lufs'), 'LUFS')}。"
             f" 內部停頓 {row['pause_count']} 段，疑似異常 {row['event_count']} 處。"]
    if row.get("pauses"):
        p = max(row["pauses"], key=lambda x: x["duration_s"])
        lines.append(f"已列出的最長停頓為 {p['start_s']:.3f}–{p['end_s']:.3f} 秒（{p['duration_s']:.3f} 秒）。")
    if row.get("speech_activity", {}).get("status") == "ok":
        lines.append(f"WebRTC 判為有語音的區間合計 {row['speech_activity']['speech_duration_s']:.3f} 秒。")
    event_names = {"clipping_candidate": "疑似削波", "click_or_splice_candidate": "瞬間跳變，可能是爆音或接縫",
                   "abrupt_tail_candidate": "疑似截尾", "plosive_candidate": "疑似噴麥或短促衝擊"}
    for kind, label in event_names.items():
        e = next((event for event in row.get("events", []) if event["kind"] == kind), None)
        if e:
            t = (f"{e['start_s']:.6f}" if e["end_s"]-e["start_s"] < .001
                 else f"{e['start_s']:.3f}–{e['end_s']:.3f}")
            lines.append(f"- {t} 秒 · {label}")
    review = row["review"]
    if review["status"] == "ok":
        lines.append(f"[試聽 {review['start_s']:.3f}–{review['end_s']:.3f} 秒]({review['file']})")
    lines.extend(f"[{f}]({f})" for f in row["plots"].get("files", []))
    transcript = row["transcript"]
    if transcript["status"] == "ok":
        lines.append(f"辨識逐字稿（節錄）「{transcript['text'][:250]}」。")
        if transcript["words_per_min"] is not None:
            lines.append(f"每分鐘辨識到 {transcript['words_per_min']} 詞。")
    elif transcript["status"] == "not_requested":
        lines.append("本次未要求語音辨識。")
    else:
        lines.append("語音辨識未取得結果，原因見待完成項目。")
    ali = row.get("reference_alignment", {})
    if ali.get("status") == "ok":
        basis = "輸入標註" if ali.get("timing_basis") == "supplied word labels" else "辨識詞匹配"
        lines.append(f"依{basis}取得時間的參考詞占 {ali['timed_reference_coverage']:.1%}。")
        if ali.get("wer") is not None:
            lines.append(f"詞錯誤率 {ali['wer']:.1%}。")
    ann = row.get("annotations", {})
    if ann.get("status") == "ok":
        lines.append(f"已測量 {len(ann['intervals'])} 個標註區間。分組時長與時長比見 JSON。")
    return lines


def summary(report):
    lines = ["# 影音分析摘要", "", f"執行狀態 {report['status']}。"]
    if report["purpose"]:
        lines.extend(["", report["purpose"]])
    for s in report["sources"]:
        w = s["window"]
        lines.extend(["", f"{s['file']} · 來源時間 {w['start_s']:.3f}–{w['end_s']:.3f} 秒。"])
        if w["capped"]:
            lines.append("已套用預設分析上限，完整檔案仍有其他區間。")
    data = report["analysis"]
    if report["command"] == "probe" and report["sources"]:
        tracks = report["sources"][0]["streams"]
        lines.extend([f"- 軌 {s['index']} · {s['codec_type']} · {s.get('codec_name', '?')}" for s in tracks])
    if report["command"] == "transcribe" and "transcript" in data:
        lines.append(f"辨識逐字稿（節錄）「{data['transcript']['text'][:300]}」。")
    if report["command"] == "reading" and "annotations" in data:
        lines.append(f"共測量 {len(data['annotations']['intervals'])} 個標註區間。")
    if report["command"] == "subtitles" and "subtitles" in data:
        sub = data["subtitles"]
        lines.append(f"共 {len(sub['cues'])} 條字幕。" if sub["status"] == "ok" else sub["reason"])
    if report["command"] == "audio":
        lines += audio_summary(data.get("audio", {}))
    if report["command"] == "compare":
        for k, name in (("a", "A"), ("b", "B")):
            lines += ["", f"## 樣本 {name}", ""] + audio_summary(data.get(k, {}))
        comp = data.get("comparison", {})
        if comp.get("status") == "ok":
            lines.append(f"共同區間 {comp['overlap_s']:.3f} 秒，B 減 A 的 RMS 差值 "
                         f"{measurement(comp['b_minus_a']['rms_dbfs'], 'dB')}。")
    if report["command"] == "clip" and "clip" in data:
        clip = data["clip"]
        lines.append(f"[重播 {clip['start_s']:.3f}–{clip['end_s']:.3f} 秒]({clip['file']})")
    if report["command"] in ("video", "frames"):
        lines += audio_summary(data.get("audio", {}))
        visual, subs = data.get("visual", {}), data.get("subtitles", {}).get("cues", [])
        if "frames" in visual:
            lines += ["", f"共偵測到 {visual['scene_cut_count']} 處疑似切鏡，保留 {len(visual['frames'])} 張代表畫面。", ""]
        transcript = data.get("audio", {}).get("transcript", {}).get("segments", [])
        ocr = {r["frame"]: r["text"] for r in data.get("ocr", {}).get("frames", [])}
        for row in data.get("timeline", []):
            samples = [subs[i]["text"] for i in row["subtitle_indices"]]
            samples += [transcript[i]["text"] for i in row["speech_segment_indices"]]
            if ocr.get(row["frame"]):
                samples.append(ocr[row["frame"]])
            link = f"[畫面]({row['frame']})" if row["frame"] else "本段尚無取樣影格"
            lines.append(f"- {row['start_s']:.3f}–{row['end_s']:.3f} 秒 · {link} {' '.join(samples)[:130]}")
    if report["unfinished"]:
        lines.extend(["", "## 待完成", ""] + [f"- {u['feature']} · {u['reason']}" for u in report["unfinished"]])
    lines += ["", *report["limitations"], "", "[結構化結果](report.json)", ""]
    return "\n\n".join(lines).replace("\n\n\n\n", "\n\n")


def analyze(args, folder, tmp, report):
    if hasattr(args, "gate_dbfs") and (not math.isfinite(args.gate_dbfs) or not -120 <= args.gate_dbfs <= 0):
        raise MediaError("--gate-dbfs must be in [-120, 0].")
    if hasattr(args, "interval") and (not .1 <= args.interval <= 3600 or not 0 < args.scene_threshold <= 100):
        raise MediaError("Use --interval 0.1..3600 and --scene-threshold greater than 0 and at most 100.")
    src = media.source(args.input, args.start, args.end, audio_budget=args.command in ("audio", "compare", "video", "transcribe", "reading"))
    report["sources"].append(src.info())
    data = report["analysis"]
    if args.command == "probe":
        return
    if args.command in ("transcribe", "reading"):
        if not src.streams("audio"):
            raise MediaError("No audio stream.")
        path = tmp/"native.f32"
        rate, channels = media.native_pcm(src, path)
        if args.command == "transcribe":
            duration = path.stat().st_size/(4*channels*rate)
            data["transcript"] = speech.transcribe(path, rate, channels, src.start, duration, args, tmp)
            if args.reference:
                data["reference_alignment"] = pipeline.optional(report, "reference_alignment", lambda: speech.align_transcript(
                    args.reference.read_text(encoding="utf-8-sig"), data["transcript"]))
        else:
            import numpy as np
            from .reading import annotations
            pcm = np.memmap(path, dtype="<f4", mode="r").reshape(-1, channels)
            data["annotations"] = annotations(args.labels, pcm, rate, src.start, src.duration)
    elif args.command == "frames":
        data.update(pipeline.visual_report(src, args, folder, tmp, report))
        data["timeline"] = video.timeline(data["visual"]["frames"], src.start, src.end, [], [], [])
    elif args.command == "subtitles":
        data["subtitles"] = pipeline.subtitle_report(src, folder, report)
    elif args.command == "clip":
        name = "clip."+args.format
        path = folder/name
        data["clip"] = media.extract(src, path)
        data["clip"].update(encoded_duration_s=media.source(path).duration,
                            confidence="decoded source samples; encoded duration may include codec padding")
        if args.play:
            data["playback"] = pipeline.optional(report, "playback", lambda: play(path, src.length))
    elif args.command == "audio":
        if not src.streams("audio"):
            raise MediaError("No audio stream.")
        data["audio"] = pipeline.analyze_audio(src, args, folder, tmp, report, labels=args.labels)
    elif args.command == "compare":
        other = media.source(args.other, args.start, args.end, audio_budget=True)
        report["sources"].append(other.info())
        for k, source, labels in (("a", src, args.labels), ("b", other, args.labels_b)):
            (tmp/k).mkdir()
            if not source.streams("audio"):
                raise MediaError(f"No audio stream in {k.upper()}.")
            data[k] = pipeline.analyze_audio(source, args, folder, tmp/k, report, k+"-", labels, make_review=False)
        pipeline.paired_reviews(data, src.start, folder, tmp, report)
        data["comparison"] = pipeline.optional(report, "comparison", lambda: pipeline.compare_audio(data["a"], data["b"], tmp/"a", tmp/"b"))
    else:
        data.update(pipeline.analyze_video(src, args, folder, tmp, report))


def play(path, length):
    media.run(["ffplay", "-hide_banner", "-loglevel", "error", "-autoexit", "-nodisp", path], timeout=math.ceil(length)+15)
    return {"file": path.name}


def main(argv=None):
    args = main_parser().parse_args(argv)
    if args.command == "doctor":
        print(json.dumps(media.tools_available(), ensure_ascii=True))
        return 0
    report = {"schema_version": 1, "command": args.command, "purpose": args.purpose, "status": "ok",
              "timebase": "seconds from container playback origin, half-open [start_s, end_s)",
              "sources": [], "analysis": {}, "artifacts": [], "unfinished": [],
              "limitations": [] if args.command == "clip" else [
                  "活動、呼吸、爆音與接縫屬聲學候選，需回聽。發音、語意重音與自然度需獨立人工驗收。"]}
    try:
        args.out.mkdir(parents=True, exist_ok=True)
        folder = Path(tempfile.mkdtemp(prefix=args.command+"-", dir=args.out)).resolve()
        with tempfile.TemporaryDirectory(prefix="dot-av-") as scratch:
            os.environ.setdefault("MPLCONFIGDIR", str(Path(scratch)/"mpl"))
            try:
                analyze(args, folder, Path(scratch), report)
                if report["unfinished"]:
                    report["status"] = "partial"
            except pipeline.EXPECTED as exc:
                report["status"] = "error"
                report["unfinished"].append({"feature": args.command, "status": "error", "reason": str(exc)})
        report["artifacts"] = sorted(x.name for x in folder.iterdir() if x.is_file()) + ["summary.md", "report.json"]
        (folder/"summary.md").write_text(summary(report), encoding="utf-8")
        (folder/"report.json").write_text(json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)+"\n", encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}))
        return 2
    print(json.dumps({"status": report["status"], "report": str(folder/"report.json"), "summary": str(folder/"summary.md")},
                     ensure_ascii=True))
    return {"ok": 0, "partial": 3, "error": 2}[report["status"]]
