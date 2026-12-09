# 安裝與操作

這組工具以 CPU 執行。基本音訊分析使用 FFmpeg、ffprobe 與 NumPy，圖表使用 Matplotlib，影格去重使用 Pillow。檢查軌道、轉檔與文字字幕提取只需 Python 和 FFmpeg。建議使用 64 位元 Python 3.12 與 FFmpeg 7.x，Python 原始碼使用 3.10 以上語法。模型、字幕語言包與原始素材均由呼叫者選定。

## 雲端 Linux

在工具庫根目錄操作。安裝 Debian 或 Ubuntu 套件時，可使用已核准的系統套件管理方式取得 `ffmpeg`、`python3-venv`，需要 OCR 時加上 `tesseract-ocr` 與對應語言包。先前已裝妥的程式可直接沿用。

```sh
python3 -m venv /tmp/dot-av-venv
AVPY=/tmp/dot-av-venv/bin/python
"$AVPY" -m pip install -r .codex/tools/avsense/requirements.txt
"$AVPY" .codex/tools/av.py doctor
"$AVPY" .codex/examples/av_fixture.py /tmp/dot-av-fixture --video
"$AVPY" .codex/tools/av.py audio /tmp/dot-av-fixture/A.wav --out /tmp/dot-av-reports
"$AVPY" .codex/tools/av.py video /tmp/dot-av-fixture/scene.mkv --interval 0.2 --max-frames 4 --out /tmp/dot-av-reports
```

`av_fixture.py` 建立新的資料夾。重跑分析可沿用原測例和同一個輸出父目錄。長期部署可將 venv 與報告放在專案的私有資料夾。使用離線套件庫時，在 pip 安裝命令加入 `--no-index --find-links /path/to/wheels`。

## Windows 本機

