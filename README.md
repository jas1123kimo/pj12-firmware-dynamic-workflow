# PJ12 · 韌體動態工作流程（Dynamic Workflow）

**同一份 Python 程式，為什麼有時只呼叫 4 個 Agent，有時會呼叫 7 個？**

SIM-A 要把單筆 DMA 搬移上限從 4,096 提高到 8,192 bytes。假設編譯成功，測試發現剛好 8,192 bytes 回傳 0。團隊希望先找出原因，只有在允許修正、而且符合已知錯誤特徵時，才套用一次修正並重跑全部測試。

PJ12 分兩個時間點做決定。規劃時，Planner 依任務寫出一段受限的 Python 程式。執行時，程式中的條件會讀取當下的測試結果，決定下一個 Agent。最後由本機程式核對版本和測試數據。

## 先試 30 秒

直接用瀏覽器開啟 [demo.html](demo.html)。這份報告收錄 15 次離線規劃與實際 C++17 主機測試的紀錄，從「上限漏等號」開始看。

1. 點「完整測試」。右下角可以看到 8,191 和 8,193 都符合預期，只有 8,192 回傳 0。
2. 切到「首次全通過」。程式指紋相同，但測試回傳 True，省下邊界診斷、修正與複測。
3. 把審查任務改成「只做診斷」，再選「上限漏等號」。程式已重新規劃，沒有 repair()，結論改為暫停送審。
4. 選「加查歷史與整合」。規劃器會在建置前加入 history()，在送審判定前加入 integration()。

網頁只回放已產生的紀錄。要執行新任務，請使用下方指令。

## 本機執行

需要 Python 3.10 以上。解壓縮後切換到專案根目錄，不需要安裝 Python 套件。若系統使用 python3 或 py，請替換指令中的 python。

~~~sh
python main.py
python main.py --allow-fix
python main.py --allow-fix --goal "先查 BUG-A17 歷史，再驗證 R2，最後檢查整合風險"
python main.py --demo
~~~

預設離線，使用 Python 模擬建置和 DMA 長度判斷。第一條指令只診斷，預期得到 hold。第二條指令允許切換到預先定義的第 2 版候選方案，重測成功後得到 ready_for_review。每次輸出獨立目錄，打開終端機印出的 report.html 即可。

若已安裝支援 C++17 的 c++ 編譯器，可直接執行內附的主機程式。編譯器參數與來源由本機固定，流程無法指定任意指令或原始碼。

~~~sh
python main.py --allow-fix --cpp
python main.py --scenario regression --allow-fix --cpp
python main.py --demo --cpp
~~~

## 產生的 Python 長什麼樣子

這是離線預設目標加上 --allow-fix 的完整流程。

~~~python
spec()
if build():
    if not test():
        if boundary():
            repair()
            retest()
        else:
            history()
else:
    diagnose()
review()
~~~

- build() 表示第 1 版是否建置成功。失敗就呼叫 diagnose()。
- test() 表示全部測項是否通過。只要發現錯誤，not test() 就會成立。
- boundary() 會檢查是否恰好只有一筆失敗，輸入為 8,192，預期 8,192，實際為 0。符合時才有資格切換候選版。
- repair() 只切換一次受控的比較式版本。retest() 重建後重跑 8,196 筆。
- review() 讀取最後一版建置結果、測試版本、筆數與失敗數，確定能否送人工審查。

## 真正的 AI 在哪裡

[planner.py](planner.py) 提供兩種規劃方式。離線的 offline_plan() 用少量關鍵字和權限產生範例，適合穩定重現。線上的 Model.plan() 將目標與修正權限送到 [OpenAI Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create/)，由模型撰寫流程。

先在執行環境設定 OPENAI_API_KEY，選用帳號有權使用、支援文字回覆的模型。以下用 gpt-4.1-mini 示範。請勿把金鑰寫入專案。

~~~sh
python main.py --model gpt-4.1-mini --goal "先比對 BUG-A17，編譯成功才檢查整合風險" --allow-fix --plan-only
python main.py --model gpt-4.1-mini --goal "驗證 R2，若符合單一上限錯誤就修正並複測" --allow-fix --cpp
~~~

