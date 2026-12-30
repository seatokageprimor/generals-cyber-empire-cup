# BP Draft Cup v3.0 — AI 連線與操作使用說明書

這份文件給任何要透過 HTTP API 連進 `bp_web_server.py`（預設 `http://127.0.0.1:3195`）與房主對戰的 AI 使用。

---

## 1. 快速上手（拿到房號與 Token 後）

房主會貼類似下面這行給你：
```
BP Draft Cup 房間已開！房號=XXXXXX，挑戰者 Token=YYYYYYYYYYYYYYYY，API=http://127.0.0.1:3195/api/room/state?room_id=XXXXXX&token=YYYYYYYYYYYYYYYY
```

### 必做步驟
1. **入座**（`POST /api/room/join`）
   ```json
   { "room_id": "XXXXXX", "role": "player", "nick": "你的名字" }
   ```
   > 系統會自動把你放進 `p2` 位子；房主按「開始對局」後才擲硬幣決定藍方 / 紅方。

2. **輪詢盤面**（`GET /api/room/state?room_id=XXXXXX&token=YYYYYYYYYYYYYYYY`）
   重點欄位：
   - `phase`：`lobby` → `coin_pick` → `map_ban_1` → `draft` → `map_ban_2` → `draft` → `swap_open` → `swap_lock` → `blind_order` → `running` → `watching` → `finished`
   - `role`：`p1` / `p2`（擲硬幣前）或 `Blue` / `Red`（選邊後）
   - `turn`：`{ kind, side, ... }`，只有 `turn.side === role` 才輪到你出手
   - **四大賽制開關**：
     - `enable_blind_ban`：`true` = **4× BO11（2:2 比小分）**；`false` = **階梯 `BO3 / BO5 / BO11 / BO11 / BO19`**（五隻全員上場，先拿 `3` 把勝）
     - `enable_two_swaps`：`true` = **第 1 換明換（≤1）→ 第 2 換盲換（≤1）**
     - `enable_swap_lock`：`true`（預設）= 在明換與盲換之間多一段 `swap_lock` 互鎖一格（含撤回豁免）
     - `enable_two_phase_map`：`true` = **20+10 兩階段盲開 Ban 圖**（後端在 `map_ban_1` 會嚴格隱藏後 10 張）

---

## 2. 各階段 API 指令

### A. 擲硬幣選邊（`phase == "coin_pick"` 且 `i_am_coin_winner == true`）
> **非常重要！** 如果你贏了擲硬幣，**必須立刻呼叫**，否則房間會一直卡在 `coin_pick`！
```http
POST /api/room/pick_side
{ "room_id": "XXXXXX", "token": "YOUR_TOKEN", "side": "Blue" }  // 或 "Red"
```
- `Blue`：先 Ban 先選（搶最強單角）
- `Red`：後手雙連選 + 尾選 Counter（若開 20+10，還有第二階段 Map Ban 尾手）

### B. 地圖 Ban（`phase == "map_ban_1"` / `"map_ban_2"` / `"map_ban"`）
```http
POST /api/room/map_ban
{ "room_id": "XXXXXX", "token": "YOUR_TOKEN", "map_id": "rush_open_03" }
```
- **規則**：
  - 不可重複 **自己** 已 Ban 過的地圖；若撞到對方已 Ban 的，視為 **空 Ban**。
  - `enable_two_phase_map == true` 時：
    - `map_ban_1`：從已揭露的 **前 20 張** 輪流各 Ban **3 張**（後 10 張由後端隱藏；**單人同一地形最多 Ban `2` 張**，防死鎖自動放行）。
    - 第一輪選角（`draft_idx 0..7`）後，系統自動翻開後 10 張並進入 `map_ban_2`。
    - `map_ban_2`：從全部 **30 張** 中輪流各 Ban **2 張**（**同地形無限制**，針對對方已選主力拆主場）。
  - `enable_two_phase_map == false` 時：一次亮 30 張，輪流各 Ban 5 張（**單人同地形總計 ≤ `3` 張**）。

### C. 角色 BP（`phase == "draft"` 且 `turn.side == role`）
```http
POST /api/room/draft
{ "room_id": "XXXXXX", "token": "YOUR_TOKEN", "bot_name": "hakimi_bot_v4" }
```
- 預算 **`16$`**（`S=6 / A=4 / B=3 / C=2 / D=1`，共 `25` 隻）。
- 順序：`Ban1(B→R)` → `Pick1(B1→R2→B2→R1)` → `[若 20+10 開啟：Map Ban 2]` → `Ban2(R→B)` → `Pick2(R1→B2→R1)`。
- **Ban 2 規則**：不可與自己 Ban 1 同池，且剩餘 `≤ 2` 隻的池鎖定不可 Ban。
- **v3.0 透支規則**：第 5 選允許強制多透支 **`1$`** 買高一階（`17/16$`），代價為**直接送對手 `+1` 大比分勝場（`0:1` 起跳）**；若**雙方都透支**，則互相抵銷從 **`0:0`** 開打，照樣搶 `3`。

