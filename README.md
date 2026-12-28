# Cyber Empire Generals Cup ⚔️

純 Python 標準庫的 `generals.io` AI 策略機器人集合、零 token 循環賽工具與單頁 HTML 視覺化重播器。

> **引擎來源**：本專案搭配 MIT 授權的開源引擎 [roastduck-lab/generals-ai-16](https://github.com/roastduck-lab/generals-ai-16) 執行（本 repo **不含**原版 `bots/` 策略檔）。

## 🏆 綜合強度排行（Tier List｜依實測對戰成績分級）

> 所有數據皆為 `generals_arena.py` 交換前後手實測結果（純標準庫、零例外、零逾時）。

| 梯隊 | 排名 | Bot | 作者 / 模型 | vs `GPT.py` (24g+) | 關鍵 T0 互打戰績 | 單步耗時 |
|---|---:|---|---|---:|---|---:|
| **SSS** | #1 | **`monk_bot_v6.py`** | 光頭僧侶（`v4` 進攻骨架 + `v5` 候選場搜家） | **15–9 (62.5%)** | vs `zergling_12d` **15–9**、vs `hakimi_v4` **15–9**、vs `monk_v4` **6–6** | 1.34 ms |
| **T0** | #2 | **`zergling_12d_bot.py`** | SC2 12D 速狗極致快攻（菌毯高速公路） | **15–9 (62.5%)** | vs `hakimi_v4` **15–9**、vs `Gemini.py` **8–4**、vs `claude_bot` **8–4** | **0.70 ms** |
| **T0** | #3 | **`hakimi_bot_v4.py`** | 哈基米（Gemini Carbon High，零偷看 `bots/`） | **39–25 (60.9%, 64g)** | vs `monk_v4` **14–10**、vs `Gemini.py` **12–8**、vs `DeepSeek` **20–0** | 1.41 ms |
| **T0** | #4 | **`monk_bot_v4.py`** | 光頭僧侶（Gemini Neon High） | **13–11 (54.2%)** | vs `claude_bot` **10–2**、vs `hakimi_v3` **8–4**、vs `monk_v5` **8–4** | 1.44 ms |
| **T0.5** | #5 | **`monk_bot_v5.py`** | 光頭僧侶（Gemini Neon High） | 11–13 (45.8%) | vs `hakimi_v3` **8–4**、vs `hakimi_v2` **8–4**（守備略過度） | 1.40 ms |
| **T1** | #6 | **`hakimi_bot_v3.py`** | 哈基米（Gemini Carbon High，零偷看盲寫） | 10–14 (41.7%) | vs `claude_bot` **9–3**（75.0%） | **0.41 ms** |
| **T1.5** | #7 | **`monk_bot_v2.py`** | 光頭僧侶（Gemini Neon High） | — | 第一屆並列亞軍（43W–17L）；vs `hakimi_v2` **7–5** | — |
| **T1.5** | #8 | **`hakimi_bot_v2.py`** | 哈基米（快攻版，零偷看盲寫） | 1–5 (16.7%, 6g) | 第一屆總冠軍（45W–15L，75.0%）；vs `tokage` **12–0** | 0.38 ms |
| **T1.5** | #9 | **`claude_bot.py`** | 小克（深度思考 18m，零提示盲寫） | — | 第一屆並列亞軍（43W–17L）；vs `muse` / `tokage` 雙 **12–0** | — |
| **T2** | #10 | `hakimi_bot.py` | 哈基米（v1 初版） | 0–6 (0.0%, 6g) | 第一屆 #4（30W–30L，50.0%）；vs `muse` **10–2** | 0.12 ms |
| **T2** | #11 | `muse_bot.py` | 繆斯 | — | 第一屆 #5（17W–43L，28.3%）；vs `tokage` **10–2** | — |
| **T3** | #12 | `tokage_bot.py` | 海蜥蜴 | — | 第一屆 #6（2W–58L，3.3%） | ~0.5 ms |
| **T3** | #13 | `monk_bot_v3.py` | 對照組（前 12 步蹲家失敗） | 0–24 (0.0%) | vs `hakimi_v2` **0–12**、vs `monk_v2` **1–11** | 0.14 ms |

### 給 AI 疊代用的實戰觀察
- **`monk_bot_v6`（目前唯一 SSS #1 王者）**：精準驗證了「**`v4` 滿血動態進攻骨架 ＋ `v5` 合法候選場搜家（`cand_mask` + `de_back` + `group_cand` 開圖即轉火）**」——在 **84 場全 T0 局打出 51W–33L（60.7%）**，對 `zergling_12d_bot`、`hakimi_bot_v4`、`bots/GPT.py` 三大怪物全部打出整整齊齊的 **15–9（62.5%）**！
- **`zergling_12d_bot`（T0 #2 速狗極速王）**：`0.70 ms`/步（比其他頂尖 bot 快兩倍），`s=8..11` 偷鋪菌毯高速公路＋`s=50` 捲狗硬殺。
- **`hakimi_bot_v4`（T0 #3 盲寫屠龍王）**：零偷看 `bots/`，對原版五大魔王 **120 場 93W–27L（77.5%）**：`GPT.py` **39–25（64g）**、`Gemini.py` **12–8**、`Doubao.py` **18–2**、`Claude.py` **18–2**、`DeepSeek.py` **20–0**。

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
