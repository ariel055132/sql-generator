# Stage 7｜sql-generator 的測試覆蓋率與合併門檻

**先量出缺口，再補高風險測試，最後用實測結果決定合併門檻。** Stage 7 開始前，CI 已要求 Ruff 和兩版 Python 的測試通過。但如果批次寫到一半，另一個程序換掉了目標檔案，現有測試能抓到誤覆寫嗎？

## 三個 PR 的成果

下表採用各次合併後 `main` 的 Python 3.13 報告。三個 PR 都沒有改動 `src/`，因此可以直接比較同一批 500 行產品程式碼和 200 個分支出口。

| 步驟 | 要解決的問題 | 通過測試數 | 行覆蓋率 | 分支覆蓋率 | 合併後的 CI |
| --- | --- | ---: | ---: | ---: | --- |
| [7.1 · PR #2](https://github.com/ariel055132/sql-generator/pull/2) | 哪些路徑沒測到？ | 116 | 490/500（98%） | 191/200（95.5%） | [#8 · `62c983a`](https://github.com/ariel055132/sql-generator/actions/runs/53158934550) |
| [7.2 · PR #3](https://github.com/ariel055132/sql-generator/pull/3) | 哪些錯誤最值得先防？ | 130 | 500/500（100%） | 199/200（99.5%） | [#11 · `cc624e7`](https://github.com/ariel055132/sql-generator/actions/runs/53160575822) |
| [7.3 · PR #4](https://github.com/ariel055132/sql-generator/pull/4) | 什麼情況要阻擋合併？ | 157 | 500/500（100%） | 199/200（99.5%） | [#14 · `3075072`](https://github.com/ariel055132/sql-generator/actions/runs/53161906443) |

## 7.1　建立基準（Coverage Baseline）

先讓 CI 產生可重現的報告。這個階段測試失敗或報告損壞會讓 CI 失敗，覆蓋率偏低則先列出漏測位置，留給下一步排優先順序。

- **量測範圍**限定在 `src/sql_generator/` 的 Python 程式。未匯入的新模組照樣計入分母，CLI 子程序執行的程式行也要算進來。
- **量測方式**採用 `pytest-cov`，在 Python 3.13 跑測試時一併收集資料。[報告腳本](https://github.com/ariel055132/sql-generator/blob/30750727304e4482e8048d91ad3ccb2d4b61efb2/scripts/coverage_report.py)讀取 `coverage.py` 的 JSON，分開計算行與分支，避免把兩者的綜合分數當成行覆蓋率。Python 3.12 繼續驗證相容性。
- **比較基準**採用 PR 的目標分支提交（`base.sha`）與 CI 實際測試的預合併提交（`HEAD`）。只計入差異中新增或修改的可執行 Python 行。

第一次量到 **10 行未執行**。其中 1 行在工作簿檔名處理、4 行在 Schema 驗證、5 行在 SQL 寫檔流程。這份清單決定了 7.2 要優先檢查的行為。

## 7.2　補強高風險測試

這一步新增 14 個測試案例。先想清楚出錯時可能造成的損失，再決定要檢查哪些輸出與檔案狀態。

| 風險 | 測試情境 | 關鍵斷言 |
| --- | --- | --- |
| 產生錯誤的 Oracle DDL | `TIMESTAMP(9)` 搭配 `current_timestamp` | SQL 保留精度，並輸出未加引號的 `DEFAULT CURRENT_TIMESTAMP`。 |
| 無效 Schema 仍產生 SQL | 在 `DEMO!D9` 填入 `TIMESTAMP(10)`，或在 `DEMO!D12` 填入 `NVARCHAR2(20 BYTE)` | 回報對應工作表、儲存格與 `COL006`，不建立輸出目錄。 |
| 檔名使輸出指向非預期位置 | 輸入 `..xlsx` 或 `...xlsx` | 拒絕輸入、來源檔內容不變，且沒有輸出。 |
| 回復時誤刪別人的檔案 | 寫入途中有其他程序替換目標檔 | 保留對方的版本，還原本次覆寫的舊檔，移除本次新增的檔案。 |

**[批次寫檔中途失敗](https://github.com/ariel055132/sql-generator/blob/30750727304e4482e8048d91ad3ccb2d4b61efb2/tests/unit/test_sql_file_writer.py#L70-L122)**

假設 `OLD.sql` 已覆寫、`NEW.sql` 已建立，輪到 `LAST.sql` 時發現它已被其他程序替換。測試除了確認寫入中止，還會逐一比對三個檔案的最終狀態。若連要還原的檔案也被替換，程式必須保留外部版本、留下原始備份，並回報復原位置。

**為什麼行覆蓋率 100%，分支只有 99.5%？**

[建立目錄的判斷](https://github.com/ariel055132/sql-generator/blob/30750727304e4482e8048d91ad3ccb2d4b61efb2/src/sql_generator/writers/sql_file_writer.py#L28-L38)已執行過，但第 30 行直接跳到第 32 行的路徑需要「目錄不存在，且父目錄就是自己」。一般檔案系統的根目錄已存在，這條路徑仍未走過。這也說明了行數可以找出漏測位置，資料是否安全仍要靠斷言驗證。

## 7.3　啟用合併門檻（Coverage Gate）

這一步新增 27 個案例驗證門檻計算、失敗報告與結束碼。這些測試針對 CI 工具，所以產品程式碼的分母仍是 500 行。

Project 底線取 7.2 合併後的行覆蓋率，無條件捨去小數後固定。這次是 `⌊100 × 500 ÷ 500⌋ = 100`。後續 PR 都使用[同一份設定](https://github.com/ariel055132/sql-generator/blob/30750727304e4482e8048d91ad3ccb2d4b61efb2/pyproject.toml#L44-L47)，不會依自身結果重設底線。

```toml
[tool.sql-generator.coverage-gate]
project-line-min = 100
diff-line-min = 90
```

| [GitHub Actions](https://github.com/ariel055132/sql-generator/blob/30750727304e4482e8048d91ad3ccb2d4b61efb2/.github/workflows/ci.yml#L39-L75) | Project 全專案行 | Diff 變更行 | Branch 分支 |
| --- | --- | --- | --- |
| Push · `pytest (Python 3.13) push` | ≥ 100% | 不計算 | 僅報告 |
| PR · `pytest (Python 3.13)` | ≥ 100% | ≥ 90% | 僅報告 |

沿用分支保護既有的三項必要檢查，包含 Ruff、Python 3.12 和 3.13 的 pytest。Push 工作名稱多了 `push`，方便辨識真正跑過雙門檻的 PR 檢查。

### 新增 10 行，測到 9 行，能合併嗎？

假設原有 500 行仍全部覆蓋，且其他檢查都通過。

| 情境 | Project | Diff | 判定 |
| --- | --- | --- | --- |
| 新增 10 行，全數執行 | 510/510 = 100% | 10/10 = 100% | 通過 |
| 新增 10 行，漏 1 行 | 509/510 ≈ 99.80% | 9/10 = 90% | Project 未達標 |
| 新增 10 行，漏 2 行 | 508/510 ≈ 99.61% | 8/10 = 80% | 兩項都未達標 |
| 只改文件，產品覆蓋率不變 | 500/500 = 100% | 0/0，顯示 `N/A` | 通過 |

**目前只要漏一行產品程式碼，Project 就會失敗。** 兩道門檻各自判定，使用 `已覆蓋行數 × 100 ≥ 門檻百分比 × 可執行行數`，只有畫面顯示時才四捨五入。

[PR #4 的實際報告](https://github.com/ariel055132/sql-generator/actions/runs/53161786383)顯示 Diff 為 `N/A`，因為這次只改了 CI、工具、測試和文件。[隔離整合測試](https://github.com/ariel055132/sql-generator/blob/30750727304e4482e8048d91ad3ccb2d4b61efb2/tests/integration/test_coverage_report.py#L129-L209)另將測試專案的 Project 門檻降至 80%，確認 Diff 在 9/10 時通過、8/10 時單獨失敗。正式設定維持 100%。這次 PR 沒有觸發遠端阻擋合併的情境。

## 本機重現與排查

在專案根目錄使用 Python 3.13。先同步依賴，再依需求選一條報告指令。每條指令都會跑完整測試。

```bash
uv sync --locked --dev

# 7.1 的報告模式
uv run --no-sync python scripts/coverage_report.py

# 7.3 的 Push 檢查
uv run --no-sync python scripts/coverage_report.py --gate

# 7.3 的 PR 檢查
uv run --no-sync python scripts/coverage_report.py --gate --base origin/main
```

`--base` 比較指定提交與已提交的 `HEAD`，執行前要確認 `src/sql_generator/` 沒有未提交的變更。要重現指定的 CI 結果，請使用摘要中的預合併 `HEAD` 和 `Diff base` SHA。

1. **先看失敗原因。** 未達門檻時，腳本會先寫出摘要，再以結束碼 `1` 離開。在 Actions Summary 的 **Test coverage** 查看兩項結果與原始行數。本機可查看 `.cache/coverage/<本次執行目錄>/summary.md` 和 `coverage.json`。
2. **從漏測行回推情境。** 先看 `Missing diff lines`，再看 `Missing lines and branches`。如果 Diff 是 `N/A` 而 Project 失敗，檢查是否有既有行因測試變動而失去覆蓋。
3. **區分沒有變更行和量測失敗。** 純文件、註解、改名或刪除可能沒有可量測的新增行。缺少比較提交、報告損壞或來源檔無法對應則必須報錯。補測或修復量測後，用相同基準重跑。

> **下次導入時**，先保存基準提交與原始分子、分母，接著把高風險情境寫成可檢查結果的測試，最後同時驗證「達標通過、未達標失敗、補測後恢復」。這次的 100% 來自 sql-generator 的實測值，其他專案應先量自己的基準。
