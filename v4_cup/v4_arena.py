#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4_arena.py — 無預算・無階級・16 強純粹 BP 選秀盃引擎（完全獨立於 v3.1）

Rules:
- 16 champions, NO tiers, NO budget, NO overdraft, NO "pool <= 2 locked" rule.
- BP sequence (LoL-style):
    Ban 1:  Blue 1 -> Red 1
    Pick 1: Blue 1 -> Red 2 -> Blue 2 -> Red 1
    Ban 2:  Red 1  -> Blue 1
    Pick 2: Red 1  -> Blue 2 -> Red 1
- Swap / Lock / Blind-Ban / Ladder BO3~BO19 same as v3.1!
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

TEAM_SIZE = 5
BO11_SWAP = [False, False, True, True, False, True, False, True, False, True, False]
LADDER_FIRST_TO = [2, 3, 6, 6, 10]  # BO3, BO5, BO11, BO11, BO19


def resolve_v4_bots():
    return {
        name: {"name": name, "path": os.path.join(BOTS_DIR, f"{name}.py")}
        for name in ROSTER_16
    }


def simulate_random_draft(seed: int = 42):
    rng = random.Random(seed)
    available = list(ROSTER_16)
    state = {"Blue": {"bans": [], "picks": []}, "Red": {"bans": [], "picks": []}}
    steps = [
        ("ban", "Blue"), ("ban", "Red"),
        ("pick", "Blue"), ("pick", "Red"), ("pick", "Red"),
        ("pick", "Blue"), ("pick", "Blue"), ("pick", "Red"),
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
