---
name: av-perception
description: 讓 Dot 或 Codex 在本機分析影音、取得可重播的時間段、比較兩份朗讀或檢查影片字幕與畫面。可使用現有的 whisper.cpp 模型或人工標註。
---

# Dot 影音分析

從專案根目錄呼叫 `python .codex/tools/av.py`。使用其他工作目錄時，改用該腳本的絕對路徑。安裝、PowerShell 命令與回傳格式見[操作手冊](references/usage.md)。量測方法與驗證數據見[朗讀研究](references/reading.md)及[驗證紀錄](references/validation.md)。

1. 取得本機素材路徑、授權範圍與分析目的。原文使用對應區間的 UTF-8 文字檔。原音、模型、個案報告及試聽片段保存在專案核准的私有目錄。
2. 新環境先執行 `doctor`。先用 `probe` 讀軌道資訊，依問題選最小命令。時間用來源開始播放後的秒數。`--start 8 --end 12` 取第 8 秒起的 4 秒。
3. 傳入 `--out` 指定報告父目錄。每次呼叫都取得新目錄。主程序 stdout 的 JSON 提供 `summary`、`report` 路徑。結束碼 `0` 可讀結果，`3` 可用部分成果，`2` 表示錯誤。讀取 `unfinished` 決定如何回報。
4. 先讀摘要，需要細節時查 JSON 的指標、區間及檔名。回報可核對的時間與試聽片段，說明量測方法、辨識模型及限制。發音與自然度交由具備目標語音知識的人回聽。
5. 只有已有本機模型且任務需要轉錄時才傳 `--model`。若需下一段，從上次 `sources[].window.end_s` 繼續，保留來源時間。跨段詞與停頓可用略有重疊的窗口複核。

| 想確認的事 | 命令 |
|---|---|
| 格式、時長、軌道 | `probe INPUT --out OUT` |
| 聲音品質、停頓、異常、圖與試聽點 | `audio INPUT --out OUT` |
| 單獨辨識與參考文字對齊 | `transcribe INPUT --model MODEL --language la --reference REF --out OUT` |
| 量測已標記的詞、音節、音素與音長 | `reading INPUT --labels LABELS --out OUT` |
| 同一段原文的 A/B 朗讀 | `compare A B --labels A_TSV --labels-b B_TSV --out OUT` |
| 擷取候選區間供驗收 | `clip INPUT --start 2.4 --end 3.1 --out OUT` |
| 畫面、語音及字幕共用時間軸 | `video INPUT --interval 5 --max-frames 8 --out OUT` |
| 只需畫面或字幕 | `frames INPUT --out OUT` 或 `subtitles INPUT --out OUT` |

可將 `--purpose` 隨呼叫寫入報告。將固定工具版本、模型路徑與輸出父目錄設在 Dot 的專案設定，後續 Session 只需換素材與區間。首次接裝可先重跑[合成測例](../../examples/av_fixture.py)。