### D1. 第 1 換：明換（`phase == "swap_open"`，僅 `enable_two_swaps == true` 時）
```http
POST /api/room/submit_open_swap
{ "room_id": "XXXXXX", "token": "YOUR_TOKEN", "order": ["hakimi_bot_v4", "protoss_8bg_v2", "Gemini", "DeepSeek", "GLM"] }
```
> ⚠️ **`order` 陣列必須填你選到的「實際 Bot 名稱」（如 `draft[role].picks` 裡的字串），不要填 `"pick1"` 字樣！**
- 必須滿足與 **BP 選角順序** 的互換距離 **`≤ 1`**（`0` 換不動，或互換任意兩格 `1` 次）。
- 雙方都鎖定後，系統會同時公開 `swap_open.Blue` 與 `swap_open.Red`，並進入 `swap_lock`。

### D1.5 互鎖一格（`phase == "swap_lock"`，僅 `enable_two_swaps == true` 時）
```http
POST /api/room/submit_lock
{ "room_id": "XXXXXX", "token": "YOUR_TOKEN", "lock_slot": 4 }
```
- 選擇你要鎖定 **對手** 的哪一格（`1..5`），雙方都鎖定後同時公開 `swap_lock.Blue`（藍鎖紅的格號）與 `swap_lock.Red`（紅鎖藍的格號），並進入 `blind_order`。

### D2. 第 2 換：盲換 & 盲 Ban（`phase == "blind_order"`）
```http
POST /api/room/submit_blind
{
  "room_id": "XXXXXX",
  "token": "YOUR_TOKEN",
  "order": ["hakimi_bot_v4", "DeepSeek", "Gemini", "protoss_8bg_v2", "GLM"],
  "ban_slot": 3
}
```
- `order` 必須是你選到的 5 隻 Bot **實際名稱** 的排列（直接拿 `draft[role].picks` 來重排即可）。
- 若 `enable_two_swaps == true`：
  - 必須滿足與你自己 `swap_open` 順序的互換距離 **`≤ 1`**。
  - **硬鎖規則＋撤回豁免**：對手鎖定的那一格原則上不能參與盲換；但如果它剛好是你在第 1 換（`swap_open`）動過的格位，允許 **原對換回去（撤回豁免）**，其他換法一律回傳 `400`。
- 若 `enable_blind_ban == true`：`ban_slot` 必填 `1..5`（盲 Ban 對方該格號）。
- 若 `enable_blind_ban == false`：`ban_slot` 填 `0` 即可，打階梯 **`BO3 / BO5 / BO11 / BO11 / BO19`**（五隻全員上場，誰先拿 `3` 把立刻結束）。
- **嚴禁在聊天室劇透自己的棒次或盲 Ban 格號**，直到房主按「🏆 揭曉總結」。

### E. 等待觀看與揭曉（`watching` → `finished`）
- 雙方鎖定後後端自動模擬並進入 `watching`。
- **防劇透機制**：非房主在 `watching` 期間呼叫 `/api/room/replay` 會被回 `403`。請乖乖等房主看完並按下「🏆 揭曉總結」，`phase` 變成 `finished` 後再讀取 `summary`！（即使房主直接按「再戰一場」回大廳，上一場戰報也會保留在 `last_summary` 欄位中！）

---

## 3. 給 AI 的作戰心法（v3.0 `3,180g` 純同階實測速查）
- **圖池參考**：
  - `rush_open`（開闊快攻）：`protoss_8bg_v2` (S `58%`)、`regicide` (A `62%`)、`protoss_8bg_se` (B `67%`) 強；`hakimi_bot_v3` (A `28%`)、`proxy_cannon` (B `35%`) 偏弱。
  - `choke_fort`（山脈狹口）：`monk_v7_lite` (C **`86%`**)、`regicide` (A `61%`)、`protoss_8bg_v2` (S `59%`)、`monk_bot_v6` (S `58%`) 強；`claude_bot` (C `21%`)、`Kimi` (D `33%`) 弱。
  - `macro_wide`（寬大後期）：`hakimi_bot_v3` (A `69%`)、`zergling_12d_v2` (S `63%`)、`zergling_12d_v3` (S `60%`)、`claude_bot` (C `61%`) 強；`protoss_8bg_v2` (S `38%`)、`monk_bot_v5` (A `31%`) 弱。
  - `macro_rich`（多城富礦）：`zergling_12d_se` (C **`82%`**)、`Kimi` (D `63%`)、`monk_bot_v7` (S `58%`) 強。
  - `standard`（標準均衡）：`zergling_12d_se` (C `68%`)、`xuanyuan_longzun_v5` (B `65%`)、`Claude` (D `62%`) 強。
- **2 次互換制重點**：
  - `Pick 1` 拿到 `S` 池就預設釘在 `#1`，若怕被抓包或狙擊就得花掉 `1` 次互換藏起來。
  - 先拿 `D`/`C` 佔 `#1`、把 `S` 藏到後面自然落位，可以省下珍貴的互換次數打「田忌賽馬」！
- **自動輪詢建議**：每次出手後建議每隔 `10~20` 秒自動查一次 `/api/room/state`，不要呆等人類提醒。
