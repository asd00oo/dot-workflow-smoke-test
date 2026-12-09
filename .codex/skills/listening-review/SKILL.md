---
name: listening-review
description: 用原生音訊語言模型審查單檔、整批或同文 A/B，亦可用已驗證的小模型定位聲音事件、估計自然度，搭配既有客觀報告與人工驗收。
---

# 朗讀聽感審查

Dot 可從專案根目錄執行 `python .codex/tools/listen.py`。首輪以人工驗收收尾。依用途選用下列引擎，並保留 JSON 中的證據類型。[安裝與資源](references/deployment.md) · [實測結果](references/results.md)

| 引擎 | 適用任務 | 證據 |
|---|---|---|
| `screen` | CPU 掃描電子尾音、氣聲類聲音；同文兩版先排回聽位置 | YAMNet 的事件分類與 DNSMOS 的品質估計。已定位兩個測例中的一個尾音。 |
| `nisqa` | 同文 A/B 的自然度研究 | NISQA-TTS 的預測分數。公開聽眾盲測有三次明確反向，須聽原檔。 |
| `native` | 讓已啟動的本機 llama.cpp 音訊模型描述聽感、提出修改方向 | 匿名音訊與中性指示送至 `127.0.0.1`。要求服務宣告 audio 能力。 |
| `flamingo` | 資源足夠且已有 AF-Next 本機快照時，重做原生模型研究 | Transformers 讀取指定快照。雲端示範有實際回覆，本機大權重路徑尚待實機驗證。 |

```sh
python .codex/tools/listen.py doctor --engine screen --models models/screen
python .codex/tools/listen.py review new.wav --engine screen --models models/screen --out private/reports
python .codex/tools/listen.py review new.mp3 --baseline accepted.wav --objective private/av-report.json --engine screen --models models/screen --out private/reports
python .codex/tools/listen.py compare take1.wav take2.wav --engine native --port 8791 --out private/reports
python .codex/tools/listen.py batch private/takes --engine screen --models models/screen --out private/reports
```

1. 先以 `doctor` 確認指定後端。單檔或批次的 `--baseline` 放同一段原文已認可的一版，作為 B。批次目錄的每一檔應對應同段基準。多段文本可分開審查。
2. 讀 stdout 的 `summary`、`report`。退出碼 0 代表完成本次處理，含模型坦承無法裁決。3 代表部分可用，查 `unfinished`。2 表示輸入或調用錯誤。每次建立獨立輸出目錄。
3. `windows[].direct_audio.final_answer` 保留原生模型對實際音訊的回答。`perceptual_estimates` 是小模型的分數與候選類別。`objective` 是 av.py 的獨立量測。`judgment`、`prediction` 與 `conclusion` 用於安排複核。信心屬模型自評或低信心規則，尚未校準為正確率。
4. 按來源 A/B 的秒數回聽。每個 16 秒視窗獨立分析，長檔跑到檔尾；共用時間偏移可能落在不同詞上。必要時先用 av.py 的 `clip` 對齊同句，再比較。帶不同段落的整篇、發音與語意重音交人工聽全段。輸出的 WAV 是原音上下文；匿名模型輸入為 16 kHz 單聲道。
5. 對擬退件的片段記錄位置、聽到的現象、信心、建議與人工決定。未定位的 MOS 差異只安排整段回聽。依[盲測手冊](references/blinding.md)保留人工偏好、發音標註及未見段落。私人音檔和答案留在本機專案。
