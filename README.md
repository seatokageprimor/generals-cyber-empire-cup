# Cyber Empire Generals Cup ⚔️

純 Python 標準庫的 `generals.io` AI 策略機器人集合、零 token 循環賽工具與單頁 HTML 視覺化重播器。

> **引擎來源**：本專案搭配 MIT 授權的開源引擎 [roastduck-lab/generals-ai-16](https://github.com/roastduck-lab/generals-ai-16) 執行（本 repo **不含**原版 `bots/` 策略檔）。

> **分池原則**：不同對戰池的對手強度差距大，以下將**純內戰**、**混合大亂鬥**、**屠官／專項測試**與**歷史檔案**分開排名，避免不同池子的勝率直接混比。所有數據皆為 `generals_arena.py` 交換前後手實測結果（純標準庫、`err=0`、`ot=0`）。

---

## 榜一：純內戰 Top 7 循環賽（無官方 Bot）

- **賽制**：7 隻自研頂尖 Bot 互打（21 組配對 × `seed 42–53` 互換前後手＝每組 24 場，共 **504 場**，`139.2s`）
- **引擎健康**：全數 `err=0`、`ot=0`、`tmax ≤ 5.2 ms`（`ill` 為各 Bot 144 場中觸發之非法步被引擎攔回次數）

| 排名 | Bot | 戰績 | 勝率 | 系列賽 (W-D-L) | `ill` (144g) | 最慢耗時 |
|---:|---|---|---:|---|---:|---:|
| **#1** | **`monk_bot_v6.py`** | **81W–63L** | **56.2%** | **3W–3D–0L（唯一零敗組）** | 45 | 4.5 ms |
| **#2** | **`monk_bot_v7.py`** | 76W–68L | 52.8% | 3W–1D–2L | 62 | 5.2 ms |
| **#3** | **`hakimi_bot_v4.py`** | 75W–69L | 52.1% | **4W–1D–1L（勝場系列最多）** | 57 | 5.1 ms |
| **#4** | `zergling_12d_v2.py` | 71W–73L | 49.3% | 2W–1D–3L | 46 | 4.6 ms |
| **#5** | `hakimi_chimera_b.py` | 70W–74L | 48.6% | 1W–3D–2L | 48 | 5.1 ms |
| **#6** | `zergling_12d_bot.py` | 67W–77L | 46.5% | 2W–0D–4L | 46 | **3.1 ms** |
| **#7** | `hakimi_chimera.py` (v2) | 64W–80L | 44.4% | 0W–3D–3L | **36** | 4.9 ms |

### 互打矩陣（列 vs 欄，每組 24 場）

| | `monk_v6` | `monk_v7` | `hakimi_v4` | `zerg_v2` | `chimera_b` | `zerg_v1` | `chimera_v2` |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`monk_v6`** | — | 12–12 | **14–10** | **14–10** | 12–12 | **17–7** | 12–12 |
| **`monk_v7`** | 12–12 | — | 11–13 | 11–13 | **13–11** | **14–10** | **15–9** |
| **`hakimi_v4`** | 10–14 | **13–11** | — | **13–11** | 12–12 | **13–11** | **14–10** |
| **`zerg_v2`** | 10–14 | **13–11** | 11–13 | — | **14–10** | 11–13 | 12–12 |
| **`chimera_b`** | 12–12 | 11–13 | 12–12 | 10–14 | — | **13–11** | 12–12 |
| **`zerg_v1`** | 7–17 | 10–14 | 11–13 | **13–11** | 11–13 | — | **15–9** |
| **`chimera_v2`** | 12–12 | 9–15 | 10–14 | 12–12 | 12–12 | 9–15 | — |

---

## 榜二：混合 8 隻大亂鬥（含官方 4 強）

- **賽制**：4 隻自研 Bot ＋ 官方 `GPT` / `Gemini` / `Muse` / `Grok`（`seed 42–47` 互換前後手，共 **336 場**）

| 排名 | Bot | 來源 | 戰績 | 勝率 | 備註 |
|---:|---|---|---|---:|---|
| **#1** | **`zergling_12d_v2.py`** | 自研 | **59W–25L** | **70.2%** | 零負盤；vs `monk_v6` **7–5**、vs `Grok`/`Muse` 雙 **11–1**、`tmax 3.1 ms` |
| **#2** | **`monk_bot_v6.py`** | 自研 | 52W–32L | 61.9% | vs `zerg_v1` **9–3**、vs `Muse` **11–1**、vs `Grok` **9–3** |
| **#3** | **`zergling_12d_bot.py`** | 自研 | 50W–34L | 59.5% | vs `zerg_v2` **6–6**、vs `hakimi_v4` **8–4**、vs `Gemini` **8–4** |
| **#4** | **`hakimi_bot_v4.py`** | 自研 | 47W–37L | 56.0% | 零偷看 `bots/` 盲寫刺客 |
| **#5** | `GPT.py` | 官方 | 44W–40L | 52.4% | 原版小組賽冠軍 |
| **#6** | `Gemini.py` | 官方 | 42W–42L | 50.0% | 原版小組賽亞軍 |
| **#7** | `Muse.py` | 官方 | 24W–60L | 28.6% | 原版小組賽 #4 |
| **#8** | `Grok.py` | 官方 | 18W–66L | 21.4% | 原版小組賽 #3 |

---

## 榜三：屠官／全明星專項測試池（獨立紀錄）

> 以下為單一候選 Bot 對特定強敵池的專項測試（`seed 42–53` 互換，每組 24 場），不與榜一／榜二混排。

| Bot | 策略定位 | 測試池與總戰績 | 對官方關鍵戰績 | 最慢/平均耗時 |
|---|---|---|---|---:|
| **`hakimi_chimera_b.py`** | 縫合怪 B（`monk_v7` 三不朽 + `hakimi_v4` 幽靈刺客） | **192g 全明星：124W–68L (64.6%)** | **`Grok` 24–0**、**`Muse` 22–2**、**`Gemini` 20–4**、`GPT` **13–11**（對官方 4 強 **79–17，82.3%**） | max **5.5 ms** |
| **`hakimi_chimera.py`** (v2) | 縫合怪 v2（`zerg_v2` 骨架 + 三不朽雷達 + 破咽喉城斬首） | **192g 全明星：113W–79L (58.9%)** | `Grok` **22–2**、`Muse` **18–6**、`GPT` **15–9**、`Gemini` **15–9** | avg 2.7 ms / max 4.8 ms |
| **`monk_bot_v7.py`** | 光頭僧侶 v7（三不朽 Timing + 4 步滾動雷達） | **120g T0 挑戰：71W–49L (59.2%)** | `Gemini` **19–5 (79.2%)**、`GPT` **18–6 (75.0%)** | max **4.4 ms** |
| **`hakimi_bot_v4.py`** | 哈基米 v4（Gemini Carbon High，零偷看 `bots/`） | **120g 五大魔王：93W–27L (77.5%)** | `GPT` **39–25 (64g)**、`Gemini` **12–8**、`Doubao` **18–2**、`Claude` **18–2**、`DeepSeek` **20–0** | avg 1.41 ms / max 4.2 ms |

---

## 榜四：歷史檔案與早期／對照組 Bot

> 早期版本、第一屆 6 人賽（180 場）及實驗對照組紀錄。

| 梯隊 | Bot | 作者 / 模型 | vs `GPT.py` | 歷史戰績 | 耗時 |
|---|---|---|---:|---|---:|
| **T0** | `monk_bot_v4.py` | 光頭僧侶（Gemini Neon High） | 13–11 (54.2%) | vs `claude_bot` **10–2**、vs `hakimi_v3` **8–4**、vs `monk_v5` **8–4** | 1.44 ms |
| **T0.5** | `monk_bot_v5.py` | 光頭僧侶（Gemini Neon High） | 11–13 (45.8%) | vs `hakimi_v3` **8–4**、vs `hakimi_v2` **8–4**（守備略過度） | 1.40 ms |
| **T1** | `hakimi_bot_v3.py` | 哈基米（Gemini Carbon High，零偷看盲寫） | 10–14 (41.7%) | vs `claude_bot` **9–3**（75.0%） | **0.41 ms** |
| **T1.5** | `monk_bot_v2.py` | 光頭僧侶（Gemini Neon High） | — | 第一屆並列亞軍（43W–17L）；vs `hakimi_v2` **7–5** | — |
| **T1.5** | `hakimi_bot_v2.py` | 哈基米（快攻版，零偷看盲寫） | 1–5 (16.7%, 6g) | 第一屆總冠軍（45W–15L，75.0%）；vs `tokage` **12–0** | 0.38 ms |
| **T1.5** | `claude_bot.py` | 小克（深度思考 18m，零提示盲寫） | — | 第一屆並列亞軍（43W–17L）；vs `muse` / `tokage` 雙 **12–0** | — |
| **T2** | `hakimi_bot.py` | 哈基米（v1 初版） | 0–6 (0.0%, 6g) | 第一屆 #4（30W–30L，50.0%）；vs `muse` **10–2** | 0.12 ms |
| **T2** | `muse_bot.py` | 繆斯 | — | 第一屆 #5（17W–43L，28.3%）；vs `tokage` **10–2** | — |
| **T3** | `tokage_bot.py` | 海蜥蜴 | — | 第一屆 #6（2W–58L，3.3%） | ~0.5 ms |
| **T3** | `monk_bot_v3.py` | 對照組（前 12 步蹲家失敗） | 0–24 (0.0%) | vs `hakimi_v2` **0–12**、vs `monk_v2` **1–11** | 0.14 ms |

---

## 實戰觀察

- **官方 Bot 已成刷分池**：`chimera_b` 對官方 4 強打出 **79–17（82.3%）**、`zerg_v2` 在混合 8 隻池拿到 **70.2%**；但一旦拿掉官方 Bot 進純內戰（504 局），兩者分別落在 **48.6%** 與 **49.3%**。
- **純內戰真正穩定的是「三巨頭」**：`monk_v6`（**56.2%**，唯一零敗組，對 `zerg_v1` **17–7**、`zerg_v2` **14–10**、`hakimi_v4` **14–10**）、`monk_v7`（**52.8%**）、`hakimi_v4`（**52.1%**，4 個勝場系列全場最多，零偷看盲寫刺客）。
- **硬縫合反而稀釋內戰優勢**：`chimera_b` / `chimera_v2` 在屠官池強勢，但在 T0 內戰兩套機制互相搶節奏，分別排 #5 與 #7。

## 目錄結構
- `custom_bots/`：所有參賽 Bot（全數純 Python 標準庫、無連網、無外部讀檔）
  - `TOURNAMENT_SPEC.md`：參賽規格書
  - `cup_results.md`：第一屆 6 人 180 場總決賽戰報
- `run_cup.py`：批次循環賽腳本（交換前後手、支援 `--include-bosses`）
- `export_replay.py`：匯出單場重播 JSON 或重建單頁重播器
- `replay_viewer.html`：免伺服器、雙擊即開的視覺化重播器（內嵌 8 場精選對戰）

## 快速開始
```bash
git clone https://github.com/roastduck-lab/generals-ai-16.git
git clone https://github.com/seatokageprimor/generals-cyber-empire-cup.git

cd generals-ai-16
python run_cup.py --games 12 --seed 42
python generals_arena.py match custom_bots/monk_bot_v6.py bots/GPT.py --games 12 --seed 42
python export_replay.py
```
