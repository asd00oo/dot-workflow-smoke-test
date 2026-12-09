"""Measure independently supplied word, syllable and phone boundaries."""
import csv
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

import numpy as np

from .audio import db
from .media import MediaError, number, stamp

TIERS = {"word", "syllable", "phone", "breath", "phrase", "paragraph"}


def load_labels(path, origin, end, source_duration):
    rows, omitted = [], 0
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if not {"tier", "label", "start_s", "end_s"}.issubset(reader.fieldnames or []):
            raise MediaError("Label TSV requires tier, label, start_s, end_s.")
        for i, row in enumerate(reader, 2):
            a, b = number(row["start_s"]), number(row["end_s"])
            if (row["tier"] not in TIERS or not (row["label"] or "").strip() or a is None or b is None
                    or not 0 <= a < b or (source_duration is not None and b > source_duration+.001)):
                raise MediaError(f"Invalid label or source bounds at TSV line {i}.")
            if a < origin-1e-6 or b > end+1e-6:
                omitted += 1
                continue
            rows.append({"tier": row["tier"], "label": row["label"].strip(), "start_s": a, "end_s": b,
                         "class": row.get("class") or "", "id": row.get("id") or ""})
    rows.sort(key=lambda r: (r["start_s"], r["end_s"]))
    return rows, omitted


def annotations(path, pcm, rate, origin, source_duration):
    rows, omitted = load_labels(path, origin, origin+len(pcm)/rate, source_duration)
    prev_end, durations = {}, defaultdict(list)
    for r in rows:
        tier = r["tier"]
        a, b = round((r["start_s"]-origin)*rate), round((r["end_s"]-origin)*rate)
        data = pcm[max(0, a):b]
        if len(data) == 0 or r["start_s"] < prev_end.get(tier, 0)-1e-6:
            raise MediaError(f"Empty samples or overlapping intervals in {tier} tier.")
        r["duration_s"] = stamp(r["end_s"]-r["start_s"])
        r["gap_before_s"] = stamp(r["start_s"]-prev_end[tier]) if tier in prev_end else None
        prev_end[tier] = r["end_s"]
        step = max(1, round(.01 * rate))
        index = np.arange(0, len(data), step)
        # Use average channel power, preserving anti-phase stereo energy.
        power = np.mean(np.square(data, dtype=np.float64), axis=1)
        counts = np.minimum(step, len(data)-index)
        levels = np.sqrt(np.add.reduceat(power, index)/counts)
        peak = int(np.argmax(levels))
        r["rms_dbfs"] = db(np.sqrt(power.mean()))
        r["envelope_dbfs"] = [[stamp(r["start_s"]+index[i]/rate), db(levels[i])]
                              for i in np.linspace(0, len(index)-1, min(10, len(index)), dtype=int)]
        r["peak_rms_at_s"] = stamp(r["start_s"]+index[peak]/rate) if levels[peak] else None
        if levels[peak]:
            above = np.flatnonzero(levels >= levels[peak]*.25)
            r["rise_to_peak_s"] = stamp((index[peak]-index[above[0]])/rate)
            r["fall_from_peak_s"] = stamp((index[above[-1]]-index[peak])/rate)
        if tier == "phone" and r["class"]:
            durations[r["class"]].append(r["duration_s"])
    phrases = [r for r in rows if r["tier"] == "phrase"]
    for phrase in phrases:
        for r in rows:
            if (r["tier"] == "syllable" and phrase["start_s"] <= r["start_s"] < r["end_s"] <= phrase["end_s"]
                    and r["rms_dbfs"] is not None and phrase["rms_dbfs"] is not None):
                r["rms_relative_to_phrase_db"] = round(r["rms_dbfs"]-phrase["rms_dbfs"], 2)
    stats = {k: {"n": len(v), "median_s": stamp(median(v))} for k, v in durations.items()}
    ratios = {}
    for longer, shorter in (("long_vowel", "short_vowel"), ("geminate", "singleton")):
        if longer in durations and shorter in durations:
            ratios[f"{longer}_over_{shorter}"] = round(median(durations[longer])/median(durations[shorter]), 4)
    return {"source": Path(path).name, "timing_basis": "supplied labels", "intervals": rows,
            "omitted_outside_window": omitted, "phone_duration_groups": stats, "median_ratios": ratios,
            "confidence": "conditional on supplied boundaries and classes"}


def paired_labels(first, second):
    def key(r):
        return r["tier"], r["id"] or r["label"]
    counts = [Counter(key(r) for r in rows) for rows in (first, second)]
    lookup = {key(r): r for r in second}
    pairs = []
    for a in first:
        k = key(a)
        if counts[0][k] != 1 or counts[1][k] != 1:
            continue
        b = lookup[k]
        pairs.append({"tier": k[0], "key": k[1], "a_start_s": a["start_s"], "b_start_s": b["start_s"],
                      "a_duration_s": a["duration_s"], "b_duration_s": b["duration_s"],
                      "b_minus_a_s": stamp(b["duration_s"]-a["duration_s"])})
    return {"pairs": pairs, "unpaired_a": len(first)-len(pairs), "unpaired_b": len(second)-len(pairs)}
