# 聽感模型實測

目前可把事件提示接進人工回聽佇列。此次沒有驗出可獨立簽核成品的模型。下列三種實驗採用不同的真值，原始輸出、人工評分、匿名 A/B 和可播放例子收在交付包。

## 原生音訊語言模型

Audio Flamingo Next 示範接收一段本次以 Flite 製作的英語 WAV，回答中列出與錄音相符的兩句話。兩個原生模型接著收到相同的匿名 A/B 刺激、固定提示和答題格式。每題以同一句朗讀的兩個版本組成，等長時槽隔一秒。這些回答出自公開示範實際推論。

| 模型 | 觀察 | 可用範圍 |
|---|---|---|
| Audio Flamingo Next | 開發集試送三題。電子尾音題和停頓題各得到一個回答，對兩題逐字重複「B 的音色不自然」。第一題猜中 B，原因錯；第二題真正的變動在 A。兩次回覆缺偏好欄且結尾多一個大括號。第三題服務回傳錯誤。 | 確認可接收音訊，兩個完成回答均無可採用的結構化退件理由。 |
| Audio Flamingo Next Think | 同一題尾音實際位於 B，模型說 B 有輕微底噪或嗡聲，並引用合併檔的時間。與注入的衰減純音及來源時間不符。下一題服務回傳錯誤。 | 一個可讀回答，無有效機讀判斷。與上一列同一模型家族。 |
| Qwen2.5-Omni-7B、Qwen3-Omni | 公開示範接受合成 WAV，上傳後的推論回傳 error，無最終文字。 | 沒有聽感判斷可評分。 |
| Gemma 4 E4B | 試送第一題保留集時，服務明示免費 GPU 可用 0 秒、一次請求 180 秒。 | 未取得模型答案。E2B 的本機量化路徑亦未跑大權重。 |

