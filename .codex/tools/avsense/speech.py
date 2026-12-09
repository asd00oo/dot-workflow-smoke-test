"""Offline transcription and sequence alignment. Never infer missing time boundaries."""
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from .media import MediaError, ff, local_file, pcm_input, run, stamp


def model_sha(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tokens(text):
    text = unicodedata.normalize("NFC", text).casefold()
    # Keep a diplomatic copy in the report. Fold only macrons for the lexical score.
    text = unicodedata.normalize("NFC", unicodedata.normalize("NFD", text).replace("\u0304", ""))
    return re.findall(r"[^\W_]+(?:['’][^\W_]+)*", text, re.UNICODE)


def transcribe(pcm_path, rate, channels, origin, duration, args, tmp):
    model = local_file(args.model)
    wav = tmp/"asr.wav"
    ff([*pcm_input(pcm_path, rate, channels), "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav])
    result = tmp/"whisper"
    cmd = [args.asr_bin, "-m", model, "-f", wav, "-l", args.language,
           "-t", str(args.threads), "-ml", "1", "-sow", "-oj", "-of", result, "-np"]
    if not args.gpu:
        cmd.append("-ng")
    run(cmd, timeout=max(120, int(duration*6)))
    output = result.with_suffix(".json")
    if not output.is_file():
        raise MediaError("whisper-cli did not produce its JSON output. Check the binary, language and model.")
    data = json.loads(output.read_text(encoding="utf-8"))
    if not isinstance(data.get("transcription"), list):
        raise MediaError("Unsupported whisper.cpp JSON (missing transcription array).")
    actual_language = data.get("result", {}).get("language")
    if args.language != "auto" and actual_language != args.language:
        raise MediaError(f"Model returned {actual_language!r} for requested language {args.language!r}.")
    word_metrics = actual_language not in {"zh", "ja", "th", "lo", "km", "my"}
    segments, words = [], []
    for seg in data["transcription"]:
        text = seg["text"].strip()
        if not text:
            continue
        raw = seg["offsets"]
        a, b = raw["from"]/1000, raw["to"]/1000
        if b < a:
            raise MediaError("Invalid reversed ASR offsets.")
        begin, end = max(0, min(duration, a)), max(0, min(duration, b))
        interval = {"start_s": stamp(origin+begin), "end_s": stamp(origin+end)}
        segments.append({"text": text, **interval, "raw_offsets_ms": [raw["from"], raw["to"]],
                         "clamped": begin != a or end != b})
        spelling = tokens(text) if word_metrics else []
        timed = len(spelling) == 1 and begin < end
        for word in spelling:
            words.append({"text": word, **(interval if timed else {"start_s": None, "end_s": None})})
    return {"engine": "whisper.cpp", "model": model.name, "model_sha256": model_sha(model), "language": actual_language,
            "text": " ".join(s["text"] for s in segments), "segments": segments, "words": words,
            "word_metrics_available": word_metrics,
            "words_per_min": round(60*len(words)/duration, 2) if word_metrics else None,
            "confidence": "uncalibrated model output; word boundaries are estimates",
            "rate_basis": "recognized words per selected audio minute" if word_metrics else "language-specific segmentation required"}


def align_transcript(reference, transcript, gold=None):
    if not transcript["word_metrics_available"]:
        raise MediaError("Word alignment requires language-specific segmentation for this transcript.")
    return align(reference, transcript["words"], gold)


def align(reference, words, gold=None):
    """Levenshtein trace with exact-match timestamps only. A bounded byte per cell."""
    ref = tokens(reference)
    hyp = [w["text"] for w in words]
    if not ref:
        raise MediaError("Reference has no lexical words.")
    if (len(ref)+1)*(len(hyp)+1) > 2_000_000:
        raise MediaError("Reference alignment exceeds 2 million cells. Use a shorter passage.")
    trace = [bytearray([2]) * (len(hyp)+1)]  # diagonal, delete, insert
    prev = list(range(len(hyp)+1))
    for i, token in enumerate(ref, 1):
        row, moves = [i], bytearray([1])
        for j, candidate in enumerate(hyp, 1):
            costs = (prev[j-1] + (token != candidate), prev[j]+1, row[-1]+1)
            move = min(range(3), key=costs.__getitem__)
            moves.append(move)
            row.append(costs[move])
        prev = row
        trace.append(moves)
    i, j = len(ref), len(hyp)
    pairs = []
    counts = dict(match=0, substitute=0, delete=0, insert=0)
    while i or j:
        move = trace[i][j]
        ri = i-1 if move != 2 else None
        hj = j-1 if move != 1 else None
        if move == 0:
            op = "match" if ref[ri] == hyp[hj] else "substitute"
        else:
            op = "delete" if move == 1 else "insert"
        counts[op] += 1
        item = {"op": op, "ref_index": ri, "ref": ref[ri] if ri is not None else None,
                "hyp": hyp[hj] if hj is not None else None, "start_s": None, "end_s": None}
        if op == "match":
            item.update(start_s=words[hj]["start_s"], end_s=words[hj]["end_s"])
        pairs.append(item)
        i -= move != 2
        j -= move != 1
    pairs.reverse()
    timed = [p for p in pairs if p["start_s"] is not None]
    out = {"reference": reference, "counts": counts, "wer": round(prev[-1]/len(ref), 5),
           "timed_reference_coverage": round(len(timed)/len(ref), 5), "alignment": pairs,
           "normalization": "NFC, casefold, ignore punctuation and macrons; preserve geminates",
           "boundary_errors": None}
    if gold and [tokens(w["label"]) for w in gold] == [[w] for w in ref]:
        if timed:
            out["boundary_errors"] = {"matched_words": len(timed),
                "start_mae_s": stamp(sum(abs(p["start_s"]-gold[p["ref_index"]]["start_s"]) for p in timed)/len(timed)),
                "end_mae_s": stamp(sum(abs(p["end_s"]-gold[p["ref_index"]]["end_s"]) for p in timed)/len(timed))}
    return out
