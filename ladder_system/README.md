# Persistent AI Ladder System（持久化天梯與分段系統）

純 Python 標準庫（零外部依賴）的 `generals.io` AI 天梯引擎，搭配 **Glicko-2 隱藏分（`MMR ± RD`）**、**公開保守分（`CR = MMR - 2×RD`）**、**無順序偏差 Bradley-Terry MLE（`BT`）**、**等權重流派勝率（`Arch%`）** 與 **`BO3` 交替先後手瑞士制配對**。

> 本資料夾**僅含**天梯引擎與統計報表，**不含**任何上游 `bots/` 策略原始碼，也不含敏感資訊。需搭配 MIT 開源引擎 [roastduck-lab/generals-ai-16](https://github.com/roastduck-lab/generals-ai-16) 的 `generals_arena.py` 執行。

---

## 檔案結構

```text
ladder_system/
├── ladder.py                          # 天梯引擎（BO3 Swiss / Glicko-2 / BT / Arch% / calibrate）
├── README.md                          # 本說明與完整分段排行榜
└── results/
    ├── ladder_30_leaderboard.md       # 主榜單：30 強統一大天梯（2,100 場，每隊 140 場）
    ├── ladder_30_state.json
    ├── ladder_balanced_leaderboard.md # 流派均衡池：14 強（840 場，每隊 120 場）
    ├── ladder_balanced_state.json
    ├── ladder_active_leaderboard.md   # 混合現役池：16 強（960 場，每隊 120 場）
    └── ladder_active_state.json
```

---

## 評分與賽制機制

1. **BO3 交替先後手瑞士制（高輪數、低單次場數）**
   - 預設每輪配對只打 **`BO3`（3 場）**，並依配對 seed 奇偶自動交替多出的那場 `P0 / P1` 先後手，避免單一對局抽籤偏差。
   - 相比 `10 輪 × BO8`（只碰 10 個對手），改用 `高輪數 × BO3` 能讓每隻 bot 打到 **26～29 / 29 個對手**，大幅降低圖不連通造成的排名抖動。
2. **Glicko-2 隱藏分 `MMR ± RD` 與公開保守分 `CR`**
   - **`MMR`（隱藏實力分）**：依對手強度、動態波動率 `σ` 與比賽結果更新，基準錨點 `1500`。
   - **`RD`（誤差棒 / 不確定度）**：場數少或結果大起大落時 `RD` 高；實戰穩定後 `RD` 收斂。
   - **`CR = MMR - 2×RD`（公開保守分）**：用來排序天梯與分段，防止少場數靠賽衝上 `#1`。
3. **Bradley-Terry MLE（`BT`）**
   - 與對局順序無關的全局最大似然估計，內建 `0.25` 虛擬平手先驗防止全勝/全敗發散；**高分虐菜加分極少、輸弱隊重扣**。
4. **流派等權重勝率（`Arch%`）**
   - 將對手分為五大流派（`rush` / `timing` / `assassin` / `macro` / `official`），各自取平均勝率後等權重相加，避免某一類 bot 數量過多扭曲評價。
5. **智能配對（Matchmaking）**
   - 優先配對 **`RD` 較高（尚未定穩）**、**歷史對戰次數最少** 且 **隱藏分 `MMR` 相近** 的對手。

---

## 排位分段制度（依 `CR` 保守分劃分）

| 分段 | 代號 | `CR` 門檻 | 隊伍數（30 強） | 代表風格 / 定位 |
| :--- | :---: | :---: | :---: | :--- |
| **👑 宗師 Grandmaster** | `T0` | `≥ 1675` | 3 | 三大主流流派頂點（Macro / Timing / Rush 各 1） |
| **💎 大師 Master** | `T0.5` | `1600 – 1674` | 6 | 頂級主力集團，與宗師誤差棒高度重疊 |
| **🔷 鑽石 Diamond** | `T1` | `1500 – 1599` | 4 | 自研前代精銳＋**官方唯一守門員 `GPT`** |
| **🥇 白金 Platinum** | `T1.5` | `1380 – 1499` | 3 | 官方次強與自研中堅分界 |
| **🥈 黃金 Gold** | — | `1200 – 1379` | 4 | 具備基礎擴張與攻防的官方與初代自研 |
| **🥉 白銀 Silver** | — | `1100 – 1199` | 5 | 節奏較慢或容易漏防的官方中段 |
| **⚙️ 青銅 Bronze** | — | `< 1100` | 5 | 現行自研群穩定平推區 |

---

## 30 強統一大天梯（`2,100` 場，每隊 `140` 場，`Err=0, OT=0`）

> 原始檔案：[results/ladder_30_leaderboard.md](results/ladder_30_leaderboard.md)（更新於 `2026-12-29`，共剔除 6 隻最弱／重複早期版：`tokage_bot`、`monk_bot_v3`、`muse_bot`、`hakimi_bot`、`hakimi_chimera`、`monk_bot_v2`）。

### 👑 宗師 Grandmaster（`CR ≥ 1675`）

| # | Bot | 流派 | **CR** | `MMR±RD` | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Tmax |
| ---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `monk_bot_v6` | macro | **1719.2** | `1853±67` | 1794.7 | 102-38-0 | **72.9%** | **71.2%** | 29 | 324.0 | 5.2ms |
| 2 | `protoss_8bg_v2` | timing | **1698.0** | `1826±64` | 1771.0 | 97-43-0 | 69.3% | 57.6% | 28 | 322.6 | 5.5ms |
| 3 | `zergling_12d_v3` | rush | **1676.4** | `1808±66` | 1769.6 | 99-41-0 | 70.7% | 69.2% | 29 | 336.2 | 5.3ms |

### 💎 大師 Master（`1600 ≤ CR < 1675`）

| # | Bot | 流派 | **CR** | `MMR±RD` | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Tmax |
| ---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 4 | `zergling_12d_v2` | rush | 1662.5 | `1798±68` | 1782.2 | 99-41-0 | 70.7% | 68.6% | 29 | 303.8 | 4.6ms |
| 5 | `monk_bot_v4` | macro | 1662.1 | `1782±60` | 1713.0 | 94-46-0 | 67.1% | 57.5% | 27 | 370.1 | 5.3ms |
| 6 | `monk_bot_v7` | macro | 1659.5 | `1794±68` | **1800.4** | 101-39-0 | 72.1% | 70.6% | 29 | 323.6 | 6.0ms |
| 7 | `protoss_8bg_v1` | timing | 1634.9 | `1759±62` | 1739.8 | 94-46-0 | 67.1% | 65.0% | 28 | 329.3 | 4.8ms |
| 8 | `hakimi_chimera_b` | assassin | 1628.4 | `1758±65` | 1716.0 | 91-49-0 | 65.0% | 60.9% | 29 | 336.4 | 5.7ms |
| 9 | `hakimi_bot_v4` | assassin | 1615.1 | `1736±60` | 1729.5 | 89-51-0 | 63.6% | 67.4% | 27 | 355.1 | 5.0ms |

### 🔷 鑽石 Diamond（`1500 ≤ CR < 1600`）

| # | Bot | 流派 | **CR** | `MMR±RD` | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Tmax |
| ---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 10 | `monk_bot_v5` | macro | 1583.5 | `1703±60` | 1681.3 | 84-56-0 | 60.0% | 55.0% | 27 | 343.7 | 5.1ms |
| 11 | `zergling_12d_bot` | rush | 1580.2 | `1703±61` | 1708.8 | 87-53-0 | 62.1% | 51.0% | 28 | 338.7 | 3.7ms |
| 12 | `hakimi_bot_v3` | assassin | 1563.7 | `1678±57` | 1656.3 | 85-55-0 | 60.7% | 56.3% | 27 | 281.6 | 3.5ms |
| 13 | `GPT` | official | 1540.7 | `1656±57` | 1596.1 | 75-65-0 | 53.6% | 39.4% | 26 | 381.6 | 7.7ms |

### 🥇 白金 Platinum（`1380 ≤ CR < 1500`）

| # | Bot | 流派 | **CR** | `MMR±RD` | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Tmax |
| ---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 14 | `Hunyuan` | official | 1463.0 | `1571±54` | 1494.9 | 65-75-0 | 46.4% | 36.8% | 23 | 723.1 | 3.5ms |
| 15 | `hakimi_bot_v2` | assassin | 1394.5 | `1506±56` | 1520.6 | 66-74-0 | 47.1% | 31.4% | 26 | 567.0 | 3.4ms |
| 16 | `Qwen` | official | 1380.4 | `1488±54` | 1486.3 | 60-80-0 | 42.9% | 40.6% | 22 | 660.4 | 1.2ms |

### 🥈 黃金 Gold（`1200 ≤ CR < 1380`）

| # | Bot | 流派 | **CR** | `MMR±RD` | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Tmax |
| ---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 17 | `Gemini` | official | 1359.4 | `1468±54` | 1513.0 | 67-73-0 | 47.9% | 38.2% | 25 | 509.6 | 2.9ms |
| 18 | `claude_bot` | other | 1324.9 | `1433±54` | 1427.8 | 61-79-0 | 43.6% | 26.7% | 24 | 727.2 | 3.0ms |
| 19 | `Grok` | official | 1263.2 | `1376±56` | 1388.7 | 58-82-0 | 41.4% | 31.7% | 27 | 629.5 | 1.6ms |
| 20 | `Mistral` | official | 1239.9 | `1369±64` | 1296.9 | 56-84-0 | 40.0% | 28.9% | 26 | 654.1 | 1.0ms |

### 🥉 白銀 Silver（`1100 ≤ CR < 1200`）

| # | Bot | 流派 | **CR** | `MMR±RD` | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Tmax |
| ---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 21 | `Muse` | official | 1195.7 | `1312±58` | 1343.6 | 56-84-0 | 40.0% | 17.9% | 28 | 561.9 | 3.3ms |
| 22 | `Kimi` | official | 1184.1 | `1299±57` | 1324.7 | 44-96-0 | 31.4% | 19.7% | 27 | 542.1 | 1.1ms |
| 23 | `Doubao` | official | 1130.7 | `1253±61` | 1289.7 | 52-88-0 | 37.1% | 17.7% | 27 | 692.3 | 1.3ms |
| 24 | `MiniMax` | official | 1122.8 | `1248±63` | 1245.4 | 51-89-0 | 36.4% | 10.3% | 23 | 509.3 | 3.4ms |
| 25 | `Claude` | official | 1120.6 | `1243±61` | 1282.7 | 46-94-0 | 32.9% | 12.6% | 28 | 881.5 | 3.0ms |

### ⚙️ 青銅 Bronze（`CR < 1100`）

| # | Bot | 流派 | **CR** | `MMR±RD` | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Tmax |
| ---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: |
| 26 | `ERNIE` | official | 1035.3 | `1165±65` | 1238.9 | 41-99-0 | 29.3% | 17.3% | 27 | 589.0 | 2.4ms |
| 27 | `GLM` | official | 1009.7 | `1141±66` | 1179.3 | 48-92-0 | 34.3% | 16.0% | 22 | 626.0 | 2.6ms |
| 28 | `Agnes` | official | 984.0 | `1114±65` | 1203.2 | 46-94-0 | 32.9% | 10.3% | 24 | 664.6 | 0.7ms |
| 29 | `MiMo` | official | 972.7 | `1101±64` | 1152.5 | 40-100-0 | 28.6% | 12.0% | 20 | 650.3 | 0.9ms |
| 30 | `DeepSeek` | official | 968.0 | `1096±64` | 1153.0 | 46-94-0 | 32.9% | 11.3% | 20 | 659.0 | 1.0ms |

---

## 三季總冠軍殿堂（NBA `2-2-1-1-1` BO7 季後賽）

| 賽季 | 賽制與地圖 | 例行賽 #1 | 總冠軍（種子） | 總決賽戰況 | 備註 |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **Season 1** | 固定輪換 `3,900g`／隨機圖 | `monk_bot_v7` | **`#4 monk_bot_v6`** | `4–3` 勝 `#7 hakimi_chimera_b` | 連打三個搶七（`4–3` / `4–3` / `4–3`）鐵血封王，[s1_playoffs.md](results/s1_playoffs.md) |
| **Season 2** | **`bo3-coin`** `2,082g`／隨機圖 | `hakimi_bot_v4` | **`#2 hakimi_chimera_b`** | `4–3` 勝 `#4 monk_bot_v6` | `1–3` 絕境大逆轉復仇 S1 總決賽！[s2_leaderboard.md](results/s2_leaderboard.md) · [s2_playoffs.md](results/s2_playoffs.md) |
| **Season 3** | **`bo3-coin` + 100 抽 30 圖池** `2,062g` | `hakimi_bot_v4` | **`#1 hakimi_bot_v4`** | **`4–0`** 勝 `#7 protoss_8bg_v1` | **史上唯一 `12–0` 完美橫掃雙冠王！** 本季圖偏大圖窄口（`macro_wide 10 / choke_fort 7 / macro_rich 6 / standard 4 / rush_open 3`），[s3_leaderboard.md](results/s3_leaderboard.md) · [s3_playoffs.md](results/s3_playoffs.md) |

### 100 張戰術地圖庫（`map_pool_100.json` / `build_map_pool.py`）
- 內建 5 大戰術類型 × 20 張＝100 張：`rush_open`、`choke_fort`、`macro_rich`、`macro_wide`、`standard`。
- 開季使用 `--map-pool map_pool_100.json --season-maps 30` **純隨機抽 30 張**（不卡每類張數），且每個 `BO3` / `BO7` 系列賽內**不重複抽圖**。

```powershell
# 開新賽季（100 抽 30 圖池 + bo3-coin + 60 輪）
python ladder.py --dir ladder_s3 init --pool top30 --rounds 60 --mode bo3-coin --map-pool map_pool_100.json --season-maps 30 --workers 4 --seed-base 50000 --reset
# Top 8 NBA BO7 季後賽（自動沿用當季 30 張圖池）
python ladder.py --dir ladder_s3 playoffs --seed-base 60000
```

---

## 其他兩份對照池與終極正賽裁決

### 🏆 王座正賽：300g/pair 終極裁決（`seed 10000–10149` 互換，全數 `err=0, ot=0`）

針對最高分段與四大家族最強代表各打 **`300` 場/組**（每隻 `900` 場，`1 SE ≈ ±1.67%`）：

**`protoss_8bg_v2` 跨 5 大頂尖對手總戰績：`820W–680L（54.7%，5W–0D–0L 全勝，3.6σ 顯著高於 50%）`**：
- vs `monk_bot_v6`：**`159–141`**（`53.0%`）
- vs `monk_bot_v7`：**`158–142`**（`52.7%`）
- vs `zergling_12d_v2`：**`163–137`**（`54.3%`）
- vs `zergling_12d_v3`：**`161–139`**（`53.7%`）
- vs `hakimi_bot_v4`：**`179–121`**（**`59.7%`**）

#### 正賽 A 組（四大家族代表，`1,800` 場）

| 排名 | Bot | 流派 | 總戰績 (`900g`) | 勝率 | 系列賽 | vs `8BG_v2` | vs `monk_v6` | vs `hakimi_v4` | vs `zerg_v3` |
| ---: | :--- | :---: | :---: | ---: | :---: | :---: | :---: | :---: | :---: |
| **#1** | **`protoss_8bg_v2`** | timing | **`499W–401L`** | **`55.4%`** | **`3W–0D–0L`** | — | **159–141** | **179–121** | **161–139** |
| #2 | `monk_bot_v6` | macro | `457W–443L` | `50.8%` | `2W–0D–1L` | 141–159 | — | **151–149** | **165–135** |
| #3 | `hakimi_bot_v4` | assassin | `435W–465L` | `48.3%` | `1W–0D–2L` | 121–179 | 149–151 | — | **165–135** |
| #4 | `zergling_12d_v3` | rush | `409W–491L` | `45.4%` | `0W–0D–3L` | 139–161 | 135–165 | 135–165 | — |

#### 正賽 B 組（`3,900g` 天梯前段，`1,800` 場）

| 排名 | Bot | 流派 | 總戰績 (`900g`) | 勝率 | 系列賽 | vs `8BG_v2` | vs `monk_v7` | vs `zerg_v2` | vs `hakimi_v4` |
| ---: | :--- | :---: | :---: | ---: | :---: | :---: | :---: | :---: | :---: |
| **#1** | **`protoss_8bg_v2`** | timing | **`500W–400L`** | **`55.6%`** | **`3W–0D–0L`** | — | **158–142** | **163–137** | **179–121** |
| #2 | `monk_bot_v7` | macro | `444W–456L` | `49.3%` | `1W–0D–2L` | 142–158 | — | **158–142** | 144–156 |
| #3 | `zergling_12d_v2` | rush | `434W–466L` | `48.2%` | `1W–0D–2L` | 137–163 | 142–158 | — | **155–145** |
| #4 | `hakimi_bot_v4` | assassin | `422W–478L` | `46.9%` | `1W–0D–2L` | 121–179 | **156–144** | 145–155 | — |

### 3,900g 天梯收斂版（`rating_period=300`，`RD` 降至 `±31~37`）

已同步至 [results/ladder_30_leaderboard.md](results/ladder_30_leaderboard.md)（共 `3,900` 場、每隊 `260` 場）：
- **`#1 monk_bot_v7`**（`CR 1689.1`, `1762±37`, `BT 1808.3`, `80.8%`）
- **`#2 protoss_8bg_v2`**（`CR 1663.5`, `1735±36`, `BT 1758.3`, `76.5%`）
- **`#3 zergling_12d_v2`**（`CR 1662.7`, `1735±36`, `BT 1771.2`, `77.7%`）
- **`#4 monk_bot_v6`**（`CR 1654.3`, `1724±35`, `BT 1754.4`, `75.4%`）
- **`#11 GPT`（官方最強）**（`CR 1576.1`, `1642±33`, `BT 1644.1`, `65.0%`）

### 其他兩份對照池摘要

- **流派均衡池（`840` 場，14 強：`Rush 3 / Timing 2 / Assassin 3 / Macro 3 / Official 3`）**：[results/ladder_balanced_leaderboard.md](results/ladder_balanced_leaderboard.md)
  - `#1 zergling_12d_v3`（BT `1618.5`, `Arch% 65.1%`）、`#2 hakimi_chimera_b`（BT `1600.5`）、`#3 hakimi_bot_v4`（BT `1588.4`）、`#4 monk_bot_v6`（BT `1583.9`）、`#5 protoss_8bg_v2`（BT `1577.6`）。
- **混合現役池（`960` 場，16 強：8 自研 + 8 官方）**：[results/ladder_active_leaderboard.md](results/ladder_active_leaderboard.md)
  - 在官方慢速對手偏多的池子裡，`#1 protoss_8bg_v2`（BT `1958.9`, **`86.7%`**, 對 8 隻對手 `64-0`）統治力最強。

---

## 快速上手指令（在 `generals-ai-16/` 根目錄執行）

```powershell
# 初始化新天梯（BO3 × 20 輪）
python ladder.py --dir ladder_30 init --pool top30 --rounds 20 --games-per-pair 3 --workers 4

# 繼續爬梯收斂
python ladder.py --dir ladder_30 climb --rounds 20 --games-per-pair 3 --workers 4

# 丟進一隻新 AI 做守門員定級賽
python ladder.py --dir ladder_30 calibrate custom_bots/my_new_bot.py --opponents 7 --games-per-pair 3

# 查看並重新匯出最新榜單
python ladder.py --dir ladder_30 standings
```

---

## 統計備註（誠實聲明）

- 宗師／大師前 9 強的 `MMR` 誤差棒仍約 **`±60～68`**，代表 **30 強大天梯最適合用來劃分分段（宗師/大師 vs 鑽石/白金 vs 黃金以下）與淘汰弱版**。
- 若要嚴格判定「`T0` 兩隻誰比較強」，建議再針對目標 **2 隻（或 Top 5）** 專打 **`500～1,000` 場** 的大樣本配對賽。