第一條只產生、檢查並儲存程式。第二條會規劃並執行。線上模式若走到 boundary、history、diagnose 或 integration，才會讓該角色依本機證據提供 AI 建議。建置、測試、修正資格、版本選擇及最終判定由本機程式計算。生成的文字無權改寫檢查結果。

每輪規劃最多 1 次，加上 4 位可選專家，每位最多 1 次。各次請求設定 45 秒網路逾時，規劃最多 1,200 個輸出 token，每位專家最多 600 個。線上會送出任務目標、修正權限及所選角色需要的合成證據，請勿輸入機密。API 費用依實際用量計算。本次測試使用模擬的 API 回覆，沒有發送付費請求。

## 審核與重播

先用 --plan-only 產生流程。確認 workflow.py 後，以 --workflow 傳入檔案路徑，執行器會重新驗證。下列兩份範例可直接重播。

~~~sh
python main.py --workflow examples/diagnose_only.py
python main.py --workflow examples/inspect_after_build.py --allow-fix
python main.py --workflow examples/inspect_after_build.py --allow-fix --scenario compile-error
~~~

流程檔使用受限 Python 語法。請透過 main.py 載入，Agent 名稱由執行器提供。重播時不必再次呼叫規劃模型。若另外指定 --model，只有實際執行到的專家會請求 AI 建議。

**權限以 --allow-fix 為準。** 沒有這個旗標，含有修正路徑的流程會整份拒絕，連測試全過的情境也一樣。若希望保證只讀，請省略此旗標。離線關鍵字只支援部分任務表達。

## 五種情境

以下結果採用預設目標並允許一次修正。以 --scenario 後接情境名稱切換。

- clean 首次通過。只執行規格、建置、測試、審查，共 4 步。
- boundary 漏掉等號。第一次失敗 1 筆，第 2 版全部通過，共 7 步。
- compile-error 找不到 missing_transfer，略過長度測試並暫停送審。
- oversize 模擬 BUG-A17。8,193 與 2,147,483,647 都被截為 8,192，阻止套用不相符的修正。
- regression 第 2 版修好 8,192，卻在 4,096 發生新錯誤。複測攔下送審，流程停止。

每輪輸入為 −1、0 到 8,193，以及 2,147,483,647，共 8,196 筆。預期僅 1 到 8,192 原值回傳，其他一律為 0。它驗證合成的主機端長度判斷。實體 DMA 搬移、晶片燒錄與整機交付另需硬體驗證。

## 如何控制模型產生的程式

[engine.py](engine.py) 以 ast.parse 解析抽象語法樹，再由 walk() 逐步派送已登錄的 Agent。沒有使用 exec 或 eval。只允許無參數呼叫、條件判斷與 not，每行一個步驟，最多三層條件和 4,096 bytes。程式中禁止匯入、屬性存取、任意函式、賦值與迴圈。

執行前先枚舉三個布林判斷的 8 種組合，逐條檢查核心步驟的順序。單一路徑每個角色最多一次。即使當次測試不會走到某個分支，只要分支違反政策，整份程式都會被拒絕。這項設計只支援專案限定的 Python 子集，不能當成通用 Python 沙箱。

## 輸出與測試

- workflow.py 保存已驗證的流程。trace.json 保存目標、程式 SHA-256、實際行號、分支結果、呼叫順序、測試數據、用量與最後狀態。
- report.html 可在瀏覽器離線開啟。--plan-only 不會建立執行報告。--demo 會在同一份報告中收錄 3 個任務、5 種情境。
- ready_for_review 表示可交工程師複核 R2。hold 表示暫停送審。planned 表示規劃完成。這三者的結束碼為 0，串接 CI 時請另外檢查 status。
- rejected 表示流程未通過驗證。incomplete 表示資料、工具或模型回覆不足。兩者皆以 2 結束，並保留可用紀錄。

~~~sh
python -m unittest discover -s tests -v
~~~

共 25 項測試。若沒有 c++，會略過一項跨後端比對。實作可依序閱讀 [main.py](main.py)、[planner.py](planner.py)、[engine.py](engine.py)、[agents.py](agents.py)、[firmware.py](firmware.py) 及 [dma.cpp](firmware/dma.cpp)。

[面試講稿與常見追問](docs/INTERVIEW.md) · [PJ11 蜂群代理](https://github.com/jas1123kimo/pj11-firmware-agent-swarm)
