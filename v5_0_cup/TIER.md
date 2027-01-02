# Generals Arena v5.0 — 各家 AI 盲測 Tier List

> **盲測規則**：所有參與者皆僅閱讀 [Character.md](Character.md)（零模擬勝率、零排名、亂序 18 強），純依底層框架、裝載模組與地形傾向推理強度與 BP 策略。

---

## 一、Muse 盲測

- **T0**：`hellfire_hydra_dragon`、`citadel_titan_v2`
  - 龍皇三勢場＋龍尊節奏＋`Reader`＋半殘 `PCST`，模組最完整只弱快攻；巨像 `MM+Cone+Area` 三掛控場，寬大後期穩。
- **T1**：`void_reaper`、`zerg_v1_reader`、`xuanyuan_longzun_v6`、`aegis_lance_v2`、`8bg_v2_waist_lite`
  - 虛空 `MM+Cone` 快攻收割；Reader 速狗情報快攻；龍尊 v6 `MM+PCST+MCMF` 標準均衡；神盾長距反打富礦；斷腰 `MM+Waist` 鎖城。
- **T2**：`zerg_v3`、`white_tiger_hydra`、`iron_piston`、`hydra_flow_v3`、`monk_v7_lite2`、`zerg_v2_meta_v2`
  - 噬星洪流標準；虎皇玻璃速攻富礦但零防弱狹口；活塞 `Waist` 寬大弱快攻；海德拉無 `PCST/MM`；灰燼 `Area` 短距狹口；冥鋼輕防富礦。
- **T3**：`xuanyuan_longzun_v5`、`proxy_cannon_v2`、`bastion_cut`、`Gemini`、`hakimi_v4`
  - 龍尊 v5 慢熱弱快攻；重砲側翼弱標準；堡壘 `Tarjan` 零留守；Gemini 純原生無外掛；哈基米拔光突襲聚兵只剩龜守。
- **硬克制預測 3 組**：
  1. `zerg_v1_reader` 克 `hellfire_hydra_dragon`（快攻打弱快攻龍皇）
  2. `citadel_titan_v2` 克 `white_tiger_hydra`（控場拖玻璃零防）
  3. `void_reaper` 克 `xuanyuan_longzun_v5`（快攻收割慢熱龍尊）
- **BP 先搶**：`hellfire > citadel > void > reader`
- **先 Ban**：`hellfire`、`citadel`、`reader`（防快攻偷龍皇）
- **版本陷阱**：
  - 正向陷阱：`white_tiger_hydra`（紙面玻璃速攻 `PCST` 很強，實際零防弱狹口容易被控場拖死）
  - 反向陷阱：`hakimi_v4`（紙面拔光很弱，龜守狹口可能偷雞）

---

## 二、Claude Sonnet 5.6 盲測（備註：舊角看過 v4.7 實測，非全盲）

- **T0（版本答案 / 必搶必 Ban）**：`xuanyuan_longzun_v6`（`MM`、`Cone`、`PCST`、`MCMF` 齊全，架構又比 v5 精簡）
- **T1（強勢主力 / 泛用首選）**：`xuanyuan_longzun_v5`、`hellfire_hydra_dragon`、`iron_piston`、`citadel_titan_v2`、`void_reaper`
- **T2（陣容對策 / 主場特化）**：`bastion_cut`、`hydra_flow_v3`、`proxy_cannon_v2`、`zerg_v3`、`8bg_v2_waist_lite`、`monk_v7_lite2`、`aegis_lance_v2`、`zerg_v2_meta_v2`
- **T3（偏弱 / 高風險陷阱）**：`white_tiger_hydra`、`zerg_v1_reader`、`Gemini`、`hakimi_v4`
- **最看好 2 隻**：`xuanyuan_longzun_v6`（短板最少）、`hellfire_hydra_dragon`（三勢場＋`Reader`＋近身 `PCST`）
- **最看衰 / 版本陷阱 2 隻**：`white_tiger_hydra`（零防禦易崩）、`hakimi_v4`（突襲聚兵幾乎拆光）
- **五圖各自最想搶**：
  - `rush_open`：`bastion_cut`
  - `standard`：`xuanyuan_longzun_v6`
  - `choke_fort`：`xuanyuan_longzun_v5`
  - `macro_rich`：`citadel_titan_v2`
  - `macro_wide`：`hellfire_hydra_dragon`
- **Patch Notes 最大贏家／輸家**：最大贏家 `iron_piston`（斷腰、抗快攻、供血一起補）；最大輸家 `hakimi_v4`（被拆最多）。

---

## 三、DeepSeek 盲測

