#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build qualitative Character.md (ZERO simulation numbers) + live match stats
(winrate, Pick/Ban/BP rate, map pick rate) from v4/live_match_log.jsonl.
"""
import json
import os
from collections import defaultdict

V4_DIR = os.path.dirname(os.path.abspath(__file__))
BENCH_JSON = os.path.join(V4_DIR, "v4_bench_4800_merged.json")
ROOMS_JSON = os.path.join(V4_DIR, "v4_web", "rooms_state.json")
LIVE_LOG = os.path.join(V4_DIR, "live_match_log.jsonl")
OUT_MD = os.path.join(V4_DIR, "Character.md")

TITLES = {
    "v4_zerg_rush": "噬星惡狼", "v4_zerg_v2": "冥鋼犬", "v4_zerg_v1": "影月蒼狼", "v4_8bg_allin": "光錐盡頭",
    "v4_monk_late": "不動明王", "v4_monk_v6": "第七局神", "v4_monk_fort": "灰燼堡壘", "v4_monk_v5": "守門人",
    "v4_hakimi_assassin": "全能暴君", "v4_chimera": "雙冕奇美拉", "v4_hakimi_v3": "無聲斬", "v4_regicide": "真・弑君者",
    "v4_gpt": "天機", "v4_gemini_kaitu": "雙子開圖", "v4_longzun": "玄淵龍尊", "v4_proxy_cannon": "折躍光砲",
}
MAP_ZH = {
    "rush_open": "開闊快攻", "standard": "標準均衡", "choke_fort": "山脈狹口",
    "macro_rich": "多城富礦", "macro_wide": "寬大後期",
}
MAP_ORDER = ["rush_open", "standard", "choke_fort", "macro_rich", "macro_wide"]


def _load_log() -> dict:
    records = {}
    if not os.path.isfile(LIVE_LOG):
        return records
    with open(LIVE_LOG, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
                key = rec.get("key")
                if key:
                    records[key] = rec
            except Exception:
                continue
    return records


def _save_log(records: dict) -> None:
    with open(LIVE_LOG, "w", encoding="utf-8") as f:
        for key in sorted(records.keys()):
            f.write(json.dumps(records[key], ensure_ascii=False) + "\n")


def room_to_record(rm: dict) -> dict | None:
    if rm.get("phase") not in ("watching", "finished"):
        return None
    matches = list(rm.get("matches") or [])
    if not matches:
        return None
    rid = rm.get("room_id") or ""
    seed = rm.get("seed")
    if not rid or seed is None:
        return None
    if str(rm.get("host_nick") or "").startswith("E2E_"):
        return None
    g5 = rm.get("g5_match")
    if g5:
        g5_copy = dict(g5)
        if "red_wins" not in g5_copy and isinstance(g5_copy.get("red"), int):
            g5_copy["red_wins"] = g5_copy["red"]
            g5_copy["red"] = (rm.get("g5_pick") or {}).get("Red") or g5_copy.get("blue") or ""
        matches.append(g5_copy)
    return {
        "key": f"{rid}:{seed}",
        "room_id": rid,
        "seed": seed,
        "version": "v4.1" if rm.get("enable_v41") else "v4.0",
        "map_slots": rm.get("map_slots") or {},
        "draft": rm.get("draft") or {"Blue": {"bans": [], "picks": []}, "Red": {"bans": [], "picks": []}},
        "matches": [
            {
                "index": m.get("index"),
                "blue": m.get("blue"),
                "red": m.get("red"),
                "winner": m.get("winner"),
                "blue_wins": m.get("blue_wins", 0),
                "red_wins": m.get("red_wins", 0),
            }
            for m in matches
        ],
        "g5_pick": rm.get("g5_pick") or {},
        "pts": rm.get("pts") or {},
        "winner": rm.get("winner"),
    }


def record_room(rm: dict) -> bool:
    rec = room_to_record(rm)
    if not rec:
        return False
    records = _load_log()
    records[rec["key"]] = rec
    _save_log(records)
    build_character_md(records)
    return True


def sync_from_rooms_state() -> int:
    records = _load_log()
    added = 0
    if os.path.isfile(ROOMS_JSON):
        with open(ROOMS_JSON, "r", encoding="utf-8") as f:
            snap = json.load(f)
        if isinstance(snap, dict):
            for rm in snap.values():
                if not isinstance(rm, dict):
                    continue
                rec = room_to_record(rm)
                if rec and rec["key"] not in records:
                    records[rec["key"]] = rec
                    added += 1
    _save_log(records)
    build_character_md(records)
    return len(records)


def _fmt_pct(num: int, den: int) -> str:
    if den <= 0:
        return "—"
    return f"{num / den * 100:.1f}%"


def build_character_md(records: dict | None = None) -> None:
    if records is None:
        records = _load_log()
    bench = json.load(open(BENCH_JSON, encoding="utf-8"))
    h2h = bench["h2h"]

    series_list = list(records.values())
    n_series = len(series_list)

    # Aggregate live stats
    picks = defaultdict(int)
    bans = defaultdict(int)
    match_w = defaultdict(int)
    match_l = defaultdict(int)
    g5_cnt = defaultdict(int)
    map_p = defaultdict(int)
    map_s = defaultdict(int)

    for rec in series_list:
        dr = rec.get("draft") or {}
        for side in ("Blue", "Red"):
            sd = dr.get(side) or {}
            for b in sd.get("bans") or []:
                bans[b] += 1
            for p in sd.get("picks") or []:
                picks[p] += 1
        ms = rec.get("map_slots") or {}
        for i in ("1", "2", "3", "4"):
            sl = ms.get(i) or {}
            if sl.get("primary") in MAP_ZH:
                map_p[sl["primary"]] += 1
            if sl.get("secondary") in MAP_ZH:
                map_s[sl["secondary"]] += 1
        for m in rec.get("matches") or []:
            bn, rn, mw = m.get("blue"), m.get("red"), m.get("winner")
            if m.get("index") == 5:
                if bn:
                    g5_cnt[bn] += 1
                if rn:
                    g5_cnt[rn] += 1
            if mw == "Blue":
                if bn:
                    match_w[bn] += 1
                if rn:
                    match_l[rn] += 1
            elif mw == "Red":
                if rn:
                    match_w[rn] += 1
                if bn:
                    match_l[bn] += 1

    # Stable deterministic order (preserve canonical roster order from TITLES)
    roster_order = list(TITLES.keys())

    lines = [
        "> ⚠️ **注意樣本數！注意樣本數！注意樣本數！**",
        "",
        "# BP Draft Cup v4 — 16 強角色圖鑑（`Character.md`）",
        "",
        "> 本圖鑑**不放置任何模擬勝率或模擬戰績數字**，僅保留定性強弱分級與相剋參考。",
        "> 每個角色最下方的統計為**本機實際對局累積紀錄**（非模擬數據，由 `update_character_md.py` 自動更新）。",
        "",
        "---",
        "",
    ]

    # Map ranking lookup solely for qualitative bucketing (NO numbers written!)
    by_bot = {r["bot"]: r for r in bench["ranking"]}
    for bot in roster_order:
        r = by_bot[bot]
        title = TITLES[bot]
        buckets = {"ss": [], "s": [], "n": [], "w": [], "ww": []}
        for mt in MAP_ORDER:
            bw, bl = r["by_map"][mt]
            pct = bw / max(1, bw + bl) * 100
            item = MAP_ZH[mt]
            if pct > 70:
                buckets["ss"].append(item)
            elif pct >= 55:
                buckets["s"].append(item)
            elif pct >= 45:
                buckets["n"].append(item)
            elif pct >= 30:
                buckets["w"].append(item)
            else:
                buckets["ww"].append(item)

        opps = []
        for ob, (ow, ol) in h2h[bot].items():
            opps.append((ow / max(1, ow + ol) * 100, ow, ol, ob))
        opps.sort(key=lambda x: (-x[0], -x[1], x[3]))
        best = [f"**{TITLES[ob]}** `{ob}`" for _, _, _, ob in opps[:2]]
        worst = [f"**{TITLES[ob]}** `{ob}`" for _, _, _, ob in opps[-2:][::-1]]
        fmt = lambda arr: "、".join(arr) if arr else "無"

        p_c = picks[bot]
        b_c = bans[bot]
        bp_c = p_c + b_c
        w_c = match_w[bot]
        l_c = match_l[bot]
        g_tot = w_c + l_c
        g5_c = g5_cnt[bot]

        lines += [
            f"## {title}（`{bot}`）",
            f"- **極善於**：{fmt(buckets['ss'])}",
            f"- **善於**：{fmt(buckets['s'])}",
            f"- **普通**：{fmt(buckets['n'])}",
            f"- **劣勢**：{fmt(buckets['w'])}",
            f"- **極劣勢**：{fmt(buckets['ww'])}",
            f"- **優勢對局（推薦追打）**：{fmt(best)}",
            f"- **劣勢對局（建議避開／Ban）**：{fmt(worst)}",
            f"- **實戰紀錄（{n_series} 場系列賽）**：勝率 **{_fmt_pct(w_c, g_tot)}**（{w_c}勝–{l_c}敗）｜Pick 率 **{_fmt_pct(p_c, n_series)}**（{p_c}/{n_series}）｜Ban 率 **{_fmt_pct(b_c, n_series)}**（{b_c}/{n_series}）｜BP 率 **{_fmt_pct(bp_c, n_series)}**（{bp_c}/{n_series}）｜G5 出場 {g5_c} 次",
            "",
        ]

    total_p_slots = sum(map_p.values())
    total_s_slots = sum(map_s.values())
    total_slots = total_p_slots + total_s_slots
    lines += [
        "---",
        "",
        f"## 地圖實戰選擇率（共 {n_series} 場系列賽）",
        "",
        "| 地形 | 主圖 50% 次數（占比） | 次圖 30% 次數（占比） | 總選擇次數（占比） |",
        "| :--- | :---: | :---: | :---: |",
    ]
    for mt in MAP_ORDER:
        mp = map_p[mt]
        ms = map_s[mt]
        mtot = mp + ms
        lines.append(
            f"| **{MAP_ZH[mt]}** (`{mt}`) | {mp}（{_fmt_pct(mp, total_p_slots)}） | {ms}（{_fmt_pct(ms, total_s_slots)}） | {mtot}（{_fmt_pct(mtot, total_slots)}） |"
        )

    lines += [
        "",
        "> ⚠️ **注意樣本數！注意樣本數！注意樣本數！**",
        "",
    ]

    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    n = sync_from_rooms_state()
    print(f"Updated Character.md from {n} live series record(s).")
