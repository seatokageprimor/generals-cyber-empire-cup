"""BP Budget-Cap Draft Arena for generals-ai-16 (internal special format).

Rules (v3.0 — LoL-style BP + Budget Cap + Blind Order + Mutual Slot Ban + 4x BO11):
- 5 Tiers & Costs (25 bots):
    S (7): 6 | A (5): 4 | B (5): 3 | C (4): 2 | D (4): 1
- Budget: 16 per team, pick 5 bots total (1$ overdraft allowed on slot 5 -> opponent starts +1 match pt; double overdraft cancels to 0:0)
- BP Sequence:
    Ban 1:  Blue 1 -> Red 1
    Pick 1: Blue 1 -> Red 2 -> Blue 2 -> Red 1
    Ban 2:  Red 1  -> Blue 1  (cannot ban same pool as own Ban 1; pool remaining must be > 2)
    Pick 2: Red 1  -> Blue 2 -> Red 1
- Blind Order & Mutual Ban:
    Each side orders picks 1..5, then both simultaneously TRUE-BLIND ban a slot 1..5.
- Matchup:
    Remaining 4 bots keep relative order -> 1v1, 2v2, 3v3, 4v4, each BO11 (first to 6 wins).
    First to 3 points stops immediately. NO Match 5!
    If tied (2-2) -> Tiebreak cascade:
      1) Total games won (小分)
      2) Fewer games lost (負分較少)
      3) Faster average winning steps (勝局平均步數較短)
      4) Sudden-death BO1 between the two blind-banned bots!
"""

import argparse
import json
import os
import random
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import generals_arena as ga
import ladder

TIERS = {
    "S": (6, [
        "hakimi_chimera_b", "hakimi_bot_v4", "zergling_12d_v2", "zergling_12d_v3",
        "protoss_8bg_v2", "monk_bot_v7", "monk_bot_v6",
    ]),
    "A": (4, [
        "hakimi_bot_v3", "GPT", "zergling_12d_bot", "monk_bot_v5", "regicide",
    ]),
    "B": (3, [
        "monk_bot_v4", "Gemini", "protoss_8bg_se", "proxy_cannon", "xuanyuan_longzun_v5",
    ]),
    "C": (2, [
        "claude_bot", "hakimi_bot_v2", "monk_v7_lite", "zergling_12d_se",
    ]),
    "D": (1, [
        "GLM", "Kimi", "Claude", "DeepSeek",
    ]),
}

BUDGET = 16
TEAM_SIZE = 5
# BO11 home-court P0 pattern (False = Blue is P0, True = Red is P0) — NBA 2-2-1-1-1-1-1-1-1
BO11_SWAP = [False, False, True, True, False, True, False, True, False, True, False]

BOT_META = {}
for tier, (cost, names) in TIERS.items():
    for n in names:
        BOT_META[n] = {"tier": tier, "cost": cost}


BP_BOTS_DIR = os.path.join(ROOT, "bp_bots")


def resolve_registry_by_name():
    reg = ladder.discover_bots()
    by_name = {}
    for bid, info in reg.items():
        info = dict(info)
        bp_override = os.path.join(BP_BOTS_DIR, f"{info['name']}.py")
        if os.path.isfile(bp_override):
            info["path"] = bp_override
        by_name[info["name"]] = info
    return by_name


def pool_remaining(tier, available):
    return [n for n in available if BOT_META[n]["tier"] == tier]


def legal_bans(available, own_prev_ban_tiers):
    res = []
    for tier in ("S", "A", "B", "C", "D"):
        if tier in own_prev_ban_tiers:
            continue
        rem = pool_remaining(tier, available)
        if len(rem) > 2:  # rule: <= 2 remaining in a pool cannot be banned
            res.extend(rem)
    return res


def legal_picks(available, budget_left, slots_left):
    if slots_left <= 0:
        return []
    # Keep at least 0 budget entering slot 5; on slot 5, allow 1$ overdraft (costs -1 pt at start)
    if slots_left == 1:
        max_spend = max(1, budget_left) if budget_left == 0 else budget_left
    else:
        max_spend = budget_left - (slots_left - 2) * 1  # allows hitting 0$ after slot 4
    cands = [n for n in available if BOT_META[n]["cost"] <= max_spend]
    return cands


