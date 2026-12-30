# Generals.io AI 模組軍火庫（插槽設計總圖）

> 本目錄用於整理 `generals-ai-16` 多代迭代後驗證可用的 AI 演算法模組，作為未來「**養成／插槽組裝玩法**」與「**精準刀法平衡調整**」的統一參考圖鑑。
> 所有數據皆來自統一 `ladder_bp` 天梯或同種子 H2H 實測。

## 重要分級（核心度）

| 分級 | 意義 | 實測影響量級 |
| :--- | :--- | :--- |
| **★ 核心（主幹）** | 決定下限與經濟地基，拆掉直接崩盤 | `±100 ~ 150 CR` |
| **● 半核心（進階裝備）** | 穩住大圖厚度與迷霧找王效率 | `±20 ~ 50 CR` / 特定圖型 |
| **◆ 錦上添花（外掛／刀法）** | 微操防呆或對症下藥抓特定流派，也是平衡調整首選刀口 | `±1% ~ 12%` |

---

## 0. 底層共用基礎（Base Infrastructure / 所有流派必備骨架）

| 零件 | 重要度 | 來源代表 | 核心功能 |
| :--- | :---: | :--- | :--- |
| **地圖自適應分類器** | ★ | `xuanyuan_longzun_v5` / `anti_hakimi_ace` | 依格數與障礙率自動判定 `rush_open / standard / choke_fort / macro_rich / macro_wide` |
| **前後手奇偶校準器** | ★ | `anti_hakimi_ace` (`growth_parity / tick_parity`) | 自動偵測生兵回合奇偶與 50 步脈衝餘數，決定防將死與兵力估算準確度 |
| **統一競價／優先級仲裁器** | ★ | `anti_hakimi_ace` (`#4 Unified Bidding`) | 集中處理所有模組出價、防送頭懲罰（`Opposition Penalty`）與衝突仲裁 |
| **流派核心參數組（Presets）** | ★ | `8BG` / `monk` / `zergling_12d` / `proxy_cannon` | 決定 `launch_step`、開城上限、All-in 比例與駐軍門檻的靈魂參數卡 |

---

## 1. 開局系（Opening）

| 模組 | 重要度 | 來源代表 | 核心功能與實測 |
| :--- | :---: | :--- | :--- |
| **Turn-25 待機轉圈開局** | ★ | `hakimi_bot_v4` / `monk_bot_v7` | 等第 25 步兵滿一次拉出最長蛇形，零浪費步數 |
| **分幀 `Beam Search` 開局求解器** | ★ | `bp_bots/xuanyuan_longzun_v5.py` | `s=2..17` 以 int bitmask 精算前 50 步多臂最佳化；修好 finalize Bug 後 **`+146.9 CR`** |
| **側翼假動作開局（Flank-Fakeout）** | ● | `custom_bots/anti_hakimi_ace.py` | 避開對手中路直衝探針，專為反刺客設計 |
| **貼邊偷渡（Proxy Cannon）** | ◆ | `bp_bots/proxy_cannon.py` | 折躍光砲流，專走死角隱蔽聚兵引爆（`choke 66.7% / m_wide 60.0% / rush 36.7%`, `Tmax 2.1ms`） |

## 2. 聚兵與擴張系（Macro / Logistics）

| 模組 | 重要度 | 來源代表 | 核心功能與實測 |
| :--- | :---: | :--- | :--- |
| **長蛇捲動／基礎 BFS 聚兵** | ★ | 多數自研 Bot | `generals.io` 每回合只能動 1 格，最穩定的低延遲送兵血管 |
| **`PCST` 賞金史坦納樹 3 桶聚兵** | ★ | `bp_bots/xuanyuan_longzun_v4.py` / `v5.py` | `O(N)` 無 `heapq`，兼顧蛇尾零損捲動與近距主力優先（`~0.6–1.2ms`） |
| **12D 速狗洪流（All-in 脈衝引擎）** | ★ | `bp_bots/zergling_12d_v3.py` | 78% 洪流比例搶 `50/100` 步結算（從 `56%` 調到 `78%` 提升 **`+9.4%`**） |
| **防卡兵接力（`relay_steps` 上限）** | ● | `bp_bots/xuanyuan_longzun_v5.py` | 單核推進防無限集結發呆 |
| **`SPFA MCMF` 最小成本最大流擴張** | ● | `bp_bots/xuanyuan_longzun_v4.py` / `v5.py` | 專治大圖／富礦「多城卻輸地皮」，全局分配擴張目標 |
| **脈衝搶地引擎（Pulse Land Engine）** | ● | `custom_bots/anti_hakimi_ace.py` (`#13`) | 依 `area_rate` 動態補貼搶地；**消融拔除後打 `monk_v4 -10%`、`v5 -18.7%`** |
| **防雷達潛行磨城（Stealth City Chipping）** | ◆ | `custom_bots/anti_hakimi_ace.py` (`#7`) | 控管自身 5 步掉兵量卡在對手雷達以下偷啃中立城（對主幹影響小） |

