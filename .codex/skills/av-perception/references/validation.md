# 驗證紀錄

2026-12-09，Linux CPU。音訊、朗讀與影片均從正式 CLI 執行。真實試料使用可追溯的公開錄音。合成試料由固定種子程式重建。報告、音檔、模型權重與個案資料存放於工具庫外。

## 驗收結果

| 狀態 | 能力與證據 |
|---|---|
| 已實測 | WAV、Ogg/Vorbis、FLAC、MP3、Matroska 的讀取或轉換。16 kHz WAV 擷取 0.913–1.333 秒得到 6,720 個樣本，逐樣本等於原檔對應範圍。 |
| 已實測 | 合成訊號的活動、低音量噪聲、停頓、削波、突變與尾端。0.80–1.10 秒的停頓量為 0.300 秒，1.82–1.86 秒標為疑似削波。注入的 1.7000625 秒脈衝落在 0.1 毫秒測試容許值內。20 毫秒分段的候選精度與逐樣本擷取精度分別驗證。 |
| 已實測 | 反相立體聲 1 kHz 測音保留 −20.0 dBFS 峰值、約 −23.0 dBFS RMS 與 1 kHz 頻譜主格。B 振幅減半的 A/B 結果為 −6.02 dB。靜音與過短片段的未定義響度回傳空值。 |
| 已實測 | 讀入詞、音節、音素、呼吸、句段與段落標註。合成標註的長／短母音及雙／單輔音中位時長比均為 2.00，雙方以相同 ID 配對 11 個區間。這項測例驗證邊界讀取與算術，語音學解讀須有真人標註。 |
| 已實測 | 本機 whisper.cpp 輸出逐字稿、帶時間的詞與對齊覆蓋率。WebRTC VAD 在真人 `insula` 錄音的 1.428 秒中標記 1.08 秒為語音。沒有獨立呼吸真值，疑似呼吸及爆音的檢出率、誤報率待測。 |
| 已實測 | 影片固定間隔候選、場景變化、去重、取音軌、字幕、OCR 和語音對應。3 秒測片的切鏡定位在 1.50 秒。裁切 0.65–2.42 秒時保留首條跨界字幕。另一測片容器 PTS 起於 4 秒，使用可變幀率並延遲音軌 0.4 秒，來源時間仍對到 1.50 秒的切鏡及約 0.70 秒的聲音起點。 |
| 已實測 | 8 秒含真人音軌的 OCR 測片以 0.2 秒間隔產生 40 個候選，最多解出 12 張供去重，最後保留 2 張。首張讀出 `SALVE`，黑畫面得到空字串。跨越切鏡的辨識段落對應到兩個時間區間。 |
| 已實測 | 相同輸入重跑、兩個程序同時使用同一輸出父目錄，產出不同目錄與相同 JSON 內容。輸入 WAV 的 SHA-256 維持一致。缺 ffprobe、NumPy、模型、辨識執行檔、OCR 語言與毀損媒體均有測試。影片缺 Python 分析依賴時，仍可取出音軌及字幕。 |
| 僅乾跑 | Windows x64 CPython 3.12 的 `pip --dry-run --only-binary=:all:` 相依解析成功，包含 NumPy、Matplotlib、Pillow 和 WebRTC VAD 的適用 wheel。Python 3.10 語法檢查通過。 |
| 尚未驗證 | 原生 Windows 執行、實體揚聲器、GPU 後端、不同麥克風與朗讀者的泛化、真人和指定合成音色的同文雙盲比較。`ffplay` 的 MP3 重播路徑在 Linux 的 SDL 虛擬音訊裝置上已跑完。 |
| 技術上無法由現有輸入確定 | 單憑 ASR、頻譜或音量數據無法認證語意焦點、古典發音與自然度。僅有音訊的來源無原始影格可提取，無字幕軌的影片也無原始文字軌可還原。OCR 與 ASR 可以另產候選文字。 |

## 古典拉丁語專項

