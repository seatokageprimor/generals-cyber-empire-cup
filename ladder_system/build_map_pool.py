#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_map_pool.py - Generate 100 curated generals.io maps across 5 tactical archetypes.

Output: map_pool_100.json (native generals_arena.py board format).
Zero external dependencies (stdlib only).
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import generals_arena as ga  # noqa: E402

OUT_FILE = os.path.join(ROOT, "map_pool_100.json")

ARCHETYPES = [
    {
        "type": "rush_open",
        "count": 20,
        "w": (16, 18),
        "h": (16, 18),
        "mtn": (0.10, 0.14),
        "city_div": 80,
        "city_extra": (0, 1),
        "city_army": (40, 46),
        "dist_min": 0.35,
        "dist_max": 0.56,
        "min_conn": 0.70,
    },
    {
        "type": "choke_fort",
        "count": 20,
        "w": (17, 20),
        "h": (17, 20),
        "mtn": (0.26, 0.32),
        "city_div": 65,
        "city_extra": (0, 2),
        "city_army": (40, 50),
        "dist_min": 0.45,
        "dist_max": 1.00,
        "min_conn": 0.55,
    },
    {
        "type": "macro_rich",
        "count": 20,
        "w": (20, 22),
        "h": (20, 22),
        "mtn": (0.16, 0.20),
        "city_div": 45,
        "city_extra": (1, 2),
        "city_army": (38, 46),
        "dist_min": 0.45,
        "dist_max": 1.00,
        "min_conn": 0.65,
    },
    {
        "type": "macro_wide",
        "count": 20,
        "w": (21, 22),
        "h": (21, 22),
        "mtn": (0.18, 0.22),
        "city_div": 60,
        "city_extra": (0, 2),
        "city_army": (42, 52),
        "dist_min": 0.62,
        "dist_max": 1.00,
        "min_conn": 0.62,
    },
    {
        "type": "standard",
        "count": 20,
        "w": (18, 20),
        "h": (18, 20),
        "mtn": (0.18, 0.22),
        "city_div": 60,
        "city_extra": (0, 2),
        "city_army": (40, 50),
        "dist_min": 0.45,
        "dist_max": 1.00,
        "min_conn": 0.65,
    },
]


def gen_one(spec, map_id, seed_val):
    rng = ga.Rng(seed_val)
    w_lo, w_hi = spec["w"]
    h_lo, h_hi = spec["h"]
    m_lo, m_hi = spec["mtn"]
    ce_lo, ce_hi = spec["city_extra"]
    ca_lo, ca_hi = spec["city_army"]

    for _attempt in range(800):
        W = w_lo + rng.randrange(w_hi - w_lo + 1)
        H = h_lo + rng.randrange(h_hi - h_lo + 1)
        m_prob = m_lo + rng.random() * (m_hi - m_lo)
        terrain = [[ga.EMPTY] * W for _ in range(H)]
        army = [[0] * W for _ in range(H)]
        m_cnt = 0
        for r in range(H):
            for c in range(W):
                if rng.random() < m_prob:
                    terrain[r][c] = ga.MOUNTAIN
                    m_cnt += 1
        ncity = W * H // spec["city_div"] + ce_lo + rng.randrange(ce_hi - ce_lo + 1)
        placed = 0
        tries = 0
        while placed < ncity and tries < 1000:
            tries += 1
            r, c = rng.randrange(H), rng.randrange(W)
            if terrain[r][c] == ga.EMPTY:
                terrain[r][c] = ga.CITY
                army[r][c] = ca_lo + rng.randrange(ca_hi - ca_lo + 1)
                placed += 1
        if placed < ncity:
            continue
        free = [(r, c) for r in range(H) for c in range(W) if terrain[r][c] == ga.EMPTY]
        if len(free) < 40:
            continue
        need_lo = int((W + H) * spec["dist_min"])
        need_hi = int((W + H) * spec["dist_max"])
        for _try in range(80):
            g0, g1 = rng.choice(free), rng.choice(free)
            dist = abs(g0[0] - g1[0]) + abs(g0[1] - g1[1])
            if dist < need_lo or dist > need_hi:
                continue
            seen = {g0}
            q = [g0]
            while q:
                r, c = q.pop()
                for dr, dc in ga.DIRS.values():
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < H and 0 <= nc < W and (nr, nc) not in seen and terrain[nr][nc] == ga.EMPTY:
                        seen.add((nr, nc))
                        q.append((nr, nc))
            if g1 in seen and len(seen) >= len(free) * spec["min_conn"]:
                terrain[g0[0]][g0[1]] = ga.GENERAL
                terrain[g1[0]][g1[1]] = ga.GENERAL
                army[g0[0]][g0[1]] = 1
                army[g1[0]][g1[1]] = 1
                return {
                    "id": map_id,
                    "type": spec["type"],
                    "seed": seed_val,
                    "W": W,
                    "H": H,
                    "mtn_pct": round(m_cnt / (W * H) * 100.0, 1),
                    "cities": ncity,
                    "gen_dist": dist,
                    "terrain": terrain,
                    "army": army,
                    "generals": [[g0[0], g0[1]], [g1[0], g1[1]]],
                }
    raise RuntimeError(f"Failed to generate map {map_id} ({spec['type']})")


def main():
    maps = []
    idx = 1
    for a_i, spec in enumerate(ARCHETYPES):
        for k in range(spec["count"]):
            map_id = f"{spec['type']}_{k + 1:02d}"
            seed_val = 900000 + a_i * 10000 + k * 97 + 13
            maps.append(gen_one(spec, map_id, seed_val))
            idx += 1

    with open(OUT_FILE, "w", encoding="utf-8") as f:
        json.dump({"version": 1, "count": len(maps), "maps": maps}, f, ensure_ascii=False)

    print(f"Generated {len(maps)} maps -> {OUT_FILE}")
    for spec in ARCHETYPES:
        sub = [m for m in maps if m["type"] == spec["type"]]
        avg_w = sum(m["W"] for m in sub) / len(sub)
        avg_h = sum(m["H"] for m in sub) / len(sub)
        avg_m = sum(m["mtn_pct"] for m in sub) / len(sub)
        avg_c = sum(m["cities"] for m in sub) / len(sub)
        avg_d = sum(m["gen_dist"] for m in sub) / len(sub)
        print(f"  {spec['type']:<12} n={len(sub):>2} | avg {avg_w:.1f}x{avg_h:.1f} | mtn {avg_m:4.1f}% | cities {avg_c:.1f} | dist {avg_d:.1f}")


if __name__ == "__main__":
    main()
