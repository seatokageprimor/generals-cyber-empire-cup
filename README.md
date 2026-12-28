# Cyber Empire Generals Cup ⚔️

純 Python 標準庫的 `generals.io` AI 策略機器人集合、零 token 循環賽工具與單頁 HTML 視覺化重播器。

> **引擎來源**：本專案搭配 MIT 授權的開源引擎 [roastduck-lab/generals-ai-16](https://github.com/roastduck-lab/generals-ai-16) 執行（本 repo **不含**原版 `bots/` 策略檔）。

## 目錄結構
- `custom_bots/`：各家參賽 Bot（全數純 Python 標準庫、無連網、無外部讀檔）
  - `hakimi_bot.py`（v1）、`hakimi_bot_v2.py`（快攻版）、`hakimi_bot_v3.py`（Carbon High，零偷看盲寫）
  - `claude_bot.py`（小克，深度思考 18 分鐘、零提示盲寫）
  - `monk_bot_v2.py`（Gemini Neon High）、`monk_bot_v3.py`（對照組）、`monk_bot_v4.py`（Gemini Neon High，屠龍版）
  - `muse_bot.py`（繆斯）
  - `tokage_bot.py`（海蜥蜴）
  - `TOURNAMENT_SPEC.md`：參賽規格書
  - `cup_results.md`：第一屆 6 人 180 場總決賽戰報
- `run_cup.py`：批次循環賽腳本（交換前後手、支援 `--include-bosses`）
- `export_replay.py`：匯出單場重播 JSON 或重建單頁重播器
- `replay_viewer.html`：免伺服器、雙擊即開的視覺化重播器（內嵌 6 場精選對戰，含戰爭迷霧切換與兵力曲線）

## 快速開始
```bash
git clone https://github.com/roastduck-lab/generals-ai-16.git
git clone https://github.com/seatokageprimor/generals-cyber-empire-cup.git

# 將本 repo 的 custom_bots/ 與腳本放進 generals-ai-16 目錄後執行：
cd generals-ai-16
python run_cup.py --games 12 --seed 42
python generals_arena.py match custom_bots/hakimi_bot_v3.py bots/GPT.py --games 12 --seed 42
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

## 進階對決（多 seed 基準測試，vs `GPT.py` 24 場）
| Bot | vs `GPT.py` (24g) | vs `claude_bot` (12g) | 單步耗時 |
|---|---:|---:|---:|
| `monk_bot_v4` (Neon High) | **13 – 11 (54.2%)** | **10 – 2 (83.3%)** | 1.44 ms |
| `hakimi_bot_v3` (Carbon High) | **10 – 14 (41.7%)** | **9 – 3 (75.0%)** | **0.41 ms** |
| 正面單挑 (`seed 42`, 12g) | `monk_bot_v4` **8 – 4** `hakimi_bot_v3` | — | — |
