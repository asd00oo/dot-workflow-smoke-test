"""Run a complete file in bounded windows and preserve the type and origin of each claim."""

import json

from avsense import media
from .models import Flamingo, LocalServer, Native, SmallModels, abstain
from .protocol import RATE, digest

ERRORS = (ValueError, OSError, ImportError, RuntimeError, KeyError, IndexError, TypeError)
CATEGORIES_ZH = {
    "naturalness": "自然度／機械感",
    "electronic": "電子音或異常尾音",
    "metallic": "金屬感",
    "breath_wind": "氣聲或風聲",
    "pause": "停頓",
    "prosody": "節奏／抑揚／重音",
    "transition": "段落銜接",
    "timbre": "音色一致性",
    "fatigue": "久聽感受",
    "latin_pronunciation": "拉丁語發音",
    "other": "其他差異",
    "none": "未指出問題",
    "unknown": "無法判斷",
}


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


class Engine:
    def __init__(self, name, models=None, port=8791):
        self.name = name
        self.problem = None
        self.model = None
        self.info = {"requested": name, "ready": False}
        try:
            if name == "screen":
                self.model = SmallModels(models)
            elif name == "nisqa":
                from .naturalness import Naturalness

                self.model = Naturalness(models)
            elif name == "native":
                self.model = Native(LocalServer(port))
            elif name == "flamingo":
                self.model = Native(Flamingo(models))
            else:
                raise ValueError("Unknown engine")
            self.info.update(self.model.info, ready=True)
        except ERRORS as e:
            self.problem = str(e)
            self.info["reason"] = self.problem


def pcm_window(src, start, end):
    bounded = media.Source(src.path, src.metadata, start, end, src.duration, False)
    res = media.ff(
        [
            *media.audio_args(bounded),
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "s16le",
            "-c:a",
            "pcm_s16le",
            "pipe:1",
        ]
    )
    if not res.stdout:
        raise ValueError("No decoded samples in requested interval")
    return res.stdout


def objective_file(path, src):
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    ref = doc["sources"][0]
    if (
        doc.get("command") != "audio"
        or ref.get("file") != src.path.name
        or not isinstance(ref.get("duration_s"), (int, float))
        or abs(ref["duration_s"] - src.duration) > 0.05
    ):
        raise ValueError("Objective report and source filename, duration or command differ")
    if ref.get("sha256") and ref["sha256"] != digest(src.path):
        raise ValueError("Objective report source hash differs")
    data = doc["analysis"]["audio"]
    return {
        "report": str(path.resolve()),
        "report_sha256": digest(path),
        "source_identity": "sha256" if ref.get("sha256") else "filename_and_duration_only",
        "window": ref["window"],
        "measurements": {
            k: data[k] for k in ("duration_s", "sample_peak_dbfs", "rms_dbfs", "pause_count") if k in data
        },
        "loudness": {
            k: v for k, v in data.get("loudness", {}).items() if k in ("integrated_lufs", "loudness_range_lu")
        },
    }


def summarize(rows, partial):
    usable = [r for r in rows if r["status"] == "ok"]
    if not usable:
        return abstain("這次沒有可核對的模型判斷。")
    # Select a single cue for the front page; the complete timeline remains in windows.
    loc = {"low": 0, "medium": 1, "high": 2}
    best = max(usable, key=lambda r: (r["judgment"]["side"] in ("A", "B"), loc[r["judgment"]["confidence"]]))
    result = best["judgment"].copy()
    if partial or len(rows) > 1:
        result["preference"] = "unknown"
    return result


def render(rep, dest):
    lines = [
        "# 朗讀審查",
        "",
        rep["conclusion"],
        "",
        f"使用引擎 `{rep['engine']['requested']}`。人工處置為{rep['human_review']['action']}。",
        "",
    ]
    for side, src in rep["sources"].items():
        lines.append(f"- {side}　{src['file']}，{src['duration_s']:.2f} 秒")
    lines += ["", "## 回聽位置", ""]
    for r in rep["windows"]:
        j = r["judgment"]
        where = f"{j['start_s']:.2f}–{j['end_s']:.2f} 秒" if j["start_s"] is not None else "未定位"
        lines.append(
            f"- {r['start_s']:.2f} 秒起的視窗。{j['side']}，{CATEGORIES_ZH[j['category']]}，{where}。"
            f"信心 {j['confidence']}。{j['evidence']} {j['action']}"
        )
    for v in rep["previews"]:
        lines.append(f"- [{v['side']} 試聽 {v['start_s']:.2f}–{v['end_s']:.2f} 秒]({v['file']})")
    if "long_form" in rep["human_review"]:
        lines.extend(["", rep["human_review"]["long_form"]])
    if rep["objective"]:
        lines += ["", "## 既有聲學量測", ""]
        for side, v in rep["objective"].items():
            lines.append(
                f"- {side}　{json.dumps(v['measurements'], ensure_ascii=False)}。來源核對 `{v['source_identity']}`。"
            )
    if rep["unfinished"]:
        lines += ["", "## 待確認", "", *[f"- {s}" for s in rep["unfinished"]]]
    lines += ["", "[完整證據與來源時間](report.json)", ""]
    (dest / "summary.md").write_text("\n".join(lines), encoding="utf-8")


