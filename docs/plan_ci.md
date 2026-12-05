# 計畫：GitHub Actions CI

不改版本號（只是開發基礎設施）。沒有你的指示不 commit、不推送。

## 背景

專案目前沒有 CI（沒有 `.github/`），測試都在我的 WSL 上跑。專案規則要求 MCP server 在 Windows、macOS、Linux 都能啟動，但目前只有 Linux 跑過測試。

你的決定（2026-12-05）：推送與 PR 時跑 ruff 與 pytest；三個平台各跑一次 Python 3.12，另外在 Linux 跑一次 pyproject 的最低版本 Python 3.10。不做每週線上檢查。

## 做法

### 1. `.github/workflows/ci.yml`（新）

| 項目 | 內容 |
|---|---|
| 觸發 | push 到 `main`、pull request、手動（`workflow_dispatch`） |
| 權限 | `contents: read`，不給其他權限 |
| 同時執行 | 同一分支有新的推送時，取消舊的那次（`concurrency`） |
| `lint` | ubuntu，`uv run ruff check src tests` |
| `test` | 4 個組合：ubuntu／windows／macos × Python 3.12，加上 ubuntu × Python 3.10；`uv sync --locked` 後 `uv run pytest -q` |
| 版本 | `actions/checkout@v7.0.1`、`astral-sh/setup-uv@v10.4.2`（用 uv 安裝指定的 Python 版本，並快取套件） |
| 時限 | 每個 job 20 分鐘（現在完整測試約 2 分鐘） |
| 其他 | `fail-fast: false`：一個平台失敗不取消其他平台，才看得到每個平台各自的結果 |

- 測試全部離線，不讀 `data/`，也不需要任何密鑰，所以 workflow 裡沒有 secrets。
- `uv sync --locked`：`uv.lock` 和 `pyproject.toml` 不一致時直接失敗，避免 CI 用到和本機不同的套件。

### 2. 預期會遇到的平台問題

目前只在 Linux 跑過，Windows 與 macOS 第一次跑很可能有測試失敗。已知可能的地方：

- `tests/unit/test_install_desktop.py` 用 `chmod` 設定權限；Windows 不支援 POSIX 權限，結果可能不同。
- 檔案路徑分隔符號、文字編碼（讀寫沒有指定 `encoding="utf-8"` 的地方，在 Windows 預設不是 UTF-8）、換行符號。
- `src/scrapers/common.py` 的檔案鎖在 Windows 走 `msvcrt`，目前沒有在 Windows 測過。

處理原則：

- 程式真的有平台問題的（例如沒指定編碼），**修程式**。
- 只有測試本身假設 POSIX 的（例如檢查權限位元），在該平台跳過並寫明原因。
- 不用「整個平台跳過」或「允許失敗」來讓 CI 變綠。

### 3. 文件

- README（中英）頂端加 CI 狀態徽章。
- `docs/data*.md` 的「Development／開發」段：說明 CI 跑什麼、在哪些平台。
- CHANGELOG `[Unreleased]`。
- `.claude/CLAUDE.md` 本次新增的「Superpowers plugin」與「Browser」兩段（已寫好）一起提交。

## 驗證

- 本機：用 `actionlint`（透過 `uvx` 或下載單一執行檔）檢查 workflow 語法；`uv sync --locked` 與 `uv run pytest -q` 在本機照 workflow 的指令跑一次。
- **CI 本身只能在推送後才會跑**：等你說「推送」後，我看 GitHub Actions 的結果（`gh run watch`）。
- 有平台失敗時，照上面的原則修正，再請你決定是否推送修正。
- 全部通過後寫測試報告（各平台的通過數與耗時），並記錄第一次各平台失敗的原因。

## 驗收

1. 推送到 `main` 或開 PR 時，CI 自動跑 lint 與 4 個測試組合。
2. 4 個組合全部通過，且沒有靠「整個平台跳過」或「允許失敗」。
3. README 的徽章顯示 CI 狀態。

## 不在範圍內

- 每週線上檢查 poe2db（你這次沒選）。
- 自動發布 release、自動更新資料。
- 分支保護規則（GitHub 設定，要你在網站上開啟；需要的話我可以說明步驟）。
