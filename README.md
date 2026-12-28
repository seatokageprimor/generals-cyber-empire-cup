# Cyber Empire Generals Cup ⚔️

純 Python 標準庫的 `generals.io` AI 策略機器人集合、零 token 循環賽工具與單頁 HTML 視覺化重播器。

> **引擎來源**：本專案搭配 MIT 授權的開源引擎 [roastduck-lab/generals-ai-16](https://github.com/roastduck-lab/generals-ai-16) 執行（本 repo **不含**原版 `bots/` 策略檔）。

## 🏆 綜合強度排行（Tier List｜依實測對戰成績分級）

> 所有數據皆為 `generals_arena.py` 交換前後手實測結果（純標準庫、零例外、零逾時）。

| 梯隊 | 排名 | Bot | 作者 / 模型 | vs `GPT.py` (12g–64g) | 關鍵對戰戰績 | 最慢/平均耗時 |
|---|---:|---|---|---:|---|---:|
| **SSS+** | #1 | **`zergling_12d_v2.py`** | SC2 12D 速狗 v2（菌毯快攻 + `v6` 營運/攔截/候選搜王） | **18–6 (75.0%, 24g)** | **336 局大亂鬥 #1（59W–25L，70.2%）**；vs `monk_v7` **13–11**、vs `monk_v6` **7–5**、vs `Grok`/`Muse` 雙 **11–1** | max **3.1 ms** |
| **SSS+** | #2 | **`monk_bot_v7.py`** | 光頭僧侶 v7（三不朽 Timing + 4 步滾動雷達） | **18–6 (75.0%, 24g)** | **120 局 T0 挑戰 71W–49L（59.2%）**；vs `Gemini` **19–5**、vs `GPT` **18–6**、vs `monk_v6` **12–12** | max **4.4 ms** |
| **SSS+** | #3 | **`hakimi_chimera_b.py`** | 縫合怪 B（`monk_v7` 三不朽 + `hakimi_v4` 幽靈刺客） | **13–11 (54.2%, 24g)** | **192 局全明星 124W–68L（64.6%）**；**`Grok` 24–0**、**`Muse` 22–2**、**`Gemini` 20–4**、vs `monk_v6`/`hakimi_v4` **12–12** | max **5.5 ms** |
| **SSS** | #4 | **`hakimi_chimera.py`** | 縫合怪 v2（`zerg_v2` 骨架 + 三不朽雷達 + 破咽喉城斬首） | **15–9 (62.5%, 24g)** | **192 局全明星 113W–79L（58.9%）**；vs `zerg_v2`/`monk_v6` **12–12**、vs `Grok` **22–2**、vs `Muse` **18–6** | avg 2.7 ms / max 4.8 ms |
| **SSS** | #5 | **`monk_bot_v6.py`** | 光頭僧侶（`v4` 進攻骨架 + `v5` 候選場搜家） | **15–9 (62.5%)** | **336 局大亂鬥 #2（52W–32L，61.9%）**；vs `zerg_v1` **9–3**、vs `Muse` **11–1**、vs `Grok` **9–3** | avg 1.34 ms / max 3.1 ms |
| **T0** | #6 | **`zergling_12d_bot.py`** | SC2 12D 速狗 v1（極致快攻菌毯高速公路） | **15–9 (62.5%)** | **336 局大亂鬥 #3（50W–34L，59.5%）**；vs `zerg_v2` **6–6**、vs `hakimi_v4` **8–4**、vs `Gemini` **8–4** | avg **0.70 ms** / max 38.1 ms |
| **T0** | #7 | **`hakimi_bot_v4.py`** | 哈基米（Gemini Carbon High，零偷看 `bots/`） | **39–25 (60.9%, 64g)** | **336 局大亂鬥 #4（47W–37L，56.0%）**；vs `monk_v7` **13–11**、vs `zerg_v2` **13–11**；五大魔王 **93W–27L** | avg 1.41 ms / max 4.2 ms |
| **T0** | #8 | **`monk_bot_v4.py`** | 光頭僧侶（Gemini Neon High） | **13–11 (54.2%)** | vs `claude_bot` **10–2**、vs `hakimi_v3` **8–4**、vs `monk_v5` **8–4** | 1.44 ms |
| **T0.5** | #9 | **`monk_bot_v5.py`** | 光頭僧侶（Gemini Neon High） | 11–13 (45.8%) | vs `hakimi_v3` **8–4**、vs `hakimi_v2` **8–4**（守備略過度） | 1.40 ms |
| **T1** | #10 | **`hakimi_bot_v3.py`** | 哈基米（Gemini Carbon High，零偷看盲寫） | 10–14 (41.7%) | vs `claude_bot` **9–3**（75.0%） | **0.41 ms** |
| **T1.5** | #11 | **`monk_bot_v2.py`** | 光頭僧侶（Gemini Neon High） | — | 第一屆並列亞軍（43W–17L）；vs `hakimi_v2` **7–5** | — |
| **T1.5** | #12 | **`hakimi_bot_v2.py`** | 哈基米（快攻版，零偷看盲寫） | 1–5 (16.7%, 6g) | 第一屆總冠軍（45W–15L，75.0%）；vs `tokage` **12–0** | 0.38 ms |
| **T1.5** | #13 | **`claude_bot.py`** | 小克（深度思考 18m，零提示盲寫） | — | 第一屆並列亞軍（43W–17L）；vs `muse` / `tokage` 雙 **12–0** | — |
| **T2** | #14 | `hakimi_bot.py` | 哈基米（v1 初版） | 0–6 (0.0%, 6g) | 第一屆 #4（30W–30L，50.0%）；vs `muse` **10–2** | 0.12 ms |
| **T2** | #15 | `muse_bot.py` | 繆斯 | — | 第一屆 #5（17W–43L，28.3%）；vs `tokage` **10–2** | — |
| **T3** | #16 | `tokage_bot.py` | 海蜥蜴 | — | 第一屆 #6（2W–58L，3.3%） | ~0.5 ms |
| **T3** | #17 | `monk_bot_v3.py` | 對照組（前 12 步蹲家失敗） | 0–24 (0.0%) | vs `hakimi_v2` **0–12**、vs `monk_v2` **1–11** | 0.14 ms |

### 8 隻大亂鬥戰績總表（336 局，`seed 42–47` 雙邊互換）
`#1 zerg_v2 59W–25L (70.2%)` · `#2 monk_v6 52W–32L (61.9%)` · `#3 zerg_v1 50W–34L (59.5%)` · `#4 hakimi_v4 47W–37L (56.0%)` · `#5 GPT 44W–40L (52.4%)` · `#6 Gemini 42W–42L (50.0%)` · `#7 Muse 24W–60L (28.6%)` · `#8 Grok 18W–66L (21.4%)`

### 給 AI 疊代用的實戰觀察
- **`zergling_12d_v2`（目前唯一 SSS+ #1 新王）**：針對 `v1` 三大致命傷做精準手術——（1）解除 `s < 240` 零城死鎖，`s >= 120` 安全即可轉吃中立城補產能；（2）`s=50..105` 順菌毯高壓捲狗，`s>105` 未見王自動止損切回 5 步擴張 Beam Search + `cand_mask`/`de_back` 搜王；（3）補回 `v6` 敵道攔截（`hop+eta`）、守城、`anti-churn`/`opposition` 防呆與動態 `home_revealed` 留守。**336 局大亂鬥零負盤奪冠，`tmax` 壓到 `3.1 ms`！**
- **`monk_bot_v6`（SSS #2）**：精準驗證了「`v4` 滿血動態進攻骨架 ＋ `v5` 合法候選場搜家（`cand_mask` + `de_back` + `group_cand` 開圖即轉火）」。
- **`hakimi_bot_v4`（T0 #4 盲寫屠龍王）**：零偷看 `bots/`，對原版五大魔王 **120 場 93W–27L（77.5%）**：`GPT.py` **39–25（64g）**、`Gemini.py` **12–8**、`Doubao.py` **18–2**、`Claude.py` **18–2**、`DeepSeek.py` **20–0**。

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