在專案根目錄開啟 PowerShell。使用已安裝的 64 位元 Python 3.12。將 FFmpeg 發行版的 `bin` 目錄加入 PATH，使 `ffmpeg.exe`、`ffprobe.exe` 與選用的 `ffplay.exe` 可被找到。若本機慣用 winget，可用 `winget install --id Gyan.FFmpeg --exact` 安裝後重新開啟 PowerShell。FFmpeg 官網列有 Windows 發行來源。[FFmpeg 下載](https://ffmpeg.org/download.html)

```powershell
$AvRoot = Join-Path $env:LOCALAPPDATA 'DotAv'
py -3.12 -m venv "$AvRoot\venv"
$AvPy = "$AvRoot\venv\Scripts\python.exe"
& $AvPy -m pip install -r .codex\tools\avsense\requirements.txt
& $AvPy .codex\tools\av.py doctor

$Fixture = Join-Path $AvRoot 'fixture'
$Out = Join-Path $AvRoot 'reports'
& $AvPy .codex\examples\av_fixture.py $Fixture --video
& $AvPy .codex\tools\av.py audio "$Fixture\A.wav" --out $Out
& $AvPy .codex\tools\av.py compare "$Fixture\A.wav" "$Fixture\B.wav" --labels "$Fixture\labels.tsv" --labels-b "$Fixture\labels.tsv" --out $Out
& $AvPy .codex\tools\av.py clip "$Fixture\A.wav" --start 1.57 --end 2.1 --play --out $Out
```

可直接指定 GGML 模型與相容版本的 `whisper-cli.exe`。使用發行包時將它與隨附的 DLL 放在同一資料夾。以下路徑由本機實際部署決定。

```powershell
& $AvPy .codex\tools\av.py transcribe 'D:\Readings\sample.wav' --language la --model 'D:\Models\ggml-tiny-q5_1.bin' --asr-bin 'D:\Tools\whisper\whisper-cli.exe' --reference 'D:\Readings\sample.txt' --out $Out
```

Windows 首次驗收可在 `summary.md` 查看 0.80–1.10 秒的停頓和 1.82–1.86 秒的削波，並播放擷取片段。PowerShell 以 `$LASTEXITCODE` 取得 CLI 狀態。Windows wheel 解析紀錄和實機驗證狀態見[驗證紀錄](validation.md)。

## 選用的能力

- **語音辨識** 使用已部署的 whisper.cpp `whisper-cli` 與 GGML 模型。古典拉丁語指定多語模型與 `--language la`。CPU 預設兩個執行緒，`--threads` 可調為 1–16。`--gpu` 允許已支援 GPU 的執行檔使用其後端。驗證過的 CLI 為 v1.8.2，支援 `-ml 1 -sow -oj`。可從該版本原始碼執行 `cmake -B build` 和 `cmake --build build --config Release --target whisper-cli`。執行工具僅載入傳入的本機模型。[whisper.cpp](https://github.com/ggml-org/whisper.cpp/tree/v1.8.2)
- **WebRTC 語音活動偵測** 可在同一個 venv 內安裝 `python -m pip install "webrtcvad-wheels>=2.0.14,<3"`，然後使用 `audio --vad webrtc`。JSON 會分別列出能量分段與 WebRTC 判定。[webrtcvad-wheels](https://github.com/daanzu/py-webrtcvad-wheels)
- **OCR** 以 `tesseract --list-langs` 查看本機語言。`--ocr eng` 或 `--ocr chi_tra+eng` 僅掃描保留的代表影格。安裝 Tesseract 與使用到的語言資料後才選用此功能。[Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html)
- **重播與轉檔** `clip INPUT --start 2.1 --end 3.0 --format flac --out OUT` 支援 WAV、FLAC、MP3。加上 `--play` 才啟動 ffplay。雲端可直接開啟產出的音檔。`video` 另存選取區間的音軌為 `audio.wav`。

## Dot 與其他 Session 的接裝方式

把工具庫的絕對路徑及該 venv 的 Python 路徑交給 Agent。這個簡短的呼叫範例可直接放進既有任務流程。若專案只複製工具，請保留 `av.py` 和同層的 `avsense/` 資料夾。Codex 的 `.agents/skills/av-perception/SKILL.md` 指向正式技能。

```python
import json
from pathlib import Path
import subprocess

def review_audio(python, toolbox, media_file, output_dir, start, end, purpose):
    cli = Path(toolbox) / ".codex" / "tools" / "av.py"
    command = [str(python), str(cli), "audio", str(media_file), "--out", str(output_dir),
               "--start", str(start), "--end", str(end), "--purpose", purpose]
    result = subprocess.run(command, capture_output=True)
    if not result.stdout:
        raise RuntimeError(result.stderr.decode("utf-8", "replace"))
    pointer = json.loads(result.stdout)
    if "report" not in pointer:
        raise RuntimeError(pointer.get("reason", pointer))
    path = Path(pointer["report"])
    report = json.loads(path.read_text(encoding="utf-8"))
    return result.returncode, path.parent, report
```

| 結束碼 | Dot 如何處理 |
|---|---|
| `0` | 本次要求完成。查看各模組的 `ok`、`not_requested` 或 `not_applicable`，後者例如來源沒有字幕軌。 |
| `3` | `partial`。讀 `unfinished[].feature/reason`，沿用其他已完成的結果。 |
| `2` | `error`。有執行目錄時讀錯誤報告。輸出目錄不可寫時，stdout 提供錯誤原因。參數語法錯誤時 argparse 寫至 stderr。 |

`doctor` 直接在 stdout 輸出可找到的程式與 Python 模組。其他子命令回傳報告路徑。`report.json` 的 `schema_version` 為 1。`sources` 記錄軌道、來源長度及選取窗口，`analysis` 包含各命令的結果，`artifacts` 是同目錄的檔名。每個時間段均使用來源播放時間的秒數與半開區間 `[start_s, end_s)`。`clip` 額外記錄編碼後長度，MP3 編碼器可增加填充。無定義的測值輸出 JSON `null`。每次執行建立獨立目錄，多個 Agent 可共用 `--out` 父目錄。

## 時間、計算量與判讀

- 預設最多分析前 120 秒。給定 `--start` 會從該點開始。明確指定的區間最多 600 秒，音訊分析另受單一來源 128 MiB 原生浮點 PCM 上限影響。隱含窗口會縮小並標 `capped`，超出預算的明確區間會回報原因。`--no-plots` 可略過圖檔。音軌以容器中的第一條音軌為準，視訊跳過封面圖。
- 峰值取所有聲道，RMS 取聲道平均功率，響度由 FFmpeg `loudnorm` 的輸入統計取得。整合響度單位為 LUFS，真峰值為 dBTP，LRA 為 LU。全靜音、低於響度閘門或太短的片段可能得到空值，LRA 至少要有三秒資料，短選段的解讀能力有限。`active_rms_p95_p10_db` 是活動窗 RMS 的第 95 與第 10 百分位差。
- 波形顯示全聲道極值。聲譜圖與頻譜摘要使用總能量最高的聲道、Hann 窗與最多 600 個時間取樣。JSON 提供主要頻率格及功率加權頻譜質心。轉錄與 A/B 波形殘差使用 16 kHz 單聲道混音，反相聲道可能相消。原生聲道峰值和 RMS 可協助發現這種情況。
- 能量分段使用 20 毫秒窗和 `--gate-dbfs`（預設 −48 dBFS）。`speech_candidate` 含可聽活動。中間至少 120 毫秒的靜音列為停頓，低音量且過零率較高的連續窗列為疑似呼吸，附音量包絡。背景音樂、擦音、底噪及麥克風距離都會影響結果。
- 三個同極性連續樣本達到 0.999 滿幅會列為疑似削波。孤立的大振幅跳變、突增的低過零率能量、音檔末端的活動可產生接縫、爆音與截尾候選。`tail_at_source_end` 指明是否觀察到來源末端。報告保留每類清單的前 240 項及總數。檢查遠端片段時請縮短窗口。
- 影片先以縮圖掃描鏡頭變化與固定間隔的實際 PTS。`--interval` 由選段起點計時，`--scene-threshold` 是 FFmpeg `scdet` 的 0–100 尺度，預設 10。輸出預設 8 張、上限 32 張。候選圖最多解出上限的三倍，比較相鄰縮圖的 RGB 平均差，再保留首張、切鏡和分布於全段的代表圖。短暫動作與細小文字可能漏掉，可針對區間調短間隔。
- `timeline` 用索引連到 `subtitles.cues`、`audio.transcript.segments` 與 `audio.intervals`。一張圖代表該時間點的一幀，列的終點是下一張保留圖或窗口終點。首個實際影格前的音訊或字幕會有 `frame: null`。字幕擷取第一條可轉為文字的字幕軌，輸出 SRT 使用來源時間。燒錄字幕可用影格 OCR 抽查，僅有點陣字幕軌時會報告限制。
