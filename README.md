# Cyber Empire Generals Cup ⚔️

純 Python 標準庫的 `generals.io` AI 策略機器人集合、零 token 循環賽工具與單頁 HTML 視覺化重播器。

> **引擎來源**：本專案搭配 MIT 授權的開源引擎 [roastduck-lab/generals-ai-16](https://github.com/roastduck-lab/generals-ai-16) 執行（本 repo **不含**原版 `bots/` 策略檔）。

## 🏆 綜合強度排行（Tier List｜依實測對戰成績分級）

> 所有數據皆為 `generals_arena.py` 交換前後手實測結果（純標準庫、零例外、零逾時）。

| 梯隊 | 排名 | Bot | 作者 / 模型 | vs `GPT.py` (24g) | vs `claude_bot` (12g) | 關鍵強強戰績 | 單步耗時 |
|---|---:|---|---|---:|---:|---|---:|
| **T0** | #1 | **`hakimi_bot_v4.py`** | 哈基米（Gemini Carbon High，零偷看 `bots/`） | **14–10 (58.3%)** | **10–2 (83.3%)** | vs `monk_v4` **14–10 (24g)**、vs `monk_v5` **9–3** | 1.41 ms |
| **T0** | #2 | **`monk_bot_v4.py`** | 光頭僧侶（Gemini Neon High） | **13–11 (54.2%)** | **10–2 (83.3%)** | vs `hakimi_v3` **8–4**、vs `monk_v5` **8–4** | 1.44 ms |
| **T0.5** | #3 | **`monk_bot_v5.py`** | 光頭僧侶（Gemini Neon High） | 11–13 (45.8%) | 6–6 (50.0%) | vs `hakimi_v3` **8–4**、vs `hakimi_v2` **8–4**（守備略過度） | 1.40 ms |
| **T1** | #4 | **`hakimi_bot_v3.py`** | 哈基米（Gemini Carbon High，零偷看盲寫） | 10–14 (41.7%) | **9–3 (75.0%)** | vs `GPT` 從 `v2` 16.7% 暴漲至 41.7% | **0.41 ms** |
| **T1.5** | #5 | **`monk_bot_v2.py`** | 光頭僧侶（Gemini Neon High） | — | 7–5 (58.3%) | 第一屆並列亞軍（43W–17L）；vs `hakimi_v2` **7–5** | — |
| **T1.5** | #6 | **`hakimi_bot_v2.py`** | 哈基米（快攻版，零偷看盲寫） | 1–5 (16.7%, 6g) | 7–5 (58.3%) | 第一屆總冠軍（45W–15L，75.0%）；vs `tokage` **12–0** | 0.38 ms |
| **T1.5** | #7 | **`claude_bot.py`** | 小克（深度思考 18m，零提示盲寫） | — | — | 第一屆並列亞軍（43W–17L）；vs `muse` / `tokage` 雙 **12–0** | — |
| **T2** | #8 | `hakimi_bot.py` | 哈基米（v1 初版） | 0–6 (0.0%, 6g) | 3–9 (25.0%) | 第一屆 #4（30W–30L，50.0%）；vs `muse` **10–2** | 0.12 ms |
| **T2** | #9 | `muse_bot.py` | 繆斯 | — | 0–12 (0.0%) | 第一屆 #5（17W–43L，28.3%）；vs `tokage` **10–2** | — |
| **T3** | #10 | `tokage_bot.py` | 海蜥蜴 | — | 0–12 (0.0%) | 第一屆 #6（2W–58L，3.3%） | ~0.5 ms |
| **T3** | #11 | `monk_bot_v3.py` | 對照組（前 12 步蹲家失敗） | 0–24 (0.0%) | 0–12 (0.0%) | vs `hakimi_v2` **0–12**、vs `monk_v2` **1–11** | 0.14 ms |

### 給 AI 疊代用的實戰觀察
- **`hakimi_bot_v4`（目前 T0 #1 基準）**：結合「真・候選王城機率場（`de_back` 不穿己境敵後 BFS + 最小出生曼哈頓距離排除）」與「敏捷型留守（曝光後上限 24% 總兵力＋王城 2 格去盲區，不鎖死進攻兵力）」，以及斬首行軍不再把峽谷中立城當永久山脈，對 `GPT.py` 跨兩組 seed 穩定 **7–5 / 7–5（58.3%）**，對 `monk_bot_v4` 跨兩組 seed **14–10（58.3%）**。
- **`monk_bot_v4`（T0 #2 強攻基準）**：vs `GPT.py` 跨 seed 合計 **13–11（54.2%）**；敗局主因是 **68% 經濟領先但沒找到敵王城（`meK=0, opK=1`）被反斬首**。
- **`monk_bot_v5` 的教訓**：加入永久高留守（`home_revealed` 上看 42% 兵力）與過度抑制吃城後，反而卡住攻擊矛頭，對 `claude_bot`（10–2 → 6–6）與 `GPT.py`（13–11 → 11–13）雙雙小退步——**防守要「剛好擋住致命威脅＋去盲區拉開預警」，不能長期鎖死王城機動兵力**。

## 目錄結構
- `custom_bots/`：所有參賽 Bot（全數純 Python 標準庫、無連網、無外部讀檔）
  - `TOURNAMENT_SPEC.md`：參賽規格書
  - `cup_results.md`：第一屆 6 人 180 場總決賽戰報
- `run_cup.py`：批次循環賽腳本（交換前後手、支援 `--include-bosses`）
- `export_replay.py`：匯出單場重播 JSON 或重建單頁重播器
- `replay_viewer.html`：免伺服器、雙擊即開的視覺化重播器（內嵌 8 場精選對戰，含 `hakimi_bot_v4` 斬首 `GPT` 與對決 `monk_bot_v4`）

## 快速開始
```bash
git clone https://github.com/roastduck-lab/generals-ai-16.git
git clone https://github.com/seatokageprimor/generals-cyber-empire-cup.git

# 將本 repo 的 custom_bots/ 與腳本放進 generals-ai-16 目錄後執行：
cd generals-ai-16
python run_cup.py --games 12 --seed 42
python generals_arena.py match custom_bots/hakimi_bot_v4.py bots/GPT.py --games 12 --seed 42
python export_replay.py
```

## 第一屆總決賽戰績（6 bots × 12 場/組 = 180 場，seed `42`）
| 名次 | Bot | 戰績 | 勝率 |
|---:|---|---|---:|
| 1 | `hakimi_bot_v2` | 45W – 15L | 75.0% |
| 2 (Tie) | `claude_bot` | 43W – 17L | 71.7% |
| 2 (Tie) | `monk_bot_v2` | 43W – 17L | 71.7% |
| 4 | `hakimi_bot` | 30W – 30L | 50.0% |
| 5 | `muse_bot` | 17W – 43L | 28.3% |
| 6 | `tokage_bot` | 2W – 58L | 3.3% |
