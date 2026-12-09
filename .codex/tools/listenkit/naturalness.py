"""Research-only NISQA-TTS scorer using the pinned upstream model and preprocessing."""

import contextlib
import io
import math
from pathlib import Path
import sys
import tempfile

from .models import abstain
from .protocol import digest, wav_bytes

FILES = {
    "nisqa/NISQA_lib.py": "f3ace1c00e21ae06e5d0fed9710f4e988c13685b2316a3b3ded46607fb25b71e",
    "nisqa/NISQA_model.py": "8f0addde02bb009ea4b890fa73df0e00263dd21a44f7c4ad6cee1efa84854dd0",
    "weights/nisqa_tts.tar": "c556a954cd9536360b4fe6f524ad432816509cd22f436f345b281a7851360656",
}
MARGIN = 0.25


class Naturalness:
    def __init__(self, root):
        if root is None:
            raise ValueError("Supply the pinned local NISQA checkout with --models")
        root = root.resolve()
        for name, sha in FILES.items():
            if not (root / name).is_file() or digest(root / name) != sha:
                raise ValueError(f"Missing or different NISQA file: {name}")
        import torch

        torch.set_num_threads(1)
        sys.path.insert(0, str(root))
        try:
            from nisqa.NISQA_model import nisqaModel
        finally:
            sys.path.pop(0)
        self.factory = nisqaModel
        self.weights = root / "weights/nisqa_tts.tar"
        self.instance = None
        self.info = {
            "kind": "learned_naturalness_estimate",
            "model": "NISQA-TTS v1",
            "weights_sha256": FILES["weights/nisqa_tts.tar"],
            "preference_margin": MARGIN,
        }

    def evaluate(self, clips):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            for side, pcm in clips.items():
                (Path(tmp) / (side + ".wav")).write_bytes(wav_bytes(pcm))
            if self.instance is None:
                self.instance = self.factory(
                    dict(
                        mode="predict_dir",
                        pretrained_model=str(self.weights),
                        data_dir=tmp,
                        output_dir=None,
                        tr_num_workers=0,
                        tr_bs_val=1,
                        tr_parallel=False,
                        tr_device="cpu",
                        ms_channel=None,
                    )
                )
            else:
                self.instance.args["data_dir"] = tmp
                self.instance._loadDatasetsFolder()
            frame = self.instance.predict()
            scores = {Path(row.deg).stem: float(row.mos_pred) for row in frame.itertuples()}
        if set(scores) != set(clips) or not all(math.isfinite(s) for s in scores.values()):
            raise ValueError("NISQA did not return a finite score for each recording")
        row = abstain(
            "NISQA-TTS 自然度估計為 "
            + "、".join(f"{s} {v:.2f}" for s, v in sorted(scores.items()))
            + "。此分數無法定位原因。"
        )
        if len(scores) == 2 and abs(scores["A"] - scores["B"]) >= MARGIN:
            row["preference"] = max(scores, key=scores.get)
            row["action"] = "先回聽分數較低的一版，比較同句的語氣，再決定是否退修。"
        return row, {
            "direct_audio": None,
            "perceptual_estimates": {s: {"naturalness_mos": round(v, 6)} for s, v in scores.items()},
        }
