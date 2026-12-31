#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4_arena.py — 無預算・無階級・16 強純粹 BP 選秀盃引擎（完全獨立於 v3.1）

Rules (v4.0 / v4.1):
- 16 champions, NO tiers, NO budget, NO overdraft, NO "pool <= 2 locked" rule.
- 20-step symmetric BP (v4.0): map_bp_1 (B1→R1→R2→B2→B2→R2) -> draft_1 -> map_bp_2 (R1→B1) -> draft_2.
- Each team locks 2 primary + 2 secondary map slots, 2 bans, 4 picks.
- Swap / Lock / Blind Swap -> M1~M4 BO11 (first to 6 games = 1 series point, series first to 3).
- 2:2 -> G5 Blind Pick (choose 1 of the 8 picked champions, mirror allowed, uniform 20-map draw, BO11).
"""

import os
import random

ROOT = os.path.dirname(os.path.abspath(__file__))
BOTS_DIR = os.path.join(ROOT, "v4_bots")

ROSTER_16 = [
    "v4_zerg_rush",
    "v4_zerg_v2",
    "v4_zerg_v1",
    "v4_8bg_allin",
    "v4_monk_late",
    "v4_monk_v6",
    "v4_monk_fort",
    "v4_monk_v5",
    "v4_hakimi_assassin",
    "v4_chimera",
    "v4_hakimi_v3",
    "v4_regicide",
    "v4_gpt",
    "v4_gemini_kaitu",
    "v4_longzun",
    "v4_proxy_cannon",
]

TEAM_SIZE = 4
BO11_SWAP = [False, False, True, True, False, True, False, True, False, True, False]
FIRST_TO_GAMES = 6  # BO11: first to 6 wins takes the match point


def resolve_v4_bots():
    return {
        name: {"name": name, "path": os.path.join(BOTS_DIR, f"{name}.py")}
        for name in ROSTER_16
    }


def simulate_random_draft(seed: int = 42):
    """Simulate a v4 4-pick-per-side BP draft (2 bans + 4 picks each)."""
    rng = random.Random(seed)
    available = list(ROSTER_16)
    state = {"Blue": {"bans": [], "picks": []}, "Red": {"bans": [], "picks": []}}
    steps = [
        ("ban", "Blue"), ("ban", "Red"),
        ("pick", "Blue"), ("pick", "Red"), ("pick", "Red"), ("pick", "Blue"),
        ("ban", "Red"), ("ban", "Blue"),
        ("pick", "Red"), ("pick", "Blue"), ("pick", "Blue"), ("pick", "Red"),
    ]
    for kind, side in steps:
        choice = rng.choice(available)
        available.remove(choice)
        state[side][f"{kind}s"].append(choice)
    return state


if __name__ == "__main__":
    bots = resolve_v4_bots()
    missing = [n for n, info in bots.items() if not os.path.exists(info["path"])]
    assert not missing, f"Missing v4 bots: {missing}"
    d = simulate_random_draft(2026)
    print(f"v4_arena OK | {len(bots)} champions | demo Blue={d['Blue']['picks']} Red={d['Red']['picks']}")
