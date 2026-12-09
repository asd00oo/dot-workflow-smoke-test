"""Public CLI regression tests. Media integrations use installed local dependencies."""
import array
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT/".codex/tools/av.py"
sys.path.insert(0, str(TOOL.parent))
from avsense.speech import align, tokens
from avsense.video import choose

MEDIA = all(shutil.which(exe) for exe in ("ffmpeg", "ffprobe")) and importlib.util.find_spec("numpy")
PLOTS = importlib.util.find_spec("matplotlib")
IMAGES = importlib.util.find_spec("PIL")


class Contracts(unittest.TestCase):
    def test_alignment_preserves_missing_boundaries_and_geminates(self):
        words = [{"text": t, "start_s": a, "end_s": b} for t, a, b in
                 [("galia", 2., 2.5), ("in", 2.5, 3.), ("tres", None, None)]]
        out = align("GALLIA in partēs trēs.", words)
        self.assertEqual(out["counts"], {"match": 2, "substitute": 1, "delete": 1, "insert": 0})
        self.assertEqual(out["wer"], .5)
        self.assertEqual(out["timed_reference_coverage"], .25)
        self.assertEqual([r["start_s"] for r in out["alignment"]], [None, 2.5, None, None])
        self.assertEqual(tokens("MĀLA, mamma"), ["mala", "mamma"])

    def test_boundary_errors_require_corresponding_gold(self):
        words = [{"text": "in", "start_s": 1.1, "end_s": 1.8}]
        gold = [{"label": "in", "start_s": 1, "end_s": 2}]
        self.assertEqual(align("in", words, gold)["boundary_errors"],
                         {"matched_words": 1, "start_mae_s": .1, "end_mae_s": .2})
        self.assertIsNone(align("in", words, [dict(gold[0], label="ad")])["boundary_errors"])

    def test_budget_keeps_initial_and_scene_frames(self):
        rows = [{"pts": i, "reasons": ["scene" if i in (3, 17) else "interval"]} for i in range(20)]
        self.assertEqual([r["pts"] for r in choose(rows, 3)], [0, 3, 17])

    def test_missing_decoder_returns_machine_readable_failure(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"in.wav"
            path.write_bytes(b"fixture")
            p = subprocess.run([sys.executable, str(TOOL), "audio", str(path), "--out", d],
                               env={**os.environ, "PATH": ""}, capture_output=True)
            self.assertEqual(p.returncode, 2)
            result = json.loads(Path(json.loads(p.stdout)["report"]).read_text(encoding="utf-8"))
            self.assertIn("ffprobe", result["unfinished"][0]["reason"])
            self.assertEqual(result["analysis"], {})

    def test_doctor_without_site_packages(self):
        p = subprocess.run([sys.executable, "-S", str(TOOL), "doctor"], capture_output=True, check=True)
        self.assertFalse(json.loads(p.stdout)["python_modules"]["numpy"])


@unittest.skipUnless(MEDIA, "requires FFmpeg, ffprobe and NumPy")
class MediaCLI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)/"有 空格"
        cls.fixture = cls.root/"fixture"
        subprocess.run([sys.executable, str(ROOT/".codex/examples/av_fixture.py"), str(cls.fixture), "--video"], check=True)
        cls.a = cls.fixture/"A.wav"
        cls.b = cls.fixture/"B.wav"

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def call(self, *args, code=0, env=None):
        p = subprocess.run([sys.executable, "-B", str(TOOL), *map(str, args), "--out", str(self.root/"runs")],
                           capture_output=True, env=env)
        self.assertEqual(p.returncode, code, (p.stdout, p.stderr))
        ptr = json.loads(p.stdout)
        path = Path(ptr["report"])
        report = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], ptr["status"])
        self.assertTrue(all((path.parent/f).is_file() for f in report["artifacts"]))
        return report, path.parent

    def test_audio_repeatable_and_known_anomalies(self):
        before = hashlib.sha256(self.a.read_bytes()).digest()
        first, p1 = self.call("audio", self.a, "--no-plots")
        again, p2 = self.call("audio", self.a, "--no-plots")
        self.assertNotEqual(p1, p2)
        self.assertEqual(first, again)
        self.assertEqual(before, hashlib.sha256(self.a.read_bytes()).digest())
        a = first["analysis"]["audio"]
        self.assertEqual((a["channels"], a["sample_rate_hz"], a["duration_s"]), (1, 16000, 3.0))
        self.assertTrue(any((r["start_s"], r["end_s"]) == (.8, 1.1) for r in a["pauses"]))
        self.assertTrue(any(r["kind"] == "breath_candidate" and r["start_s"] == 1.1 for r in a["intervals"]))
        self.assertTrue(any(r["kind"] == "clipping_candidate" and r["start_s"] == 1.82 for r in a["events"]))
        self.assertTrue(any(r["kind"] == "click_or_splice_candidate" and abs(r["start_s"]-1.7000625) < .0001 for r in a["events"]))
        self.assertIn("abrupt_tail_candidate", {r["kind"] for r in a["events"]})

    def test_compare_gain_and_independent_annotations(self):
        labels = self.fixture/"labels.tsv"
        result, _ = self.call("compare", self.a, self.b, "--no-plots", "--labels", labels,
                              "--labels-b", labels, "--reference", self.fixture/"reference.txt")
        a = result["analysis"]["a"]
        self.assertIsNone(a["reference_alignment"]["wer"])
        self.assertEqual(a["annotations"]["median_ratios"], {"long_vowel_over_short_vowel": 2, "geminate_over_singleton": 2})
        comp = result["analysis"]["comparison"]
        self.assertAlmostEqual(comp["b_minus_a"]["rms_dbfs"], -6.02, places=2)
        self.assertAlmostEqual(comp["mono_correlation"], 1, places=5)
        self.assertEqual(len(comp["label_comparison"]["pairs"]), 11)
        b = result["analysis"]["b"]
        self.assertEqual((a["review"]["start_s"], a["review"]["end_s"]), (b["review"]["start_s"], b["review"]["end_s"]))
        self.assertFalse(comp["identical_mono_samples_in_overlap"])

    def test_cut_matches_source_samples_and_nonzero_timeline(self):
        result, folder = self.call("clip", self.a, "--start", ".913", "--end", "1.333")
        clip = result["analysis"]["clip"]
        self.assertEqual((clip["start_s"], clip["end_s"]), (.913, 1.333))
        with wave.open(str(folder/clip["file"])) as cut, wave.open(str(self.a)) as original:
            original.setpos(round(.913*16000))
            self.assertEqual(cut.getnframes(), 6720)
            self.assertEqual(cut.readframes(6720), original.readframes(6720))
        report, _ = self.call("audio", self.a, "--start", "1.6", "--end", "1.9", "--no-plots")
        a = report["analysis"]["audio"]
        self.assertFalse(a["tail_at_source_end"])
        self.assertTrue(all(1.6 <= r["start_s"] <= r["end_s"] <= 1.9 for r in a["events"]))
        self.assertIsNone(a["loudness"]["integrated_lufs"])

    def test_missing_model_and_bad_reference_are_partial(self):
        report, _ = self.call("audio", self.a, "--model", self.root/"missing.bin", "--reference", self.fixture/"reference.txt",
                              "--no-plots", code=3)
        a = report["analysis"]["audio"]
        self.assertEqual(a["transcript"]["status"], "unavailable")
        self.assertNotIn("words", a["transcript"])
        self.assertNotIn("alignment", a["reference_alignment"])
        self.assertEqual(a["loudness"]["status"], "ok")
        report, _ = self.call("audio", self.a, "--asr-bin", self.root/"missing-executable", "--model", self.a, "--no-plots", code=3)
        self.assertIn("Missing executable", report["unfinished"][0]["reason"])

    def test_invalid_ranges_and_corrupt_media(self):
        bad = self.root/"corrupt.mp4"
        bad.write_bytes(b"invalid media")
        for path, opts in ((bad, []), (self.a, ["--start", "1", "--end", "1"]), (self.a, ["--end", "nan"])):
            result, _ = self.call("audio", path, *opts, code=2)
            self.assertTrue(result["unfinished"])

    def test_probe_cap_and_reading_only(self):
        quiet = self.root/"long.wav"
        with wave.open(str(quiet), "wb") as w:
            w.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            w.writeframes(bytes(121*8000*2))
        r, _ = self.call("probe", quiet)
        self.assertEqual(r["sources"][0]["window"], {"start_s": 0., "end_s": 120., "capped": True})
        r, _ = self.call("reading", self.a, "--labels", self.fixture/"labels.tsv", "--start", ".3", "--end", ".8")
        self.assertEqual(r["analysis"]["annotations"]["median_ratios"]["long_vowel_over_short_vowel"], 2.)
        self.assertGreater(r["analysis"]["annotations"]["omitted_outside_window"], 0)

    @unittest.skipUnless(IMAGES, "requires Pillow")
    def test_component_outputs_and_partial_video_without_python_deps(self):
        video = self.fixture/"scene.mkv"
        r, _ = self.call("frames", video, "--max-frames", "1")
        self.assertEqual(len(r["analysis"]["visual"]["frames"]), 1)
        self.assertNotIn("audio.wav", r["artifacts"])
        r, _ = self.call("subtitles", video)
        self.assertEqual([c["text"] for c in r["analysis"]["subtitles"]["cues"]], ["FIRST", "SECOND"])
        p = subprocess.run([sys.executable, "-S", str(TOOL), "video", str(video), "--out", str(self.root)], capture_output=True)
        self.assertEqual(p.returncode, 3, p.stderr)
        r = json.loads(Path(json.loads(p.stdout)["report"]).read_text(encoding="utf-8"))
        self.assertEqual(r["analysis"]["visual"]["status"], "unavailable")
        self.assertEqual(r["analysis"]["audio_track"]["status"], "ok")
        self.assertEqual(r["analysis"]["subtitles"]["status"], "ok")

    def test_short_silence_and_antiphase_stereo(self):
        file = self.root/"silence.wav"
        with wave.open(str(file), "wb") as w:
            w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            w.writeframes(b"\0\0"*159)
        a = self.call("audio", file, "--no-plots")[0]["analysis"]["audio"]
        self.assertIsNone(a["sample_peak_dbfs"])
        self.assertIsNone(a["loudness"]["integrated_lufs"])
        self.assertEqual(a["event_count"], 0)
        stereo = self.root/"antiphase.wav"
        v = array.array("h")
        for i in range(16000):
            s = round(3276.7*math.sin(2*math.pi*1000*i/16000))
            v.extend([s, -s])
        if sys.byteorder != "little":
            v.byteswap()
        with wave.open(str(stereo), "wb") as w:
            w.setparams((2, 2, 16000, 0, "NONE", "not compressed"))
            w.writeframes(v.tobytes())
        a = self.call("audio", stereo, "--no-plots")[0]["analysis"]["audio"]
        self.assertAlmostEqual(a["sample_peak_dbfs"], -20, places=1)
        self.assertAlmostEqual(a["rms_dbfs"], -23.01, places=1)
        self.assertEqual(a["spectrum"]["dominant_bin_hz"], 1000.0)
        self.assertAlmostEqual(a["loudness"]["integrated_lufs"], -20, delta=.3)

    @unittest.skipUnless(PLOTS, "requires Matplotlib")
    def test_plots_and_explicit_missing_python_dependency(self):
        r, folder = self.call("audio", self.a)
        for f in r["analysis"]["audio"]["plots"]["files"]:
            self.assertEqual((folder/f).read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
        p = subprocess.run([sys.executable, "-S", str(TOOL), "audio", str(self.a), "--out", str(self.root)], capture_output=True)
        self.assertEqual(p.returncode, 2)
        d = json.loads(Path(json.loads(p.stdout)["report"]).read_text(encoding="utf-8"))
        self.assertIn("numpy", d["unfinished"][0]["reason"])

    @unittest.skipUnless(IMAGES, "requires Pillow")
    def test_video_active_subtitle_cut_and_duplicate_budget(self):
        d, folder = self.call("video", self.fixture/"scene.mkv", "--interval", ".2", "--max-frames", "4",
                              "--start", ".65", "--end", "2.42", "--no-plots")
        v = d["analysis"]
        self.assertEqual(v["visual"]["scene_cuts_s"], [1.5])
        self.assertEqual([r["start_s"] for r in v["visual"]["frames"]], [.7, 1.5])
        self.assertLessEqual(v["visual"]["extracted_for_dedup"], 12)
        self.assertEqual(v["subtitles"]["cues"][0], {"start_s": .65, "end_s": 1.4, "text": "FIRST"})
        self.assertEqual(v["timeline"][0]["subtitle_indices"], [0])
        self.assertIsNone(v["timeline"][0]["frame"])
        self.assertEqual(v["timeline"][-1]["subtitle_indices"], [1])
        with wave.open(str(folder/"audio.wav")) as w:
            self.assertAlmostEqual(w.getnframes()/w.getframerate(), 1.77, delta=.001)

    @unittest.skipUnless(IMAGES, "requires Pillow")
    def test_vfr_nonzero_origin_and_delayed_audio(self):
        file = self.root/"offset.mkv"
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(self.fixture/"scene.mkv"),
                        "-itsoffset", "0.4", "-i", str(self.a), "-map", "0:v", "-map", "1:a",
                        "-vf", "select='eq(mod(n,4),0)+eq(n,15)'", "-fps_mode", "vfr", "-c:v", "ffv1",
                        "-c:a", "copy", "-output_ts_offset", "4", str(file)], check=True)
        d, _ = self.call("video", file, "--start", ".13", "--end", "2.27", "--no-plots", "--interval", ".5")
        self.assertAlmostEqual(d["sources"][0]["duration_s"], 3.4, places=3)
        v = d["analysis"]
        self.assertEqual(v["visual"]["scene_cuts_s"], [1.5])
        self.assertEqual(v["visual"]["frames"][0]["start_s"], .4)
        voice = next(i for i in v["audio"]["intervals"] if i["kind"] == "speech_candidate")
        self.assertAlmostEqual(voice["start_s"], .7, delta=.02)

    @unittest.skipUnless(importlib.util.find_spec("webrtcvad"), "optional WebRTC VAD is unavailable")
    def test_vad_frames_stay_within_selected_interval(self):
        d, _ = self.call("audio", self.a, "--vad", "webrtc", "--no-plots", "--start", ".23", "--end", "2.133")
        vad = d["analysis"]["audio"]["speech_activity"]
        self.assertEqual(vad["status"], "ok")
        self.assertEqual((vad["intervals"][0]["start_s"], vad["intervals"][-1]["end_s"]), (.23, 2.133))
