# SQL Generator

[![CI](https://github.com/ariel055132/sql-generator/actions/workflows/ci.yml/badge.svg)](https://github.com/ariel055132/sql-generator/actions/workflows/ci.yml)

將一份或多份固定版型的 Excel Schema 轉為 Oracle 19c DDL。每份 Excel 對應一個資料夾，每張表產生一份 UTF-8 SQL，包含該表的序列、主鍵、唯一限制、索引和註解。安裝後可離線使用，工具不會連線到資料庫或執行 SQL。

## 開始使用

在專案根目錄操作。若已建立 `.venv`，可直接使用裡面的 CLI。新環境請準備 Python 3.12 以上及 uv，然後執行以下指令。首次安裝需要套件來源或已有的快取。

```sh
uv sync --locked --no-python-downloads
```

uv 將依照 `uv.lock` 安裝到專案的 `.venv`，快取使用專案的 `.cache/uv`。在專案根目錄依目前使用的 shell 選擇一條啟用指令。

| Shell | 啟用指令 |
| --- | --- |
| fish | `source .venv/bin/activate.fish` |
| Bash、Zsh | `source .venv/bin/activate` |

啟用後可執行 `sql-generator --version` 或 `sql-generator --help` 確認。使用完可執行 `deactivate` 退出環境。

也可以略過啟用步驟，將下方範例的 `sql-generator` 換成 `.venv/bin/sql-generator`（macOS、Linux）或 `.venv\Scripts\sql-generator.exe`（Windows PowerShell）。

### 檔案放置方式

從專案根目錄執行以下範例。相對路徑以執行指令時的工作目錄為準。請把工作簿放進 `input/`，工具會在驗證通過後建立缺少的輸出目錄。

```text
input/
├── accounts.xlsx
└── payments.xlsx
output/
├── accounts/
│   ├── ACCOUNT.sql
│   └── HISTORY.sql
└── payments/
    ├── PAYMENT.sql
    └── HISTORY.sql
```

兩份工作簿可包含同名表。子目錄沿用 Excel 檔名並去掉最後的副檔名，SQL 檔名使用大寫表名。CLI 依照各工作簿的 `index` 順序列出產生的檔案。

### 驗證與產生

| 操作 | 指令 |
|---|---|
| 驗證一份 Excel，不建立任何輸出 | `sql-generator validate -i input/accounts.xlsx` |
| 批次產生 SQL，直接覆蓋同名檔 | `sql-generator generate` |
| 只產生指定的工作簿 | `sql-generator generate -i input/accounts.xlsx` |
| 指定單一 Excel 和輸出根目錄 | `sql-generator generate -i input/accounts.xlsx -o release/` |

- `generate` 未指定 `-i/--input` 時按檔名順序讀取 `input/` 第一層的 `.xlsx`，副檔名不分大小寫。略過隱藏檔、Excel 暫存檔（`~$` 開頭）、符號連結和子目錄。找不到任何工作簿會回傳 2。指定 `-i` 時只處理該路徑，不掃描其餘檔案。
- `validate` 仍需指定 `-i`。兩個指令的 `-d/--database` 均預設為 `oracle`，目前僅支援此值。
- V1.1 的 `-o/--output-dir` 是輸出根目錄，預設為 `output/`。上例會產生 `release/accounts/ACCOUNT.sql` 等檔案。舊版的 `--output` 及 `-o merged.sql` 已停用，不再產生合併檔。本機從 V1.0 搬移的合併檔保留在 `output/legacy/` 供比對。這個目錄保留給歷史檔案，若檔名為 `legacy.xlsx`，請改用其他檔名或指定不同的輸出根目錄，例如 `-o release/`。

### 覆蓋與失敗復原

工具先驗證整批工作簿，錯誤訊息包含檔名與工作表位置。任何工作簿驗證失敗，整批都不寫入。驗證通過後，批次和 `-i` 單檔模式都會直接覆蓋本次輸出路徑下的同名 SQL，不會再詢問。若需保留手動修改，請先備份或指定其他 `-o` 目錄。舊指令中的 `-f/--force` 仍可使用，效果相同。未列入此次輸出的檔案會保留，包括已從 Excel 移除的表。CI 建議使用獨立的輸出目錄並檢查結束碼。

所有 SQL 先寫入輸出根目錄下的暫存區，再逐檔發布。輸出檔案系統需支援硬連結，請使用實際目錄，避免讓輸出路徑經過符號連結。既有目標不能是符號連結或指向其他檔案的硬連結。寫入中途失敗時會嘗試移除本次新增檔案並還原被替換檔案。若還原也失敗，錯誤訊息會列出保留的復原目錄。多檔更新無法保證斷電時整批復原，請避免同時寫入同一批目標。

### 結束碼

正常摘要輸出至 stdout，錯誤訊息輸出至 stderr。指令不會要求互動輸入。

| 碼 | 意義 | 建議處理 |
|---|---|---|
| 0 | 驗證或產生成功 | 可進入下一步 |
| 1 | Schema 不符合規則 | 修正列出的工作表及儲存格後重試 |
| 2 | 參數、輸入或輸出檔案錯誤 | 檢查副檔名、檔案內容、路徑、權限和檔案連結 |
| 3 | 非預期程式錯誤 | 記錄工具版本、錯誤內容及可重現步驟 |

## Excel 版型

| 位置 | 用途 |
|---|---|
| `index` 第 2 列起 | B 為表名，C 為中文名稱，E 為 Schema。依目錄列的順序產生。略過 `index`、`ref-*` 及未列入目錄的工作表 |
| 同名工作表 C1、C2 | 表名必須與目錄相符。中文名稱來源為 C2，空白時沿用目錄 C 欄 |
| C3 | `S_<表名>`。留空時自動套用此名稱 |
| C4 | 一般索引及唯一限制。多筆以分號分隔，沒有定義時可留空 |
| 第 6 列 | 標題列。後續欄位依固定位置讀取 |
| 第 7 列起 B 至 F | 欄位名稱、中文註解、Oracle 型別、可空標記、預設值。忽略空白列，保留 Excel 列順序 |

各表均需有 `LIST_ID`、`CREATED_USER_ID`、`UPDATED_USER_ID`、`CREATED_TIMESTAMP`、`UPDATED_TIMESTAMP`。工具會去除名稱首尾空白並轉為大寫，約束及索引依此比對。請使用以英文字母開頭的未加引號識別字，其餘字元可為英數、底線、`$`、`#`，避免使用 Oracle 保留字。

- `LIST_ID` 為主鍵，名稱為 `PK_<表名>`。序列從 1 起算，每次加 1，採 `NOCYCLE`。由應用程式取號，工具不會自動將序列綁至主鍵或建立 Trigger。
- E 欄填入 `V` 代表允許 NULL，空白代表 NOT NULL。主鍵不得標示為可空。
- 支援 NUMBER、NUMBER(p[,s])、DATE、TIMESTAMP[(p)]、CLOB、需指定長度的 CHAR、VARCHAR2、NCHAR、NVARCHAR2。CHAR 及 VARCHAR2 可指定 BYTE 或 CHAR 長度單位。
- F 欄留空時不產生 DEFAULT。數字填數值，日期或時間可填 SYSDATE、SYSTIMESTAMP、CURRENT_DATE、CURRENT_TIMESTAMP。文字填原始內容，無須附 SQL 引號。建議用 Excel 文字格式保存 `00` 等代碼，避免前導零遺失。字串預設值會保留首尾空白。工具處理 SQL 單引號跳脫，不執行 Excel 公式。
- 中文名稱有值時才輸出 COMMENT。G 至 I 欄、初始化資料、資轉設定及其他參考工作表不參與產生。

C4 可使用以下格式。沒有明示類型時，`IDX_` 代表一般索引，`UC_` 代表唯一限制。一般索引可指定排序方向。

```sql
INDEX IDX_DEMO_01 ON (CODE, UPDATED_TIMESTAMP DESC);
UC_DEMO_01 ON (CODE, CREATED_USER_ID);
```

驗證器會檢查[未加引號的保留字](https://docs.oracle.com/en/database/oracle/oracle-database/19/sqlrf/Oracle-SQL-Reserved-Words.html)、[主鍵和唯一限制](https://docs.oracle.com/en/database/oracle/oracle-database/19/sqlrf/constraint.html)及[一般索引的欄位限制](https://docs.oracle.com/en/database/oracle/oracle-database/19/sqlrf/CREATE-INDEX.html)，例如 CLOB 不能用於此處的鍵值，已作為主鍵的欄位也不能再單獨列作唯一限制。工具依據工作簿執行靜態檢查。正式套用前仍需在目標 Oracle 環境確認物件、保留字、權限、字元集與長度限制。工具不會查詢現有資料庫結構，亦不產生 DROP、資料移轉或增量更新。

## 錯誤代碼

例如 `[IDX002] DEMO!C4 - IDX_DEMO references unknown column: CODE` 表示索引引用未宣告欄位。缺少整個欄位時，報告會指出工作表及欄位名稱。

| 代碼 | 含義 |
|---|---|
| SCH001 / SCH002 | 缺少 index / 缺少目錄指向的工作表 |
| SCH003 / SCH004 | 表名或 Schema 缺漏、格式有誤、空目錄 / 重複或不一致的表名 |
| COL001 / COL002 | 缺少必備欄位 / 重複欄位 |
| COL003 / COL004 | 名稱或型別缺漏、名稱格式錯誤 / 可空標記錯誤 |
| COL005 / COL006 | 主鍵允許 NULL / 型別或預設值不支援 |
| SEQ001 / SEQ002 | 序列名稱不符 / 序列名稱衝突 |
| IDX001 / IDX002 / IDX003 | 索引定義錯誤 / 引用未知欄位 / 索引或限制名稱衝突 |

## 開發及測試

[GitHub Actions](https://github.com/ariel055132/sql-generator/actions/workflows/ci.yml) 會在每次 push 以及 PR 建立、更新程式碼或重新開啟時執行 CI。已開啟 PR 的分支再次推送時，會分別檢查推送的提交和 PR 的預合併結果。

CI 在 Ubuntu 上平行執行 Ruff 和 Python 3.12、3.13 的 pytest。Ruff 只檢查程式碼與格式，涵蓋 `src/`、`tests/`、`scripts/` 和 Codex Hook 腳本。測試會在暫存目錄建立模擬工作簿，並以 [預期 DDL](tests/fixtures/demo.sql) 核對完整輸出，無需業務文件或 Oracle 帳號。

在專案根目錄執行以下指令，可用本機 Python 版本重現檢查。若依賴宣告與 `uv.lock` 不一致，安裝步驟會失敗。

```sh
uv sync --locked --dev
uv run --no-sync ruff check --no-fix src tests scripts .codex/ruff_after_edit.py
uv run --no-sync ruff format --check src tests scripts .codex/ruff_after_edit.py
uv run --no-sync pytest -q
```

[類別圖](docs/class-diagram.png) · [Mermaid 原始碼](docs/class-diagram.mmd)

CLI 呼叫 SchemaService 逐份讀取與驗證工作簿。OracleSqlGenerator 逐表產生 DDL，SqlFileWriter 負責暫存、發布與失敗復原。擴充資料庫時可實作 SqlGenerator 介面，並同步處理目標資料庫的型別、函式和驗證規則。原始 Excel、產生的業務 SQL、虛擬環境與快取應留在本機。

### Claude PR 初審

同一儲存庫內、目標為 `main` 且符合權限條件的 PR，建立或從草稿轉為可審查時，GitHub Actions 會依主幹的 [REVIEW.md](REVIEW.md) 呼叫 Claude Code 初審。`github-actions[bot]` 會在 PR 貼出摘要，有具體問題時也會留下繁體中文行內留言。每張 PR 只發表一次初審，後續推送不會自動複審。

初審使用維護者的 Claude 訂閱額度。請先了解[送審範圍、憑證設定與失敗處理](docs/stage-8-claude-review.md)。測試與覆蓋率仍由 CI 獨立檢查。

### 測試覆蓋率

在 GitHub Actions 的 Summary 查看 Python 3.13 的 **Test coverage**。同一次 pytest 會收集 CLI 子程序的執行結果。PR 的必要檢查 `pytest (Python 3.13)` 會分別判定兩項行覆蓋率，任一項未達標就會阻擋合併。一般推送的 `pytest (Python 3.13) push` 只強制 Project 門檻。

| 指標 | 門檻 | 計算範圍 |
| --- | --- | --- |
| Project lines | 100% | `src/sql_generator/` 內的可執行 Python 行，包含未匯入的模組。 |
| Diff lines | 90% | 僅 PR 計算。比較目標分支提交與實際受測的預合併提交，計入新增或修改的可執行 Python 行。 |
| Branches | 僅報告 | 已走過的條件分支數及可走的分支總數，與行覆蓋率分開顯示。 |

[門檻設定](pyproject.toml)位於 `[tool.sql-generator.coverage-gate]`。Project 固定採用 [PR #3 合併後的 CI 基準](https://github.com/ariel055132/sql-generator/actions/runs/53160575822)（`cc624e7`，500/500 行），後續 PR 不重新計算底線。兩項判定都用原始行數比較，等於門檻即通過，只有顯示值會四捨五入。例如新增 10 行只覆蓋 9 行，Diff 達標，Project 仍會因漏測一行而失敗。

只改文件、測試、註解或 SQL 模板，或純改名、刪除且沒有可量測的變更行時，Diff 顯示 `N/A`，Project 照常判定。模板輸出仍由完整 DDL 比對驗證。缺少比較提交、門檻設定無效、報告資料不完整或測試失敗，CI 都會失敗。

在專案根目錄同步開發依賴後，選一條指令執行完整測試。比對 CI 時使用 Python 3.13。

```sh
# 只看報告，可加 --base origin/main 查看變更行
uv run --no-sync python scripts/coverage_report.py

# 模擬 push，強制 Project 門檻
uv run --no-sync python scripts/coverage_report.py --gate

# 模擬 PR，強制 Project 和 Diff 門檻
uv run --no-sync python scripts/coverage_report.py --gate --base origin/main
```

`--base` 接受本機已有的提交 SHA 或分支名稱，與已提交的 HEAD 比較。`src/sql_generator/` 須沒有未提交的修改，避免行號與 HEAD 不一致。重現特定 PR 時，在相同預合併提交上使用摘要中的 Diff base SHA。

未達門檻時，腳本先列出實測行數、門檻、各項結果和漏測位置，再以結束碼 1 離開。每次執行在 `.cache/coverage/` 下建立獨立目錄，產生的 `coverage.json` 和 `summary.md` 供本機查閱，不納入版本控制。

### 提交前自動檢查

每份新 clone 在專案根目錄執行一次以下指令。只使用 SQL 產生工具時可略過這一步。

```sh
uv sync --locked --no-python-downloads
uv run --no-sync pre-commit install
```

執行 `git commit` 時，[pre-commit](.pre-commit-config.yaml) 只檢查已暫存的 Python 檔案，先用 Ruff 修正可安全修復的問題，再格式化程式碼。提交時請確保 Git 能找到 `uv`。Hook 離線使用專案 `.venv` 裡的 Ruff，更新 `uv.lock` 後請重新執行上述同步指令。

若 Ruff 修改檔案或仍有錯誤，本次提交會中止。請用 `git diff` 檢視修改、修正剩餘問題，再用 `git add -p` 選擇要暫存的內容，確認 `git diff --cached` 後重新提交。Hook 不會自動暫存修改或執行 pytest。

可用 `uv run --no-sync pre-commit run --all-files` 主動檢查所有受版本控制的 Python 檔案。這個指令也會套用修正與格式化。

### Codex 編輯後自動排版

1. 在專案根目錄執行 `uv sync --locked --no-python-downloads`。Hook 需要 `git` 和 `python3`（3.9 以上）。
2. 從這個儲存庫啟動 Codex CLI。確認信任專案後，檢閱 [Hook 設定](.codex/hooks.json) 和 [執行腳本](.codex/ruff_after_edit.py)。
3. 輸入 `/hooks`，選取 `PostToolUse` 下的 `Checking edited Python files with Ruff`。確認指令後信任該 Hook，未信任時 Codex 會略過它。

Codex 透過 `apply_patch` 成功新增、修改或搬移 `.py`、`.pyi` 檔案後，Hook 會用專案的 Ruff 排版整份受影響檔案，再回報 lint 診斷。排版可能改動同檔其他行，後續編輯前請重新讀取檔案。編輯階段保留尚未使用的 import，安全修正交由 pre-commit 處理。

從其他專案開啟的對話、Shell 指令直接寫檔和一般 IDE 存檔都不會觸發此 Hook。它不會執行 pytest、暫存或提交變更。可請 Codex 透過 `apply_patch` 在測試檔寫入 `value=  1`，檢查是否自動變為 `value = 1`。