def ai_choose_ban(candidates, rng):
    # Prioritize banning higher tiers (S > A > B > C > D) with light randomness
    tier_rank = {"S": 0, "A": 1, "B": 2, "C": 3, "D": 4}
    best_rank = min(tier_rank[BOT_META[n]["tier"]] for n in candidates)
    top = [n for n in candidates if tier_rank[BOT_META[n]["tier"]] == best_rank]
    return rng.choice(top)


def ai_choose_pick(candidates, budget_left, slots_left, rng):
    # Prefer balanced high-value picks that spend budget cleanly
    # Score = cost (want strong units) + slight noise; try not to waste budget
    if slots_left == 1:
        max_cost = max(BOT_META[n]["cost"] for n in candidates)
        best = [n for n in candidates if BOT_META[n]["cost"] == max_cost]
        return rng.choice(best)
    # Mix of aggressive dual-S and balanced builds
    scored = []
    for n in candidates:
        c = BOT_META[n]["cost"]
        # Favor spending ~budget/slots on average
        target = budget_left / slots_left
        # Strong bonus for S/A if affordable
        bonus = 1.4 if c == 5 else (1.1 if c == 4 else (0.7 if c == 3 else (0.2 if c == 2 else 0.0)))
        diff_pen = abs(c - target) * 0.25
        scored.append((bonus - diff_pen + rng.random() * 0.65, n))
    scored.sort(reverse=True)
    return scored[0][1]


def run_bp_draft(rng, coach_blue="ai", coach_red="ai"):
    available = [n for _, (_, names) in TIERS.items() for n in names]
    state = {
        "Blue": {"picks": [], "bans": [], "ban_tiers": set(), "budget": BUDGET},
        "Red": {"picks": [], "bans": [], "ban_tiers": set(), "budget": BUDGET},
    }
    log = []

    def do_ban(side, round_lbl):
        cands = legal_bans(available, state[side]["ban_tiers"])
        if not cands:
            log.append(f"  [{round_lbl}] {side} Ban: (NO LEGAL BAN — all pools <= 2 or already banned)")
            return
        pick = ai_choose_ban(cands, rng)
        t = BOT_META[pick]["tier"]
        available.remove(pick)
        state[side]["bans"].append(pick)
        state[side]["ban_tiers"].add(t)
        rem_cnt = len(pool_remaining(t, available))
        log.append(f"  [{round_lbl}] {side} BAN  `{pick}` ({t}, {BOT_META[pick]['cost']}$) -> {t} pool left: {rem_cnt}")

    def do_pick(side, round_lbl):
        slots_left = TEAM_SIZE - len(state[side]["picks"])
        cands = legal_picks(available, state[side]["budget"], slots_left)
        pick = ai_choose_pick(cands, state[side]["budget"], slots_left, rng)
        t = BOT_META[pick]["tier"]
        cost = BOT_META[pick]["cost"]
        available.remove(pick)
        state[side]["picks"].append(pick)
        state[side]["budget"] -= cost
        log.append(f"  [{round_lbl}] {side} PICK `{pick}` ({t}, {cost}$) | budget left: {state[side]['budget']}$")

    # Round 1 Ban: Blue 1 -> Red 1
    do_ban("Blue", "Ban 1")
    do_ban("Red", "Ban 1")
    # Round 1 Pick: Blue 1 -> Red 2 -> Blue 2 -> Red 1
    for side in ("Blue", "Red", "Red", "Blue", "Blue", "Red"):
        do_pick(side, "Pick 1")
    # Round 2 Ban: Blue 1 -> Red 1
    do_ban("Blue", "Ban 2")
    do_ban("Red", "Ban 2")
    # Round 2 Pick: Red 1 -> Blue 2 -> Red 1
    for side in ("Red", "Blue", "Blue", "Red"):
        do_pick(side, "Pick 2")

    return state, log


