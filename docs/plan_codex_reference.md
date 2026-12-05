# 計畫：參考流亡者典籍（0.17.0）

核准後存為 `docs/plan_codex_reference.md`。沒有你的指示不 commit、不推送。
版本：這項排 0.17.0，原本的 PoB 複核順延為 0.18.0（ROADMAP 一起改）。

## 背景

惡魔貓的 [流亡者典籍](https://devilcatpoe.com/) 收錄作者實戰的流派、章節跑法、做裝與機制文章，網站寫明它不重複資料庫數值，只寫資料庫查不到的內容，剛好補上 POBG 資料沒有的部分。

你的決定（2026-12-05）：

1. 使用者問到資料沒有的問題（章節跑法、王的打法、做裝步驟等）時，AI **不硬答**，請他去看典籍的對應文章。
2. 生成流派後，和典籍的同類文章**比對差異**，比對主技能與輔助寶石、昇華與天賦方向、裝備與詞綴重點、拓荒順序。
3. **只存索引，AI 當下讀**：POBG 只存文章清單，不存內文；需要比對時由 AI 客戶端自己讀網頁。

已確認：robots.txt 允許所有抓取（`Allow: /`），有 sitemap（中文與英文共 147 個網址）。網站沒有寫內容授權條款，所以不存內文。

## 索引存什麼：`data/codex/articles.jsonl`

每篇文章一筆，欄位都來自頁面上的標記（`art-class`、`route-chip`、`ver-tag`、`art-en`、`art-aliases`、`tag`，以及 JSON-LD 的 headline、description、dateModified、author）：

| 欄位 | 例子（閃電箭轉冰霜射擊） |
|---|---|
| `url`、`en_url` | `/builds/lightning-arrow-ice-shot-leveling`、`/en/builds/…` |
| `section` | builds、starter、crafting、mechanics、leagues |
| `title`、`title_en` | 閃電箭轉冰霜射擊 最速章節／Lightning Arrow to Ice Shot Leveling |
| `summary` | 一句話（網站自己的 description，不是內文） |
| `classes` | 傭兵／遊俠／女獵手／武僧（敏捷系通用） |
| `game_version`、`route` | 0.5；「0.5拓荒套路・1.0 不保證適用」 |
| `aliases`、`tags` | 閃電箭矢、冰霜射擊、Ice Shot、Lightning Arrow…；#弓 #開荒 |
| `author`、`date_modified`、`in_review` | 惡魔貓、2026-11-21、審稿中 |

不收：作者頁、職業分類頁、貓咪頁、各區首頁、英文頁內容（只記英文網址）。不存段落、表格、圖片或 PoB 碼。

## 實作

1. **抓取：`src/scrapers/collect_codex.py`（新）**
   - 讀 sitemap，取中文文章網址；每篇抓一次頁面，只解析上表的標記，用 `common.fetch_html`（POBG 的 User-Agent、每次請求間隔 0.8 秒）。約 45 次請求。
   - 頁面解析不出標題或網址時，整批不寫入（和其他 scraper 一樣）。
   - 網址與選擇器寫進 `src/catalog/poe2db_sources.json` 的新項目 `codex`（改名不需要，但項目註明「不是 poe2db」）。
2. **更新與狀態：`src/tools/maintenance.py`**
   - `update_data` 新 scope `codex`，`data_status` 列出篇數、抓取日期。
   - 資料夾內附 `SOURCE.md`：來源、作者、只存索引的說明。
3. **查詢工具：`codex_guides`（`src/tools/codex.py` 新，`mcp_server.py` 註冊）**
   - 參數：`topic`（關鍵字，如「章節」「褻瀆」「探險」）、`class_name`、`main_skill`、`section`、`limit`。
   - `main_skill` 先用 `lookup_entity` 轉成中英文名稱，再比對 `aliases`、標題、英文標題；`class_name` 比對 `classes`（中英文職業名對照表放在模組常數）。
   - 回傳文章清單（依符合程度排序）、每篇的 `game_version` 與 `route`（是否標「不保證適用」），以及 `source_markdown`：「流亡者典籍（惡魔貓 等作者）：標題 — 網址」。
   - 沒有索引時，回報「沒有典籍索引，可用 update_data scope codex 建立」，並附網站首頁連結。
4. **流程與 skill：`build_workflow.py`、`skills/poe2-advisor/SKILL.md`、伺服器 `INSTRUCTIONS`**
   - **資料沒有的問題**：`not_in_data` 出現的項目、章節跑法、王的打法、做裝步驟、聯盟機制玩法、過濾器 → 不猜，呼叫 `codex_guides(topic=…)`，推薦對應文章並附連結；找不到對應文章就推薦網站首頁。
   - **流派比對**（第 6 步，和天梯比對並列）：流派生成並驗證完後，呼叫 `codex_guides(class_name, main_skill, section="builds")`。
     - 有對應文章：AI 用自己的讀網頁工具讀那篇文章，寫一段「和流亡者典籍的差異」，比四項：主技能與輔助寶石、昇華與天賦方向、裝備與詞綴重點、拓荒順序（換技能的等級）。只寫差異和相同處，不轉貼文章內容；標明文章的遊戲版本，版本不同時說明可能不適用。
     - 客戶端不能讀網頁：只附連結，請使用者自己對照。
     - 沒有對應文章：說沒有，不硬比。
   - 典籍的內容是作者的經驗，**不能**當成 `verify_build` 的事實來源；流派仍然只從資料生成，比對只用來說明差異。
   - 回答最後的來源清單加上 `codex_guides` 的 `source_markdown`。
5. **文件**：`docs/tools*.md`（新工具）、`docs/data*.md`（來源、範圍、只存索引）、README 已加的「推薦閱讀」段落改寫成「POBG 會推薦並比對」、CHANGELOG、ROADMAP。

## 錯誤處理

- 網站改版、解析不出必要欄位：不寫入，回報哪一頁失敗（和其他 scraper 相同）。
- 單篇頁面 404：略過該篇並列在結果裡，其餘照寫。
- 查詢不到：回傳空清單和網站首頁，不猜。
- 文章版本和目前遊戲版本不同：工具回傳原文的 `route`，回答照實說明。

## 測試（合成資料）

- 解析：合成文章 HTML（含別名、職業、版本、審稿中、無英文版、缺欄位）→ 正確的索引列；缺標題 → 整批不寫。
- sitemap：只收文章網址，排除作者、職業分類、首頁、英文頁。
- 查詢：中文或英文技能名都能找到同一篇；職業過濾；topic 關鍵字；沒有索引；沒有結果。
- 工具：透過 MCP 伺服器呼叫、`update_data scope codex`（假的抓取器）、`data_status` 列出。
- 流程文字：`build_workflow` 有比對步驟與「不硬答」的規則。
- 實測：真實抓一次索引，查「閃電箭矢」「Lightning Arrow」「章節」「褻瀆」，結果正確；在 Claude Code 問一題章節跑法、生成一個遊俠流派，確認會推薦文章並寫出差異段落。
- 交付：測試報告、獨立 reviewer 複查、CHANGELOG。

## 驗收

1. 問章節跑法、王的打法、做裝步驟：回答不自己編，給出典籍的對應文章連結。
2. 生成的流派有「和流亡者典籍的差異」段落（有對應文章時），四項都比到，並標明文章版本。
3. `data/` 裡沒有典籍的內文，只有索引。
4. 沒有索引或網站連不上時，原本的流程照常運作。

## 不在範圍內

- 抓取或保存文章內文、PoB 碼、圖片。
- 用典籍內容修改流派或當作驗證依據。
- PoB 複核（順延到 0.18.0）。

## 實作補記（2026-12-05）

- 網址與選擇器放在 `src/scrapers/collect_codex.py` 的常數區，沒有放進 `poe2db_sources.json`：那個檔案是 poe2db 的目錄，探測程式會逐一檢查它的來源。
- 職業比對：典籍內文寫的職業名（女獵手、武僧、女術士）和 POBG 資料的（女獵人、僧侶、女術者）不同。改用網站自己的職業分類頁（`builds/class-*`，標出英文職業名與該職業的文章）對應英文職業，不靠名稱猜測；昇華名（獄火師、泰坦）寫在文章職業欄時排序加分。
- 標題取頁面 `h1`（JSON-LD 的 headline 會重複版本與職業）；區塊排序照網站選單（拓荒在流派之前），所以「章節跑法」第一篇是章節流程全攻略。
- 最低門檻（38 篇時設 20 篇文章、5 篇流派、6 個職業頁）集中成 `MINIMUMS` 常數，測試用較小的值。
- 真實抓取：38 篇文章、12 個職業頁、0 頁略過，約 55 個請求。
