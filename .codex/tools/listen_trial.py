"""Build anonymous listening trials, run one sealed split and score after inference."""

import argparse
import json
import math
from pathlib import Path
import random
import secrets
import subprocess
import sys
import tempfile

from avsense.media import ff, local_file
from listenkit.protocol import CATEGORIES, RATE, digest


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, data):
    Path(path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def clean_wav(src, dest):
    ff(
        [
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            local_file(src),
            "-map",
            "0:a:0",
            "-vn",
            "-map_metadata",
            "-1",
            "-fflags",
            "+bitexact",
            "-flags:a",
            "+bitexact",
            "-ar",
            str(RATE),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            dest,
        ]
    )


def prepare(manifest, out, seed=None):
    import wave

    out = out.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():
        raise ValueError("Use a fresh output directory")
    rng = random.Random(seed if seed is not None else secrets.randbits(128))
    rows = load(manifest)["trials"]
    if not rows:
        raise ValueError("Empty manifest")
    groups, fingerprints, key, packs = {}, {}, {}, {"develop": [], "holdout": []}
    rng.shuffle(rows)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        staging = Path(temp) / "built"
        for item in rows:
            split, group = item["split"], item["group"]
            if split not in packs or not group or groups.setdefault(group, split) != split:
                raise ValueError("Keep each passage and its variants in exactly one split")
            tid = f"{rng.getrandbits(64):016x}"
            folder = staging / "blinded" / split / tid
            folder.mkdir(parents=True)
            mapping = ["A", "B"]
            if rng.randrange(2):
                mapping.reverse()
            hashes, lengths = {}, {}
            for src_side, blind_side in zip(("a", "b"), mapping):
                path = folder / (blind_side + ".wav")
                clean_wav(Path(manifest).parent / item[src_side], path)
                hashes[blind_side] = digest(path)
                with wave.open(str(path)) as w:
                    lengths[blind_side] = w.getnframes() / w.getframerate()
                if not lengths[blind_side] or fingerprints.setdefault(hashes[blind_side], split) != split:
                    raise ValueError("Empty audio or same decoded audio appears in both splits")
            t = dict(item["truth"])
            if t.get("origin") not in ("edit_control", "human") or t.get("category") not in CATEGORIES:
                raise ValueError("Gold needs an origin and valid category")
            tr = {
                "A": mapping[0],
                "B": mapping[1],
                "none": "none",
                "unknown": "unknown",
                "equal": "equal",
                None: None,
            }
            t["side"], t["preference"] = tr[t["side"]], tr[t.get("preference")]
            if t["side"] not in ("A", "B", "none", "unknown") or t["preference"] not in (
                "A",
                "B",
                "equal",
                None,
                "unknown",
            ):
                raise ValueError("Invalid side or preference in gold")
            if (t["side"] in ("none", "unknown") or t["category"] in ("none", "unknown")) and t["side"] != t[
                "category"
            ]:
                raise ValueError("Gold side and category disagree")
            a, b = t.get("start_s"), t.get("end_s")
            if (a, b) != (None, None):
                if (
                    t["side"] not in lengths
                    or any(type(v) not in (float, int) or not math.isfinite(v) for v in (a, b))
                    or not 0 <= a < b <= lengths[t["side"]] + 0.001
                ):
                    raise ValueError("Gold interval outside the source")
            key[tid] = {
                "split": split,
                "group": group,
                "truth": t,
                "hashes": hashes,
                "source_to_blind": dict(zip(("A", "B"), mapping)),
            }
            packs[split].append({"id": tid, "sha256": hashes})
        for split, trials in packs.items():
            folder = staging / "blinded" / split
            folder.mkdir(parents=True, exist_ok=True)
            save(folder / "index.json", {"version": 1, "trials": trials})
        (staging / "judge").mkdir()
        save(staging / "judge" / "key.json", key)
        staging.rename(out)
    return {"blinded": str(out / "blinded"), "private_key": str(out / "judge" / "key.json")}


def run_split(pack, out, engine, models, port):
    from listenkit.review import Engine, review_pair

    index = load(pack / "index.json")
    if not index["trials"]:
        raise ValueError("Empty split")
    out.mkdir(parents=True, exist_ok=False)
    backend = Engine(engine, models, port)
    result = {"engine": backend.info, "index_sha256": digest(pack / "index.json"), "trials": {}}
    for r in index["trials"]:
        tid = r["id"]
        if len(tid) != 16 or any(c not in "0123456789abcdef" for c in tid):
            raise ValueError("Invalid anonymous trial ID")
        paths = {s: pack / tid / (s + ".wav") for s in ("A", "B")}
        if {k: digest(p) for k, p in paths.items()} != r["sha256"]:
            raise ValueError("Blind audio checksum mismatch")
        dest = out / tid
        dest.mkdir()
        rep = review_pair(paths, backend, dest)
        result["trials"][tid] = {
            "sha256": r["sha256"],
            "prediction": rep["prediction"],
            "status": rep["status"],
            "report": f"{tid}/report.json",
        }
        save(out / "predictions.json", result)
    return {"predictions": str(out / "predictions.json")}


def score(keyfile, predfile, split):
    key, preds = load(keyfile), load(predfile)["trials"]
    rows = []
    for tid, item in key.items():
        if item["split"] != split:
            continue
        entry = preds.get(tid, {})
        if entry and entry.get("sha256") != item["hashes"]:
            raise ValueError("Prediction belongs to different audio")
        t = item["truth"]
        p = entry.get("prediction") or {}
        side, cat = p.get("side", "unknown"), p.get("category", "unknown")
        valid = entry.get("status") == "ok"
        matched = valid and side == t["side"] and cat == t["category"]
        a, b = p.get("start_s"), p.get("end_s")
        overlap = None
        if t.get("start_s") is not None:
            overlap = 0.0
            if matched and a is not None and b is not None:
                intersection = max(0, min(t["end_s"], b) - max(t["start_s"], a))
                overlap = intersection / (max(b, t["end_s"]) - min(a, t["start_s"]))
        pref = t.get("preference")
        rows.append(
            {
                "id": tid,
                "group": item["group"],
                "origin": t["origin"],
                "gold_side": t["side"],
                "gold_category": t["category"],
                "status": entry.get("status", "missing"),
                "side": side,
                "category": cat,
                "abstained": not valid or side == "unknown",
                "side_correct": None if t["side"] == "unknown" else valid and side == t["side"],
                "side_and_reason_correct": None if t["category"] == "unknown" else matched,
                "interval_iou": overlap,
                "preference": p.get("preference", "unknown"),
                "gold_preference": pref,
                "preference_decided": None
                if pref in (None, "unknown")
                else valid and p.get("preference") in ("A", "B", "equal"),
                "preference_correct": None
                if pref in (None, "unknown")
                else valid and p.get("preference") == pref,
            }
        )
    if not rows:
        raise ValueError("No trials in selected split")
    extras = set(preds) - {r["id"] for r in rows}
    if extras:
        raise ValueError("Unexpected trial ID or predictions from another split")

    def tally(k):
        eligible = [r[k] for r in rows if r[k] is not None]
        return {"count": sum(bool(x) for x in eligible), "of": len(eligible)}

    loc = [r["interval_iou"] for r in rows if r["interval_iou"] is not None]
    controls = [r for r in rows if r["gold_side"] == "none"]
    return {
        "split": split,
        "trials": len(rows),
        "abstentions_or_missing": tally("abstained"),
        "side_correct": tally("side_correct"),
        "side_and_reason_correct": tally("side_and_reason_correct"),
        "localization_with_correct_reason_iou_at_least_0.3": {
            "count": sum(x >= 0.3 for x in loc),
            "of": len(loc),
        },
        "same_clip_false_alarms": {
            "count": sum(r["side"] in ("A", "B") for r in controls),
            "of": len(controls),
        },
        "preference_decided": tally("preference_decided"),
        "preference_agreement": tally("preference_correct"),
        "rows": rows,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("prepare")
    v.add_argument("manifest", type=Path)
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("--seed", type=int)
    v = sub.add_parser("run")
    v.add_argument("pack", type=Path)
    v.add_argument("--out", type=Path, required=True)
    v.add_argument("--engine", choices=("native", "screen", "nisqa", "flamingo"), default="native")
    v.add_argument("--models", type=Path)
    v.add_argument("--port", type=int, default=8791)
    v = sub.add_parser("score")
    v.add_argument("--key", type=Path, required=True)
    v.add_argument("--predictions", type=Path, required=True)
    v.add_argument("--split", choices=("develop", "holdout"), required=True)
    v.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    if a.cmd == "prepare":
        res = prepare(a.manifest, a.out, a.seed)
    elif a.cmd == "run":
        res = run_split(a.pack, a.out, a.engine, a.models, a.port)
    else:
        res = score(a.key, a.predictions, a.split)
        with a.out.open("x", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
        res = {k: v for k, v in res.items() if k != "rows"}
    print(json.dumps(res, ensure_ascii=False))
    return (
        3
        if a.cmd == "run"
        and any(x["status"] != "ok" for x in load(a.out / "predictions.json")["trials"].values())
        else 0
    )


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, ImportError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}, ensure_ascii=False))
        sys.exit(2)
