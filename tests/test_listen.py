import base64
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

TOOLS = Path(__file__).resolve().parents[1] / ".codex" / "tools"
sys.path.insert(0, str(TOOLS))
import listen_trial
from listenkit import models, protocol, review


def finding(side="A"):
    return dict(
        side=side,
        category="pause",
        start_s=0.12,
        end_s=0.18,
        confidence="low",
        evidence="Audible break",
        action="Listen to the join",
        preference="unknown",
    )


def write_wave(path, seconds=1, level=200):
    p = int(level).to_bytes(2, "little", signed=True) + int(-level).to_bytes(2, "little", signed=True)
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(p * round(seconds * 8000))


class ProtocolTests(unittest.TestCase):
    def test_matches_both_anonymous_audio_slots_without_source_metadata(self):
        clips = {"A": b"\x09\x00" * 22000, "B": b"\x02\x00" * 16000}
        audio, prompt = protocol.stimulus(clips)
        with wave.open(io.BytesIO(audio)) as wav:
            self.assertEqual(wav.getnframes(), 5 * 16000)
            data = wav.readframes(wav.getnframes())
        self.assertEqual(data[:44000], clips["A"])
        self.assertEqual(data[3 * 32000 : 4 * 32000], clips["B"])
        self.assertNotIn("22000", prompt)
        self.assertIn("B starts at 3 s", prompt)
        self.assertEqual(base64.b64decode(protocol.audio_content(audio)["input_audio"]["data"]), audio)

    def test_outside_audio_rejected(self):
        for start, end in ((-1, 0.4), (1, 0.9), (True, 1), (0.9, 1.4), (None, 0.3)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                protocol.parse_reply(json.dumps(dict(finding(), start_s=start, end_s=end)), {"A": 1})

    def test_malformed_text_stays_out_of_judgment(self):
        class Transport:
            info = {"kind": "test_transport"}

            def answer(self, audio, prompt):
                return "Probably perfect!"

        candidate, record = models.Native(Transport()).evaluate({"A": b"\1\0" * 16000})
        self.assertEqual(candidate["side"], "unknown")
        self.assertEqual(record["direct_audio"]["final_answer"], "Probably perfect!")
        self.assertIn("invalid_output", record)

    def test_server_requires_audio_and_forbids_redirect(self):
        with patch.object(models.LocalServer, "request", return_value={"modalities": {"vision": True}}):
            with self.assertRaisesRegex(ValueError, "audio input"):
                models.LocalServer(8791)
        with self.assertRaises(ValueError):
            models.NoRedirect().redirect_request(None, None, 307, "", {}, "https://elsewhere.invalid")

    def test_local_request_contains_audio_and_no_names(self):
        with patch.object(
            models.LocalServer,
            "request",
            side_effect=[
                {"modalities": {"audio": True}, "model_alias": "test"},
                {"choices": [{"message": {"content": json.dumps(finding())}}]},
            ],
        ) as request:
            s = models.Native(models.LocalServer(8791))
            p, record = s.evaluate({"A": b"\1\0" * 16000})
            self.assertEqual(p["side"], "A")
            path, call = request.call_args.args
            self.assertEqual(path, "/v1/chat/completions")
            parts = call["messages"][0]["content"]
            self.assertEqual([p["type"] for p in parts], ["text", "input_audio"])
            self.assertEqual(base64.b64decode(parts[1]["input_audio"]["data"])[:4], b"RIFF")


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class FileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.original = self.root / "judges-rejected-private-name.wav"
        write_wave(self.original)

    def test_group_and_decoded_audio_do_not_cross_split(self):
        t = dict(origin="edit_control", side="none", category="none", preference=None)
        row = dict(group="one", split="develop", a=self.original.name, b=self.original.name, truth=t)
        for group in ("one", "two"):
            manifest = self.root / "m.json"
            dest = self.root / "pack"
            listen_trial.save(manifest, {"trials": [row, dict(row, group=group, split="holdout")]})
            with self.assertRaisesRegex(ValueError, "split"):
                listen_trial.prepare(manifest, dest, 2)
            self.assertFalse(dest.exists())

    def test_missing_guesses_and_null_controls_are_not_hits(self):
        manifest = self.root / "m.json"
        dest = self.root / "pack"
        truth = {"origin": "human", "side": "none", "category": "none", "preference": "equal"}
        listen_trial.save(
            manifest,
            {
                "trials": [
                    dict(
                        split="holdout", group="one", a=self.original.name, b=self.original.name, truth=truth
                    )
                ]
            },
        )
        listen_trial.prepare(manifest, dest, 21)
        blind = dest / "blinded" / "holdout"
        self.assertNotIn("judges", (blind / "index.json").read_text())
        self.assertNotIn(b"judges", next(blind.glob("*/A.wav")).read_bytes())
        listen_trial.save(self.root / "pred.json", {"trials": {}})
        scored = listen_trial.score(dest / "judge/key.json", self.root / "pred.json", "holdout")
        self.assertEqual(scored["abstentions_or_missing"], {"count": 1, "of": 1})
        self.assertEqual(scored["preference_agreement"], {"count": 0, "of": 1})

    def test_unlabelled_reason_is_excluded_from_preference_only_study(self):
        key = {
            "abc": {
                "split": "holdout",
                "group": "g",
                "hashes": {},
                "truth": {"side": "unknown", "category": "unknown", "preference": "B", "origin": "human"},
            }
        }
        result = {
            "trials": {
                "abc": {
                    "status": "ok",
                    "sha256": {},
                    "prediction": {"category": "unknown", "side": "unknown", "preference": "B"},
                }
            }
        }
        listen_trial.save(self.root / "key.json", key)
        listen_trial.save(self.root / "results.json", result)
        score = listen_trial.score(self.root / "key.json", self.root / "results.json", "holdout")
        self.assertEqual(score["side_and_reason_correct"], {"count": 0, "of": 0})
        self.assertEqual(score["preference_agreement"], {"count": 1, "of": 1})
        self.assertEqual(score["preference_decided"], {"count": 1, "of": 1})

    def test_timestamps_and_uncertainty_for_multiple_windows(self):
        write_wave(self.original, 17)

        class Model:
            def evaluate(self, clips):
                return finding(), {
                    "direct_audio": {"final_answer": "test answer"},
                    "perceptual_estimates": {},
                }

        class Fixture:
            problem = None
            info = {"requested": "protocol test"}
            model = Model()

        before = protocol.digest(self.original)
        dest = self.root / "out"
        dest.mkdir()
        rep = review.review_pair({"A": self.original}, Fixture(), dest)
        self.assertEqual(rep["status"], "ok")
        self.assertEqual(rep["windows"][1]["judgment"]["start_s"], 16.12)
        self.assertEqual(rep["prediction"]["preference"], "unknown")
        self.assertEqual(before, protocol.digest(self.original))
        self.assertTrue(rep["human_review"]["required"])
        self.assertTrue((dest / "A.wav").is_file())

    def test_missing_model_preserves_correct_objective_report_and_replay(self):
        cmd = subprocess.run(
            [
                sys.executable,
                "-B",
                str(TOOLS / "av.py"),
                "audio",
                str(self.original),
                "--no-plots",
                "--out",
                str(self.root),
            ],
            capture_output=True,
        )
        self.assertIn(cmd.returncode, (0, 3), cmd.stderr)
        av = Path(json.loads(cmd.stdout)["report"])
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(TOOLS / "listen.py"),
                "review",
                str(self.original),
                "--engine",
                "screen",
                "--models",
                str(self.root),
                "--objective",
                str(av),
                "--out",
                str(self.root),
            ],
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 3, proc.stderr)
        rep = json.loads(Path(json.loads(proc.stdout)["report"]).read_text())
        self.assertEqual(rep["windows"], [])
        self.assertEqual(rep["prediction"]["side"], "unknown")
        self.assertEqual(rep["objective"]["A"]["source_identity"], "filename_and_duration_only")
        self.assertIn("rms_dbfs", rep["objective"]["A"]["measurements"])
        self.assertTrue(rep["previews"])

    def test_batch_reports_bad_file_and_keeps_valid_one(self):
        (self.root / "broken.mp3").write_bytes(b"bad")
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                str(TOOLS / "listen.py"),
                "batch",
                str(self.root),
                "--engine",
                "screen",
                "--models",
                str(self.root),
                "--out",
                str(self.root / "out"),
            ],
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 3)
        rows = json.loads(Path(json.loads(proc.stdout)["report"]).read_text())
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(Path(r["report"]).is_file() for r in rows))


if __name__ == "__main__":
    unittest.main()
