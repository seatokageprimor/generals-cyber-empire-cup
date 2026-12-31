#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4_web_server.py — BP Draft Cup v4 獨立網頁伺服器（port 3196，與 v3.1 3195 完全隔離）

Implements:
- 16 balanced terrain-specialist champions (NO budget, NO tiers, NO overdraft)
- Free-slot Map BP (4 matches M1..M4, primary 50% / secondary 30% / other 3 terrains 20%)
  - map_bp_1: B1 -> R1 -> R2 -> B2 -> B2 -> R2
  - draft_1 : B3(ban) -> R3(ban) -> B4(pick) -> R4(pick) -> R4(pick) -> B4(pick)
  - map_bp_2: R1 -> B1
  - draft_2 : R3(ban) -> B3(ban) -> R4(pick) -> B4(pick) -> B4(pick) -> R4(pick)
  - Reveal ALL M1..M4 final weights after draft_2 finishes
- Swap psychology: swap_open (<=1) -> swap_lock (1..4, w/ revert exemption) -> swap_blind (<=1)
- M1..M4 BO11 (20 unique maps drawn per match by final weights; first to 3 wins)
- 2:2 -> G5 Blind Pick (any of 16 champions, mirrors allowed, 20 uniform random maps, BO11)
"""

import argparse
import json
import mimetypes
import os
import random
import secrets
import sys
import threading
import time
import urllib.parse
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
V4_DIR = os.path.dirname(HERE)
ROOT = os.path.dirname(V4_DIR)
for p in (ROOT, V4_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import generals_arena as ga  # noqa: E402
import ladder  # noqa: E402
import v4_arena  # noqa: E402

AVATARS_DIR = os.path.join(ROOT, "bp_web", "avatars")
MAP_TYPES = ["rush_open", "standard", "choke_fort", "macro_rich", "macro_wide"]
MAP_LABELS = {
    "rush_open": "開闊快攻",
    "standard": "標準均衡",
    "choke_fort": "山脈狹口",
    "macro_rich": "多城富礦",
    "macro_wide": "寬大後期",
}

# Avatar filename mapping (reusing existing v3.1 avatars read-only)
BOT_META_V4 = {
    "v4_zerg_rush":       {"title": "噬星惡狼",   "avatar": "zergling_12d_v3.jpg",    "home": ["rush_open", "standard"],   "weak": ["macro_wide", "choke_fort"]},
    "v4_zerg_v2":         {"title": "冥鋼犬",     "avatar": "zergling_12d_v2.jpg",    "home": ["macro_wide", "standard"],  "weak": ["macro_rich", "choke_fort"]},
    "v4_zerg_v1":         {"title": "影月蒼狼",   "avatar": "zergling_12d_bot.jpg",   "home": ["macro_rich", "macro_wide"],"weak": ["choke_fort", "standard"]},
    "v4_8bg_allin":       {"title": "光錐盡頭",   "avatar": "protoss_8bg_v2.jpg",     "home": ["standard", "choke_fort"],  "weak": ["macro_rich", "macro_wide"]},
    "v4_monk_late":       {"title": "不動明王",   "avatar": "monk_bot_v7.jpg",        "home": ["choke_fort", "macro_wide"],"weak": ["rush_open", "standard"]},
    "v4_monk_v6":         {"title": "第七局神",   "avatar": "monk_bot_v6.jpg",        "home": ["macro_rich", "standard"],  "weak": ["rush_open", "choke_fort"]},
    "v4_monk_fort":       {"title": "灰燼堡壘",   "avatar": "monk_v7_lite.jpg",       "home": ["choke_fort", "macro_rich"],"weak": ["macro_wide", "rush_open"]},
    "v4_monk_v5":         {"title": "守門人",     "avatar": "monk_bot_v5.jpg",        "home": ["macro_wide", "macro_rich"],"weak": ["rush_open", "choke_fort"]},
    "v4_hakimi_assassin": {"title": "全能暴君",   "avatar": "hakimi_bot_v4.jpg",      "home": ["rush_open", "macro_wide"], "weak": ["macro_rich", "choke_fort"]},
    "v4_chimera":         {"title": "雙冕奇美拉", "avatar": "hakimi_chimera_b.jpg",   "home": ["macro_rich", "macro_wide"],"weak": ["choke_fort", "standard"]},
    "v4_hakimi_v3":       {"title": "無聲斬",     "avatar": "hakimi_bot_v3.jpg",      "home": ["standard", "macro_wide"],  "weak": ["macro_rich", "rush_open"]},
    "v4_regicide":        {"title": "真・弑君者", "avatar": "regicide.jpg",           "home": ["choke_fort", "rush_open"], "weak": ["macro_rich", "macro_wide"]},
    "v4_gpt":             {"title": "天機",       "avatar": "GPT.jpg",                "home": ["rush_open", "macro_rich"], "weak": ["choke_fort", "macro_wide"]},
    "v4_gemini_kaitu":    {"title": "雙子開圖",   "avatar": "Gemini.jpg",             "home": ["choke_fort", "macro_wide"],"weak": ["rush_open", "standard"]},
    "v4_longzun":         {"title": "玄淵龍尊",   "avatar": "xuanyuan_longzun_v5.jpg","home": ["choke_fort", "standard"],  "weak": ["rush_open", "macro_wide"]},
    "v4_proxy_cannon":    {"title": "折躍光砲",   "avatar": "proxy_cannon.jpg",       "home": ["choke_fort", "macro_wide"],"weak": ["rush_open", "macro_rich"]},
}

# Exact 20-step BP sequence (user finalized!)
BP_STEPS = [
    # map_bp_1: B1 -> R1 -> R2 -> B2 -> B2 -> R2
    ("map_bp_1", "Blue", "primary"),
    ("map_bp_1", "Red",  "primary"),
    ("map_bp_1", "Red",  "secondary"),
    ("map_bp_1", "Blue", "secondary"),
    ("map_bp_1", "Blue", "secondary"),
    ("map_bp_1", "Red",  "secondary"),
    # draft_1: B3 -> R3 -> B4 -> R4 -> R4 -> B4
    ("draft_1",  "Blue", "ban"),
    ("draft_1",  "Red",  "ban"),
    ("draft_1",  "Blue", "pick"),
    ("draft_1",  "Red",  "pick"),
    ("draft_1",  "Red",  "pick"),
    ("draft_1",  "Blue", "pick"),
    # map_bp_2: R1 -> B1
    ("map_bp_2", "Red",  "primary"),
    ("map_bp_2", "Blue", "primary"),
    # draft_2: R3 -> B3 -> R4 -> B4 -> B4 -> R4
    ("draft_2",  "Red",  "ban"),
    ("draft_2",  "Blue", "ban"),
    ("draft_2",  "Red",  "pick"),
    ("draft_2",  "Blue", "pick"),
    ("draft_2",  "Blue", "pick"),
    ("draft_2",  "Red",  "pick"),
]

# v4.1 optional ruleset: 1 random locked primary before map_bp_1 + 1 random primary before map_bp_2;
# each team picks 1 Primary + 2 Secondary + 1 simultaneous Map Disrupt (can target system primaries);
# ALL maps & 50/30/20 weights revealed right after map_disrupt (before draft_2).
BP_STEPS_V41 = [
    # map_bp_1: B1(primary) -> R1(primary) -> R2(secondary) -> B2(secondary)
    ("map_bp_1",    "Blue", "primary"),
    ("map_bp_1",    "Red",  "primary"),
    ("map_bp_1",    "Red",  "secondary"),
    ("map_bp_1",    "Blue", "secondary"),
    # draft_1: B3 -> R3 -> B4 -> R4 -> R4 -> B4
    ("draft_1",     "Blue", "ban"),
    ("draft_1",     "Red",  "ban"),
    ("draft_1",     "Blue", "pick"),
    ("draft_1",     "Red",  "pick"),
    ("draft_1",     "Red",  "pick"),
    ("draft_1",     "Blue", "pick"),
    # (before map_bp_2: system randomly fills the remaining 1 empty primary slot)
    # map_bp_2: R2(secondary) -> B2(secondary)
    ("map_bp_2",    "Red",  "secondary"),
    ("map_bp_2",    "Blue", "secondary"),
    # map_disrupt: simultaneous blind pick by BOTH Red & Blue (reroll / swap_ps / skip); applied & revealed together!
    ("map_disrupt", "Both", "disrupt"),
    # (after map_disrupt: reveal ALL M1..M4 maps & final 50/30/20 weights BEFORE draft_2!)
    # draft_2: R3 -> B3 -> R4 -> B4 -> B4 -> R4
    ("draft_2",     "Red",  "ban"),
    ("draft_2",     "Blue", "ban"),
    ("draft_2",     "Red",  "pick"),
    ("draft_2",     "Blue", "pick"),
    ("draft_2",     "Blue", "pick"),
    ("draft_2",     "Red",  "pick"),
]


def _steps_for_room(rm: dict):
    return BP_STEPS_V41 if rm.get("enable_v41") else BP_STEPS


def _fill_one_random_primary(rm: dict, salt: int):
    empty_keys = [str(i) for i in range(1, 5) if rm["map_slots"][str(i)]["primary"] is None]
    if not empty_keys:
        return None
    rng = random.Random(rm["seed"] + salt)
    chosen_m = rng.choice(empty_keys)
    sl = rm["map_slots"][chosen_m]
    pool = [t for t in MAP_TYPES if t != sl["secondary"]]
    sl["primary"] = rng.choice(pool)
    sl["primary_by"] = "System"
    return chosen_m


def _fill_missing_map_slots(rm: dict):
    rng = random.Random(rm["seed"] + 777)
    for i in range(1, 5):
        sl = rm["map_slots"][str(i)]
        if sl["primary"] is None:
            pool = [t for t in MAP_TYPES if t != sl["secondary"]]
            sl["primary"] = rng.choice(pool)
            sl["primary_by"] = "System"
        if sl["secondary"] is None:
            pool = [t for t in MAP_TYPES if t != sl["primary"]]
            sl["secondary"] = rng.choice(pool)
            sl["secondary_by"] = "System"

ROOMS: dict[str, dict] = {}
ROOMS_LOCK = threading.Lock()
REPLAYS_DIR = os.path.join(HERE, "replays")
ROOMS_STATE_FILE = os.path.join(HERE, "rooms_state.json")


def _save_rooms_state() -> None:
    try:
        snap = {}
        for rid, rm in ROOMS.items():
            snap[rid] = {k: v for k, v in rm.items() if k != "replays"}
        tmp = ROOMS_STATE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, ROOMS_STATE_FILE)
    except Exception as e:
        print(f"[v4 rooms state save error] {e}", flush=True)


def _load_rooms_state() -> None:
    if not os.path.isfile(ROOMS_STATE_FILE):
        return
    try:
        with open(ROOMS_STATE_FILE, "r", encoding="utf-8") as f:
            snap = json.load(f)
        if not isinstance(snap, dict):
            return
        loaded = 0
        for rid, rm in snap.items():
            if not isinstance(rm, dict):
                continue
            rm.setdefault("replays", {})
            # Migrate v4.1 rooms created under old 20-step BP_STEPS_V41 (2 disrupt steps) to new 19-step simultaneous disrupt
            if rm.get("enable_v41"):
                dr = rm.get("draft") or {"Blue": {"bans": [], "picks": []}, "Red": {"bans": [], "picks": []}}
                bp2 = max(0, len(dr.get("Blue", {}).get("picks", [])) - 2)
                rp2 = max(0, len(dr.get("Red", {}).get("picks", [])) - 2)
                bb2 = max(0, len(dr.get("Blue", {}).get("bans", [])) - 1)
                rb2 = max(0, len(dr.get("Red", {}).get("bans", [])) - 1)
                if rm.get("phase") in ("swap_open", "swap_lock", "swap_blind", "g5_blind_pick", "watching", "finished"):
                    rm["bp_idx"] = len(BP_STEPS_V41)
                elif rm.get("phase") == "draft_2":
                    rm["bp_idx"] = 13 + bb2 + rb2 + bp2 + rp2
                elif rm.get("phase") == "map_disrupt":
                    rm["bp_idx"] = 12
            if rm.get("phase") == "running":
                rm["phase"] = "swap_blind"
                rm["running_msg"] = "伺服器曾重啟，請重新鎖定盲換以繼續。"
            elif rm.get("phase") == "running_g5":
                rm["phase"] = "g5_blind_pick"
                rm["running_msg"] = "伺服器曾重啟，請重新鎖定 G5 盲選。"
            if rm.get("g5_match") and "red_wins" not in rm["g5_match"] and isinstance(rm["g5_match"].get("red"), int):
                g5 = rm["g5_match"]
                g5["red_wins"] = g5["red"]
                g5["red"] = (rm.get("g5_pick") or {}).get("Red") or g5.get("blue") or ""
            ROOMS[rid] = rm
            loaded += 1
        print(f"Restored {loaded} v4 room(s) from rooms_state.json", flush=True)
    except Exception as e:
        print(f"[v4 rooms state load error] {e}", flush=True)


MAP_LIB = ladder.load_map_library("map_pool_100.json")
MAP_BY_TYPE = defaultdict(list)
for _m in MAP_LIB:
    MAP_BY_TYPE[_m["type"]].append(_m)
V4_BOTS = v4_arena.resolve_v4_bots()


def swap_distance(a: list[str], b: list[str]) -> int:
    if sorted(a) != sorted(b):
        return 999
    if a == b:
        return 0
    diffs = [i for i in range(len(a)) if a[i] != b[i]]
    if len(diffs) == 2:
        return 1
    return 2


def compute_final_weights(slot: dict) -> dict[str, float]:
    """Compute final match weights: primary 50%, secondary 30%, other 3 terrains share 20%."""
    p = slot["primary"]
    s = slot["secondary"]
    w = {t: 0.0 for t in MAP_TYPES}
    w[p] += 50.0
    w[s] += 30.0
    others = [t for t in MAP_TYPES if t not in (p, s)]
    rem = 20.0
    share = rem / len(others)
    for t in others:
        w[t] += round(share, 2)
    return w


def draw_match_maps(weights: dict[str, float], count: int, rng: random.Random) -> list[dict]:
    """Draw `count` unique maps from MAP_LIB matching `weights` as closely as possible."""
    used_ids = set()
    drawn = []
    types = list(weights.keys())
    wts = [max(0.0, weights[t]) for t in types]
    for _ in range(count):
        # Try weighted type pick with remaining unused maps
        avail_types = [t for t in types if any(m["id"] not in used_ids for m in MAP_BY_TYPE[t])]
        if not avail_types:
            break
        avail_wts = [max(0.01, weights[t]) for t in avail_types]
        t_pick = rng.choices(avail_types, weights=avail_wts, k=1)[0]
        cands = [m for m in MAP_BY_TYPE[t_pick] if m["id"] not in used_ids]
        m = rng.choice(cands)
        used_ids.add(m["id"])
        drawn.append(m)
    return drawn


def record_game_with_board(cls_blue, cls_red, blue_name: str, red_name: str, seed: int, swap: bool, m_obj: dict | None) -> dict:
    board = ladder.map_to_board(m_obj) if m_obj is not None else None
    if swap:
        cls_0, cls_1, name_0, name_1, side_0, side_1 = cls_red, cls_blue, red_name, blue_name, "Red", "Blue"
    else:
        cls_0, cls_1, name_0, name_1, side_0, side_1 = cls_blue, cls_red, blue_name, red_name, "Blue", "Red"

    g = ga.Game(seed, swap=swap, board=board)
    b0 = cls_0(0, seed * 1000 + 0)
    b1 = cls_1(1, seed * 1000 + 1)
    H, W = g.H, g.W
    flat_terrain = [g.terrain[r][c] for r in range(H) for c in range(W)]
    prev_owner = [g.owner[r][c] for r in range(H) for c in range(W)]
    prev_army = [g.army[r][c] for r in range(H) for c in range(W)]
    init_owner, init_army = list(prev_owner), list(prev_army)
    sc0 = g.scores()
    scores = [[sc0[0]["land"], sc0[0]["army"], sc0[1]["land"], sc0[1]["army"]]]
    frames = []

    def _safe_move(bot, obs):
        try:
            return bot.move(obs)
        except Exception:
            return None

    def _fmt_mv(mv):
        if not mv or not isinstance(mv, (list, tuple)) or len(mv) < 3:
            return None
        return [int(mv[0]), int(mv[1]), str(mv[2]), bool(mv[3]) if len(mv) > 3 else False]

    while g.winner is None and g.step < ga.MAX_STEPS:
        m0 = _safe_move(b0, g.observation(0))
        m1 = _safe_move(b1, g.observation(1))
        g.advance(m0, m1)
        cur_owner = [g.owner[r][c] for r in range(H) for c in range(W)]
        cur_army = [g.army[r][c] for r in range(H) for c in range(W)]
        deltas = [[idx, cur_owner[idx], cur_army[idx]] for idx in range(H * W) if cur_owner[idx] != prev_owner[idx] or cur_army[idx] != prev_army[idx]]
        prev_owner, prev_army = cur_owner, cur_army
        frames.append([deltas, _fmt_mv(m0), _fmt_mv(m1)])
        sc = g.scores()
        scores.append([sc[0]["land"], sc[0]["army"], sc[1]["land"], sc[1]["army"]])

    winner_side = side_0 if g.winner == 0 else (side_1 if g.winner == 1 else "Draw")
    return {
        "title": f"{name_0} vs {name_1}", "name0": name_0, "name1": name_1,
        "side0": side_0, "side1": side_1, "seed": seed, "swap": swap,
        "map_id": m_obj["id"] if m_obj else "random",
        "map_type": m_obj["type"] if m_obj else "random",
        "H": H, "W": W, "terrain": flat_terrain,
        "init_owner": init_owner, "init_army": init_army,
        "frames": frames, "scores": scores, "steps": g.step,
        "winner": g.winner, "winner_side": winner_side, "reason": g.reason,
    }


def _save_replay_file(rid: str, key: str, rec: dict) -> None:
    try:
        os.makedirs(REPLAYS_DIR, exist_ok=True)
        path = os.path.join(REPLAYS_DIR, f"{rid}_{key.replace(':','_')}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
    except Exception:
        pass


def run_bo11(blue_name: str, red_name: str, maps: list[dict], seed_start: int, first_to: int = 6, match_idx: int = 1, rid: str = ""):
    cls_b, _ = ga.load_bot_class(V4_BOTS[blue_name]["path"])
    cls_r, _ = ga.load_bot_class(V4_BOTS[red_name]["path"])
    wb = wr = 0
    games = []
    replays = {}
    for gi, m in enumerate(maps):
        if wb >= first_to or wr >= first_to:
            break
        swap = v4_arena.BO11_SWAP[gi % len(v4_arena.BO11_SWAP)]
        rec = record_game_with_board(cls_b, cls_r, blue_name, red_name, seed_start + gi, swap=swap, m_obj=m)
        wside = rec["winner_side"]
        if wside == "Blue":
            wb += 1
        elif wside == "Red":
            wr += 1
        rkey = f"{match_idx}:{gi + 1}"
        replays[rkey] = rec
        if rid:
            _save_replay_file(rid, rkey, rec)
        games.append({
            "g": gi + 1, "map_id": m["id"], "map_type": m["type"],
            "winner": wside, "steps": rec["steps"], "score": f"{wb}-{wr}",
            "reason": rec["reason"], "replay_key": rkey,
        })
    winner = "Blue" if wb > wr else ("Red" if wr > wb else "Draw")
    return winner, wb, wr, games, replays


def new_room(host_nick: str = "Host", seed: int | None = None, host_plays: bool = True, enable_v41: bool = False) -> dict:
    rid = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    host_tok = secrets.token_hex(8)
    p1_tok = host_tok if host_plays else secrets.token_hex(8)
    p2_tok = secrets.token_hex(8)
    return {
        "room_id": rid,
        "seed": seed if seed is not None else random.randint(100000, 999999),
        "phase": "lobby",
        "created_at": time.time(),
        "enable_v41": bool(enable_v41),
        "disrupt_log": [],
        "map_disrupt": {"Blue": None, "Red": None, "Blue_locked": False, "Red_locked": False},
        "host_plays": bool(host_plays),
        "host_token": host_tok,
        "host_nick": host_nick,
        "tokens": {"p1": p1_tok, "p2": p2_tok},
        "nicks": {"p1": host_nick if host_plays else "", "p2": ""},
        "p1_claimed": bool(host_plays),
        "p2_claimed": False,
        "spectators": 0,
        "spectator_nicks": [],
        "sides": {"p1": None, "p2": None},
        "coin_winner": None,
        "bp_idx": 0,
        "map_slots": {str(i): {"primary": None, "secondary": None, "weights": None} for i in range(1, 5)},
        "map_owners": {
            "Blue": {"primary": [], "secondary": []},
            "Red": {"primary": [], "secondary": []},
        },
        "weights_revealed": False,
        "draft": {
            "Blue": {"bans": [], "picks": []},
            "Red":  {"bans": [], "picks": []},
        },
        "swap_open": {"Blue": None, "Red": None, "Blue_locked": False, "Red_locked": False},
        "swap_lock": {"Blue": None, "Red": None, "Blue_locked": False, "Red_locked": False},
        "swap_blind": {"Blue": None, "Red": None, "Blue_locked": False, "Red_locked": False},
        "g5_pick": {"Blue": None, "Red": None, "Blue_locked": False, "Red_locked": False},
        "g5_first_to": 6,  # BO11 default
        "matches": [],
        "g5_match": None,
        "replays": {},
        "pts": {"Blue": 0, "Red": 0},
        "winner": None,
        "revealed": False,
        "running_msg": "",
    }


def _role_and_host(rm: dict, tok: str | None) -> tuple[str, bool]:
    t = tok or ""
    is_host = bool(t) and t == rm.get("host_token")
    if t and rm["tokens"].get("p1") == t:
        return (rm["sides"]["p1"] or "p1"), is_host
    if t and rm["tokens"].get("p2") == t:
        return (rm["sides"]["p2"] or "p2"), is_host
    return ("host" if is_host else "spectator"), is_host


def role_for_token(rm: dict, tok: str | None) -> str:
    return _role_and_host(rm, tok)[0]


def current_bp_turn(rm: dict):
    steps = _steps_for_room(rm)
    idx = rm["bp_idx"]
    if idx >= len(steps):
        return None
    stage, side, kind = steps[idx]
    return {"idx": idx, "stage": stage, "side": side, "kind": kind}


def serialize_room(rm: dict, tok: str | None) -> dict:
    role, is_host = _role_and_host(rm, tok)
    phase = rm["phase"]
    is_blue = role == "Blue"
    is_red = role == "Red"
    can_see_results = (phase == "finished") or (phase == "watching" and is_host) or (phase == "g5_blind_pick")

    # Hide unrevealed swap/lock/g5 secrets!
    so = rm["swap_open"]
    so_pub = {
        "Blue_locked": so["Blue_locked"],
        "Red_locked": so["Red_locked"],
        "Blue": so["Blue"] if (so["Blue_locked"] and so["Red_locked"]) or is_blue else None,
        "Red": so["Red"] if (so["Blue_locked"] and so["Red_locked"]) or is_red else None,
    }
    sl = rm["swap_lock"]
    sl_pub = {
        "Blue_locked": sl["Blue_locked"],
        "Red_locked": sl["Red_locked"],
        "Blue": sl["Blue"] if (sl["Blue_locked"] and sl["Red_locked"]) or is_blue else None,
        "Red": sl["Red"] if (sl["Blue_locked"] and sl["Red_locked"]) or is_red else None,
    }
    sb = rm["swap_blind"]
    reveal_final = phase in ("running", "g5_blind_pick", "running_g5", "watching", "finished")
    sb_pub = {
        "Blue_locked": sb["Blue_locked"],
        "Red_locked": sb["Red_locked"],
        "Blue": sb["Blue"] if reveal_final or is_blue else None,
        "Red": sb["Red"] if reveal_final or is_red else None,
    }
    gp = rm["g5_pick"]
    reveal_g5 = can_see_results and phase in ("watching", "finished")
    gp_pub = {
        "Blue_locked": gp["Blue_locked"],
        "Red_locked": gp["Red_locked"],
        "Blue": gp["Blue"] if reveal_g5 or is_blue else None,
        "Red": gp["Red"] if reveal_g5 or is_red else None,
    }

    pub_pts = rm["pts"] if can_see_results else {"Blue": 0, "Red": 0}
    pub_matches = rm["matches"] if can_see_results else []
    pub_g5 = rm["g5_match"] if (can_see_results and phase in ("watching", "finished")) else None
    pub_winner = rm["winner"] if (can_see_results and phase in ("watching", "finished")) else None
    pub_msg = rm["running_msg"]
    if phase == "watching" and not is_host:
        pub_msg = "🔒 比賽已計算完畢，等待房主按「揭曉總結」通知所有人（防劇透中）…"

    md_raw = rm.get("map_disrupt") or {"Blue": None, "Red": None, "Blue_locked": False, "Red_locked": False}
    md_pub = {
        "Blue_locked": bool(md_raw.get("Blue_locked")),
        "Red_locked": bool(md_raw.get("Red_locked")),
        "Blue": md_raw.get("Blue") if (is_blue or phase != "map_disrupt") else None,
        "Red": md_raw.get("Red") if (is_red or phase != "map_disrupt") else None,
    }
    return {
        "version": "v4.1" if rm.get("enable_v41") else "v4",
        "enable_v41": bool(rm.get("enable_v41", False)),
        "disrupt_log": rm.get("disrupt_log", []),
        "map_disrupt": md_pub,
        "room_id": rm["room_id"],
        "seed": rm["seed"],
        "phase": phase,
        "role": role,
        "is_host": is_host,
        "host_plays": rm.get("host_plays", True),
        "host_nick": rm.get("host_nick", "Host"),
        "p1_claimed": rm.get("p1_claimed", True),
        "p2_claimed": rm.get("p2_claimed", False),
        "spectators": rm.get("spectators", 0),
        "spectator_nicks": rm.get("spectator_nicks", []),
        "revealed": bool(rm.get("revealed", False)),
        "nicks": rm["nicks"],
        "sides": rm["sides"],
        "coin_winner": rm["coin_winner"],
        "i_am_coin_winner": (
            (rm["coin_winner"] == "p1" and tok == rm["tokens"]["p1"]) or
            (rm["coin_winner"] == "p2" and tok == rm["tokens"]["p2"])
        ),
        "turn": current_bp_turn(rm) if phase in ("map_bp_1", "draft_1", "map_bp_2", "map_disrupt", "draft_2") else None,
        "bp_idx": rm["bp_idx"],
        "bp_total": len(_steps_for_room(rm)),
        "map_slots": rm["map_slots"],
        "map_owners": rm.get("map_owners") or {"Blue": {"primary": [], "secondary": []}, "Red": {"primary": [], "secondary": []}},
        "weights_revealed": rm["weights_revealed"],
        "draft": rm["draft"],
        "swap_open": so_pub,
        "swap_lock": sl_pub,
        "swap_blind": sb_pub,
        "g5_pick": gp_pub,
        "pts": pub_pts,
        "matches": pub_matches,
        "g5_match": pub_g5,
        "winner": pub_winner,
        "running_msg": pub_msg,
    }


def _run_m1_to_m4_worker(rid: str):
    with ROOMS_LOCK:
        rm = ROOMS.get(rid)
        if not rm:
            return
        blue_order = list(rm["swap_blind"]["Blue"])
        red_order = list(rm["swap_blind"]["Red"])
        slots = {k: dict(v) for k, v in rm["map_slots"].items()}
        seed = rm["seed"]
        rm["phase"] = "running"
        rm["running_msg"] = "正在模擬 M1～M4（BO11，每局 20 張不重複地圖）…"

    rng = random.Random(seed + 4000)
    pts = {"Blue": 0, "Red": 0}
    matches = []
    for mi in range(1, 5):
        if pts["Blue"] >= 3 or pts["Red"] >= 3:
            break
        w_dict = slots[str(mi)]["weights"]
        drawn = draw_match_maps(w_dict, 20, rng)
        bn, rn = blue_order[mi - 1], red_order[mi - 1]
        mw, wb, wr, games, rps = run_bo11(bn, rn, drawn, seed + mi * 100, first_to=6, match_idx=mi, rid=rid)
        if mw in ("Blue", "Red"):
            pts[mw] += 1
        matches.append({
            "index": mi, "blue": bn, "red": rn, "winner": mw,
            "blue_wins": wb, "red_wins": wr, "weights": w_dict,
            "series_after": f"{pts['Blue']}-{pts['Red']}", "games": games,
        })
        with ROOMS_LOCK:
            if rid in ROOMS:
                ROOMS[rid]["pts"] = dict(pts)
                ROOMS[rid]["matches"] = list(matches)
                ROOMS[rid].setdefault("replays", {}).update(rps)

    with ROOMS_LOCK:
        rm = ROOMS.get(rid)
        if not rm:
            return
        rm["pts"] = pts
        rm["matches"] = matches
        if pts["Blue"] >= 3:
            rm["winner"] = "Blue"
            rm["phase"] = "watching"
            rm["revealed"] = False
            rm["running_msg"] = "藍方先奪 3 分獲勝！（等待房主按「揭曉總結」）"
        elif pts["Red"] >= 3:
            rm["winner"] = "Red"
            rm["phase"] = "watching"
            rm["revealed"] = False
            rm["running_msg"] = "紅方先奪 3 分獲勝！（等待房主按「揭曉總結」）"
        else:
            rm["phase"] = "g5_blind_pick"
            rm["running_msg"] = "🔥 2:2 戰平！進入 G5 真・盲選（可鏡像＋全盲抽 20 張圖）！"
        _save_rooms_state()
        if rm["phase"] == "watching":
            try:
                import update_character_md as _ucm
                _ucm.record_room(rm)
            except Exception as _e:
                print(f"[Character.md auto-update error] {_e}", flush=True)


def _run_g5_worker(rid: str):
    with ROOMS_LOCK:
        rm = ROOMS.get(rid)
        if not rm:
            return
        bn = rm["g5_pick"]["Blue"]
        rn = rm["g5_pick"]["Red"]
        seed = rm["seed"]
        ft = rm["g5_first_to"]
        rm["phase"] = "running_g5"
        rm["running_msg"] = f"🔥 正在模擬 G5 盲選決戰：{bn} vs {rn}（全盲抽 20 張圖）…"

    rng = random.Random(seed + 9999)
    uniform_w = {t: 20.0 for t in MAP_TYPES}
    drawn = draw_match_maps(uniform_w, 20, rng)
    mw, wb, wr, games, rps = run_bo11(bn, rn, drawn, seed + 5000, first_to=ft, match_idx=5, rid=rid)

    with ROOMS_LOCK:
        rm = ROOMS.get(rid)
        if not rm:
            return
        if mw in ("Blue", "Red"):
            rm["pts"][mw] += 1
        rm.setdefault("replays", {}).update(rps)
        rm["g5_match"] = {
            "index": 5, "blue": bn, "red": rn, "winner": mw,
            "blue_wins": wb, "red_wins": wr, "games": games, "mirror": (bn == rn),
        }
        rm["winner"] = mw
        rm["phase"] = "watching"
        rm["revealed"] = False
        rm["running_msg"] = f"🏆 G5 決戰結束！{mw} 奪冠！（等待房主按「揭曉總結」）"
        _save_rooms_state()
        try:
            import update_character_md as _ucm
            _ucm.record_room(rm)
        except Exception as _e:
            print(f"[Character.md auto-update error] {_e}", flush=True)


def build_init_payload() -> dict:
    return {
        "version": "v4",
        "roster": [
            {
                "name": name,
                "title": BOT_META_V4[name]["title"],
                "avatar": f"/avatars/{BOT_META_V4[name]['avatar']}",
                "home": BOT_META_V4[name]["home"],
                "weak": BOT_META_V4[name]["weak"],
            }
            for name in v4_arena.ROSTER_16
        ],
        "map_types": [{"id": t, "label": MAP_LABELS[t]} for t in MAP_TYPES],
        "bp_steps": BP_STEPS,
    }


def _advance_bp_phase(rm: dict):
    t = current_bp_turn(rm)
    if t is None:
        # draft_2 finished -> ensure any empty slots filled, reveal ALL remaining 20% weights NOW, then enter swap_open!
        _fill_missing_map_slots(rm)
        for i in range(1, 5):
            slot = rm["map_slots"][str(i)]
            slot["weights"] = compute_final_weights(slot)
        rm["weights_revealed"] = True
        rm["phase"] = "swap_open"
    else:
        if rm.get("enable_v41"):
            if t["stage"] == "map_bp_2":
                # Before second map round (secondary picks), fill remaining 1 random primary slot
                while any(rm["map_slots"][str(i)]["primary"] is None for i in range(1, 5)):
                    _fill_one_random_primary(rm, salt=202)
            elif t["stage"] == "draft_2":
                # After map_disrupt settles, fill any remaining empty slots and reveal ALL maps & weights!
                _fill_missing_map_slots(rm)
                for i in range(1, 5):
                    slot = rm["map_slots"][str(i)]
                    slot["weights"] = compute_final_weights(slot)
                rm["weights_revealed"] = True
        rm["phase"] = t["stage"]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def _send_json(self, obj, code=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _read_body(self) -> dict:
        ln = int(self.headers.get("Content-Length", "0"))
        if ln <= 0:
            return {}
        return json.loads(self.rfile.read(ln).decode("utf-8"))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/" or path == "/index.html":
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        if path.startswith("/avatars/"):
            fname = os.path.basename(path)
            fpath = os.path.join(AVATARS_DIR, fname)
            if os.path.isfile(fpath):
                ctype = mimetypes.guess_type(fpath)[0] or "image/jpeg"
                with open(fpath, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            self._send_json({"error": "avatar not found"}, 404)
            return

        if path == "/api/init":
            self._send_json(build_init_payload())
            return

        if path == "/api/room/replay":
            rid = (qs.get("room_id") or [""])[0].upper()
            tok = (qs.get("token") or [""])[0]
            key = (qs.get("key") or [""])[0]
            if not key:
                m_i = (qs.get("match") or [""])[0]
                g_i = (qs.get("game") or [""])[0]
                if m_i and g_i:
                    key = f"{m_i}:{g_i}"
            with ROOMS_LOCK:
                rm = ROOMS.get(rid)
                if not rm:
                    self._send_json({"error": "room not found"}, 404)
                    return
                _, is_host = _role_and_host(rm, tok)
                phase = rm["phase"]
                # Anti-spoiler: during watching, only host can view replays!
                if phase == "watching" and not is_host:
                    self._send_json({"error": "waiting for host to reveal results"}, 403)
                    return
                if phase not in ("watching", "finished", "g5_blind_pick", "running", "running_g5"):
                    self._send_json({"error": "replays not ready"}, 409)
                    return
                if key:
                    rec = (rm.get("replays") or {}).get(key)
                    if not rec:
                        fpath = os.path.join(REPLAYS_DIR, f"{rid}_{key.replace(':','_')}.json")
                        if os.path.isfile(fpath):
                            with open(fpath, "r", encoding="utf-8") as f:
                                rec = json.load(f)
                    if not rec:
                        self._send_json({"error": f"replay {key} not found"}, 404)
                        return
                    self._send_json(rec)
                    return
                # No key -> return full v3.1-compatible series object with embedded game replays!
                out_matches = []
                all_m = list(rm.get("matches") or [])
                if rm.get("g5_match"):
                    all_m.append(rm["g5_match"])
                for m in all_m:
                    m_games = []
                    for g in m.get("games", []):
                        rk = g.get("replay_key") or f"{m['index']}:{g['g']}"
                        rec = (rm.get("replays") or {}).get(rk)
                        if not rec:
                            fpath = os.path.join(REPLAYS_DIR, f"{rid}_{rk.replace(':','_')}.json")
                            if os.path.isfile(fpath):
                                try:
                                    with open(fpath, "r", encoding="utf-8") as f:
                                        rec = json.load(f)
                                except Exception:
                                    rec = None
                        if rec:
                            m_games.append(rec)
                    out_matches.append({
                        "index": m["index"],
                        "blue": m["blue"],
                        "red": m["red"] if isinstance(m.get("red"), str) else ((rm.get("g5_pick") or {}).get("Red") or ""),
                        "winner": m["winner"],
                        "blue_wins": m.get("blue_wins", 0),
                        "red_wins": m.get("red_wins", m.get("red") if isinstance(m.get("red"), int) else 0),
                        "mirror": bool(m.get("mirror", False)),
                        "weights": m.get("weights"),
                        "games": m_games,
                    })
                self._send_json({
                    "room_id": rid,
                    "pts": rm["pts"],
                    "winner": rm["winner"],
                    "matches": out_matches,
                    "blue_order": rm["swap_blind"]["Blue"],
                    "red_order": rm["swap_blind"]["Red"],
                })
            return

        if path == "/api/history":
            items = []
            if os.path.isdir(REPLAYS_DIR):
                for fn in sorted(os.listdir(REPLAYS_DIR), reverse=True):
                    if not fn.endswith("_series.json"):
                        continue
                    fp = os.path.join(REPLAYS_DIR, fn)
                    try:
                        with open(fp, "r", encoding="utf-8") as f:
                            d = json.load(f)
                        items.append({
                            "id": fn,
                            "room_id": d.get("room_id", ""),
                            "blue_nick": d.get("blue_nick", "Blue"),
                            "red_nick": d.get("red_nick", "Red"),
                            "pts": d.get("pts", {"Blue": 0, "Red": 0}),
                            "winner": d.get("winner", ""),
                            "ts": os.path.getmtime(fp),
                        })
                    except Exception:
                        pass
            self._send_json({"items": items[:40]})
            return

        if path == "/api/history/replay":
            fid = (qs.get("id") or [""])[0].strip()
            if not fid or "/" in fid or "\\" in fid or ".." in fid or not fid.endswith(".json"):
                self._send_json({"error": "invalid id"}, 400)
                return
            fp = os.path.join(REPLAYS_DIR, fid)
            if not os.path.isfile(fp):
                self._send_json({"error": "not found"}, 404)
                return
            with open(fp, "r", encoding="utf-8") as f:
                self._send_json(json.load(f))
            return

        if path == "/api/room/state":
            rid = (qs.get("room_id") or [""])[0].upper()
            tok = (qs.get("token") or [""])[0]
            with ROOMS_LOCK:
                rm = ROOMS.get(rid)
                if not rm:
                    self._send_json({"error": "room not found"}, 404)
                    return
                self._send_json(serialize_room(rm, tok))
            return

        self._send_json({"error": "not found"}, 404)

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = self._read_body()
        except Exception:
            self._send_json({"error": "invalid json"}, 400)
            return

        if path == "/api/room/create":
            nick = str(body.get("nick") or "Host")[:24]
            host_plays = bool(body.get("host_plays", True))
            enable_v41 = bool(body.get("enable_v41", False))
            solo = bool(body.get("solo", False))
            raw_seed = body.get("seed")
            seed = int(raw_seed) if (raw_seed not in (None, "")) else None
            rm = new_room(nick, seed, host_plays=(host_plays or solo), enable_v41=enable_v41)
            if solo:
                rm["solo"] = True
                rm["nicks"]["p1"] = "Blue (本機)"
                rm["nicks"]["p2"] = "Red (本機)"
                rm["p1_claimed"] = True
                rm["p2_claimed"] = True
                rm["sides"]["p1"] = "Blue"
                rm["sides"]["p2"] = "Red"
                rm["phase"] = "map_bp_1"
            with ROOMS_LOCK:
                ROOMS[rm["room_id"]] = rm
                _save_rooms_state()
            self._send_json({
                "room_id": rm["room_id"],
                "token": rm["host_token"],
                "host_token": rm["host_token"],
                "p1_token": rm["tokens"]["p1"],
                "p2_token": rm["tokens"]["p2"],
                "blue_token": rm["tokens"]["p1"] if solo else "",
                "red_token": rm["tokens"]["p2"] if solo else "",
                "solo": solo,
                "host_plays": rm["host_plays"],
                "enable_v41": enable_v41,
                "seed": rm["seed"],
                "state": serialize_room(rm, rm["host_token"]),
            })
            return

        rid = str(body.get("room_id") or "").upper().strip()
        tok = str(body.get("token") or "").strip()

        if path == "/api/room/join":
            nick = str(body.get("nick") or "Challenger").strip()[:24] or "Challenger"
            want = str(body.get("role") or "player").strip()
            with ROOMS_LOCK:
                rm = ROOMS.get(rid)
                if not rm:
                    self._send_json({"error": "room not found"}, 404)
                    return
                # 1) Token-bound seat claim (prevents P1/P2 from stealing each other!)
                if tok:
                    if tok == rm["tokens"]["p1"]:
                        rm["p1_claimed"] = True
                        rm["nicks"]["p1"] = nick
                        self._send_json({"room_id": rid, "role": rm["sides"]["p1"] or "p1", "token": tok, "state": serialize_room(rm, tok)})
                        return
                    if tok == rm["tokens"]["p2"]:
                        rm["p2_claimed"] = True
                        rm["nicks"]["p2"] = nick
                        self._send_json({"room_id": rid, "role": rm["sides"]["p2"] or "p2", "token": tok, "state": serialize_room(rm, tok)})
                        return
                    if tok == rm["host_token"]:
                        self._send_json({"room_id": rid, "role": "host", "token": tok, "state": serialize_room(rm, tok)})
                        return
                # 2) Player seat claim (idempotent by nick)
                if want in ("player", "Blue", "Red"):
                    if rm.get("p1_claimed") and rm["nicks"]["p1"] == nick:
                        t1 = rm["tokens"]["p1"]
                        self._send_json({"room_id": rid, "role": rm["sides"]["p1"] or "p1", "token": t1, "state": serialize_room(rm, t1)})
                        return
                    if rm.get("p2_claimed") and rm["nicks"]["p2"] == nick:
                        t2 = rm["tokens"]["p2"]
                        self._send_json({"room_id": rid, "role": rm["sides"]["p2"] or "p2", "token": t2, "state": serialize_room(rm, t2)})
                        return
                    if not rm.get("p1_claimed"):
                        rm["p1_claimed"] = True
                        rm["nicks"]["p1"] = nick
                        t1 = rm["tokens"]["p1"]
                        self._send_json({"room_id": rid, "role": rm["sides"]["p1"] or "p1", "token": t1, "state": serialize_room(rm, t1)})
                        return
                    if not rm.get("p2_claimed"):
                        rm["p2_claimed"] = True
                        rm["nicks"]["p2"] = nick
                        t2 = rm["tokens"]["p2"]
                        self._send_json({"room_id": rid, "role": rm["sides"]["p2"] or "p2", "token": t2, "state": serialize_room(rm, t2)})
                        return
                # 3) Deduplicated spectator join
                sn = rm.setdefault("spectator_nicks", [])
                if nick not in sn:
                    sn.append(nick)
                    rm["spectators"] = len(sn)
                self._send_json({"room_id": rid, "role": "spectator", "token": "", "state": serialize_room(rm, "")})
            return

        with ROOMS_LOCK:
            rm = ROOMS.get(rid)
            if not rm:
                self._send_json({"error": "room not found"}, 404)
                return
            role, is_host = _role_and_host(rm, tok)

            if path == "/api/room/start":
                if not is_host:
                    self._send_json({"error": "only host can start"}, 403)
                    return
                if not (rm.get("p1_claimed") and rm.get("p2_claimed")):
                    self._send_json({"error": "need both player 1 and player 2"}, 400)
                    return
                rng = random.Random(rm["seed"])
                rm["coin_winner"] = rng.choice(["p1", "p2"])
                rm["phase"] = "coin_pick"
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/pick_side":
                if rm["phase"] != "coin_pick":
                    self._send_json({"error": "wrong phase"}, 400)
                    return
                cw = rm["coin_winner"]
                if tok != rm["tokens"][cw]:
                    self._send_json({"error": "not coin winner"}, 403)
                    return
                side = body.get("side")
                if side not in ("Blue", "Red"):
                    self._send_json({"error": "invalid side"}, 400)
                    return
                other = "p2" if cw == "p1" else "p1"
                rm["sides"][cw] = side
                rm["sides"][other] = "Red" if side == "Blue" else "Blue"
                if rm.get("enable_v41"):
                    _fill_one_random_primary(rm, salt=101)
                rm["phase"] = "map_bp_1"
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/map_bp":
                t = current_bp_turn(rm)
                if not t or t["stage"] not in ("map_bp_1", "map_bp_2"):
                    self._send_json({"error": "not map_bp phase"}, 400)
                    return
                if role != t["side"]:
                    self._send_json({"error": f"waiting for {t['side']}"}, 403)
                    return
                match_num = str(body.get("match_num"))
                map_type = body.get("map_type")
                if match_num not in rm["map_slots"] or map_type not in MAP_TYPES:
                    self._send_json({"error": "invalid match_num or map_type"}, 400)
                    return
                slot_key = t["kind"]  # "primary" or "secondary"
                other_key = "secondary" if slot_key == "primary" else "primary"
                if rm["map_slots"][match_num][slot_key] is not None:
                    self._send_json({"error": f"M{match_num} {slot_key} already locked"}, 400)
                    return
                if rm["map_slots"][match_num][other_key] == map_type:
                    self._send_json({"error": f"M{match_num} primary and secondary cannot be the same terrain ({map_type})"}, 400)
                    return
                owners = rm.setdefault("map_owners", {"Blue": {"primary": [], "secondary": []}, "Red": {"primary": [], "secondary": []}})
                role_list = owners.setdefault(role, {"primary": [], "secondary": []}).setdefault(slot_key, [])
                if map_type in role_list:
                    kind_zh = "主" if slot_key == "primary" else "次"
                    self._send_json({"error": f"你已選過 {map_type} 作為{kind_zh}圖（每人每種地形主／次最多各選 1 次）"}, 400)
                    return
                role_list.append(map_type)
                rm["map_slots"][match_num][slot_key] = map_type
                rm["map_slots"][match_num][f"{slot_key}_by"] = role
                rm["bp_idx"] += 1
                _advance_bp_phase(rm)
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/map_disrupt":
                t = current_bp_turn(rm)
                if not t or t["stage"] != "map_disrupt":
                    self._send_json({"error": "not map_disrupt phase"}, 400)
                    return
                if role not in ("Blue", "Red"):
                    self._send_json({"error": "only Blue/Red can submit map_disrupt"}, 403)
                    return
                md = rm.setdefault("map_disrupt", {"Blue": None, "Red": None, "Blue_locked": False, "Red_locked": False})
                if md.get(f"{role}_locked"):
                    self._send_json({"error": f"{role} already locked map_disrupt"}, 400)
                    return
                action = str(body.get("action") or "skip")
                if action == "skip":
                    entry = {"action": "skip"}
                elif action == "reroll":
                    mnum = str(body.get("match_num") or "")
                    slot_key = str(body.get("slot") or "primary")
                    if mnum not in rm["map_slots"] or slot_key not in ("primary", "secondary"):
                        self._send_json({"error": "invalid match_num or slot"}, 400)
                        return
                    if rm["map_slots"][mnum][slot_key] is None:
                        self._send_json({"error": f"M{mnum} {slot_key} is empty"}, 400)
                        return
                    entry = {"action": "reroll", "match_num": mnum, "slot": slot_key}
                elif action == "swap_ps":
                    mnum = str(body.get("match_num") or "")
                    if mnum not in rm["map_slots"]:
                        self._send_json({"error": "invalid match_num"}, 400)
                        return
                    sl = rm["map_slots"][mnum]
                    if sl["primary"] is None or sl["secondary"] is None:
                        self._send_json({"error": f"M{mnum} needs both primary and secondary to swap"}, 400)
                        return
                    entry = {"action": "swap_ps", "match_num": mnum}
                elif action == "swap":
                    ma = str(body.get("match_a") or "")
                    mb = str(body.get("match_b") or "")
                    if ma not in rm["map_slots"] or mb not in rm["map_slots"] or ma == mb:
                        self._send_json({"error": "invalid match_a / match_b"}, 400)
                        return
                    entry = {"action": "swap", "match_a": ma, "match_b": mb}
                else:
                    self._send_json({"error": "invalid action (skip|reroll|swap)"}, 400)
                    return
                md[role] = entry
                md[f"{role}_locked"] = True
                # Execute BOTH simultaneously only after both Blue & Red lock!
                # Resolution rules:
                # 1. Identical action on the same target cancels out (no effect).
                # 2. Otherwise, reroll executes BEFORE swap_ps (e.g., P=1,S=3 + reroll P->4 + swap_ps => P=3,S=4).
                if md["Blue_locked"] and md["Red_locked"]:
                    dlog = rm.setdefault("disrupt_log", [])
                    e_red, e_blue = md["Red"], md["Blue"]
                    cancelled = set()
                    # Check mutual cancellation for identical actions on same target
                    if e_red["action"] == e_blue["action"]:
                        act_same = e_red["action"]
                        if act_same == "reroll" and e_red["match_num"] == e_blue["match_num"] and e_red["slot"] == e_blue["slot"]:
                            mnum, slot_key = e_red["match_num"], e_red["slot"]
                            cancelled.update(("Red", "Blue"))
                            for sname in ("Red", "Blue"):
                                dlog.append({"side": sname, "action": "cancel", "match_num": int(mnum), "slot": slot_key, "msg": f"{sname} 重抽 M{mnum} {slot_key}（雙方同格同動作，已抵銷）"})
                        elif act_same == "swap_ps" and e_red["match_num"] == e_blue["match_num"]:
                            mnum = e_red["match_num"]
                            cancelled.update(("Red", "Blue"))
                            for sname in ("Red", "Blue"):
                                dlog.append({"side": sname, "action": "cancel", "match_num": int(mnum), "msg": f"{sname} 互換 M{mnum} 主次（雙方同動作，已抵銷）"})
                        elif act_same == "swap" and {e_red["match_a"], e_red["match_b"]} == {e_blue["match_a"], e_blue["match_b"]}:
                            ma, mb = e_red["match_a"], e_red["match_b"]
                            cancelled.update(("Red", "Blue"))
                            for sname in ("Red", "Blue"):
                                dlog.append({"side": sname, "action": "cancel", "match_a": int(ma), "match_b": int(mb), "msg": f"{sname} 對調 M{ma} ↔ M{mb}（雙方同動作，已抵銷）"})

                    # Fixed priority order: skip -> reroll -> swap_ps -> legacy swap
                    action_prio = {"skip": 0, "reroll": 1, "swap_ps": 2, "swap": 3}
                    pending = [(idx_s, sname, md[sname]) for idx_s, sname in enumerate(("Red", "Blue")) if sname not in cancelled]
                    pending.sort(key=lambda item: (action_prio.get(item[2]["action"], 9), item[0]))
                    for idx_s, sname, e in pending:
                        act = e["action"]
                        if act == "skip":
                            dlog.append({"side": sname, "action": "skip", "msg": f"{sname} 放棄地形干擾"})
                        elif act == "reroll":
                            mnum, slot_key = e["match_num"], e["slot"]
                            sl = rm["map_slots"][mnum]
                            if sl[slot_key] is None:
                                dlog.append({"side": sname, "action": "skip", "msg": f"{sname} 重抽 M{mnum} {slot_key} 失敗（已成空槽）"})
                            else:
                                other_key = "secondary" if slot_key == "primary" else "primary"
                                old_t = sl[slot_key]
                                pool = [x for x in MAP_TYPES if x not in (old_t, sl[other_key])]
                                rng = random.Random(rm["seed"] + (rm["bp_idx"] + idx_s + 1) * 131)
                                sl[slot_key] = rng.choice(pool)
                                dlog.append({"side": sname, "action": "reroll", "match_num": int(mnum), "slot": slot_key, "from": old_t, "to": sl[slot_key], "msg": f"{sname} 重抽 M{mnum} {slot_key}: {old_t} -> {sl[slot_key]}"})
                        elif act == "swap_ps":
                            mnum = e["match_num"]
                            sl = rm["map_slots"][mnum]
                            if sl["primary"] is None or sl["secondary"] is None:
                                dlog.append({"side": sname, "action": "skip", "msg": f"{sname} M{mnum} 主次互換失敗（存在空槽）"})
                            else:
                                sl["primary"], sl["secondary"] = sl["secondary"], sl["primary"]
                                dlog.append({"side": sname, "action": "swap_ps", "match_num": int(mnum), "msg": f"{sname} 互換 M{mnum} 主圖 ↔ 次圖"})
                        elif act == "swap":
                            ma, mb = e["match_a"], e["match_b"]
                            rm["map_slots"][ma], rm["map_slots"][mb] = rm["map_slots"][mb], rm["map_slots"][ma]
                            dlog.append({"side": sname, "action": "swap", "match_a": int(ma), "match_b": int(mb), "msg": f"{sname} 對調 M{ma} ↔ M{mb} 地形設定"})
                    rm["bp_idx"] += 1
                    _advance_bp_phase(rm)
                _save_rooms_state()
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/draft":
                t = current_bp_turn(rm)
                if not t or t["stage"] not in ("draft_1", "draft_2"):
                    self._send_json({"error": "not draft phase"}, 400)
                    return
                if role != t["side"]:
                    self._send_json({"error": f"waiting for {t['side']}"}, 403)
                    return
                bot_name = body.get("bot_name")
                if bot_name not in v4_arena.ROSTER_16:
                    self._send_json({"error": "unknown bot"}, 400)
                    return
                used = set(rm["draft"]["Blue"]["bans"] + rm["draft"]["Red"]["bans"] + rm["draft"]["Blue"]["picks"] + rm["draft"]["Red"]["picks"])
                if bot_name in used:
                    self._send_json({"error": "bot already used"}, 400)
                    return
                if t["kind"] == "ban":
                    rm["draft"][role]["bans"].append(bot_name)
                else:
                    rm["draft"][role]["picks"].append(bot_name)
                rm["bp_idx"] += 1
                _advance_bp_phase(rm)
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/submit_open_swap":
                if rm["phase"] != "swap_open" or role not in ("Blue", "Red"):
                    self._send_json({"error": "wrong phase or role"}, 400)
                    return
                order = body.get("order") or []
                base = rm["draft"][role]["picks"]
                if swap_distance(base, order) > 1:
                    self._send_json({"error": "open swap distance must be <= 1"}, 400)
                    return
                rm["swap_open"][role] = list(order)
                rm["swap_open"][f"{role}_locked"] = True
                if rm["swap_open"]["Blue_locked"] and rm["swap_open"]["Red_locked"]:
                    rm["phase"] = "swap_lock"
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/submit_lock":
                if rm["phase"] != "swap_lock" or role not in ("Blue", "Red"):
                    self._send_json({"error": "wrong phase or role"}, 400)
                    return
                slot = int(body.get("lock_slot") or 0)
                if slot not in (1, 2, 3, 4):
                    self._send_json({"error": "lock_slot must be 1..4"}, 400)
                    return
                rm["swap_lock"][role] = slot
                rm["swap_lock"][f"{role}_locked"] = True
                if rm["swap_lock"]["Blue_locked"] and rm["swap_lock"]["Red_locked"]:
                    rm["phase"] = "swap_blind"
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/submit_blind":
                if rm["phase"] != "swap_blind" or role not in ("Blue", "Red"):
                    self._send_json({"error": "wrong phase or role"}, 400)
                    return
                order = body.get("order") or []
                base = rm["draft"][role]["picks"]
                after_open = rm["swap_open"][role]
                if swap_distance(after_open, order) > 1:
                    self._send_json({"error": "blind swap distance must be <= 1"}, 400)
                    return
                opp = "Red" if role == "Blue" else "Blue"
                locked_idx = rm["swap_lock"][opp] - 1
                # Hard lock check + revert exemption
                if order[locked_idx] != after_open[locked_idx]:
                    open_changed = {i for i in range(4) if base[i] != after_open[i]}
                    blind_changed = {i for i in range(4) if after_open[i] != order[i]}
                    if not (locked_idx in open_changed and blind_changed == open_changed and order == base):
                        self._send_json({"error": f"slot #{locked_idx+1} is hard-locked by opponent"}, 400)
                        return
                rm["swap_blind"][role] = list(order)
                rm["swap_blind"][f"{role}_locked"] = True
                if rm["swap_blind"]["Blue_locked"] and rm["swap_blind"]["Red_locked"]:
                    threading.Thread(target=_run_m1_to_m4_worker, args=(rid,), daemon=True).start()
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/submit_g5":
                if rm["phase"] != "g5_blind_pick" or role not in ("Blue", "Red"):
                    self._send_json({"error": "not g5_blind_pick phase"}, 400)
                    return
                bot_name = body.get("bot_name")
                if bot_name not in v4_arena.ROSTER_16:
                    self._send_json({"error": "unknown bot"}, 400)
                    return
                allowed_g5 = set((rm["draft"]["Blue"]["picks"] or []) + (rm["draft"]["Red"]["picks"] or []))
                if bot_name not in allowed_g5:
                    self._send_json({"error": "G5 blind pick must be one of the 8 picked champions"}, 400)
                    return
                rm["g5_pick"][role] = bot_name
                rm["g5_pick"][f"{role}_locked"] = True
                if rm["g5_pick"]["Blue_locked"] and rm["g5_pick"]["Red_locked"]:
                    threading.Thread(target=_run_g5_worker, args=(rid,), daemon=True).start()
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/reveal":
                if not is_host:
                    self._send_json({"error": "only host can reveal"}, 403)
                    return
                if rm["phase"] != "watching":
                    self._send_json({"error": "not watching phase"}, 400)
                    return
                rm["revealed"] = True
                rm["phase"] = "finished"
                if rm["winner"]:
                    rm["running_msg"] = f"🏆 房主已揭曉總結！{rm['winner']} 獲勝（{rm['pts']['Blue']} - {rm['pts']['Red']}）！"
                _save_rooms_state()
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/rematch":
                if not is_host:
                    self._send_json({"error": "only host"}, 403)
                    return
                old_host_plays = rm.get("host_plays", True)
                old_v41 = bool(rm.get("enable_v41", False))
                old_p1_tok, old_p2_tok = rm["tokens"]["p1"], rm["tokens"]["p2"]
                old_n1, old_n2 = rm["nicks"]["p1"], rm["nicks"]["p2"]
                old_c1, old_c2 = rm.get("p1_claimed", True), rm.get("p2_claimed", False)
                old_sn = list(rm.get("spectator_nicks", []))
                nr = new_room(rm.get("host_nick", "Host"), host_plays=old_host_plays, enable_v41=old_v41)
                nr["room_id"] = rid
                nr["host_token"] = rm["host_token"]
                nr["tokens"]["p1"] = old_p1_tok
                nr["tokens"]["p2"] = old_p2_tok
                nr["nicks"]["p1"] = old_n1
                nr["nicks"]["p2"] = old_n2
                nr["p1_claimed"] = old_c1
                nr["p2_claimed"] = old_c2
                nr["spectator_nicks"] = old_sn
                nr["spectators"] = len(old_sn)
                ROOMS[rid] = nr
                self._send_json(serialize_room(nr, tok))
                return

        self._send_json({"error": "not found"}, 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=3196)
    args = ap.parse_args()
    _load_rooms_state()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"BP Draft Cup v4 Server listening on http://{args.host}:{args.port} (16 champions, NO budget, G5 Blind Pick)", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
