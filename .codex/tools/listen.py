"""Dot listening CLI. Review never downloads models or sends audio to an external endpoint."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request

from listenkit.models import WEIGHTS
from listenkit.protocol import digest
from listenkit.review import Engine, review_pair, save


def install_small(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for name, (sha, url, size) in WEIGHTS.items():
        dest = directory / name
        if dest.exists():
            if dest.is_file() and digest(dest) == sha:
                continue
            raise ValueError(f"Existing {name} has different content")
        with urllib.request.urlopen(url, timeout=30) as r:
            data = r.read(size + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"Invalid model download: {name}")
        with tempfile.NamedTemporaryFile(dir=directory, delete=False) as f:
            tmp = Path(f.name)
        try:
            tmp.write_bytes(data)
            # link is exclusive, so a concurrent install cannot overwrite a local file.
            try:
                dest.hardlink_to(tmp)
            except FileExistsError:
                if digest(dest) != sha:
                    raise
        finally:
            tmp.unlink(missing_ok=True)
    return {"status": "ok", "models": {n: s for n, (s, _, _) in WEIGHTS.items()}}


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    v = sub.add_parser("fetch-small", help="Explicit download of the two pinned small model files")
    v.add_argument("--models", required=True, type=Path)
    for cmd in ("doctor", "review", "batch", "compare"):
        v = sub.add_parser(cmd)
        v.add_argument("--engine", choices=("native", "screen", "nisqa", "flamingo"), default="native")
        v.add_argument("--port", type=int, default=8791, help="llama-server on 127.0.0.1")
        v.add_argument("--models", type=Path)
        if cmd == "doctor":
            continue
        v.add_argument(
            "--out", type=Path, required=True, help="Private output parent; each call creates a fresh run"
        )
        v.add_argument("input", type=Path)
        if cmd == "compare":
            v.add_argument("other", type=Path)
        else:
            v.add_argument(
                "--baseline", type=Path, help="Corresponding accepted passage, anonymously presented as B"
            )
        if cmd != "batch":
            v.add_argument("--objective", type=Path, help="Existing av.py audio report for A")
            v.add_argument("--objective-b", type=Path, help="Existing av.py audio report for B")
    return p


def main(args):
    if args.cmd == "fetch-small":
        return 0, install_small(args.models)
    engine = Engine(args.engine, args.models, args.port)
    if args.cmd == "doctor":
        apps = {k: shutil.which(k) for k in ("ffmpeg", "ffprobe")}
        ready = all(apps.values()) and engine.info["ready"]
        return (0 if ready else 3), {
            "status": "ok" if ready else "unavailable",
            "audio_tools": apps,
            "engine": engine.info,
        }
    args.out.mkdir(parents=True, exist_ok=True)
    parent = Path(tempfile.mkdtemp(prefix="listen-", dir=args.out)).resolve()
    if args.cmd == "batch":
        if not args.input.is_dir():
            raise ValueError("Batch input must be a local directory")
        suffixes = {".wav", ".mp3", ".flac", ".ogg", ".opus", ".m4a", ".aif", ".aiff"}
        files = sorted(
            f
            for f in args.input.iterdir()
            if f.is_file()
            and f.suffix.lower() in suffixes
            and (not args.baseline or f.resolve() != args.baseline.resolve())
        )
        if not files:
            raise ValueError("No supported audio files in the batch directory")
    else:
        files = [args.input]
    rows = []
    for i, file in enumerate(files, 1):
        pair = {"A": file}
        b = args.other if args.cmd == "compare" else args.baseline
        if b:
            pair["B"] = b
        obj = {
            s: p
            for s, p in (("A", getattr(args, "objective", None)), ("B", getattr(args, "objective_b", None)))
            if p
        }
        if "B" in obj and not b:
            raise ValueError("--objective-b needs a second recording")
        dest = parent
        if args.cmd == "batch":
            dest = parent / f"{i:04d}"
            dest.mkdir()
        report = review_pair(pair, engine, dest, obj)
        rows.append(
            {
                "source": file.name,
                "status": report["status"],
                "summary": str(dest / "summary.md"),
                "report": str(dest / "report.json"),
                "conclusion": report["conclusion"],
            }
        )
    status = "partial" if any(x["status"] != "ok" for x in rows) else "ok"
    if args.cmd == "batch":
        save(parent / "batch.json", rows)
        lines = ["# 批次回聽", ""]
        lines.extend(
            f"- [{x['source']}]({i:04d}/summary.md)　{x['conclusion']}" for i, x in enumerate(rows, 1)
        )
        (parent / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return (3 if status == "partial" else 0), {
            "status": status,
            "count": len(rows),
            "summary": str(parent / "summary.md"),
            "report": str(parent / "batch.json"),
        }
    return (3 if status == "partial" else 0), rows[0]


if __name__ == "__main__":
    try:
        code, result = main(parser().parse_args())
    except (OSError, ValueError, KeyError, ImportError) as exc:
        code, result = 2, {"status": "error", "reason": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    sys.exit(code)