def review_pair(paths, engine, dest, objectives=None):
    sources = {}
    rep = {
        "schema": 1,
        "engine": dict(engine.info),
        "status": "ok",
        "sources": {},
        "windows": [],
        "objective": {},
        "previews": [],
        "unfinished": [],
        "human_review": {"required": True, "action": "回聽後決定是否退修", "automatic_rejection": False},
    }
    try:
        for side, path in paths.items():
            src = media.source(path)
            if not src.streams("audio") or not src.duration:
                raise ValueError(f"{side}: source has no audio or no known duration")
            sources[side] = src
            rep["sources"][side] = {"file": src.path.name, "duration_s": src.duration, "sha256": digest(path)}
        if engine.problem:
            raise ValueError(engine.problem)
        stop = max(s.duration for s in sources.values())
        at = 0.0
        while at < stop:
            clips = {
                s: pcm_window(src, at, min(at + 16, src.duration))
                for s, src in sources.items()
                if at < src.duration
            }
            lengths = {s: len(buf) / (RATE * 2) for s, buf in clips.items()}
            if not all(any(buf) for buf in clips.values()):
                j = abstain("視窗中有全靜音錄音，沒有可供比較的聽感內容。")
                evidence = {
                    "direct_audio": None,
                    "perceptual_estimates": {},
                    "input_guard": "digital_silence",
                }
            else:
                j, evidence = engine.model.evaluate(clips)
            if j["start_s"] is not None:
                j = dict(j, start_s=round(at + j["start_s"], 6), end_s=round(at + j["end_s"], 6))
            status = "invalid_output" if "invalid_output" in evidence else "ok"
            rep["windows"].append(
                {"start_s": at, "audible_duration_s": lengths, "status": status, "judgment": j, **evidence}
            )
            if status != "ok":
                rep["unfinished"].append(f"{at:.2f}s: " + evidence["invalid_output"])
            at += 16
        if len(rep["windows"]) > 1:
            rep["human_review"]["long_form"] = "跨視窗的段落銜接、語意重音與長篇耐聽度需完整回聽。"
    except ERRORS as e:
        rep["unfinished"].append(str(e))
    for side, path in (objectives or {}).items():
        try:
            rep["objective"][side] = objective_file(path, sources[side])
        except ERRORS as e:
            rep["unfinished"].append(f"客觀報告 {side}：{e}")
    rep["prediction"] = summarize(rep["windows"], bool(rep["unfinished"]))
    p = rep["prediction"]
    if p["side"] in ("A", "B"):
        rep["conclusion"] = f"先回聽 {p['side']} 的{CATEGORIES_ZH[p['category']]}。{p['evidence']}"
    elif p["preference"] in ("A", "B"):
        rep["conclusion"] = f"模型暫偏好 {p['preference']}，需人工核對。{p['evidence']}"
    elif p["side"] == "none":
        rep["conclusion"] = "這個視窗未指出明確異常，整體聽感仍由人工驗收。"
    else:
        rep["conclusion"] = "模型無法可靠裁決，交由人工回聽。"
    anchor = p["start_s"] if p["start_s"] is not None else 0.0
    end = p["end_s"] if p["end_s"] is not None else anchor + 3.0
    for side, src in sources.items():
        # For unequal takes the same source offset is only a navigation aid.
        start = max(0.0, min(anchor - 0.35, src.duration - 2.0))
        finish = min(src.duration, max(start + 1.0, min(end + 0.35, start + 6.0)))
        try:
            clip = media.extract(
                media.Source(src.path, src.metadata, start, finish, src.duration, False), dest / f"{side}.wav"
            )
            rep["previews"].append({**clip, "side": side})
        except ERRORS as e:
            rep["unfinished"].append(f"試聽片段 {side}：{e}")
    rep["status"] = "partial" if rep["unfinished"] else "ok"
    save(dest / "report.json", rep)
    render(rep, dest)
    return rep