雲端為 2 個 CPU 核心配額、8 GiB 記憶體，沒有可用 NVIDIA 裝置或大音訊模型快取。所有示範呼叫只使用本次生成的英語。沒有購買 API 或啟用私人音訊上傳。回覆格式錯誤、缺服務及超額分別記錄；這些試次並未給出原生模型對保留集的正確率。[AF-Next 模型卡](https://huggingface.co/nvidia/audio-flamingo-next-hf/tree/5634886e2615c2f587dcf8b93c6edfe9907930ca) · [Think 權重](https://huggingface.co/nvidia/audio-flamingo-next-think-hf/tree/e3b98384d4daae6f6e31c168393681269dbe8d7d) · [公開示範程式](https://huggingface.co/spaces/nvidia/audio-flamingo-next/blob/608b7f76fd67963ec144e636137d6bf4a18421ed/app.py)

另查過 Qwen2-Audio-7B-Instruct，Apache-2.0，含音訊編碼器的 8.40B BF16 參數約 15.6 GiB。上游 llama.cpp 明示其預量化版本效果不佳。Qwen2.5-Omni **3B** 採 Qwen Research License，完整 checkpoint 有 5.54B 參數，內含語音生成元件；此數字與 7B 示範分開。兩者未在本機快取中。[Qwen2-Audio](https://huggingface.co/Qwen/Qwen2-Audio-7B-Instruct) · [Qwen2.5-Omni-3B 授權](https://huggingface.co/Qwen/Qwen2.5-Omni-3B/blob/main/LICENSE) · [llama.cpp 支援列表](https://github.com/ggml-org/llama.cpp/blob/c09e86b49dcf6011ecbc23eca1395a17cf3db13f/docs/multimodal.md)

## 八組已知編輯的匿名 A/B

兩段不同英語、兩個 Flite 音色，開發與保留各四組。每組內相同文字、相同聲音來源。種子 61037。YAMNet 事件門檻 0.35，A/B 同類別差 0.20；DNSMOS 候選門檻 0.30 分。這些是本輪固定的篩選值。所有輸入均直接解碼為 PCM，執行中沒有 ASR。

| 真值 | 本機 YAMNet ＋ DNSMOS 的結論 |
|---|---|
| 開發段電子尾音 4.850–5.600 秒 | 選中 B，標 Beep, bleep，4.975–5.950 秒，IoU 0.568。 |
| 保留段不同頻率尾音 5.620–6.370 秒 | 選中 B，標 Dial tone，4.800–5.775 秒，IoU 0.099。類別正確，位置過早。 |
| 句間延長 0.26、0.32 秒，各一組 | 兩組均棄答。 |
| 人工氣聲 2.120–2.560 秒、局部金屬調變 3.120–3.970 秒，各一組 | 兩組均棄答。氣聲組的 DNSMOS 整體分數從 2.788 上升到 2.991。 |
| 兩組相同檔 A/A | 均棄答，未產生異常提示。未主張模型能證明相同。 |

六個有編輯的案例中，兩個指出正確側別與類別，一個達到時間 IoU ≥ 0.30。這個小樣本支持把電子提示當作回聽入口。八組的 NISQA-TTS 自然度估計也逐檔跑過，停頓組的分差只有 0.034、0.034，人工氣聲的分數微升。已知編輯只提供側別、類型與時間，沒有虛構聽眾的偏好。

## 聽眾的自然度偏好

SOMOS 是有聽眾逐檔評分的英語 TTS 語料。取官方展示頁與正式 clean test 評分的交集；每個至少有兩檔的原文按頁面順序取前兩檔，得到 10 段原文、20 份錄音，共 4,651,120 bytes。全數保留作外部配對測試，種子 61039。以相同句子的聽眾平均自然度作比較；人評分差小於 0.25 的一組保留作近似平手觀察。模型只看匿名 PCM。[官方展示與錄音](https://innoetics.github.io/publications/somos-dataset/) · [正式評分、授權與作者](https://doi.org/10.5281/zenodo.7378801)

- NISQA-TTS 的模型分差達 0.25 才選邊。九組可評偏好中，選對 3 組、選錯 3 組、棄答 3 組。只看原始分數高低則是 5/9。近似平手的第十組，人評差 0.005，模型仍給出約 0.56 分的差距。
- 例如同一句 LJ030-0231，聽眾給兩版 3.125、2.308；模型給 1.759、3.101，方向相反。這是可直接重播的反例。
- DNSMOS 整體通訊音質原始排序在九組中有 6 組與聽眾自然度方向一致。此比較只分析分數，正式 `screen` 不以通訊品質代替自然度偏好。

這裡的十分句皆來自單一公開英語語料；母音長短、句意重音、長篇疲勞感及個別使用者偏好仍需各自的驗收證據。另以 EncycloPetey 的真人古典拉丁語 *Gallia* 原檔驗證讀取，SHA-256 與既有影音研究一致。小模型無法裁決，轉人工；沒有確定雙子音發音。[真人錄音與授權](https://commons.wikimedia.org/wiki/File:La-cls-Gallia.ogg)

## 工程驗證與重跑

Linux CPU、Python 3.12，YAMNet LiteRT 2.4.1、DNSMOS ONNX Runtime 1.32.0、NISQA 使用 PyTorch 2.8.0+cpu 與 librosa 0.11.0。相同 5.95 秒朗讀的獨立 CLI 實測，含啟動、解碼、推論、報告與 WAV 擷取。單次樣本，峰值為子程序最大常駐記憶體，非整台機器合計。

| 呼叫 | 耗時 | 峰值 RSS |
|---|---:|---:|
| MP3 單檔 screen，併入 av.py 報告 | 1.43 秒 | 233 MiB |
| WAV 同文 A/B，screen | 1.61 秒 | 269 MiB |
| WAV 同文 A/B，NISQA-TTS | 5.18 秒 | 561 MiB |

長檔按 16 秒分窗，批次共用引擎。以上沒有量到生產現場節省的人工分鐘數。每份結果保留原音回聽連結；模型找不到原因時，仍需人工完整驗收。

```sh
python -B -m unittest discover -s tests -v
python .codex/examples/listen_fixture.py controls-new
python .codex/tools/listen_trial.py prepare controls-new/manifest.json --out trials-new --seed 61037
python .codex/tools/listen_trial.py run trials-new/blinded/holdout --engine screen --models models/screen --out predictions-new
python .codex/tools/listen_trial.py score --key trials-new/judge/key.json --predictions predictions-new/predictions.json --split holdout --out scores-new.json
```

工具庫標準測試在 Linux 通過 41 項。另實跑正式 CLI 的 WAV、MP3、同文 A/B、盲測、公開人評與客觀 sidecar。既有 av.py 報告若只有檔名和時長，會保留這項來源核對限制。Windows x64 CPython 3.12 的小模型相依 wheel 解析成功，PowerShell 與實體 GPU 尚未在該平台執行。原生本機協定有輸入音訊、缺模型、格式錯誤與時間超界測試；實際大模型回答來自上述公開示範。
