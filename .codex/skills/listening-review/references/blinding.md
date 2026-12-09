# 基線與盲測

協調員收齊同段認可版與退件版、呼吸與停頓變體、電子或金屬尾音版本、一次新工廠產出，再填私有清單。每個檔案保留來源雜湊、產線版本、評者、原評與是否具資格評古典拉丁語。使用者與其他評者有分歧時，分開計分。已認可版本只表達該段的品質偏好。

同一段原文、剪輯、重編碼及不同速度放在同一 `group`。以原文段落劃分 `develop` 與 `holdout`。開發集用來定提示、模型和門檻。鎖定設定、權重版本和預測之後才評保留集。要調整時另外留新段落。固定種子供重播真實實驗，平常可省略。每輪輸出使用新目錄。

```json
{"trials":[
  {"group":"p01","split":"develop","a":"approved.wav","b":"revision.wav",
   "truth":{"origin":"human","side":"B","category":"breath_wind","start_s":4.3,"end_s":4.9,"preference":"A","rater":"listener-1","reason":"氣聲像風"}},
  {"group":"p02","split":"holdout","a":"new1.wav","b":"new2.wav",
   "truth":{"origin":"human","side":"unknown","category":"unknown","start_s":null,"end_s":null,"preference":"B","rater":"listener-1"}}
]}
```

`side` 填主要問題在哪一版，`preference` 填偏好哪一版。相同音檔的假 A/B 可標 `none`、`none`、`equal`。無真值填 `unknown` 或偏好 `null`。有可重建的人工編輯用 `edit_control`；不將編輯當成聽眾偏好。接受類別見 CLI [聽感欄位](../../../tools/listenkit/protocol.py)。

```sh
python .codex/tools/listen_trial.py prepare private/manifest.json --out private/trial-01
python .codex/tools/listen_trial.py run private/trial-01/blinded/develop --engine screen --models models/screen --out private/dev-01
python .codex/tools/listen_trial.py score --key private/trial-01/judge/key.json --predictions private/dev-01/predictions.json --split develop --out private/dev-score.json
python .codex/tools/listen_trial.py run private/trial-01/blinded/holdout --engine screen --models models/screen --out private/hold-01
python .codex/tools/listen_trial.py score --key private/trial-01/judge/key.json --predictions private/hold-01/predictions.json --split holdout --out private/hold-score.json
```

準備階段隨機翻轉 A/B、產生匿名 ID、去除檔名和內嵌標籤，以相同格式寫入 PCM。若完整解碼音訊或 passage group 橫跨兩集會停止。不同截取範圍仍須協調員依原文歸組。引擎只取得 PCM，原評、答案、原檔名、客觀報告均在推論之外。原生 A/B 的兩個等長時槽中間隔一秒，提示只提供時槽分界。分裝防止意外洩題；正式盲測可把 `blinded/holdout` 單獨交給執行端。

計分列出猜對側別、側別加退件原因、同檔誤報、棄答、偏好一致，以及原因正確且區間 IoU 達 0.30 的定位數。IoU 是預測和標註時間的交集除以聯集。未完成的預測列入分母；無標註的項目排除。只評偏好的資料集應讀 `preference_agreement`，其中包括棄答和反向。另記錄模型錯判卻高信心的例子。相同片段重播、AB／BA 重測可檢查順序偏差；使用第二個種子生成新的匿名包，依私有清單對照。

工廠首輪由聽眾獨立做完整驗收，再對另一組同難度樣本計時使用有提示的流程，交錯次序。分開記錄每十分鐘成品花費的人工分鐘、錯放的退件片段、無效回聽點、需要查資料的次數及最後重製量。抽查沒有收到提示的成品。樣本數小時同時給分子、分母；由 Dot 依漏件成本決定後續的使用範圍。
