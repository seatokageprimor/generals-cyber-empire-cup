#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ladder.py - Persistent Elo & Bradley-Terry ladder for generals-ai-16.

Zero external dependencies (stdlib only). Safe on Windows spawn multiprocessing.
Stores match logs in ladder/matches.jsonl, snapshot in ladder/state.json,
and Markdown leaderboard in ladder/leaderboard.md.

Usage:
  python ladder.py init --pool active --rounds 4 --games-per-pair 8 --workers 4
  python ladder.py climb --rounds 3 --games-per-pair 8 --workers 4
  python ladder.py calibrate custom_bots/my_new_bot.py --opponents 5 --games-per-pair 8
  python ladder.py standings
"""
import argparse
import concurrent.futures
import datetime as dt
import json
import math
import os
import random
import sys
import time
from collections import defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import generals_arena as ga  # noqa: E402

LADDER_DIR = os.path.join(ROOT, "ladder")
MATCHES_FILE = os.path.join(LADDER_DIR, "matches.jsonl")
STATE_FILE = os.path.join(LADDER_DIR, "state.json")
BOARD_MD_FILE = os.path.join(LADDER_DIR, "leaderboard.md")
SEASON_MAPS_FILE = os.path.join(LADDER_DIR, "season_maps.json")


def set_ladder_dir(name):
    global LADDER_DIR, MATCHES_FILE, STATE_FILE, BOARD_MD_FILE, SEASON_MAPS_FILE
    LADDER_DIR = name if os.path.isabs(name) else os.path.join(ROOT, name)
    MATCHES_FILE = os.path.join(LADDER_DIR, "matches.jsonl")
    STATE_FILE = os.path.join(LADDER_DIR, "state.json")
    BOARD_MD_FILE = os.path.join(LADDER_DIR, "leaderboard.md")
    SEASON_MAPS_FILE = os.path.join(LADDER_DIR, "season_maps.json")


def map_to_board(m):
    return (m["W"], m["H"], m["terrain"], m["army"], [tuple(g) for g in m["generals"]])


def load_map_library(path):
    p = path if os.path.isabs(path) else os.path.join(ROOT, path)
    with open(p, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data["maps"]


def draw_season_maps(pool_path, count, seed):
    maps = load_map_library(pool_path)
    rng = random.Random(seed)
    k = min(count, len(maps))
    chosen = rng.sample(maps, k)  # pure uniform random draw, no per-type quota
    ensure_dir()
    with open(SEASON_MAPS_FILE, "w", encoding="utf-8") as f:
        json.dump({"source": pool_path, "count": len(chosen), "draw_seed": seed, "maps": chosen}, f, ensure_ascii=False)
    type_counts = defaultdict(int)
    for m in chosen:
        type_counts[m["type"]] += 1
    print(f"Season map pool drawn ({len(chosen)}/{len(maps)} uniform random): {dict(sorted(type_counts.items()))}")
    return chosen


def load_season_maps(override_pool=None):
    if override_pool:
        return load_map_library(override_pool)
    if os.path.exists(SEASON_MAPS_FILE):
        with open(SEASON_MAPS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)["maps"]
    return None


ARCHETYPE_MAP = {
    # Rush (3)
    "custom:zergling_12d_bot": "rush",
    "custom:zergling_12d_v2": "rush",
    "custom:zergling_12d_v3": "rush",
    # Timing (2)
    "custom:protoss_8bg_v1": "timing",
    "custom:protoss_8bg_v2": "timing",
    # Assassin / Flank (3 in balanced, all hakimi mapped)
    "custom:hakimi_bot": "assassin",
    "custom:hakimi_bot_v2": "assassin",
    "custom:hakimi_bot_v3": "assassin",
    "custom:hakimi_bot_v4": "assassin",
    "custom:hakimi_chimera": "assassin",
    "custom:hakimi_chimera_b": "assassin",
    # Macro (3 in balanced, all monk mapped)
    "custom:monk_bot_v2": "macro",
    "custom:monk_bot_v3": "macro",
    "custom:monk_bot_v4": "macro",
    "custom:monk_bot_v5": "macro",
    "custom:monk_bot_v6": "macro",
    "custom:monk_bot_v7": "macro",
}

BALANCED_POOL = [
    # Rush (3)
    "custom:zergling_12d_bot",
    "custom:zergling_12d_v2",
    "custom:zergling_12d_v3",
    # Timing (2)
    "custom:protoss_8bg_v1",
    "custom:protoss_8bg_v2",
    # Assassin (3)
    "custom:hakimi_bot_v3",
    "custom:hakimi_bot_v4",
    "custom:hakimi_chimera_b",
    # Macro (3)
    "custom:monk_bot_v5",
    "custom:monk_bot_v6",
    "custom:monk_bot_v7",
    # Official (3)
    "official:GPT",
    "official:Gemini",
    "official:Grok",
]


def get_archetype(bot_id):
    if bot_id in ARCHETYPE_MAP:
        return ARCHETYPE_MAP[bot_id]
    if bot_id.startswith("official:"):
        return "official"
    return "other"

ACTIVE_CUSTOM = [
    "zergling_12d_v3",
    "hakimi_bot_v4",
    "protoss_8bg_v2",
    "monk_bot_v7",
    "monk_bot_v6",
    "claude_bot",
    "tokage_bot",
    "muse_bot",
]
ACTIVE_OFFICIAL = [
    "GPT",
    "Gemini",
    "Grok",
    "Muse",
    "Claude",
    "DeepSeek",
    "Qwen",
    "GLM",
]

BASE_ELO = 1500.0


def ensure_dir():
    os.makedirs(LADDER_DIR, exist_ok=True)


def discover_bots():
    """Return dict: bot_id -> {id, name, group, path}."""
    registry = {}
    for group, subdir in (("official", "bots"), ("custom", "custom_bots")):
        d = os.path.join(ROOT, subdir)
        if not os.path.isdir(d):
            continue
        for fname in sorted(os.listdir(d)):
            if not fname.endswith(".py") or fname.startswith("_"):
                continue
            name = fname[:-3]
            bot_id = f"{group}:{name}"
            registry[bot_id] = {
                "id": bot_id,
                "name": name,
                "group": group,
                "path": os.path.join(d, fname),
            }
    return registry


DROP_FOR_TOP30 = {
    "custom:tokage_bot",
    "custom:monk_bot_v3",
    "custom:muse_bot",
    "custom:hakimi_bot",
    "custom:hakimi_chimera",
    "custom:monk_bot_v2",
}


def resolve_pool(pool_name, registry):
    if pool_name == "all":
        return sorted(registry.keys())
    if pool_name == "top30":
        return sorted(k for k in registry.keys() if k not in DROP_FOR_TOP30)
    if pool_name == "official":
        return sorted(k for k, v in registry.items() if v["group"] == "official")
    if pool_name == "custom":
        return sorted(k for k, v in registry.items() if v["group"] == "custom")
    if pool_name == "balanced":
        return [k for k in BALANCED_POOL if k in registry]
    if pool_name == "active":
        ids = []
        for n in ACTIVE_CUSTOM:
            k = f"custom:{n}"
            if k in registry:
                ids.append(k)
        for n in ACTIVE_OFFICIAL:
            k = f"official:{n}"
            if k in registry:
                ids.append(k)
        return ids
    raise SystemExit(f"Unknown pool: {pool_name}")


def resolve_bot_spec(spec, registry):
    """Resolve a bot id, filename, or absolute/relative path into registry entry."""
    if spec in registry:
        return registry[spec]
    for k, v in registry.items():
        if v["name"].lower() == spec.lower():
            return v
    cand = spec if os.path.isabs(spec) else os.path.join(ROOT, spec)
    cand = os.path.abspath(cand)
    if os.path.exists(cand) and cand.endswith(".py"):
        rel = os.path.relpath(cand, ROOT).replace("\\", "/")
        group = "custom"
        if rel.startswith("bots/"):
            group = "official"
        name = os.path.splitext(os.path.basename(cand))[0]
        bot_id = f"{group}:{name}"
        return {"id": bot_id, "name": name, "group": group, "path": cand}
    raise SystemExit(f"Bot not found: {spec}")


def load_matches():
    if not os.path.exists(MATCHES_FILE):
        return []
    out = []
    with open(MATCHES_FILE, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            out.append(json.loads(line))
    return out


def append_matches(records):
    ensure_dir()
    with open(MATCHES_FILE, "a", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _run_batch_worker(task):
    """Top-level worker safe for Windows spawn multiprocessing.
    Modes:
      - 'bo3-coin': First-to-2 BO3, coin flip for G1 P0, loser chooses P0 next game, fresh random map seed every game.
      - 'fixed': Legacy fixed-length schedule with alternating swap pairs.
    """
    mode = "fixed"
    map_choices = None
    if len(task) == 6:
        a_info, b_info, seeds, games_per_pair, mode, map_choices = task
    elif len(task) == 5:
        a_info, b_info, seeds, games_per_pair, mode = task
    elif len(task) == 4:
        a_info, b_info, seeds, games_per_pair = task
    else:
        a_info, b_info, seeds = task
        games_per_pair = len(seeds) * 2
    cls_a, _ = ga.load_bot_class(a_info["path"])
    cls_b, _ = ga.load_bot_class(b_info["path"])
    results = []

    def play_one(seed, swap, map_obj=None):
        board = map_to_board(map_obj) if map_obj is not None else None
        r = ga.run_game(cls_a, cls_b, seed, swap=swap, enforce_time=True, board=board)
        a_pid = r["a_pid"]
        b_pid = 1 - a_pid
        sa = r["stats"][a_pid]
        sb = r["stats"][b_pid]
        w = r["winner_is_a"]
        res_str = "D" if w is None else ("A" if w else "B")
        rec = {
            "ts": dt.datetime.now().isoformat(timespec="seconds"),
            "a": a_info["id"],
            "b": b_info["id"],
            "seed": seed,
            "swap": swap,
            "winner": res_str,
            "steps": r["steps"],
            "reason": r["reason"],
            "a_err": sa["errors"],
            "a_ot": sa["overtime"],
            "a_ill": sa["illegal"],
            "a_tmax_ms": round(sa["t_max"] * 1000.0, 2),
            "b_err": sb["errors"],
            "b_ot": sb["overtime"],
            "b_ill": sb["illegal"],
            "b_tmax_ms": round(sb["t_max"] * 1000.0, 2),
        }
        if map_obj is not None:
            rec["map_id"] = map_obj["id"]
            rec["map_type"] = map_obj["type"]
        results.append(rec)
        return res_str

    if mode == "bo3-coin":
        rng = random.Random(seeds[0] * 1009 + 17)
        # Coin flip decides G1 P0 (swap=False -> A is P0, swap=True -> B is P0)
        swap = bool(rng.randrange(2))
        wins_a = wins_b = 0
        for s_idx, seed in enumerate(seeds):
            m_obj = map_choices[s_idx % len(map_choices)] if map_choices else None
            res_str = play_one(seed, swap, m_obj)
            if res_str == "A":
                wins_a += 1
                # Loser (B) picks P0 for next game
                swap = True
            elif res_str == "B":
                wins_b += 1
                # Loser (A) picks P0 for next game
                swap = False
            else:
                # Draw: flip coin again
                swap = bool(rng.randrange(2))
            if wins_a >= 2 or wins_b >= 2:
                break
        return results

    # Legacy fixed schedule
    schedule = []
    if games_per_pair % 2 == 0:
        for seed in seeds:
            schedule.append((seed, False))
            schedule.append((seed, True))
    else:
        base_swaps = [False, True] * (games_per_pair // 2)
        extra_swap = bool(seeds[0] % 2)
        base_swaps.append(extra_swap)
        for idx, sw in enumerate(base_swaps):
            schedule.append((seeds[idx % len(seeds)], sw))

    for seed, swap in schedule:
        play_one(seed, swap)
    return results


def expected_score(ra, rb):
    return 1.0 / (1.0 + 10.0 ** ((rb - ra) / 400.0))


def compute_bradley_terry(bot_ids, pair_wins, iters=200):
    """
    Order-independent MLE Bradley-Terry ratings anchored so mean = BASE_ELO.
    Includes a tiny virtual draw prior (0.25) to keep undefeated/winless bots finite.
    """
    if not bot_ids:
        return {}
    strength = {b: 1.0 for b in bot_ids}
    wins_total = defaultdict(float)
    matches = defaultdict(lambda: defaultdict(float))
    for (a, b), w in pair_wins.items():
        if a in strength and b in strength:
            wins_total[a] += w
            matches[a][b] += w
            matches[b][a] += w
    # Virtual prior against average opponent
    prior = 0.25
    for b in bot_ids:
        wins_total[b] += prior * 0.5
    for _ in range(iters):
        new_s = {}
        for i in bot_ids:
            denom = prior / (strength[i] + 1.0)
            for j, n_ij in matches[i].items():
                denom += n_ij / (strength[i] + strength[j])
            new_s[i] = max(1e-6, wins_total[i] / max(denom, 1e-9))
        # Normalize geometric mean = 1.0
        log_mean = sum(math.log(v) for v in new_s.values()) / len(new_s)
        scale = math.exp(log_mean)
        for i in bot_ids:
            strength[i] = new_s[i] / scale
    # Convert to Elo scale: 400 * log10(strength) + BASE_ELO
    raw = {b: BASE_ELO + 400.0 * math.log10(strength[b]) for b in bot_ids}
    avg = sum(raw.values()) / len(raw)
    return {b: raw[b] - avg + BASE_ELO for b in bot_ids}


def compute_glicko2(bot_ids, matches, tau=0.5, rating_period=300):
    """
    Standard Glicko-2 (Mark Glickman) over sequential rating periods.
    Returns dict: bot_id -> (mu, rd, vol) on the familiar Elo scale (mean~1500).
    """
    SCALE = 173.7178
    state = {b: (0.0, 350.0 / SCALE, 0.06) for b in bot_ids}

    def g(phi):
        return 1.0 / math.sqrt(1.0 + 3.0 * phi * phi / (math.pi * math.pi))

    def E(mu, mu_j, phi_j):
        return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, g(phi_j) * (mu - mu_j)))))

    # Process matches in chronological rating periods for clean RD shrinkage
    for start in range(0, len(matches), rating_period):
        chunk = matches[start:start + rating_period]
        opps = defaultdict(list)
        for m in chunk:
            a, b, w = m["a"], m["b"], m["winner"]
            if a not in state or b not in state:
                continue
            sa = 1.0 if w == "A" else (0.0 if w == "B" else 0.5)
            sb = 1.0 - sa
            opps[a].append((b, sa))
            opps[b].append((a, sb))

        new_state = {}
        for b in bot_ids:
            mu, phi, sigma = state[b]
            games = opps.get(b)
            if not games:
                # Slight RD drift when idle
                phi_new = min(350.0 / SCALE, math.sqrt(phi * phi + sigma * sigma))
                new_state[b] = (mu, phi_new, sigma)
                continue

            v_inv = 0.0
            delta_sum = 0.0
            for opp, score in games:
                mu_j, phi_j, _ = state[opp]
                gj = g(phi_j)
                ej = E(mu, mu_j, phi_j)
                v_inv += gj * gj * ej * (1.0 - ej)
                delta_sum += gj * (score - ej)
            if v_inv <= 1e-12:
                new_state[b] = (mu, phi, sigma)
                continue
            v = 1.0 / v_inv
            delta = v * delta_sum

            # Volatility update (Illinois algorithm)
            a_val = math.log(sigma * sigma)
            eps = 1e-6

            def f(x):
                ex = math.exp(max(-40.0, min(40.0, x)))
                num = ex * (delta * delta - phi * phi - v - ex)
                den = 2.0 * (phi * phi + v + ex) ** 2
                return num / max(den, 1e-15) - (x - a_val) / (tau * tau)

            A = a_val
            if delta * delta > phi * phi + v:
                B = math.log(delta * delta - phi * phi - v)
            else:
                k = 1
                while f(a_val - k * tau) < 0 and k < 30:
                    k += 1
                B = a_val - k * tau
            fA, fB = f(A), f(B)
            for _ in range(40):
                if abs(B - A) <= eps:
                    break
                C = A + (A - B) * fA / (fB - fA) if abs(fB - fA) > 1e-15 else 0.5 * (A + B)
                fC = f(C)
                if fC * fB <= 0:
                    A, fA = B, fB
                else:
                    fA *= 0.5
                B, fB = C, fC
            sigma_new = math.exp(max(-10.0, min(1.0, A / 2.0)))
            phi_star = math.sqrt(phi * phi + sigma_new * sigma_new)
            phi_new = 1.0 / math.sqrt(1.0 / (phi_star * phi_star) + 1.0 / v)
            mu_new = mu + phi_new * phi_new * delta_sum
            new_state[b] = (mu_new, phi_new, sigma_new)
        state = new_state

    return {b: (BASE_ELO + SCALE * mu, SCALE * phi, vol) for b, (mu, phi, vol) in state.items()}


def assign_tiers(rows):
    """Assign T0 / T0.5 / T1 / T1.5 / T2 relative to the top Conservative Rating (CR)."""
    if not rows:
        return
    top_cr = rows[0]["cr"]
    for row in rows:
        gap = top_cr - row["cr"]
        if gap <= 45:
            row["tier"] = "T0"
        elif gap <= 120:
            row["tier"] = "T0.5"
        elif gap <= 210:
            row["tier"] = "T1"
        elif gap <= 320:
            row["tier"] = "T1.5"
        else:
            row["tier"] = "T2"


def compute_standings(matches, registry, extra_bots=None):
    stats = {}

    def ensure(bid):
        if bid not in stats:
            info = registry.get(bid)
            if info is None:
                group, _, name = bid.partition(":")
                info = {"id": bid, "name": name or bid, "group": group or "custom", "path": ""}
            stats[bid] = {
                "id": bid,
                "name": info["name"],
                "group": info["group"],
                "elo": BASE_ELO,
                "bt": BASE_ELO,
                "w": 0,
                "l": 0,
                "d": 0,
                "games": 0,
                "steps_sum": 0,
                "err": 0,
                "ot": 0,
                "ill": 0,
                "tmax_ms": 0.0,
                "opps": set(),
                "arch_scores": defaultdict(lambda: [0.0, 0]),
            }
        return stats[bid]

    if extra_bots:
        for bid in extra_bots:
            ensure(bid)

    pair_wins = defaultdict(float)
    for m in matches:
        a_id, b_id = m["a"], m["b"]
        sa, sb = ensure(a_id), ensure(b_id)
        sa["games"] += 1
        sb["games"] += 1
        sa["steps_sum"] += m["steps"]
        sb["steps_sum"] += m["steps"]
        sa["err"] += m.get("a_err", 0)
        sa["ot"] += m.get("a_ot", 0)
        sa["ill"] += m.get("a_ill", 0)
        sa["tmax_ms"] = max(sa["tmax_ms"], m.get("a_tmax_ms", 0.0))
        sb["err"] += m.get("b_err", 0)
        sb["ot"] += m.get("b_ot", 0)
        sb["ill"] += m.get("b_ill", 0)
        sb["tmax_ms"] = max(sb["tmax_ms"], m.get("b_tmax_ms", 0.0))
        sa["opps"].add(b_id)
        sb["opps"].add(a_id)

        w = m["winner"]
        if w == "A":
            sa["w"] += 1
            sb["l"] += 1
            score_a, score_b = 1.0, 0.0
        elif w == "B":
            sa["l"] += 1
            sb["w"] += 1
            score_a, score_b = 0.0, 1.0
        else:
            sa["d"] += 1
            sb["d"] += 1
            score_a, score_b = 0.5, 0.5
        pair_wins[(a_id, b_id)] += score_a
        pair_wins[(b_id, a_id)] += score_b
        arch_a = get_archetype(a_id)
        arch_b = get_archetype(b_id)
        sa["arch_scores"][arch_b][0] += score_a
        sa["arch_scores"][arch_b][1] += 1
        sb["arch_scores"][arch_a][0] += score_b
        sb["arch_scores"][arch_a][1] += 1

        ea = expected_score(sa["elo"], sb["elo"])
        eb = 1.0 - ea
        ka = 32.0 if sa["games"] <= 20 else 20.0
        kb = 32.0 if sb["games"] <= 20 else 20.0
        sa["elo"] += ka * (score_a - ea)
        sb["elo"] += kb * (score_b - eb)

    all_ids = sorted(stats.keys())
    bt_map = compute_bradley_terry(all_ids, pair_wins)
    glicko_map = compute_glicko2(all_ids, matches)
    rows = []
    for bid in all_ids:
        s = stats[bid]
        g = s["games"]
        wr = ((s["w"] + 0.5 * s["d"]) / g * 100.0) if g > 0 else 0.0
        arch_wrs = [sc / n * 100.0 for sc, n in s["arch_scores"].values() if n > 0]
        arch_bal = (sum(arch_wrs) / len(arch_wrs)) if arch_wrs else 0.0
        mu, rd, _ = glicko_map.get(bid, (BASE_ELO, 350.0, 0.06))
        cr = mu - 2.0 * rd
        rows.append({
            "id": bid,
            "name": s["name"],
            "group": s["group"],
            "arch": get_archetype(bid),
            "mmr": round(mu, 1),
            "rd": round(rd, 1),
            "cr": round(cr, 1),
            "bt": round(bt_map.get(bid, BASE_ELO), 1),
            "elo": round(s["elo"], 1),
            "w": s["w"],
            "l": s["l"],
            "d": s["d"],
            "games": g,
            "wr": round(wr, 1),
            "arch_wr": round(arch_bal, 1),
            "avg_steps": round(s["steps_sum"] / g, 1) if g > 0 else 0.0,
            "opps": len(s["opps"]),
            "err": s["err"],
            "ot": s["ot"],
            "ill": s["ill"],
            "tmax_ms": round(s["tmax_ms"], 1),
            "tier": "T2",
        })
    rows.sort(key=lambda r: (r["cr"], r["mmr"], r["bt"]), reverse=True)
    assign_tiers(rows)
    return rows


def next_seed_base(matches, default_base=1000):
    if not matches:
        return default_base
    return max(m["seed"] for m in matches) + 1


def swiss_pairings(rows, pool_ids, played_counts, rng):
    """Pair active pool bots by high uncertainty (RD) first, then closest hidden MMR and fewest repeats."""
    row_map = {r["id"]: r for r in rows}
    ordered = sorted(
        pool_ids,
        key=lambda bid: (
            (row_map[bid]["rd"] if bid in row_map else 350.0) * 0.5
            + (row_map[bid]["mmr"] if bid in row_map else BASE_ELO),
            rng.random(),
        ),
        reverse=True,
    )
    used = set()
    pairs = []
    for i, a in enumerate(ordered):
        if a in used:
            continue
        best_b = None
        best_key = None
        mmr_a = row_map[a]["mmr"] if a in row_map else BASE_ELO
        for b in ordered[i + 1:]:
            if b in used:
                continue
            mmr_b = row_map[b]["mmr"] if b in row_map else BASE_ELO
            # Prefer fewer previous meetings, then closer hidden MMR
            key = (played_counts.get(tuple(sorted((a, b))), 0), abs(mmr_a - mmr_b))
            if best_key is None or key < best_key:
                best_key = key
                best_b = b
        if best_b is not None:
            used.add(a)
            used.add(best_b)
            pairs.append((a, best_b))
    return pairs


def build_played_counts(matches):
    counts = defaultdict(int)
    for m in matches:
        counts[tuple(sorted((m["a"], m["b"])))] += 1
    return counts


def run_pairs(pairs, registry, games_per_pair, seed_start, workers, mode="bo3-coin", season_maps=None):
    if mode == "bo3-coin":
        # Allocate up to 5 fresh random seeds per BO3 (handles draws cleanly)
        seeds_per_pair = 5
    else:
        seeds_per_pair = max(1, (games_per_pair + 1) // 2)
    tasks = []
    cur_seed = seed_start
    map_rng = random.Random(seed_start + 31337)
    for a, b in pairs:
        seeds = list(range(cur_seed, cur_seed + seeds_per_pair))
        cur_seed += seeds_per_pair
        map_choices = None
        if season_maps:
            k = min(seeds_per_pair, len(season_maps))
            map_choices = map_rng.sample(season_maps, k)
        tasks.append((registry[a], registry[b], seeds, games_per_pair, mode, map_choices))

    t0 = time.perf_counter()
    all_recs = []
    if workers <= 1 or len(tasks) <= 1:
        for task in tasks:
            all_recs.extend(_run_batch_worker(task))
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as ex:
            for res in ex.map(_run_batch_worker, tasks):
                all_recs.extend(res)
    dt_s = time.perf_counter() - t0
    print(f"Completed {len(all_recs)} games ({mode}) across {len(pairs)} pairs in {dt_s:.1f}s")
    append_matches(all_recs)
    return all_recs, cur_seed


def render_table(rows):
    header = (
        f"{'#':>2} {'Tier':<4} {'Bot':<18} {'Arch':<8} "
        f"{'CR':>6} {'MMR±RD':<11} {'BT':>6} {'W-L-D':<9} {'WR%':>5} {'Arch%':>5} {'Opps':>4} "
        f"{'AvgSt':>5} {'Err':>3} {'OT':>2} {'Tmax':>6}"
    )
    lines = [header, "-" * len(header)]
    for idx, r in enumerate(rows, 1):
        wld = f"{r['w']}-{r['l']}-{r['d']}"
        mmr_rd = f"{r['mmr']:.0f}±{r['rd']:.0f}"
        lines.append(
            f"{idx:>2} {r['tier']:<4} {r['name']:<18} {r['arch']:<8} "
            f"{r['cr']:>6.1f} {mmr_rd:<11} {r['bt']:>6.1f} {wld:<9} {r['wr']:>5.1f} {r['arch_wr']:>5.1f} {r['opps']:>4} "
            f"{r['avg_steps']:>5.1f} {r['err']:>3} {r['ot']:>2} {r['tmax_ms']:>5.1f}m"
        )
    return "\n".join(lines)


def save_outputs(rows, total_matches):
    ensure_dir()
    now = dt.datetime.now().isoformat(timespec="seconds")
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(
            {
                "updated_at": now,
                "total_matches": total_matches,
                "base_elo": BASE_ELO,
                "standings": rows,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )
    md = [
        "# generals-ai-16 Persistent AI Ladder",
        "",
        f"- Updated: `{now}`",
        f"- Total games logged: `{total_matches}`",
        f"- Rating: **Glicko-2 Conservative Rating (`CR = MMR - 2×RD`)**, hidden **MMR ± RD**, **Bradley-Terry (BT)**",
        "",
        "| # | Tier | Bot | Arch | CR | MMR±RD | BT | W-L-D | WR% | Arch% | Opps | AvgSt | Err | OT | Tmax |",
        "| ---: | :---: | :--- | :---: | ---: | :---: | ---: | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for idx, r in enumerate(rows, 1):
        wld = f"{r['w']}-{r['l']}-{r['d']}"
        mmr_rd = f"{r['mmr']:.0f}±{r['rd']:.0f}"
        md.append(
            f"| {idx} | **{r['tier']}** | `{r['name']}` | {r['arch']} | "
            f"{r['cr']:.1f} | {mmr_rd} | {r['bt']:.1f} | {wld} | {r['wr']:.1f}% | {r['arch_wr']:.1f}% | "
            f"{r['opps']} | {r['avg_steps']:.1f} | {r['err']} | {r['ot']} | {r['tmax_ms']:.1f}ms |"
        )
    md.append("")
    with open(BOARD_MD_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(md))


def cmd_init(args):
    registry = discover_bots()
    pool = resolve_pool(args.pool, registry)
    if args.reset:
        ensure_dir()
        for p in (MATCHES_FILE, STATE_FILE, BOARD_MD_FILE, SEASON_MAPS_FILE):
            if os.path.exists(p):
                os.remove(p)
    season_maps = None
    if args.map_pool:
        season_maps = draw_season_maps(args.map_pool, args.season_maps, args.seed_base + 555)
    matches = load_matches()
    rng = random.Random(args.seed_base)
    cur_seed = next_seed_base(matches, args.seed_base)
    print(f"Ladder init: pool={args.pool} ({len(pool)} bots), rounds={args.rounds}, mode={args.mode}, workers={args.workers}")
    for rd in range(1, args.rounds + 1):
        rows = compute_standings(matches, registry, extra_bots=pool)
        played = build_played_counts(matches)
        pairs = swiss_pairings(rows, pool, played, rng)
        print(f"\n[Round {rd}/{args.rounds}] {len(pairs)} pairings, seed_start={cur_seed}")
        new_recs, cur_seed = run_pairs(pairs, registry, args.games_per_pair, cur_seed, args.workers, mode=args.mode, season_maps=season_maps)
        matches.extend(new_recs)
    rows = compute_standings(matches, registry)
    save_outputs(rows, len(matches))
    print("\n=== Season Standings ===")
    print(render_table(rows))


def cmd_climb(args):
    registry = discover_bots()
    matches = load_matches()
    if not matches:
        raise SystemExit("No ladder history found. Run `python ladder.py init` first.")
    existing_ids = sorted({m["a"] for m in matches} | {m["b"] for m in matches})
    pool = existing_ids if args.pool is None else resolve_pool(args.pool, registry)
    pool = [bid for bid in pool if bid in registry]
    rng = random.Random(len(matches) + 77)
    cur_seed = next_seed_base(matches)
    season_maps = load_season_maps(args.map_pool)
    print(f"Ladder climb: {len(pool)} bots, rounds={args.rounds}, mode={args.mode}, maps={len(season_maps) if season_maps else 'random'}, workers={args.workers}")
    for rd in range(1, args.rounds + 1):
        rows = compute_standings(matches, registry, extra_bots=pool)
        played = build_played_counts(matches)
        pairs = swiss_pairings(rows, pool, played, rng)
        print(f"\n[Climb {rd}/{args.rounds}] {len(pairs)} pairings, seed_start={cur_seed}")
        new_recs, cur_seed = run_pairs(pairs, registry, args.games_per_pair, cur_seed, args.workers, mode=args.mode, season_maps=season_maps)
        matches.extend(new_recs)
    rows = compute_standings(matches, registry)
    save_outputs(rows, len(matches))
    print("\n=== Updated Standings ===")
    print(render_table(rows))


def cmd_calibrate(args):
    registry = discover_bots()
    target = resolve_bot_spec(args.bot, registry)
    registry[target["id"]] = target
    matches = load_matches()
    rows = compute_standings(matches, registry)
    candidates = [r["id"] for r in rows if r["id"] != target["id"] and r["id"] in registry]
    if not candidates:
        raise SystemExit("No existing ladder opponents found. Run `python ladder.py init` first.")
    k = min(args.opponents, len(candidates))
    if k == 1:
        idxs = [len(candidates) // 2]
    else:
        idxs = sorted({round(i * (len(candidates) - 1) / (k - 1)) for i in range(k)})
    opps = [candidates[i] for i in idxs]
    pairs = [(target["id"], o) for o in opps]
    cur_seed = next_seed_base(matches)
    season_maps = load_season_maps(args.map_pool)
    print(f"Calibrating {target['id']} vs {len(opps)} gatekeepers ({args.mode}, maps={len(season_maps) if season_maps else 'random'}): {[registry[o]['name'] for o in opps]}")
    new_recs, _ = run_pairs(pairs, registry, args.games_per_pair, cur_seed, args.workers, mode=args.mode, season_maps=season_maps)
    matches.extend(new_recs)
    rows = compute_standings(matches, registry)
    save_outputs(rows, len(matches))
    print("\n=== Updated Standings ===")
    print(render_table(rows))


def _run_bo7_series(high_seed, high_info, low_seed, low_info, seed_start, season_maps=None):
    """NBA 2-2-1-1-1 BO7 playoffs: higher seed gets P0 home-court in G1, G2, G5, G7."""
    NBA_HOME_P0 = [False, False, True, True, False, True, False]  # False => high_info is P0
    cls_h, _ = ga.load_bot_class(high_info["path"])
    cls_l, _ = ga.load_bot_class(low_info["path"])
    wh = wl = 0
    games_log = []
    cur_seed = seed_start
    map_order = None
    if season_maps:
        map_rng = random.Random(seed_start + 777)
        map_order = map_rng.sample(season_maps, min(len(season_maps), 11))
    g_num = 0
    while wh < 4 and wl < 4:
        g_num += 1
        sw = NBA_HOME_P0[(g_num - 1) % 7] if g_num <= 7 else bool(g_num % 2)
        m_obj = map_order[(g_num - 1) % len(map_order)] if map_order else None
        board = map_to_board(m_obj) if m_obj is not None else None
        r = ga.run_game(cls_h, cls_l, cur_seed, swap=sw, enforce_time=True, board=board)
        w = r["winner_is_a"]
        p0_name = low_info["name"] if sw else high_info["name"]
        if w is None:
            win_name = "DRAW"
        elif w:
            wh += 1
            win_name = high_info["name"]
        else:
            wl += 1
            win_name = low_info["name"]
        entry = {
            "g": g_num,
            "seed": cur_seed,
            "p0": p0_name,
            "winner": win_name,
            "steps": r["steps"],
            "reason": r["reason"],
            "high_wins": wh,
            "low_wins": wl,
        }
        if m_obj is not None:
            entry["map_id"] = m_obj["id"]
            entry["map_type"] = m_obj["type"]
        games_log.append(entry)
        cur_seed += 1
    winner_seed, winner_info = (high_seed, high_info) if wh >= 4 else (low_seed, low_info)
    return {
        "high_seed": high_seed,
        "high": high_info["name"],
        "low_seed": low_seed,
        "low": low_info["name"],
        "score": f"{wh}-{wl}",
        "winner_seed": winner_seed,
        "winner": winner_info["name"],
        "games": games_log,
    }, cur_seed


def cmd_playoffs(args):
    registry = discover_bots()
    matches = load_matches()
    if not matches:
        raise SystemExit("No ladder history found. Run `python ladder.py init` first.")
    rows = compute_standings(matches, registry)
    top8 = [r for r in rows if r["id"] in registry][:8]
    if len(top8) < 8:
        raise SystemExit(f"Need at least 8 registered bots in ladder, found {len(top8)}.")
    seeds_map = {i + 1: registry[r["id"]] for i, r in enumerate(top8)}
    cur_seed = args.seed_base if args.seed_base is not None else next_seed_base(matches, 20000)

    season_maps = load_season_maps(args.map_pool)
    print(f"=== NBA-Format BO7 Playoffs (2-2-1-1-1 Home-Court P0, maps={len(season_maps) if season_maps else 'random'}) ===")
    for s in range(1, 9):
        print(f"  #{s} {seeds_map[s]['name']} (CR {top8[s-1]['cr']:.1f})")

    def play_match(s1, s2):
        nonlocal cur_seed
        # Higher seed (smaller number) always holds home-court P0 in G1/G2/G5/G7
        hs, ls = (s1, s2) if s1 < s2 else (s2, s1)
        res, cur_seed = _run_bo7_series(hs, seeds_map[hs], ls, seeds_map[ls], cur_seed, season_maps=season_maps)
        print(f"  [#{hs} {res['high']} vs #{ls} {res['low']}] -> {res['winner']} wins {res['score']} ({len(res['games'])}g)")
        for gl in res["games"]:
            m_tag = f", map={gl['map_id']}" if "map_id" in gl else ""
            print(f"     G{gl['g']} (seed {gl['seed']}, P0={gl['p0']}{m_tag}): {gl['winner']} ({gl['steps']}st) [{gl['high_wins']}-{gl['low_wins']}]")
        return res

    print("\n--- Quarterfinals (First Round) ---")
    qf1 = play_match(1, 8)
    qf2 = play_match(4, 5)
    qf3 = play_match(2, 7)
    qf4 = play_match(3, 6)

    print("\n--- Semifinals ---")
    sf1 = play_match(qf1["winner_seed"], qf2["winner_seed"])
    sf2 = play_match(qf3["winner_seed"], qf4["winner_seed"])

    print("\n--- Finals ---")
    finals = play_match(sf1["winner_seed"], sf2["winner_seed"])
    print(f"\nCHAMPION: #{finals['winner_seed']} {finals['winner']} (def. #{finals['low_seed'] if finals['winner_seed']==finals['high_seed'] else finals['high_seed']} {finals['low'] if finals['winner_seed']==finals['high_seed'] else finals['high']}, {finals['score']})")

    ensure_dir()
    out_json = os.path.join(LADDER_DIR, "playoffs.json")
    out_md = os.path.join(LADDER_DIR, "playoffs.md")
    payload = {
        "ts": dt.datetime.now().isoformat(timespec="seconds"),
        "format": "NBA 2-2-1-1-1 BO7 (higher seed P0 in G1,G2,G5,G7; fresh random map per game)",
        "seeds": [{"seed": i + 1, "name": top8[i]["name"], "cr": top8[i]["cr"]} for i in range(8)],
        "quarterfinals": [qf1, qf2, qf3, qf4],
        "semifinals": [sf1, sf2],
        "finals": finals,
    }
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    md = [
        "# Top-8 NBA BO7 Playoffs",
        "",
        f"- Date: `{payload['ts']}`",
        "- Format: **BO7 (`2-2-1-1-1`)** — Higher seed holds `P0` priority in `G1, G2, G5, G7`; **fresh random map seed every game**.",
        f"- Champion: **#{finals['winner_seed']} `{finals['winner']}`** ({finals['score']})",
        "",
        "## Seeds",
        "",
        "| Seed | Bot | CR |",
        "| :---: | :--- | ---: |",
    ]
    for i in range(8):
        md.append(f"| #{i+1} | `{top8[i]['name']}` | {top8[i]['cr']:.1f} |")
    for title, group in (("Quarterfinals", [qf1, qf2, qf3, qf4]), ("Semifinals", [sf1, sf2]), ("Finals", [finals])):
        md.extend(["", f"## {title}", ""])
        for sr in group:
            md.append(f"- **#{sr['high_seed']} `{sr['high']}` vs #{sr['low_seed']} `{sr['low']}`** → **`{sr['winner']}` ({sr['score']})**")
            detail = " · ".join(f"G{g['g']}(`{g['p0']}` P0→**{g['winner']}** {g['steps']}st)" for g in sr["games"])
            md.append(f"  - {detail}")
    md.append("")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(md))


def cmd_standings(args):
    registry = discover_bots()
    matches = load_matches()
    if not matches:
        print("No ladder matches logged yet.")
        return
    rows = compute_standings(matches, registry)
    save_outputs(rows, len(matches))
    if args.top:
        rows = rows[: args.top]
    print(render_table(rows))


def main():
    p = argparse.ArgumentParser(description="Persistent Elo & Bradley-Terry ladder for generals-ai-16")
    p.add_argument("--dir", default="ladder", help="Directory name under repo root to store ladder state")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="Run initial Swiss rounds for a bot pool")
    p_init.add_argument("--pool", choices=["active", "balanced", "top30", "official", "custom", "all"], default="active")
    p_init.add_argument("--rounds", type=int, default=20)
    p_init.add_argument("--games-per-pair", type=int, default=3)
    p_init.add_argument("--mode", choices=["bo3-coin", "fixed"], default="bo3-coin")
    p_init.add_argument("--map-pool", default=None, help="Path to map_pool_100.json")
    p_init.add_argument("--season-maps", type=int, default=30, help="Randomly draw N maps for this season")
    p_init.add_argument("--workers", type=int, default=4)
    p_init.add_argument("--seed-base", type=int, default=1000)
    p_init.add_argument("--reset", action="store_true")
    p_init.set_defaults(func=cmd_init)

    p_climb = sub.add_parser("climb", help="Run additional close-BT Swiss climbing rounds")
    p_climb.add_argument("--pool", choices=["active", "balanced", "top30", "official", "custom", "all"], default=None)
    p_climb.add_argument("--rounds", type=int, default=20)
    p_climb.add_argument("--games-per-pair", type=int, default=3)
    p_climb.add_argument("--mode", choices=["bo3-coin", "fixed"], default="bo3-coin")
    p_climb.add_argument("--map-pool", default=None, help="Override season map pool JSON")
    p_climb.add_argument("--workers", type=int, default=4)
    p_climb.set_defaults(func=cmd_climb)

    p_cal = sub.add_parser("calibrate", help="Place a new or existing bot against quantile gatekeepers")
    p_cal.add_argument("bot", help="Bot id (custom:name), short name, or path to .py file")
    p_cal.add_argument("--opponents", type=int, default=5)
    p_cal.add_argument("--games-per-pair", type=int, default=3)
    p_cal.add_argument("--mode", choices=["bo3-coin", "fixed"], default="bo3-coin")
    p_cal.add_argument("--map-pool", default=None, help="Override season map pool JSON")
    p_cal.add_argument("--workers", type=int, default=4)
    p_cal.set_defaults(func=cmd_calibrate)

    p_po = sub.add_parser("playoffs", help="Run NBA-format 2-2-1-1-1 BO7 playoffs for top 8 seeds")
    p_po.add_argument("--seed-base", type=int, default=None)
    p_po.add_argument("--map-pool", default=None, help="Override season map pool JSON")
    p_po.set_defaults(func=cmd_playoffs)

    p_st = sub.add_parser("standings", help="Print and save current standings")
    p_st.add_argument("--top", type=int, default=0)
    p_st.set_defaults(func=cmd_standings)

    args = p.parse_args()
    set_ladder_dir(args.dir)
    args.func(args)


if __name__ == "__main__":
    main()
