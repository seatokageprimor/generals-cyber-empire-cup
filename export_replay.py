#!/usr/bin/env python3
"""
export_replay.py — Run Generals matches and export a self-contained HTML replay viewer.

Usage:
  python export_replay.py
  python export_replay.py custom_bots/hakimi_bot_v2.py custom_bots/claude_bot.py --seed 42 --out custom_replay.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import generals_arena as ga  # noqa: E402

OUT_HTML = BASE_DIR / "replay_viewer.html"
TEMPLATE_HTML = BASE_DIR / "replay_viewer_template.html"


def label_of(path_str: str) -> str:
    p = Path(path_str)
    return p.stem if p.suffix == ".py" else path_str


def record_game(path_a: str, path_b: str, seed: int, swap: bool = False) -> dict:
    def _unwrap_cls(val):
        return val[0] if isinstance(val, tuple) else val

    cls_a = _unwrap_cls(ga.load_bot_class(path_a))
    cls_b = _unwrap_cls(ga.load_bot_class(path_b))
    if swap:
        cls_0, cls_1 = cls_b, cls_a
        name_0, name_1 = label_of(path_b), label_of(path_a)
    else:
        cls_0, cls_1 = cls_a, cls_b
        name_0, name_1 = label_of(path_a), label_of(path_b)

    g = ga.Game(seed, swap=swap)
    b0 = cls_0(0, seed * 1000 + 0)
    b1 = cls_1(1, seed * 1000 + 1)

    H, W = g.H, g.W
    flat_terrain = [g.terrain[r][c] for r in range(H) for c in range(W)]
    prev_owner = [g.owner[r][c] for r in range(H) for c in range(W)]
    prev_army = [g.army[r][c] for r in range(H) for c in range(W)]

    frames = []
    # step 0 snapshot deltas empty (initial state stored in init_owner/init_army)
    init_owner = list(prev_owner)
    init_army = list(prev_army)
    sc0 = g.scores()
    scores = [[sc0[0]["land"], sc0[0]["army"], sc0[1]["land"], sc0[1]["army"]]]

    def _safe_move(bot, obs):
        try:
            return bot.move(obs)
        except Exception:
            return None

    while g.winner is None and g.step < ga.MAX_STEPS:
        m0 = _safe_move(b0, g.observation(0))
        m1 = _safe_move(b1, g.observation(1))
        g.advance(m0, m1)

        cur_owner = [g.owner[r][c] for r in range(H) for c in range(W)]
        cur_army = [g.army[r][c] for r in range(H) for c in range(W)]
        deltas = []
        for idx in range(H * W):
            if cur_owner[idx] != prev_owner[idx] or cur_army[idx] != prev_army[idx]:
                deltas.append([idx, cur_owner[idx], cur_army[idx]])
        prev_owner = cur_owner
        prev_army = cur_army

        def _fmt_mv(mv):
            if not mv or not isinstance(mv, (list, tuple)) or len(mv) < 3:
                return None
            return [int(mv[0]), int(mv[1]), str(mv[2]), bool(mv[3]) if len(mv) > 3 else False]

        frames.append([deltas, _fmt_mv(m0), _fmt_mv(m1)])
        sc = g.scores()
        scores.append([sc[0]["land"], sc[0]["army"], sc[1]["land"], sc[1]["army"]])

    return {
        "title": f"{name_0} vs {name_1} (seed {seed}{', swap' if swap else ''})",
        "name0": name_0,
        "name1": name_1,
        "seed": seed,
        "swap": swap,
        "H": H,
        "W": W,
        "generals": [list(g.generals[0]), list(g.generals[1])],
        "terrain": flat_terrain,
        "init_owner": init_owner,
        "init_army": init_army,
        "frames": frames,
        "scores": scores,
        "steps": g.step,
        "winner": g.winner,
        "reason": g.reason,
    }


def find_win_seed(path_a: str, path_b: str, start_seed: int = 42, tries: int = 20) -> tuple[int, bool] | None:
    for i in range(tries):
        s = start_seed + i
        for sw in (False, True):
            r = record_game(path_a, path_b, s, swap=sw)
            want = 1 if sw else 0
            if r["winner"] == want:
                return s, sw
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description="Export Generals replays + self-contained HTML viewer")
    parser.add_argument("bot_a", nargs="?", help="Optional single-match bot A path")
    parser.add_argument("bot_b", nargs="?", help="Optional single-match bot B path")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--swap", action="store_true")
    parser.add_argument("--out", default="", help="Write single replay JSON to this path")
    args = parser.parse_args()

    if args.bot_a and args.bot_b:
        rep = record_game(args.bot_a, args.bot_b, args.seed, swap=args.swap)
        out_path = Path(args.out) if args.out else BASE_DIR / f"replay_{label_of(args.bot_a)}_vs_{label_of(args.bot_b)}_{args.seed}.json"
        out_path.write_text(json.dumps(rep, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        win_name = rep["name0"] if rep["winner"] == 0 else (rep["name1"] if rep["winner"] == 1 else "DRAW")
        print(f"Exported {out_path} ({rep['steps']} steps, winner={win_name}, {out_path.stat().st_size:,} bytes)")
        return 0

    featured = [
        ("custom_bots/hakimi_bot_v4.py", "bots/GPT.py", 42, True),
        ("custom_bots/hakimi_bot_v4.py", "custom_bots/monk_bot_v4.py", 100, False),
        ("custom_bots/hakimi_bot_v2.py", "custom_bots/claude_bot.py", 42, False),
        ("custom_bots/hakimi_bot_v2.py", "custom_bots/monk_bot_v2.py", 42, False),
        ("custom_bots/monk_bot_v2.py", "custom_bots/claude_bot.py", 42, False),
        ("custom_bots/claude_bot.py", "custom_bots/muse_bot.py", 42, False),
        ("custom_bots/hakimi_bot_v2.py", "custom_bots/tokage_bot.py", 42, False),
    ]

    # Try to include a real hakimi_bot_v2 victory vs GPT.py if present
    if (BASE_DIR / "bots/GPT.py").exists():
        hit = find_win_seed("custom_bots/hakimi_bot_v2.py", "bots/GPT.py", 42, tries=25)
        if hit:
            featured.append(("custom_bots/hakimi_bot_v2.py", "bots/GPT.py", hit[0], hit[1]))
        else:
            featured.append(("custom_bots/hakimi_bot_v2.py", "bots/GPT.py", 42, False))

    replays = []
    for a, b, s, sw in featured:
        if not (BASE_DIR / a).exists() or not (BASE_DIR / b).exists():
            continue
        r = record_game(a, b, s, swap=sw)
        wname = r["name0"] if r["winner"] == 0 else (r["name1"] if r["winner"] == 1 else "DRAW")
        print(f"  Recorded: {r['title']} -> {r['steps']} steps, winner={wname} ({r['reason']})")
        replays.append(r)

    if not TEMPLATE_HTML.exists():
        print(f"Missing template: {TEMPLATE_HTML}")
        return 1

    payload = json.dumps(replays, ensure_ascii=False, separators=(",", ":"))
    html = TEMPLATE_HTML.read_text(encoding="utf-8").replace("__EMBEDDED_REPLAYS__", payload)
    OUT_HTML.write_text(html, encoding="utf-8")
    print(f"\nBuilt standalone viewer -> {OUT_HTML} ({OUT_HTML.stat().st_size:,} bytes, {len(replays)} replays)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
