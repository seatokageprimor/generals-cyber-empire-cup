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
    "v4_zerg_rush":       {"title": "噬星惡狼",   "avatar": "zergling_12d_v3.jpg",   "home": ["rush_open", "standard"],   "weak": ["choke_fort", "macro_wide"]},
    "v4_zerg_v2":         {"title": "冥鋼犬",     "avatar": "zergling_12d_v2.jpg",   "home": ["standard", "macro_wide"],  "weak": ["choke_fort", "macro_rich"]},
    "v4_zerg_v1":         {"title": "影月蒼狼",   "avatar": "zergling_12d_bot.jpg",  "home": ["rush_open", "macro_rich"], "weak": ["standard", "choke_fort"]},
    "v4_8bg_allin":       {"title": "光錐盡頭",   "avatar": "protoss_8bg_v2.jpg",    "home": ["rush_open", "standard"],   "weak": ["macro_rich", "macro_wide"]},
    "v4_monk_late":       {"title": "不動明王",   "avatar": "monk_bot_v7.jpg",       "home": ["choke_fort", "macro_wide"],"weak": ["rush_open", "standard"]},
    "v4_monk_v6":         {"title": "第七局神",   "avatar": "monk_bot_v6.jpg",       "home": ["standard", "macro_rich"],  "weak": ["rush_open", "choke_fort"]},
    "v4_monk_fort":       {"title": "灰燼堡壘",   "avatar": "monk_v7_lite.jpg",      "home": ["choke_fort", "macro_rich"],"weak": ["rush_open", "macro_wide"]},
    "v4_monk_v5":         {"title": "守門人",     "avatar": "monk_bot_v5.jpg",       "home": ["macro_rich", "macro_wide"],"weak": ["rush_open", "choke_fort"]},
    "v4_hakimi_assassin": {"title": "全能暴君",   "avatar": "hakimi_bot_v4.jpg",     "home": ["rush_open", "macro_wide"], "weak": ["choke_fort", "macro_rich"]},
    "v4_chimera":         {"title": "雙冕奇美拉", "avatar": "hakimi_chimera_b.jpg",  "home": ["macro_rich", "macro_wide"],"weak": ["standard", "choke_fort"]},
    "v4_hakimi_v3":       {"title": "無聲斬",     "avatar": "hakimi_bot_v3.jpg",     "home": ["standard", "macro_wide"],  "weak": ["rush_open", "macro_rich"]},
    "v4_regicide":        {"title": "真・弑君者", "avatar": "regicide.jpg",          "home": ["rush_open", "choke_fort"], "weak": ["macro_rich", "macro_wide"]},
    "v4_gpt":             {"title": "天機",       "avatar": "GPT.jpg",               "home": ["standard", "macro_rich"],  "weak": ["choke_fort", "macro_wide"]},
    "v4_gemini_kaitu":    {"title": "雙子開圖",   "avatar": "Gemini.jpg",            "home": ["macro_rich", "macro_wide"],"weak": ["rush_open", "choke_fort"]},
    "v4_longzun":         {"title": "玄淵龍尊",   "avatar": "xuanyuan_longzun_v5.jpg","home": ["choke_fort", "standard"], "weak": ["rush_open", "macro_wide"]},
    "v4_proxy_cannon":    {"title": "折躍光砲",   "avatar": "proxy_cannon.jpg",      "home": ["choke_fort", "macro_wide"],"weak": ["standard", "macro_rich"]},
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

ROOMS: dict[str, dict] = {}
ROOMS_LOCK = threading.Lock()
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


def run_bo11(blue_name: str, red_name: str, maps: list[dict], seed_start: int, first_to: int = 6):
    cls_b, _ = ga.load_bot_class(V4_BOTS[blue_name]["path"])
    cls_r, _ = ga.load_bot_class(V4_BOTS[red_name]["path"])
    wb = wr = 0
    games = []
    for gi, m in enumerate(maps):
        if wb >= first_to or wr >= first_to:
            break
        swap = v4_arena.BO11_SWAP[gi % len(v4_arena.BO11_SWAP)]
        r = ga.run_game(cls_b, cls_r, seed_start + gi, swap=swap, enforce_time=True, board=ladder.map_to_board(m))
        wia = r["winner_is_a"]
        if wia is True:
            wb += 1
            wside = "Blue"
        elif wia is False:
            wr += 1
            wside = "Red"
        else:
            wside = "Draw"
        games.append({
            "g": gi + 1, "map_id": m["id"], "map_type": m["type"],
            "winner": wside, "steps": r["steps"], "score": f"{wb}-{wr}",
        })
    winner = "Blue" if wb > wr else ("Red" if wr > wb else "Draw")
    return winner, wb, wr, games