- **T0（版本答案／首搶首 Ban）**：`hellfire_hydra_dragon`、`xuanyuan_longzun_v6`、`zerg_v3`
- **T1（主力）**：`citadel_titan_v2`、`iron_piston`、`8bg_v2_waist_lite`、`white_tiger_hydra`、`void_reaper`
- **T2（情境對策／偏科）**：`aegis_lance_v2`、`xuanyuan_longzun_v5`、`zerg_v1_reader`、`proxy_cannon_v2`、`monk_v7_lite2`、`bastion_cut`
- **T3（偏弱／高風險）**：`zerg_v2_meta_v2`、`Gemini`、`hydra_flow_v3`、`hakimi_v4`
- **硬克制預測 3 組**：
  1. `zerg_v1_reader` → `iron_piston` / `xuanyuan_longzun_v5`
  2. `8bg_v2_waist_lite` → `bastion_cut`
  3. `proxy_cannon_v2` → `Gemini`
- **BP 先搶**：`hellfire_hydra_dragon > xuanyuan_longzun_v6 > zerg_v3 > citadel_titan_v2 > iron_piston > 8bg_v2_waist_lite`
- **先 Ban**：`hellfire_hydra_dragon > xuanyuan_longzun_v6 > zerg_v3 > citadel_titan_v2`
- **版本陷阱／暗馬**：
  - 主陷阱：`white_tiger_hydra`（零 `Resv/Def`、弱狹口，翻車風險最高）
  - 暗馬：`Gemini`（純 BFS＋Attack 沒有模組切換失誤點，反而可能穩穩撿場）
  - 次級陷阱：`bastion_cut`、`hydra_flow_v3`

---

## 四、Gemini Helium 盲測

- **T0（版本答案／全方位核心）**：`iron_piston`、`xuanyuan_longzun_v6`
- **T1（一線主力）**：`xuanyuan_longzun_v5`、`hellfire_hydra_dragon`、`hydra_flow_v3`、`citadel_titan_v2`、`void_reaper`
- **T2（特化拼圖）**：`white_tiger_hydra`、`proxy_cannon_v2`、`8bg_v2_waist_lite`、`zerg_v3`、`aegis_lance_v2`、`zerg_v2_meta_v2`
- **T3（下水道／大改受災戶）**：`bastion_cut`、`zerg_v1_reader`、`monk_v7_lite2`、`Gemini`、`hakimi_v4`
- **硬克制預測 3 組**：
  1. `void_reaper` 剋 `hellfire_hydra_dragon`（快攻＋`MM`＋`Cone` 打弱快攻且無 `MM` 的龍皇）
  2. `proxy_cannon_v2` 剋 `white_tiger_hydra`（貼邊隱匿走廊懲罰零防禦後場）
  3. `xuanyuan_longzun_v5` 剋 `zerg_v3`（狹口 4-Ply AB＋`MCMF` 精算洪流）
- **BP 先搶**：`xuanyuan_longzun_v6` ＞ `iron_piston` ＞ `void_reaper`
- **先 Ban**：`iron_piston` ＞ `xuanyuan_longzun_v6` ＞ `void_reaper` / `xuanyuan_longzun_v5`
- **版本陷阱／暗馬**：
  - 版本陷阱：`hellfire_hydra_dragon`（半殘 `PCST`＋無 `MM`＋弱快攻，紙面賣相大於實戰容錯）
  - 版本暗馬：`8bg_v2_waist_lite`（寬大後期少數兼具 `MM+Waist` 的奇襲角）

---

## 五、Gemini Neon 盲測

- **T0（版本絕對核心）**：`xuanyuan_longzun_v6`、`iron_piston`、`xuanyuan_longzun_v5`
- **T1（強勢版本解答）**：`hellfire_hydra_dragon`、`void_reaper`、`citadel_titan_v2`、`white_tiger_hydra`
- **T2（功能型／地形特化）**：`bastion_cut`、`zerg_v3`、`8bg_v2_waist_lite`、`aegis_lance_v2`、`zerg_v1_reader`、`proxy_cannon_v2`、`hydra_flow_v3`
- **T3（版本邊緣／結構弱勢）**：`zerg_v2_meta_v2`、`monk_v7_lite2`、`Gemini`、`hakimi_v4`
- **硬克制預測 3 組**：
  1. `void_reaper` / `bastion_cut` → `xuanyuan_longzun_v5` / `hellfire_hydra_dragon` / `iron_piston`
  2. `xuanyuan_longzun_v5` → `white_tiger_hydra` / `bastion_cut`
  3. `iron_piston` / `citadel_titan_v2` → `zerg_v1_reader` / `void_reaper`
- **BP 先 Ban**：`xuanyuan_longzun_v6` ＞ `iron_piston` ＞ `white_tiger_hydra`
- **BP 先搶**：`longzun_v6` / `iron_piston` ＞ `longzun_v5` ＞ `void_reaper` ＞ `hellfire_hydra_dragon`
- **版本陷阱預測**：
  - 紙面超強易翻車：`hellfire_hydra_dragon`（半殘 `PCST`＋留守收斂，切換期怕速攻）
  - 紙面被砍仍有奇效：`hydra_flow_v3`（移除重裝外掛後單點矛頭輕快）
  - G5 盲選暴斃風險：`white_tiger_hydra`（零 `Resv/Def` 撞到狹口即崩）