def blind_order_and_mutual_ban(state, rng):
    """Both sides secretly order 1..5, then simultaneously TRUE-BLIND ban a slot number 1..5."""
    orders = {}
    for side in ("Blue", "Red"):
        picks = list(state[side]["picks"])
        rng.shuffle(picks)
        orders[side] = picks

    # TRUE BLIND SLOT BAN: attacker does NOT see defender's slot assignments!
    # Just picks a slot index 0..4 to guess where the opponent hid their ace.
    banned_slot = {
        "Red": rng.randint(0, TEAM_SIZE - 1),   # Blue guesses Red's slot 1..5
        "Blue": rng.randint(0, TEAM_SIZE - 1),  # Red guesses Blue's slot 1..5
    }

    lineup = {}
    banned_bot = {}
    for side in ("Blue", "Red"):
        bi = banned_slot[side]
        banned_bot[side] = orders[side][bi]
        lineup[side] = [n for i, n in enumerate(orders[side]) if i != bi]

    return orders, banned_slot, banned_bot, lineup


def run_bo11_match(blue_name, red_name, by_name, seed_start, season_maps):
    cls_b, _ = ga.load_bot_class(by_name[blue_name]["path"])
    cls_r, _ = ga.load_bot_class(by_name[red_name]["path"])
    wb = wr = 0
    games_log = []
    cur_seed = seed_start
    map_rng = random.Random(seed_start + 999)
    map_order = map_rng.sample(season_maps, min(len(season_maps), 15)) if season_maps else None
    g_idx = 0
    while wb < 6 and wr < 6 and g_idx < 15:
        swap = BO11_SWAP[g_idx % len(BO11_SWAP)]
        m_cfg = map_order[g_idx % len(map_order)] if map_order else None
        board = ladder.map_to_board(m_cfg) if m_cfg is not None else None
        p0_name = red_name if swap else blue_name
        res = ga.run_game(cls_b, cls_r, cur_seed, swap=swap, enforce_time=True, board=board)
        wa = res.get("winner_is_a")
        if wa is True:
            winner_side = "Blue"
        elif wa is False:
            winner_side = "Red"
        else:
            winner_side = "Draw"
        if winner_side == "Blue":
            wb += 1
        elif winner_side == "Red":
            wr += 1
        games_log.append({
            "g": g_idx + 1,
            "seed": cur_seed,
            "p0": p0_name,
            "winner": blue_name if winner_side == "Blue" else (red_name if winner_side == "Red" else "Draw"),
            "steps": res.get("steps", 0),
            "map_id": m_cfg["id"] if m_cfg else "random",
            "score": f"{wb}-{wr}",
        })
        cur_seed += 1
        g_idx += 1
    match_winner = "Blue" if wb > wr else ("Red" if wr > wb else "Draw")
    return match_winner, wb, wr, games_log, cur_seed


