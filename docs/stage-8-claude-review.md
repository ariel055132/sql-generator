# GitHub PR 的 Claude 初審

[Claude PR review](../.github/workflows/claude-review.yml) 由 GitHub Actions 執行，使用 Claude Code 和維護者的訂閱額度。建立 PR 後，無須在本機啟動 Claude 或留言呼叫。請在 PR 的 Conversation 和 Files changed 查看結果。

## 何時執行

- 同庫 PR 以 `main` 為目標，作者和觸發者須有寫入以上權限。重新執行工作的人也須有相同權限。排除 fork、機器人和草稿。
- 建立、重新開啟或將草稿轉為 Ready for review 時嘗試初審。推送新提交時只補做尚未發表的初審。每張 PR 的工作依序處理。有合併衝突時，先解決衝突並推送，讓 GitHub 能觸發 `pull_request`。
- 發表前再核對權限、PR 狀態、主幹與 PR 提交、差異和既有審查。版本已改變就放棄舊結果。新推送可能再次使用額度，即使舊結果未發表。
- 只有 `github-actions[bot]` 帶有初審標記的已發表 review 會阻止重複發文。摘要標示受審提交。即使換版或重開，也不再發第二次初審。

## 審查邊界

[Claude review request](../.github/workflows/claude-review-request.yml) 由 `pull_request` 觸發，只執行固定通知指令，不授予寫入權限、不使用環境憑證。主幹的 `workflow_run` 收到成功通知後，由[審查腳本](../scripts/claude_review.py) 核對工作流程來源、GitHub 關聯的唯一 PR、分支、提交與操作者權限。無法確認關聯時停止，不從 PR 標題或附件推測編號。

審查與發文只載入主幹程式和規則，不執行 PR 程式，也不讀取上游的產物或快取。傳給 Claude 的資料包括主幹 [REVIEW.md](../REVIEW.md)、README、GitHub 提供的變更路徑與文字差異，以及部分受影響的主幹 Python 或模板原文。額外原文限 `src/sql_generator/` 內的小檔案，每份最多 24,000 位元組，合計最多 48,000 位元組。

請勿提交憑證、業務資料或私人檔案。保護規則只能辨識部分敏感路徑和憑證格式。變更包含 Excel、`input/`、`output/`、測試樣本目錄以外的 SQL、二進位檔、缺失的差異或疑似憑證時，工作會中止。超過 60 個檔案或整份送審內容超過 160,000 位元組也會中止。請拆分 PR 或安排人工審查。

初審工作只讀取 GitHub，核對固定版本 Claude Code 的 SHA-512，再於獨立暫存目錄呼叫 Sonnet。模型無工具可用，也不取得 GitHub 權杖。另一個沒有 Claude 憑證的工作驗證結果和行號，發表一份 `COMMENT` 審查，最多十則行內意見。沒有具體問題時只發摘要。這是靜態審查，無法取代測試或人工判斷。

工作不會改碼、核准、解決討論或合併。請逐項確認留言，依現有主幹規則處理討論。原有 Ruff、pytest 與覆蓋率門檻維持不變。

## 由本機 Codex 交付已驗證的修正

在 sql-generator 工作階段中，可指定「依 Claude 的行內意見修正這張 PR，驗證後提交、推回原分支並回覆原串」。[deliver-claude-fix](../.agents/skills/deliver-claude-fix/SKILL.md) 會在授權範圍內使用現有 Git 和 GitHub 連線。這一步需要本機 Codex 執行，不會建立背景監聽或新增 GitHub 憑證。

Codex 逐項確認問題並驗證修正後，固定受審提交、原留言和已測試的檔案內容。[交付腳本](../scripts/claude_fix_delivery.py) 每次最多提交或推送一次。修正提交的 PR CI 通過後，Codex 才在各原串附上提交和測試證據，讀回確認，保留討論供審查者複核。中斷時用原始目標和最新狀態續做，避免重複提交或留言。若分支、權限或內容不符就停止。此步驟不觸發 Claude 複審、不解決討論、不合併。

離線執行 `uv run --no-sync pytest -q tests/unit/test_claude_fix_delivery.py` 可使用暫存 Git 儲存庫驗證流程，不會推送至 GitHub 或發表留言。

## 維護者設定

1. 在 GitHub 的 Settings → Environments 建立 `claude-review`。Deployment branches and tags 選 Selected branches and tags，僅新增 Branch `main`，不新增 Tag。先確認限制已儲存。
2. 在自己的終端機執行 [`claude setup-token`](https://code.claude.com/docs/en/authentication)，使用有訂閱的帳號完成驗證。
3. 在該環境的 Environment secrets 新增 `CLAUDE_CODE_OAUTH_TOKEN`，直接填入憑證。請勿存為全庫 Secret、寫入檔案、PR 或日誌。到期或撤銷後在相同位置更新。
4. 在 Actions → Claude PR review 檢查執行結果。需要暫停額度使用時，可停用該工作流程。請勿放寬環境的主幹限制。

## 排查與測試

- 先在 Actions 確認 PR 的 Claude review request，再看 `main` 上的 Claude PR review。若工作跳過，請確認草稿、來源、權限、受審提交和是否已有初審。只有 PR 中實際發表的摘要代表初審完成。
- 若工作失敗，確認環境限制、Secret 名稱與有效性、訂閱額度、GitHub 權限及差異大小。未取得合法結果時不會發表「未發現問題」。只有尚未發表的 PR 才需要重試。
- 若版本沒變，可在 Actions 重新執行全部工作。若主幹或 PR 已更新，請使用對應新版本的事件，或重新開啟尚未初審的 PR。
- 離線測試可執行 `uv run --no-sync pytest -q tests/unit/test_claude_review.py`。測試模擬 GitHub 和 Claude，不會對外留言或使用訂閱額度。
