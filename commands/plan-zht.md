---
description: "啟動 Manus 風格的檔案規劃。為複雜任務建立 task_plan.md、findings.md、progress.md。"
---

從以下路徑中第一個存在的檔案讀取繁體中文技能正文，並嚴格按照其指示執行：

- `$HOME/.claude/skills/planning-with-files-zht/SKILL.md`
- `${CLAUDE_PLUGIN_ROOT}/skills/i18n/planning-with-files-zht/SKILL.md`

如果兩個路徑都不存在，請調用 planning-with-files:planning-with-files 技能，並繼續以繁體中文工作。

先還原，再建立。如果設定了 `PWF_PLAN_ROOT`，先驗證它是一個存在的絕對專案根目錄；在讀取或建立任何檔案之前，拒絕無效的根目錄釘選值。否則，專案根目錄就是目前的目錄。以 `sh "${CLAUDE_PLUGIN_ROOT}/scripts/resolve-plan-dir.sh"`（PowerShell：`& "$env:CLAUDE_PLUGIN_ROOT\scripts\resolve-plan-dir.ps1"`）解析選定的任務：
- 輸出一個目錄，表示這就是選定的任務。接續該任務：讀取並保留它的 `task_plan.md`、`findings.md` 和 `progress.md`；絕不覆寫既有的規劃檔案。
- 輸出為空且 `PLAN_ID` 非空，表示計畫選擇器被拒絕。停下來，請使用者更正釘選值。不要退回到根目錄或其他計畫。
- 輸出為空，且 `resolve-plan-dir.sh --check-ambiguity`（PowerShell：`-CheckAmbiguity`）輸出 `PWF_PLAN_AMBIGUOUS_V1`，表示存在多個計畫但沒有選擇器。停下來，請使用者設定 `PLAN_ID=<slug>`。
- 其他情況下，空輸出對應舊版（legacy）的專案根目錄慣例：如果已驗證的專案根目錄（設定了 `PWF_PLAN_ROOT` 時即為它）中存在 `task_plan.md`，就從那裡接續。僅有一個有效的根目錄釘選值，並不會拒絕根目錄中的舊版計畫。

只有在開始新任務時，才從已驗證的專案根目錄執行初始化腳本，即使 `PWF_PLAN_ROOT` 指向主機 cwd 以外的位置也是如此：`sh "${CLAUDE_PLUGIN_ROOT}/scripts/init-session.sh"`（PowerShell：`init-session.ps1`）。傳入任務名稱以在 `.planning/<id>/` 下建立獨立計畫，並以輸出的 `PLAN_ID` 釘選主機。`.planning/.active_plan` 只是共用的預設值，不會綁定並行的工作階段。
- task_plan.md — 用於階段、進度和決策
- findings.md — 用於研究和發現
- progress.md — 用於工作階段日誌

如果已載入的技能對範本或工具有不同指示，以這些路由規則為準。新計畫只使用上述標準初始化腳本及其標準範本；翻譯內容，不翻譯結構。每個階段保留 `### Phase N: Name` 和且僅保留一行 `**Status:**`，例如 `**Status:** complete`。`pending`、`in_progress`、`complete` 保持原樣。

對既有計畫，先依實際階段標題和狀態欄位辨識格式。標準格式使用 `sh "${CLAUDE_PLUGIN_ROOT}/scripts/check-complete.sh" --validate "path/to/task_plan.md"`（PowerShell：`check-complete.ps1 -Validate -PlanFile "path/to/task_plan.md"`）驗證明確的計畫路徑。繁體中文格式使用 `### 階段` 和 `**狀態：**`，應使用繁體中文檢查器。其他已辨識格式只使用對應語言的檢查器。如果格式未知、混雜或找不到對應檢查器，回報問題並停止；不要改寫既有計畫。

各語言檢查器位於其 SKILL.md 所在目錄的 `scripts/check-complete.sh --validate` 或 `scripts/check-complete.ps1 -Validate -PlanFile`，獨立安裝和外掛路徑均如此。檢查其他語言格式時，尋找該語言獨立安裝或外掛內的技能，不要使用繁體中文檢查器。務必傳入明確的計畫路徑。繼續使用繁體中文工作。