def new_room(host_nick: str = "Host", seed: int | None = None) -> dict:
    rid = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    return {
        "room_id": rid,
        "seed": seed if seed is not None else random.randint(100000, 999999),
        "phase": "lobby",
        "created_at": time.time(),
        "tokens": {"p1": secrets.token_hex(8), "p2": None},
        "nicks": {"p1": host_nick, "p2": None},
        "sides": {"p1": None, "p2": None},
        "coin_winner": None,
        "bp_idx": 0,
        "map_slots": {str(i): {"primary": None, "secondary": None, "weights": None} for i in range(1, 5)},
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
        "pts": {"Blue": 0, "Red": 0},
        "winner": None,
        "running_msg": "",
    }


def role_for_token(rm: dict, tok: str | None) -> str:
    if not tok:
        return "spectator"
    for p in ("p1", "p2"):
        if rm["tokens"].get(p) == tok:
            return rm["sides"][p] or p
    return "spectator"


def current_bp_turn(rm: dict):
    idx = rm["bp_idx"]
    if idx >= len(BP_STEPS):
        return None
    stage, side, kind = BP_STEPS[idx]
    return {"idx": idx, "stage": stage, "side": side, "kind": kind}


def serialize_room(rm: dict, tok: str | None) -> dict:
    role = role_for_token(rm, tok)
    phase = rm["phase"]
    is_blue = role == "Blue"
    is_red = role == "Red"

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
    reveal_final = phase in ("running", "g5_blind_pick", "running_g5", "finished")
    sb_pub = {
        "Blue_locked": sb["Blue_locked"],
        "Red_locked": sb["Red_locked"],
        "Blue": sb["Blue"] if reveal_final or is_blue else None,
        "Red": sb["Red"] if reveal_final or is_red else None,
    }
    gp = rm["g5_pick"]
    gp_pub = {
        "Blue_locked": gp["Blue_locked"],
        "Red_locked": gp["Red_locked"],
        "Blue": gp["Blue"] if phase in ("running_g5", "finished") or is_blue else None,
        "Red": gp["Red"] if phase in ("running_g5", "finished") or is_red else None,
    }

    return {
        "version": "v4",
        "room_id": rm["room_id"],
        "seed": rm["seed"],
        "phase": phase,
        "role": role,
        "nicks": rm["nicks"],
        "sides": rm["sides"],
        "coin_winner": rm["coin_winner"],
        "i_am_coin_winner": (
            (rm["coin_winner"] == "p1" and tok == rm["tokens"]["p1"]) or
            (rm["coin_winner"] == "p2" and tok == rm["tokens"]["p2"])
        ),
        "turn": current_bp_turn(rm) if phase in ("map_bp_1", "draft_1", "map_bp_2", "draft_2") else None,
        "bp_idx": rm["bp_idx"],
        "bp_total": len(BP_STEPS),
        "map_slots": rm["map_slots"],
        "weights_revealed": rm["weights_revealed"],
        "draft": rm["draft"],
        "swap_open": so_pub,
        "swap_lock": sl_pub,
        "swap_blind": sb_pub,
        "g5_pick": gp_pub,
        "pts": rm["pts"],
        "matches": rm["matches"],
        "g5_match": rm["g5_match"],
        "winner": rm["winner"],
        "running_msg": rm["running_msg"],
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
        mw, wb, wr, games = run_bo11(bn, rn, drawn, seed + mi * 100, first_to=6)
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

    with ROOMS_LOCK:
        rm = ROOMS.get(rid)
        if not rm:
            return
        rm["pts"] = pts
        rm["matches"] = matches
        if pts["Blue"] >= 3:
            rm["winner"] = "Blue"
            rm["phase"] = "finished"
            rm["running_msg"] = "藍方先奪 3 分獲勝！"
        elif pts["Red"] >= 3:
            rm["winner"] = "Red"
            rm["phase"] = "finished"
            rm["running_msg"] = "紅方先奪 3 分獲勝！"
        else:
            rm["phase"] = "g5_blind_pick"
            rm["running_msg"] = "🔥 2:2 戰平！進入 G5 真・盲選（可鏡像＋全盲抽 20 張圖）！"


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
    mw, wb, wr, games = run_bo11(bn, rn, drawn, seed + 5000, first_to=ft)

    with ROOMS_LOCK:
        rm = ROOMS.get(rid)
        if not rm:
            return
        if mw in ("Blue", "Red"):
            rm["pts"][mw] += 1
        rm["g5_match"] = {
            "index": 5, "blue": bn, "red": rn, "winner": mw,
            "blue_wins": wb, "red": wr, "games": games, "mirror": (bn == rn),
        }
        rm["winner"] = mw
        rm["phase"] = "finished"
        rm["running_msg"] = f"🏆 G5 決戰結束！{mw} 奪冠！"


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
        # draft_2 finished -> reveal ALL remaining 20% weights NOW, then enter swap_open!
        for i in range(1, 5):
            slot = rm["map_slots"][str(i)]
            slot["weights"] = compute_final_weights(slot)
        rm["weights_revealed"] = True
        rm["phase"] = "swap_open"
    else:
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
            rm = new_room(nick, body.get("seed"))
            with ROOMS_LOCK:
                ROOMS[rm["room_id"]] = rm
            self._send_json({"room_id": rm["room_id"], "token": rm["tokens"]["p1"], "state": serialize_room(rm, rm["tokens"]["p1"])})
            return

        rid = str(body.get("room_id") or "").upper()
        tok = str(body.get("token") or "")

        if path == "/api/room/join":
            nick = str(body.get("nick") or "Challenger")[:24]
            with ROOMS_LOCK:
                rm = ROOMS.get(rid)
                if not rm:
                    self._send_json({"error": "room not found"}, 404)
                    return
                if not rm["tokens"]["p2"]:
                    rm["tokens"]["p2"] = secrets.token_hex(8)
                    rm["nicks"]["p2"] = nick
                    p2tok = rm["tokens"]["p2"]
                    self._send_json({"room_id": rid, "token": p2tok, "role": "p2", "state": serialize_room(rm, p2tok)})
                    return
                self._send_json({"room_id": rid, "token": "", "role": "spectator", "state": serialize_room(rm, "")})
            return

        with ROOMS_LOCK:
            rm = ROOMS.get(rid)
            if not rm:
                self._send_json({"error": "room not found"}, 404)
                return
            role = role_for_token(rm, tok)

            if path == "/api/room/start":
                if tok != rm["tokens"]["p1"]:
                    self._send_json({"error": "only host can start"}, 403)
                    return
                if not rm["tokens"]["p2"]:
                    self._send_json({"error": "need player 2"}, 400)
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
                rm["map_slots"][match_num][slot_key] = map_type
                rm["bp_idx"] += 1
                _advance_bp_phase(rm)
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
                rm["g5_pick"][role] = bot_name
                rm["g5_pick"][f"{role}_locked"] = True
                if rm["g5_pick"]["Blue_locked"] and rm["g5_pick"]["Red_locked"]:
                    threading.Thread(target=_run_g5_worker, args=(rid,), daemon=True).start()
                self._send_json(serialize_room(rm, tok))
                return

            if path == "/api/room/rematch":
                if tok != rm["tokens"]["p1"]:
                    self._send_json({"error": "only host"}, 403)
                    return
                old_p2, old_n2 = rm["tokens"]["p2"], rm["nicks"]["p2"]
                nr = new_room(rm["nicks"]["p1"])
                nr["room_id"] = rid
                nr["tokens"]["p1"] = tok
                nr["tokens"]["p2"] = old_p2
                nr["nicks"]["p2"] = old_n2
                ROOMS[rid] = nr
                self._send_json(serialize_room(nr, tok))
                return

        self._send_json({"error": "not found"}, 404)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=3196)
    args = ap.parse_args()
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"BP Draft Cup v4 Server listening on http://{args.host}:{args.port} (16 champions, NO budget, G5 Blind Pick)", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
