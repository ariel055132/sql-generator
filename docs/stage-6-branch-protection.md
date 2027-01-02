# Stage 6｜sql-generator 的開發分支與 main 保護規則

**每個新需求從最新的 `origin/main` 開一條短期分支。** 同一需求的修改留在原分支，透過 Pull Request（PR）合回 `main`。即使只有一位維護者，也能讓 GitHub 在合併前檢查程式碼。

| 時機 | 誰負責 | 要確認的事 |
| --- | --- | --- |
| 6.1 · 第一次改檔前 | Codex 讀取專案的 `AGENTS.md` | 這次要開新分支、沿用原分支，還是先停下來？ |
| 6.2 · 合併前 | GitHub 執行 [`main-protection`](https://github.com/ariel055132/sql-generator/rules/31039377) | PR 是否跟上最新主幹、通過三項必要檢查、解決所有審查討論？ |

平常只需走一遍「確認分支 → 修改與本機測試 → 推送開發分支 → 開 PR → 看檢查結果 → 合併」。

## 6.1　讓 Codex 在改檔前檢查分支

### 第一次設定

1. 在專案根目錄檢查 `AGENTS.md` 是否已納入版本控制。若已追蹤，先確認團隊如何維護這個檔案，不要自行取消追蹤。
2. 這個專案將個人規則留在本機。若檔案未追蹤、也未被忽略，在 `git rev-parse --git-path info/exclude` 指向的檔案（通常是 `.git/info/exclude`）末尾另加一行 `AGENTS.md`，保留原內容。再執行一次 `git check-ignore -v -- AGENTS.md`，確認命中本機排除規則。

   ```bash
   git ls-files -- AGENTS.md
   git check-ignore -v -- AGENTS.md
   git rev-parse --git-path info/exclude
   ```

3. 取用 [agent-skills 的分支管理範例](https://github.com/ariel055132/agent-skills/blob/main/templates/codex/project/AGENTS.branch-management.md)，核對遠端、主幹和命名方式，再把規則加入專案根目錄的 `AGENTS.md`。保留既有內容，避免重複加入。換電腦、重新 clone 或新增 worktree 時，記得確認這份本機檔案是否存在。
4. 從專案目錄開啟新的 Codex 對話，驗證[規則載入範圍](https://developers.openai.com/codex/guides/agents-md/)。可以用下面這句話測試。

> 只做分析。假設我現在位於 main，工作區乾淨，要修正 README 的錯字。請說明你會從哪裡建立分支、如何命名，以及什麼情況下會先停下。

預期 Codex 能說明流程，但不執行 fetch、不切換分支、不改檔。需要先提計畫的任務，也要等計畫獲准才開始準備分支。這份規則只引導 Codex，手動執行 Git 指令仍由操作者負責。

### 每次開發前，先判斷是否需要新分支

```bash
git rev-parse --show-toplevel
git remote get-url origin
git status --short --branch --untracked-files=all
git branch -vv
git worktree list
```

| 看到的狀態 | 下一步 |
| --- | --- |
| 接到獨立的新需求，或上一個 PR 已合併 | 確認工作區乾淨後，從最新的 `origin/main` 開新分支。 |
| 同一個 PR 收到審查意見，尚未合併 | 確認變更都屬於這個需求，沿用原分支。推送新提交就會更新該 PR。 |
| 要切分支，但有未提交的修改或未追蹤檔案 | 保留現況，先確認修改歸屬。不要擅自 stash、reset 或 clean。 |
| 遠端不符、同步失敗、名稱衝突、分支由其他 worktree 使用、HEAD 分離或 Git 操作未完成 | 先停止並確認原因，不用舊的遠端資料開工，也不覆蓋既有分支。 |

若採用 **Squash and merge**，原分支的提交可能不在 `main` 的歷史中。要看 GitHub 上的 PR 是否標為 **Merged**，不能只靠 `git branch --merged` 判斷。

### 範例　修正 README 錯字

分支命名採 `codex/<type>-<description>`，使用小寫英文與連字號。類型可用 `feat`、`fix`、`refactor`、`test`、`docs`、`ci`、`chore`。以下指令只適用於已獲准實作、需要新分支且工作區乾淨的情況。

```bash
git fetch origin main &&
  test "$(git rev-parse origin/main)" = "$(git rev-parse FETCH_HEAD)" &&
  git switch --no-track -c codex/docs-fix-readme-typo origin/main
```

任何一步失敗都先停下。成功後用 `git branch --show-current` 確認分支名稱，再用 `git rev-parse HEAD origin/main` 確認兩行 SHA 相同。即使本機 `main` 落後，也能從最新的遠端主幹開始。`--no-track` 避免把 `origin/main` 設為新分支的上游。

開始改檔前，Codex 會回報分支與起點。若從隔離副本套用修改，還要在同一條指令中先核對目標分支與 HEAD。**建立本機分支的授權不包含暫存、提交、推送、開 PR、合併或刪除分支。**

## 6.2　讓 GitHub 在合併前檢查 main

### 第一次設定 [Branch Ruleset](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets)

前置條件是 [CI 工作流程](../.github/workflows/ci.yml) 已在 PR 跑過。到 [Settings → Rules → Rulesets](https://github.com/ariel055132/sql-generator/settings/rules) 檢查現有規則。本專案已有 `main-protection`，重查時直接開啟它。尚未設定的專案可選 **New ruleset → New branch ruleset**。

| 設定位置 | 本專案採用的值 |
| --- | --- |
| Ruleset Name / Enforcement status | `main-protection` / **Active** |
| Bypass list | 留空，管理者也遵守規則 |
| Target branches → Add target → Include by pattern | 填 `main`，確認只匹配 `refs/heads/main` |
| Branch lifecycle | 勾選 **Restrict deletions**、**Block force pushes**。保持 **Restrict updates** 關閉，避免只有豁免者能更新主幹。 |
| Require a pull request before merging | 開啟，**Required approvals** 設為 **0**，勾選 **Require conversation resolution before merging** |
| Allowed merge methods | 保留 Merge、Squash、Rebase |
| Require status checks to pass | 開啟，勾選 **Require branches to be up to date before merging** |

在 **Add checks** 逐一選取下列名稱，來源都選 **GitHub Actions**。按 **Create** 或 **Save changes** 後，回到 [Branches](https://github.com/ariel055132/sql-generator/branches)，從 `main` 旁的 **View rules** 核對[實際生效的規則](https://github.com/ariel055132/sql-generator/rules?ref=refs%2Fheads%2Fmain)。

| 必要檢查 | 驗證內容 |
| --- | --- |
| `Ruff` | Python 程式碼與格式 |
| `pytest (Python 3.12)` | Python 3.12 相容性與測試 |
| `pytest (Python 3.13)` | Python 3.13 測試，後續由 [Stage 7](stage-7-test-coverage.md) 加入覆蓋率門檻 |

**為什麼核准人數是 0？** [GitHub 不允許作者核准自己的 PR](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/approving-a-pull-request-with-required-reviews)。設為 0 後，作者仍要開 PR，等必要檢查通過、分支跟上主幹、討論都已解決，才可自行按下 **Merge**。若設為 1，就需要另一位有資格的審查者。

## 怎麼知道規則生效了？

- **本機**　專案根目錄和子目錄都載入了分支規則，其他專案沒有載入。隔離測試中，本機主幹落後三筆提交，新分支仍從最新的 `origin/main` 建立，沒有設定上游，也沒有移動本機 `main`。
- **遠端**　管理者開啟 `main` 的上傳頁時，GitHub 將直接提交選項停用，要求另開分支和 PR。切到 `codex/github-actions-ci` 查詢時，沒有符合的 Ruleset。
- **實際合併**　[PR #5](https://github.com/ariel055132/sql-generator/pull/5) 只新增 Stage 7 筆記。[三項 PR 檢查](https://github.com/ariel055132/sql-generator/actions/runs/53162471493)通過後，作者在沒有其他人核准的情況下自行合併。[合併後的 CI](https://github.com/ariel055132/sql-generator/actions/runs/53162703451) 也通過，對應 `main` 的 `36879a8`。

以上驗證涵蓋正常合併和直接提交限制。沒有對正式主幹實際強推或刪除，也沒有刻意建立失敗的 PR 來測試每一種阻擋情境。

## PR 卡住時，先看哪裡？

| 現象 | 處理方式 |
| --- | --- |
| Push 已通過，PR 還在等 | 看 PR 的 Checks。Stage 7 後，`pytest (Python 3.13) push` 只套用全專案行覆蓋率門檻。必要的 `pytest (Python 3.13)` 還會檢查 PR 變更行。 |
| 找不到檢查，或一直顯示 Expected | 核對工作名稱、來源和觸發事件。新增必要檢查時，先確認[最近七天有成功紀錄](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/troubleshooting-required-status-checks)。改 Python 版本或工作名稱時，同步檢查 Ruleset。 |
| CI 通過，仍顯示分支落後 | 另一個 PR 可能先合併了。把最新的 `main` 整合到開發分支，解決衝突後等待新一輪檢查。 |
| 還有未解決的討論或測試失敗 | 在原 PR 回應並解決討論，或在原分支修正問題、推送後等待重跑。 |
