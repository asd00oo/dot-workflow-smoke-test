"""Backends operate on anonymous, bounded PCM buffers. Model acquisition is separate."""

from pathlib import Path
import json
import tempfile
import urllib.error
import urllib.request
import zipfile

from .protocol import RATE, audio_content, digest, parse_reply, stimulus

WEIGHTS = {
    "yamnet.tflite": (
        "4d8b4a53282dc83ef04e3e7dbc4fbc98082e34e44ed798e16c3a0cdd4c584faf",
        "https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite",
        4126810,
    ),
    "sig_bak_ovr.onnx": (
        "269fbebdb513aa23cddfbb593542ecc540284a91849ac50516870e1ac78f6edd",
        "https://raw.githubusercontent.com/microsoft/DNS-Challenge/785ab12275d5cf9341c5e946b0eee9f8825ece3b/DNSMOS/DNSMOS/sig_bak_ovr.onnx",
        1157965,
    ),
}
LABELS = {
    "electronic": ("Beep, bleep", "Chirp tone", "Buzzer", "Dial tone", "Ringtone", "Sidetone"),
    "breath_wind": ("Breathing", "Sigh", "Gasp", "Sniff", "Wind", "Wind noise (microphone)"),
}
THRESHOLD = 0.35


def abstain(reason):
    return {
        "side": "unknown",
        "category": "unknown",
        "start_s": None,
        "end_s": None,
        "confidence": "low",
        "evidence": reason,
        "action": "人工回聽原段，先保留現有版本。",
        "preference": "unknown",
    }


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("The local audio service attempted to redirect")


class LocalServer:
    def __init__(self, port):
        if not 1 <= port <= 65535:
            raise ValueError("Invalid local port")
        self.base = f"http://127.0.0.1:{port}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
        props = self.request("/props", timeout=4)
        if props.get("modalities", {}).get("audio") is not True:
            raise ValueError("llama-server /props must advertise audio input; check model and mmproj")
        self.info = {
            "kind": "native_audio_language",
            "backend": "llama.cpp",
            "model": props.get("model_alias") or Path(props.get("model_path") or "unknown").name,
            "build": props.get("build_info"),
        }

    def request(self, path, payload=None, timeout=180):
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            self.base + path, data=data, headers={"Content-Type": "application/json"}
        )
        with self.opener.open(req, timeout=timeout) as r:
            raw = r.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("Local service response is too large")
        return json.loads(raw)

    def answer(self, audio, prompt):
        answer = self.request(
            "/v1/chat/completions",
            {
                "messages": [
                    {"role": "user", "content": [{"type": "text", "text": prompt}, audio_content(audio)]}
                ],
                "temperature": 0,
                "stream": False,
                "max_tokens": 600,
                "response_format": {"type": "json_object"},
            },
        )
        return answer["choices"][0]["message"]["content"]


class Flamingo:
    def __init__(self, path):
        if path is None or not path.is_dir() or not (path / "config.json").is_file():
            raise ValueError("Supply an existing local AF-Next model snapshot with --models")
        import torch
        from transformers import AutoProcessor, MusicFlamingoForConditionalGeneration

        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = (
            (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16)
            if self.device == "cuda"
            else torch.float32
        )
        self.processor = AutoProcessor.from_pretrained(path, local_files_only=True, trust_remote_code=False)
        self.model = (
            MusicFlamingoForConditionalGeneration.from_pretrained(
                path, local_files_only=True, trust_remote_code=False, dtype=dtype
            )
            .to(self.device)
            .eval()
        )
        self.info = {
            "kind": "native_audio_language",
            "backend": "transformers",
            "model": path.name,
            "config_sha256": digest(path / "config.json"),
            "device": self.device,
            "dtype": str(dtype),
        }

    def answer(self, audio, prompt):
        import torch

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.wav"
            path.write_bytes(audio)
            messages = [
                [
                    {
                        "role": "user",
                        "content": [{"type": "text", "text": prompt}, {"type": "audio", "path": str(path)}],
                    }
                ]
            ]
            data = self.processor.apply_chat_template(
                messages, tokenize=True, add_generation_prompt=True, return_tensors="pt", return_dict=True
            ).to(self.device, self.model.dtype)
            with torch.inference_mode():
                ids = self.model.generate(**data, max_new_tokens=600, do_sample=False)
            return self.processor.batch_decode(
                ids[:, data["input_ids"].shape[1] :], skip_special_tokens=True
            )[0]


class Native:
    def __init__(self, transport):
        self.transport = transport
        self.info = transport.info

    def evaluate(self, clips):
        audio, prompt = stimulus(clips)
        text = self.transport.answer(audio, prompt)
        if not isinstance(text, str):
            raise ValueError("No final text from audio model")
        if "<think>" in text and "</think>" not in text:
            raise ValueError("Audio model returned no final answer")
        final = text.split("</think>")[-1].strip()
        record = {"direct_audio": {"final_answer": final}, "perceptual_estimates": {}}
        try:
            return parse_reply(final, {s: len(p) / (2 * RATE) for s, p in clips.items()}), record
        except (ValueError, TypeError, KeyError) as exc:
            record["invalid_output"] = str(exc)
            return abstain("模型回答的欄位或時間無法核對。"), record


def frame_starts(n, length, step):
    if n <= length:
        return [0]
    starts = list(range(0, n - length + 1, step))
    if starts[-1] != n - length:
        starts.append(n - length)
    return starts


