# 計畫：選用的 PoB 二次驗證（0.18.0）

核准後存為 `docs/plan_pob_check.md`。沒有你的指示不 commit、不推送。

## 背景

0.16.0 用標籤比對判斷天賦是否適用主技能。第二層用 Path of Building 本身確認：逐一拿掉流派的每個天賦，看主技能傷害、防禦、屬性有沒有變化；完全沒變化的天賦就換掉。

你的決定：
- 2026-12-05 先前：用使用者自己的 PoB；只用來修正流派，回答說明「已用 PoB 驗證」，不列數字。
- 2026-12-05 本次：
  - **選用**：使用者自己決定要不要用 PoB 二次驗證，預設不啟用；
  - wrapper 依使用者的 PoB 版本下載；
  - 設定存在使用者設定資料夾；
  - 只檢查天賦。

## 實驗結果（2026-12-05，暫存區，沒有動到你的 PoB 資料夾）

| 項目 | 結果 |
|---|---|
| Lua 執行環境 | PoB 需要 LuaJIT：Lua 5.1 不支援 `goto`，Lua 5.2 不接受 PoB 的字串替換寫法。lupa 2.8 只有 Windows、Linux 版附 LuaJIT，macOS 版沒有，所以 **macOS 不支援** |
| 你的 PoB | `G:\POB\poe2\PoeCharm2-20260728` 裡的 PoB 是 0.23.1（最新正式版），Lua 檔和官方版完全相同；根目錄那份是 0.11.2，太舊跑不動 |
| HeadlessWrapper.lua | 安裝版不附，官方 repo 有（v0.23.1 的版本 226 行，MIT 授權） |
| 執行 | 補上 wrapper、用 LuaJIT 跑 v0.23.1：啟動約 2 秒，7 個天賦檢查 0.03 秒；結果和 0.16.0 的標籤比對一致（Careful Aim 9.28%、Kite Runner 7.00%、Electrifying Nature 3.94%，Smash、Potent Incantation、Raw Power 0%） |
| 寫入 | 跑完後 PoB 資料夾內沒有任何新增或修改的檔案 |
| stdout | PoB 會印訊息到 stdout，所以必須在子程序裡跑（MCP 的 stdout 只能放協定內容） |

## 使用者流程（選用）

1. 預設**不啟用**。生成流派時，AI 會在第一次問使用者：「要不要用你的 Path of Building 做二次驗證？」並說明它的作用、需要 PoB 0.23 以上、只支援 Windows 和 Linux。
2. 回答「要」：AI 請使用者提供 PoB 資料夾（或 PoeCharm2 資料夾），記住後之後都自動驗證。
3. 回答「不要」：記住，之後不再問，流派只做標籤比對。
4. 隨時可以改：說「開啟／關閉 PoB 驗證」或換資料夾，AI 呼叫設定工具修改。
5. macOS：不問，照實說明不支援。

## 實作

1. **設定：`src/tools/pob_check.py`（新）**
   - 檔案位置：Windows `%APPDATA%\pobg\settings.json`，Linux `$XDG_CONFIG_HOME/pobg/settings.json`（或 `~/.config/pobg/`）。macOS 不寫。
   - 內容：`{"pob_check": "on" | "off", "pob_folder": "..."}`。沒有檔案代表還沒問過。
   - 資料夾辨識沿用 `pob_update.find_install`（PoB 或 PoeCharm2 資料夾、讀 `manifest.xml` 版本）。
   - 版本低於已測試的最低版本（0.23.1）時，回報並建議用 `/pobg:update-pob` 更新，這次不驗證。
2. **Wrapper 下載**：依使用者 PoB 的版本 tag，從 PoB 官方 repo 下載 `src/HeadlessWrapper.lua`（1 個請求，POBG 的 User-Agent），快取在使用者設定資料夾的 `pob/HeadlessWrapper-<版本>.lua`，連同 PoB 的 MIT 授權說明。下載失敗：回報，這次不驗證。**不寫入使用者的 PoB 資料夾**。
3. **Headless 執行：`src/tools/pob_headless.py`（新，以子程序執行）**
   - `sys.executable -m src.tools.pob_headless`：輸入（PoB 資料夾、wrapper 路徑、build XML、要檢查的節點）從 stdin 傳入，結果寫進暫存 JSON 檔；PoB 的輸出留在子程序，不會到 MCP 的 stdout。逾時 120 秒。
   - 子程序：`lupa.luajit21`、切換到 PoB 資料夾、補上 `lua-utf8`／`lzip` 替代模組（實驗用的那組）、`dofile(wrapper)`、`loadBuildFromXML`。
   - 每個天賦用 `GetMiscCalculator` 的 `removeNodes` 拿掉，比較主技能傷害（TotalDPS、CombinedDPS 等）、生命、能量護盾、魔力、護甲、閃避、抗性、屬性、精魂、移動速度。任一項有變化就算「有效果」。
   - 數字只在內部比較，輸出只有：每個節點有沒有效果、影響哪一類（傷害／防禦／屬性）、PoB 認定的主技能名稱、PoB 版本。