def main():
    ap = argparse.ArgumentParser(description="BP Budget-Cap Draft Arena (BO11)")
    ap.add_argument("--seed", type=int, default=400000)
    ap.add_argument("--out", default="bp_demo")
    args = ap.parse_args()

    t0 = time.time()
    rng = random.Random(args.seed)
    by_name = resolve_registry_by_name()

    # Draw 30 random maps from map_pool_100.json (uniform random)
    maps = ladder.load_map_library(os.path.join(ROOT, "map_pool_100.json"))
    drawn_30 = rng.sample(maps, min(30, len(maps)))
    type_cnt_30 = defaultdict(int)
    for m in drawn_30:
        type_cnt_30[m["type"]] += 1

    # Map Ban Phase: Blue & Red alternate banning 5 maps each
    # Own duplicate is disallowed; banning a map the OPPONENT already banned = empty/wasted ban
    banned_by_side = {"Blue": set(), "Red": set()}
    banned_map_ids = set()
    map_ban_log = []
    drawn_ids = [m["id"] for m in drawn_30]
    for r_idx in range(5):
        for side in ("Blue", "Red"):
            opp = "Red" if side == "Blue" else "Blue"
            own_pool = [mid for mid in drawn_ids if mid not in banned_by_side[side]]
            pick_id = rng.choice(own_pool)
            banned_by_side[side].add(pick_id)
            if pick_id in banned_by_side[opp]:
                map_ban_log.append(f"  [MapBan {r_idx+1}] {side} BAN `{pick_id}` -> **(撞到對方已 Ban・空 Ban!)**")
            else:
                banned_map_ids.add(pick_id)
                mtype = next(m["type"] for m in drawn_30 if m["id"] == pick_id)
                map_ban_log.append(f"  [MapBan {r_idx+1}] {side} BAN `{pick_id}` ({mtype})")
    season_maps = [m for m in drawn_30 if m["id"] not in banned_map_ids]
    type_cnt_final = defaultdict(int)
    for m in season_maps:
        type_cnt_final[m["type"]] += 1

    lines = []
    lines.append("# BP Budget-Cap Draft Arena — Demo Match")
    lines.append("")
    lines.append(f"- Seed: `{args.seed}` | Budget: `{BUDGET}` | Team size: `{TEAM_SIZE}` | Format: `4× BO11` (first to 6; `2:2` tiebreak by small score)")
    lines.append("")
    lines.append("## 0. Map Pool Draw (30/100) & Map Ban Phase (5 each, alternating)")
    lines.append(f"- Drawn 30/100: `{dict(sorted(type_cnt_30.items()))}`")
    for ml in map_ban_log:
        print(ml)
        lines.append(ml)
    lines.append(f"- Active pool ({len(season_maps)} maps): `{dict(sorted(type_cnt_final.items()))}`")
    lines.append("")
    lines.append("## 1. Draft Log (LoL BP Sequence)")
    state, draft_log = run_bp_draft(rng)
    for l in draft_log:
        print(l)
        lines.append(l)

    lines.append("")
    lines.append("## 2. Blind Order (1–5) & TRUE-BLIND Mutual Slot Ban")
    orders, banned_slot, banned_bot, lineup = blind_order_and_mutual_ban(state, rng)
    overdraft = {
        side: max(0, -state[side]["budget"]) for side in ("Blue", "Red")
    }
    for side in ("Blue", "Red"):
        spent = BUDGET - state[side]["budget"]
        od_tag = f" [OVERDRAFT {overdraft[side]}$ -> opponent starts +{overdraft[side]} pt!]" if overdraft[side] else ""
        hdr = f"### {side} Team (spent `{spent}/{BUDGET}$`){od_tag}"
        print("\n" + hdr)
        lines.append(hdr)
        for i, n in enumerate(orders[side]):
            mark = " **[BLIND-BANNED]**" if i == banned_slot[side] else ""
            row = f"- #{i+1} `{n}` ({BOT_META[n]['tier']}, {BOT_META[n]['cost']}$){mark}"
            print(row)
            lines.append(row)

    print(f"\nBlind guesses: Blue banned Red `#{banned_slot['Red']+1}` | Red banned Blue `#{banned_slot['Blue']+1}`")
    lines.append(f"\n- Blind guesses: Blue banned Red **`#{banned_slot['Red']+1}`** (`{banned_bot['Red']}`) | Red banned Blue **`#{banned_slot['Blue']+1}`** (`{banned_bot['Blue']}`)")

    lines.append("")
    lines.append("## 3. Match Results (BO11, first to 6 wins)")
    print("\n=== BO11 MATCHES ===")
    cur_seed = args.seed + 1000
    pts_b = max(0, overdraft["Red"] - overdraft["Blue"])
    pts_r = max(0, overdraft["Blue"] - overdraft["Red"])
    if pts_b != 0 or pts_r != 0:
        print(f"Starting score (overdraft bonus to opponent): Blue {pts_b} : Red {pts_r}")
        lines.append(f"- Starting score (overdraft bonus to opponent): **Blue `{pts_b}` : Red `{pts_r}`**")

    gw_b = gw_r = gl_b = gl_r = 0
    win_steps_b, win_steps_r = [], []

    for idx in range(4):
        if pts_b >= 3 or pts_r >= 3:
            break
        bn = lineup["Blue"][idx]
        rn = lineup["Red"][idx]
        mw, wb, wr, glog, cur_seed = run_bo11_match(bn, rn, by_name, cur_seed, season_maps)
        gw_b += wb; gl_b += wr
        gw_r += wr; gl_r += wb
        for g in glog:
            if g["winner"] == bn:
                win_steps_b.append(g["steps"])
            elif g["winner"] == rn:
                win_steps_r.append(g["steps"])
        if mw == "Blue": pts_b += 1
        elif mw == "Red": pts_r += 1
        summary = f"### Match {idx+1}: Blue `{bn}` ({BOT_META[bn]['tier']}) vs Red `{rn}` ({BOT_META[rn]['tier']}) -> **{mw}** `{wb}-{wr}` (Series: **{pts_b}-{pts_r}** | Games: `{gw_b}-{gw_r}`)"
        print(summary)
        lines.append(summary)
        for g in glog:
            lines.append(f"- G{g['g']} (P0=`{g['p0']}`, map=`{g['map_id']}`): **`{g['winner']}`** ({g['steps']}st) [{g['score']}]")
        lines.append("")

    # Tiebreak cascade if tied (e.g. 2-2) — NO Match 5 BO11!
    tiebreak_note = ""
    if pts_b < 3 and pts_r < 3 and pts_b == pts_r:
        avg_b = sum(win_steps_b) / len(win_steps_b) if win_steps_b else 9999.0
        avg_r = sum(win_steps_r) / len(win_steps_r) if win_steps_r else 9999.0
        if gw_b != gw_r:
            champ = "BLUE" if gw_b > gw_r else "RED"
            tiebreak_note = f" (Tiebreak ① 小分: Blue `{gw_b}` vs Red `{gw_r}`)"
        elif gl_b != gl_r:
            champ = "BLUE" if gl_b < gl_r else "RED"
            tiebreak_note = f" (Tiebreak ② 負分較少: Blue `{gl_b}` vs Red `{gl_r}`)"
        elif abs(avg_b - avg_r) > 1e-6:
            champ = "BLUE" if avg_b < avg_r else "RED"
            tiebreak_note = f" (Tiebreak ③ 勝局平均步數較快: Blue `{avg_b:.1f}` vs Red `{avg_r:.1f}`)"
        else:
            # Final fallback: sudden-death BO1 between the two blind-banned bots
            bn, rn = banned_bot["Blue"], banned_bot["Red"]
            m_cfg = season_maps[0] if season_maps else None
            board = ladder.map_to_board(m_cfg) if m_cfg is not None else None
            cls_b, _ = ga.load_bot_class(by_name[bn]["path"])
            cls_r, _ = ga.load_bot_class(by_name[rn]["path"])
            res = ga.run_game(cls_b, cls_r, cur_seed, swap=False, enforce_time=True, board=board)
            wa = res.get("winner_is_a")
            champ = "BLUE" if wa is True else ("RED" if wa is False else "DRAW")
            tiebreak_note = f" (Tiebreak ④ 驟死 BO1 `{bn}` vs `{rn}` -> **{champ}**)"
        print(f"=== TIEBREAK{tiebreak_note} ===")
        lines.append(f"### Tiebreak{tiebreak_note}")
        lines.append("")
    else:
        champ = "BLUE" if pts_b > pts_r else ("RED" if pts_r > pts_b else "DRAW")

    final_line = f"## WINNER: **{champ}** (`{pts_b}-{pts_r}` | Games `{gw_b}-{gw_r}`{tiebreak_note}, elapsed `{time.time()-t0:.1f}s`)"
    print("\n" + final_line)
    lines.append(final_line)

    out_dir = os.path.join(ROOT, args.out)
    os.makedirs(out_dir, exist_ok=True)
    rep = os.path.join(out_dir, "report.md")
    with open(rep, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"Saved: {rep}")


if __name__ == "__main__":
    main()