class SmallModels:
    def __init__(self, path):
        if path is None:
            raise ValueError("Supply the directory containing the two verified small models with --models")
        for name, (sha, _, size) in WEIGHTS.items():
            p = path / name
            if not p.is_file() or p.stat().st_size != size or digest(p) != sha:
                raise ValueError(f"Missing or different model: {name}")
        from ai_edge_litert.interpreter import Interpreter
        import onnxruntime as ort

        ort.disable_telemetry_events()
        self.yam = Interpreter(model_path=str(path / "yamnet.tflite"), num_threads=1)
        self.yam.allocate_tensors()
        self.inp = self.yam.get_input_details()[0]["index"]
        self.out = self.yam.get_output_details()[0]["index"]
        with zipfile.ZipFile(path / "yamnet.tflite") as z:
            self.labels = z.read("yamnet_label_list.txt").decode().splitlines()
        self.classes = {
            k: [(self.labels.index(label), label) for label in labels] for k, labels in LABELS.items()
        }
        opts = ort.SessionOptions()
        opts.inter_op_num_threads = opts.intra_op_num_threads = 1
        self.dns = ort.InferenceSession(
            str(path / "sig_bak_ovr.onnx"), opts, providers=["CPUExecutionProvider"]
        )
        self.info = {
            "kind": "limited_perceptual_models",
            "models": {k: v[0] for k, v in WEIGHTS.items()},
            "event_threshold": THRESHOLD,
            "between_clip_score_margin": 0.20,
            "mos_margin": 0.30,
        }

    def listen(self, raw):
        import numpy as np

        x = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        if not len(x) or not np.any(x):
            return {
                "events": [],
                "mos_windows": [],
                "overall_mos": None,
                "unusable": "empty or digitally silent",
            }
        events = []
        for start in frame_starts(len(x), 15600, 7680):
            part = x[start : start + 15600]
            if len(part) < 15600:
                part = np.pad(part, (0, 15600 - len(part)))
            self.yam.set_tensor(self.inp, part)
            self.yam.invoke()
            scores = self.yam.get_tensor(self.out)[0]
            for category, indices in self.classes.items():
                score, label = max((float(scores[i]), label) for i, label in indices)
                if score >= THRESHOLD:
                    events.append(
                        {
                            "category": category,
                            "label": label,
                            "score": round(score, 5),
                            "start_s": start / RATE,
                            "end_s": min(start + 15600, len(x)) / RATE,
                        }
                    )
        windows = []
        # The published P.835 graph consumes 9.01 s. Repeat short recordings and flag it.
        for start in frame_starts(len(x), 144160, 16000):
            part = x[start : start + 144160]
            tiled = len(part) < 144160
            feed = np.resize(part, 144160) if tiled else part
            sig, bak, overall = self.dns.run(None, {"input_1": feed[None, :]})[0][0]
            poly = (
                (-0.08397278, 1.22083953, 0.0052439),
                (-0.13166888, 1.60915514, -0.39604546),
                (-0.06766283, 1.11546468, 0.04602535),
            )
            vals = [
                round(float(np.polyval(p, float(value))), 4) for p, value in zip(poly, (sig, bak, overall))
            ]
            windows.append(
                dict(
                    start_s=start / RATE,
                    end_s=min(start + 144160, len(x)) / RATE,
                    tiled=tiled,
                    speech=vals[0],
                    background=vals[1],
                    overall=vals[2],
                )
            )
        return {
            "events": events,
            "mos_windows": windows,
            "overall_mos": round(sum(w["overall"] for w in windows) / len(windows), 4),
        }

    def evaluate(self, clips):
        estimates = {s: self.listen(p) for s, p in clips.items()}
        record = {"direct_audio": None, "perceptual_estimates": estimates}
        if any(e.get("unusable") for e in estimates.values()):
            return abstain("有片段無可用語音內容。"), record
        contrasts = []
        for side, values in estimates.items():
            other = next((v["events"] for s, v in estimates.items() if s != side), [])
            for event in values["events"]:
                peer = max((v["score"] for v in other if v["category"] == event["category"]), default=0.0)
                if event["score"] - peer >= 0.20:
                    contrasts.append((event["score"] - peer, side, event))
        if contrasts:
            _, side, e = max(contrasts, key=lambda v: v[0])
            row = {
                "side": side,
                "category": e["category"],
                "start_s": e["start_s"],
                "end_s": e["end_s"],
                "confidence": "low",
                "evidence": f"YAMNet 標記 {e['label']}，分數 {e['score']:.2f}。",
                "action": (
                    "回聽詞尾和相鄰語句；若確認多出電子聲，重製該句的收尾再比較。"
                    if e["category"] == "electronic"
                    else "回聽前後語句；若氣聲突兀，再比較降低呼吸聲或移動其位置的版本。"
                ),
                "preference": "unknown",
            }
        elif (
            len(estimates) == 2 and abs(estimates["A"]["overall_mos"] - estimates["B"]["overall_mos"]) >= 0.30
        ):
            side = min(estimates, key=lambda s: estimates[s]["overall_mos"])
            row = {
                "side": side,
                "category": "other",
                "start_s": None,
                "end_s": None,
                "confidence": "low",
                "evidence": f"DNSMOS 預測整體通訊語音品質 A {estimates['A']['overall_mos']:.2f}、B {estimates['B']['overall_mos']:.2f}。",
                "action": "對照兩版試聽，由人工確認差異的性質。",
                "preference": "unknown",
            }
        else:
            row = abstain("兩個小模型提供的訊號不足以指出具體聽感差異。")
        return row, record
