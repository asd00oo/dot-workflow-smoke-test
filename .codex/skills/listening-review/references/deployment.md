# 部署與資源

預設在本機執行。Python 3.12 x64 及 FFmpeg、ffprobe 位於 PATH。工具和暫存環境可獨立於語音工廠；報告輸出指向私有資料夾。只有 `fetch-small` 會連線取得權重。已備妥模型的交付包可直接使用其中的 `models/screen`。

```sh
python -m venv .venv
# Linux 使用 .venv/bin/python；Windows 使用 .venv\Scripts\python.exe
.venv/bin/python -m pip install -r .codex/tools/listenkit/requirements.txt
.venv/bin/python .codex/tools/listen.py fetch-small --models models/screen
.venv/bin/python .codex/tools/listen.py doctor --engine screen --models models/screen
```

Windows PowerShell 從解壓縮的工具根目錄執行以下命令。每條命令在同一視窗執行。安裝 Python 相依套件會使用網路；事先備妥 wheels 的環境可由本機 wheel 目錄安裝。

```powershell
py -3.12 -m venv .venv
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install -r .codex/tools/listenkit/requirements.txt
& $py .codex/tools/listen.py doctor --engine screen --models models/screen
```

YAMNet 使用 Google 發布的 MediaPipe 模型，4,126,810 bytes、Apache-2.0。每次接收 15,600 個波形樣本，回傳 521 類分數；工具用 0.48 秒步長和類別門檻 0.35。DNSMOS P.835 接收 9.01 秒 PCM，回傳語音、背景、整體評分；短檔會重複填滿並標記 `tiled`。只使用非個人化的 P.835 圖與原作者二次校正。權重為 1,157,965 bytes，專案內容 CC BY 4.0、程式 MIT。兩份權重合計約 5.04 MiB。[YAMNet 檔案與授權](https://huggingface.co/litert-community/MediaPipe-AudioClassifier-YAMNet) · [YAMNet 原理](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet) · [DNSMOS 參考實作及授權](https://github.com/microsoft/DNS-Challenge/tree/785ab12275d5cf9341c5e946b0eee9f8825ece3b/DNSMOS)

## NISQA-TTS 自然度研究

使用套件中的 `models/nisqa`，或使用上游 commit `fe84f0f252abec382b24367d5b22498a7ce34dbb` 的 `nisqa/NISQA_lib.py`、`nisqa/NISQA_model.py` 及 `weights/nisqa_tts.tar`。CLI 會校驗三份 SHA-256。選用 CPU。權重 1,237,159 bytes，CC BY-NC-SA 4.0；上游程式 MIT。研究環境的 CPU PyTorch wheel 約 184 MB。[上游 TTS 模型及說明](https://github.com/gabrielmittag/NISQA/tree/fe84f0f252abec382b24367d5b22498a7ce34dbb) · [模型論文](https://arxiv.org/abs/2104.09494)

```sh
python -m pip install --index-url https://download.pytorch.org/whl/cpu torch==2.8.0
python -m pip install -r .codex/tools/listenkit/requirements-nisqa.txt
python .codex/tools/listen.py compare A.wav B.wav --engine nisqa --models models/nisqa --out private/reports
```

## 本機原生音訊語言模型

以 GTX 1660 Ti 6 GB 的本機候選而言，Gemma 4 E2B IT 的 GGUF Q4_0 為 2,841,481,184 bytes，配對的 Q8_0 音訊／視覺投影器為 557,368,096 bytes。約 3.17 GiB 是檔案合計；執行時還需要上下文、暫存及驅動記憶體。1660 Ti 為 Turing，GPU 版本須支援 sm_75。這次沒有實測該卡的速度或可完全卸載的層數。先以已取得且版本相符的檔案啟動，記錄音訊能力、顯存峰值與耗時，再決定是否採用。原始模型 Apache-2.0。[Gemma 模型卡](https://huggingface.co/google/gemma-4-E2B-it) · [GGUF 版本及大小](https://huggingface.co/ggml-org/gemma-4-E2B-it-GGUF/tree/2a8538c2e2d4687953a86c422c7c623cfd022880) · [llama.cpp 音訊支援](https://github.com/ggml-org/llama.cpp/blob/c09e86b49dcf6011ecbc23eca1395a17cf3db13f/docs/multimodal.md)

```powershell
llama-server -m models/gemma-4-E2B-it-Q4_0.gguf --mmproj models/mmproj-gemma-4-E2B-it-Q8_0.gguf --host 127.0.0.1 --port 8791 -c 4096 -ngl 16
# 在另一視窗執行
python .codex/tools/listen.py doctor --engine native --port 8791
python .codex/tools/listen.py compare A.wav B.wav --engine native --port 8791 --out private/reports
```

CPU 備援可用同一組檔案和 CPU 版 llama-server，改為 `-ngl 0 --no-mmproj-offload -t 2`。兩種硬體都先跑假 A/A 與未見段落。原生 CLI 使用 `/props` 的 audio 宣告及 `/v1/chat/completions` 的 `input_audio` 欄位，本機連線停用 proxy 和重新導向。[伺服器輸入格式](https://github.com/ggml-org/llama.cpp/blob/c09e86b49dcf6011ecbc23eca1395a17cf3db13f/tools/server/README.md)

Audio Flamingo Next 使用既有本機模型快照時可執行 `python .codex/tools/listen.py review sample.wav --engine flamingo --models /path/to/AF-Next --out private/reports`。依模型卡安裝支援 `MusicFlamingoForConditionalGeneration` 的 Transformers、PyTorch 與解碼相依。8.27B 個 BF16 參數的權重約 15.4 GiB，整個 CPU FP32 模型約 30.8 GiB，還有執行開銷。卡片限定非商業研究。研究示範的免費服務只使用本次合成的公開英語控制音，日常 CLI 採用本機後端。[模型卡與授權](https://huggingface.co/nvidia/audio-flamingo-next-hf) · [研究](https://arxiv.org/abs/2604.10905)