## 3. 機率熱點與情報系（Intel / 「開圖」）

| 模組 | 重要度 | 來源代表 | 核心功能與實測 |
| :--- | :---: | :--- | :--- |
| **光錐嚴格消去＋貝氏機率熱點（Light-Cone）** | ● | `zergling_12d_v3` / `protoss_8bg_v2` / `xuanyuan` | 依視野與最小王距持續縮小敵王候選區 |
| **負向消去信念場（Negative Elimination）** | ● | `xuanyuan_longzun_v4` / `v5` | 久未接敵自動衰減近處機率 |
| **消失敵軍幽靈追蹤（Ghost Tracking）** | ● | `hakimi_bot_v4` / `xuanyuan_longzun_v4` | 追蹤剛鑽進迷霧的敵軍部隊防偷家 |
| **`scores[]` 開城雷達** | ◆ | `xuanyuan` / `anti_hakimi_ace` | 偵測單步兵力暴跌抓開城真空窗 |
| **「開圖」外掛（`scores[]` 排行榜指紋讀牌）** | ◆ | `custom_bots/xuanyuan_reader.py` | 93 行獨立繼承外掛，前 100 步合法識別速狗／農夫／開城（同種子 400g A/B：**`Gemini +12.5%`、`12d_v3 +5.0%`、`8bg_v2 +5.0%`**） |
| **毒丸偵察（Poison-Pill Scout）** | ◆ | `custom_bots/anti_hakimi_ace.py` (`#12` 前半) | 繞山繞球派小兵摸 `ring[enemy_gen]`，強迫對手王城鎖死駐軍 |

## 4. 搜尋樹與微操系（Search / Micro）

| 模組 | 重要度 | 來源代表 | 核心功能與實測 |
| :--- | :---: | :--- | :--- |
| **多分支樹狀集結（Formation Tree / Reverse Pickup）** | ★ | `hakimi_chimera_b` / `anti_hakimi_ace` (`#10/#11`) | 自動尋找多條合兵與反推撿路斬首 |
| **9 步 Bitmask Raid Beam** | ● | `anti_hakimi_ace` (`#12` 後半) | 中短程掃霧、偷城與斬首探路 |
| **4 步局部 Beam / Direct BFS Surge** | ◆ | `anti_hakimi_ace` (`#9/#13`) | 最短路徑直插搶城與 1 步合兵 |
| **輕量 1-ply / `Blunder-Veto` Minimax** | ◆ | `bp_bots/protoss_8bg_v2.py` | 嚴格防呆微操（對純單線 **`+1%~+2%`**；門檻太鬆反而掉 `-14.5%~-17.2%`） |
| **4-ply 局部 `Alpha-Beta Minimax`** | ◆ | `bp_bots/xuanyuan_longzun_v5.py` | 近距離 3 格內精算對撞、橫移繞側與止損 |

## 5. 防禦與反制系（Defense / Counter）

| 模組 | 重要度 | 來源代表 | 核心功能與實測 |
| :--- | :---: | :--- | :--- |
| **雙向防將死盾（`_secure_action`）** | ★ | `anti_hakimi_ace` (`#14`) | 精算 `s%2` 前後手 1~2 步偷家殺著，防低級暴斃 |
| **動態威脅場／風險感知駐軍** | ● | `xuanyuan_longzun_v5` / `anti_hakimi_ace` (`#2/#6`) | 依地圖與敵方機動兵力彈性調整守家留兵 |
| **反應式高速公路反拳（Highway Counter-Punch）** | ● | `anti_hakimi_ace` (`#2/#3/#6`) | 擋下 `>=12` 一波後沿 `ever_enemy` 公路發動 28 步反推（避免消極蹲家：`anti_hakimi_sniper` 蹲家白送地皮暴跌 **`-100.4 CR`**） |

---

## 未來「養成／組裝玩法」插槽建議
- **基礎素體（必備 3 槽）**：開局槽 ＋ 聚兵槽 ＋ 防將死／節奏槽
- **進階裝備（補短板 2 槽）**：擴張調度槽（MCMF / 脈衝搶地）＋ 光錐情報槽
- **稀有外掛（刀法 2 槽）**：微操槽（Minimax / Raid Beam）＋ **「開圖」／對策槽**（`xuanyuan_reader` / 毒丸偵察 / 潛行磨城）

> **現有可直接當獨立外掛示範的檔案**：`custom_bots/xuanyuan_reader.py`（93 行繼承 `xuanyuan_longzun_v5.py`，不改本體即可插拔）。
