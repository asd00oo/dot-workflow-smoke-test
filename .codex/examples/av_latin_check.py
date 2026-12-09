"""Repeat the four-word Classical Latin study with local copies of the cited sources."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

CLI = Path(__file__).resolve().parents[1]/"tools/av.py"
# Wikimedia Commons, EncycloPetey, CC BY-SA 3.0. Provenance in references/validation.md.
FILES = {
    "Gallia": "e6a2a158071f42e2bb9440a2ac53317804dc9d5173887394c73365907b9894d6",
    "insula": "e2c75792ed0ae99a0d1bdf90e3ba38b7797e0c6305843c4f680dfb27d75d1ecd",
    "amicus": "e50ee8d4f1cbd6e0198b248a6bca6d55759798482562912c192179e34131162d",
    "salve": "b76cd094a53b21799b129c3484fa8b3d7dfc90563e05317049f87c1753970cd6",
}


def measure(args, folder, path, reference, labels=None):
    cmd = [sys.executable, str(CLI), "audio", str(path), "--reference", str(reference),
           "--model", str(args.model), "--asr-bin", args.asr_bin, "--language", "la",
           "--out", str(folder), "--no-plots"]
    if labels:
        cmd.extend(["--labels", str(labels)])
    p = subprocess.run(cmd, capture_output=True)
    ptr = json.loads(p.stdout)
    if p.returncode:
        raise ValueError(f"Analysis {ptr['status']}: {ptr.get('report', ptr.get('reason'))}")
    report = Path(ptr["report"])
    audio = json.loads(report.read_text(encoding="utf-8"))["analysis"]["audio"]
    align = audio["reference_alignment"]
    return {"recognized": audio["transcript"]["text"], "model_sha256": audio["transcript"]["model_sha256"],
            "counts": align["counts"], "wer": align["wer"], "coverage": align["timed_reference_coverage"],
            "boundary_errors_s": align["boundary_errors"], "report": str(report.relative_to(folder.resolve()))}


def study(args):
    paths = {w: args.media_dir/f"La-cls-{w}.ogg" for w in FILES}
    for word, path in paths.items():
        if hashlib.sha256(path.read_bytes()).hexdigest() != FILES[word]:
            raise ValueError(f"Input checksum differs from the documented corpus: {path.name}")
    if not args.model.is_file():
        raise ValueError("Select an existing local multilingual whisper.cpp model.")
    args.out.mkdir(exist_ok=True, parents=True)
    folder = Path(tempfile.mkdtemp(prefix="latin-", dir=args.out))
    results, counts = {}, Counter()
    with tempfile.TemporaryDirectory(prefix="dot-latin-") as d:
        temp = Path(d)
        ref, labels, composite = temp/"ref.txt", temp/"slots.tsv", temp/"sequence.wav"
        slots = ["tier\tlabel\tstart_s\tend_s"]
        with wave.open(str(composite), "wb") as out:
            out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            for i, (word, path) in enumerate(paths.items()):
                ref.write_text(word, encoding="utf-8")
                results[word] = measure(args, folder, path, ref)
                counts.update(results[word]["counts"])
                samples = subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
                                                   "-ar", "16000", "-ac", "1", "-f", "s16le", "-"])
                if len(samples) > 64000:
                    raise ValueError("Recording exceeds its two-second placement slot.")
                out.writeframes(samples.ljust(64000, b"\x00"))
                slots.append(f"word\t{word}\t{i*2}\t{i*2+len(samples)/32000}")
        ref.write_text(" ".join(FILES), encoding="utf-8")
        labels.write_text("\n".join(slots)+"\n", encoding="utf-8")
        sentence = measure(args, folder, composite, ref, labels)
    out = {"isolated": results, "isolated_counts": dict(counts),
           "isolated_micro_wer": (counts["substitute"]+counts["insert"]+counts["delete"])/len(FILES),
           "sequence": sentence, "sequence_boundary_basis": "placed source-file spans, including in-file silence",
           "limits": "One reader, four words. No expert acoustic phone or word gold boundaries."}
    result = folder/"latin.json"
    result.write_text(json.dumps(out, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"status": "ok", "report": str(result.resolve())}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media-dir", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--asr-bin", default="whisper-cli")
    parser.add_argument("--out", type=Path, required=True)
    try:
        study(parser.parse_args())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(json.dumps({"status": "error", "reason": str(exc)}))
        sys.exit(2)