4. **MCP 工具（`mcp_server.py`）**
   - `pob_check_settings(action, folder)`：`status`（是否啟用、資料夾、版本、平台是否支援）、`enable`（帶資料夾）、`disable`。
   - `pob_check(...)`：參數和 `export_pob` 相同，沿用 `export_pob` 的組裝與 `pob_export.build_xml`，只檢查使用者指定的目標天賦（路線上的過路節點不檢查，因為拿掉會斷路）。未啟用時直接回報「未啟用」，不做任何事。
5. **流程（`build_workflow.py`、`poe2-advisor` skill、伺服器說明）**
   - `export_pob` 之後：呼叫 `pob_check_settings status`；
     - 還沒問過：問使用者一次；
     - 已啟用：呼叫 `pob_check`，把 `no_effect` 裡的天賦換掉，重新呼叫 `verify_build`、`path_to`、`export_pob`，最多一輪；
     - 已關閉：跳過。
   - 回答寫一句「已用你的 Path of Building（版本 X）驗證天賦」，或說明為什麼沒驗證（未啟用、macOS、版本太舊、執行失敗）。不列 PoB 的數字。
6. **相依套件**：`lupa` 加進 `pyproject.toml`（Windows、Linux、macOS 都裝得起來；macOS 上沒有 LuaJIT 時，工具回報不支援）。
7. **文件**：README（選用功能、平台、需要 PoB 0.23 以上）、`docs/tools*.md`、`docs/data*.md`（下載 wrapper 的網址與次數）、CHANGELOG、ROADMAP、第三方授權說明（PoB 的 MIT）。

## 錯誤處理

- 未啟用或平台不支援：不執行、不下載，回報原因。
- 資料夾不存在或不是 PoB：回報，請使用者重新設定。
- 版本太舊：回報，建議 `/pobg:update-pob`。
- wrapper 下載失敗、PoB 載入失敗、逾時、子程序崩潰：回報錯誤摘要，這次不驗證；流派照標籤比對的結果給出。
- PoB 找不到某些天賦（樹的版本不同）：列出，不判斷那些節點。
- 設定檔損壞：當作沒設定，重新問。

## 測試（合成資料，不需要真的 PoB）

- 設定：讀寫、各平台的位置、損壞的檔案、macOS 不支援。
- 資料夾辨識與版本門檻（假的 `manifest.xml`）。
- wrapper 下載：假的下載函式、快取、失敗。
- 子程序：一個假的 PoB 資料夾，裡面放假的 wrapper（Lua，定義 `loadBuildFromXML` 和會依拿掉的節點回傳不同數字的 calculator），驗證「有效果／沒效果」的判斷、逾時、崩潰、PoB 的 stdout 不會外洩。沒有 LuaJIT 的平台（macOS CI）跳過這組，改測「不支援」。
- 工具：未啟用時不執行、透過 MCP 伺服器呼叫、流程文字。
- 實測：用你的 PoeCharm2 PoB（0.23.1）跑閃電箭的例子，結果和實驗一致；在 Windows（CI）上確認 LuaJIT 版可用。
- 交付：測試報告、獨立 reviewer 複查、CHANGELOG。

## 驗收

1. 預設不啟用；第一次生成流派時問一次，回答會被記住，之後可隨時開關。
2. 啟用後，對 PoB 沒有任何效果的目標天賦會被換掉，回答說明「已用 PoB 驗證」，不列數字。
3. 使用者的 PoB 資料夾不會被寫入；MCP 的 stdout 不會混入 PoB 的輸出。
4. 沒有 PoB、未啟用、macOS 或任何失敗時，原本的流程照常完成。

## 不在範圍內

- 裝備詞綴的驗證、傷害數字、自動搜尋硬碟找 PoB、macOS。

## 補充（2026-12-05，實作與複查後）

- 實測發現：流派沒有武器時 PoB 算不出傷害，傷害類天賦會被誤判為「沒效果」。新增 `no_damage`（不判斷、不換掉），流程要求帶武器。
- 獨立複查（Needs Revision → 已修正）：
  - 改成比較 PoB 回傳的**所有**數字（含召喚物），完全沒變化才算 `no_effect`；換掉前先讀天賦說明（PoB 不計算功能性效果）。
  - 「有沒有傷害」只看傷害總值，不看速度、命中率。
  - 已測試版本（0.23.1）的 wrapper 比對 SHA-256、限制大小；未測試版本照用但標示。
  - 在 PoB 裡拒絕寫檔、刪除、改名、執行程式（強制「不寫入使用者 PoB 資料夾」）。
  - Windows 子程序不開主控台視窗；設定檔損壞時重新問；資料夾存成絕對路徑。
- `pob_check` 也接受 `config`，和 `export_pob` 一致。