真人錄音來自同一位朗讀者。名稱中的 `cls` 為來源標註的古典拉丁發音。參考詞使用檔案詞名，此次沒有專家逐音素邊界。固定語料檢查程式核對四個原始 Ogg 的 SHA-256。這些錄音的作者為 EncycloPetey，採 CC BY-SA 3.0。語料自 Wikimedia Commons 個別取得，工具庫只保存檢查程式與量測結果。[授權條款](https://creativecommons.org/licenses/by-sa/3.0/)

| 參考詞 | 逐檔辨識 | 正規化後的詞彙結果 | 來源 |
|---|---|---|---|
| `Gallia` | `Galia.` | 1 替換，雙輔音拼寫差異保留 | [錄音與授權](https://commons.wikimedia.org/wiki/File:La-cls-Gallia.ogg) |
| `insula` | `Insula.` | 1 匹配 | [錄音與授權](https://commons.wikimedia.org/wiki/File:La-cls-insula.ogg) |
| `amicus` | `Amigos!` | 1 替換 | [錄音與授權](https://commons.wikimedia.org/wiki/File:La-cls-amicus.ogg) |
| `salve` | `Sal way!` | 1 替換、1 插入 | [錄音與授權](https://commons.wikimedia.org/wiki/File:La-cls-salve.ogg) |

**逐檔辨識**共 4 個參考詞，1 匹配、3 替換、1 插入。合併計算的詞錯誤率為 100%，有時間的匹配詞占 25%。四個錄音最後一個辨識片段的原始詞尾都超出檔長，可從 `raw_offsets_ms` 追查。`Gallia` 的原始估計為 0.30–2.00 秒，錄音長度只有 1.219 秒。

**串接測例**依表列順序把四個完整錄音置於 0、2、4、6 秒，其餘位置補靜音。模型輸出「Galia, Insula, Amigos, Saluei.」，4 詞中有 3 替換，WER 為 75%，有時間的匹配詞仍占 25%。唯一匹配的 `insula` 相對其已知檔案置入起點、終點，誤差分別為 0.490 與 1.012 秒。這個邊界基準包含錄音內部的靜音。實際發聲起訖與音素邊界準確度仍待獨立人工標註。

**英文管線對照**使用相同模型與 whisper.cpp 隨附的 JFK 就職演說片段，將語言改為 `en`。22 個參考詞全部匹配，WER 為 0%。這一筆結果只涵蓋該段錄音與該正規化規則。[測試錄音](https://github.com/ggml-org/whisper.cpp/blob/4979e04f5dcaccb36057e059bbaed8a2f5288315/samples/jfk.wav) · [就職演說文本](https://www.jfklibrary.org/learn/about-jfk/historic-speeches/inaugural-address)

**辨識設定**為 whisper.cpp v1.8.2，commit `4979e04f5dcaccb36057e059bbaed8a2f5288315`，Linux CPU、兩個執行緒，四個拉丁錄音指定 `--language la`。使用量化多語 `ggml-tiny-q5_1.bin`，32,152,673 bytes（30.7 MiB），SHA-256 為 `818710568da3ca15689e31a743197b520007872ff9576237bda97bd1b469c3d7`。執行時與自動測試均使用本機檔案。[模型版本與來源](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-tiny-q5_1.bin) · [Whisper 專案及授權](https://github.com/openai/whisper)

## 重跑

在工具庫根目錄執行下列指令。測試自己建立暫存目錄，媒體整合測試依本機已安裝的依賴執行；留意 `skipped` 計數。本次安裝選用 WebRTC VAD 後，**30 項通過、0 跳過**，含原庫 13 項與新增 17 項。OCR、真實語料與資源量測另外從 CLI 執行。合成素材與外部授權錄音各自獨立。

```sh
python -B -m unittest discover -s tests -v
python .codex/examples/av_fixture.py /tmp/av-fixture-new --video
python .codex/tools/av.py compare /tmp/av-fixture-new/A.wav /tmp/av-fixture-new/B.wav --labels /tmp/av-fixture-new/labels.tsv --labels-b /tmp/av-fixture-new/labels.tsv --out /tmp/av-checks
python .codex/examples/av_latin_check.py --media-dir /path/to/four-ogg-files --model /path/to/ggml-tiny-q5_1.bin --asr-bin /path/to/whisper-cli --out /tmp/av-checks
```

依表中的來源將四份原始錄音以原檔名放在同一資料夾。最後一條命令會輸出 `latin.json`，逐筆列出辨識原文、詞錯誤率、覆蓋率、模型雜湊，以及對應分析報告。預期不同軟硬體或模型可能出現不同辨識值，應保存該次實際輸出。

## 執行資源

Debian 13 x86-64、CPU 配額 2 核心、容器記憶體上限 8 GiB。Python 3.12.14、FFmpeg / ffprobe 7.1.5、NumPy 2.3.5、Matplotlib 3.10.8、Pillow 13.0.0、WebRTC VAD wheel 2.0.14.post1。各列為獨立程序單次實測，包含啟動與檔案 I/O。RSS 為 Linux 回報的子程序最大常駐量，整個程序樹的合計用量可能較高。

| 輸入與命令 | 耗時 | 最大 RSS |
|---|---:|---:|
| 3 秒 16 kHz 單聲道，`audio` 含雙圖與 WAV 試聽片段 | 2.96 秒 | 81.0 MiB |
| 120 秒 48 kHz 立體聲靜音，`audio` 含雙圖 | 8.90 秒 | 126.4 MiB |
| 約 11 秒英文朗讀，`transcribe`、tiny Q5_1 | 3.05 秒 | 127.7 MiB |
| 3 秒合成影片，`video` 含音軌、字幕、圖與代表影格 | 2.85 秒 | 81.2 MiB |

長片、不同編碼器、含音樂或多人重疊的素材需另外抽樣。先用短選段確認時間與閘值，再擴大取樣範圍。
