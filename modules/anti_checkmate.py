#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
modules/anti_checkmate.py — 雙向防將死盾獨立可插拔外掛模組
抽自 anti_hakimi_ace (#14)，精算 s%2 前後手 1~2 步內偷家殺著，
在王城瀕危時攔截自殺出兵或替換成最優救王動作（耗時 <0.05ms）。
"""

EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
INF = 1000000
DIRS = {"U": (-1, 0), "D": (1, 0), "L": (0, -1), "R": (0, 1)}


def secure_move(bot, move_tuple):
    """接受 move() 回傳的 (r, c, d[, half]) 或 None，回傳修正後的安全動作。"""
    if not bot.initialized:
        return move_tuple
    s = bot.step
    m, e = bot.me, bot.enemy
    g = bot.my_gen
    W, H = bot.W, bot.H
    raw_adj = bot.adj
    adj = [
        [nb[0] if isinstance(nb, tuple) else nb for nb in row]
        for row in raw_adj
    ]
    k = bot.terrain
    o = bot.owner
    a = bot.army
    gp = bot.growth_parity if bot.growth_parity is not None else 0
    tp = bot.tick_parity if bot.tick_parity is not None else 0

    def rc_to_idx(r, c):
        return r * W + c

    def dir_between(i, j):
        r1, c1 = bot.coords[i]
        r2, c2 = bot.coords[j]
        dr, dc = r2 - r1, c2 - c1
        if dr == -1:
            return "U"
        if dr == 1:
            return "D"
        if dc == -1:
            return "L"
        return "R"

    # 解析輸入動作為 (i, j, half)
    act = None
    if move_tuple is not None:
        r, c, d = move_tuple[0], move_tuple[1], move_tuple[2]
        half = bool(move_tuple[3]) if len(move_tuple) >= 4 else False
        dr, dc = DIRS[d]
        nr, nc = r + dr, c + dc
        if 0 <= nr < H and 0 <= nc < W:
            act = (rc_to_idx(r, c), rc_to_idx(nr, nc), half)

    g_nbs = adj[g]

    # 對方先動回合：避免從王城亂抽兵被一步帶走
    if s % 2 != m:
        if act is not None and act[0] == g:
            _, j, half = act
            rem_g = a[g] - (a[g] // 2 if half else a[g] - 1)
            for x in g_nbs:
                if o[x] == e and a[x] >= 2:
                    if x != j and (a[x] - 1) >= rem_g:
                        return None
                    if x == j and a[x] >= (a[g] - 1):
                        return None
        return move_tuple

    # 己方先動回合：僅在兩步內有敵軍 >=2 時精算
    ring2 = set(g_nbs)
    for x in g_nbs:
        ring2.update(adj[x])
    ring2.discard(g)
    if not any(o[x] == e and a[x] >= 2 for x in ring2):
        return move_tuple

    t_gen = 1 if ((s + 1) % 2 == gp) else 0
    t_land = 1 if ((s + 1) % 50 == tp) else 0

    def growth(x):
        return (t_gen if k[x] in (CITY, GENERAL) else 0) + t_land

    kg = growth(g)

    def worst_risk():
        cap = a[g]
        worst = -INF
        for x in g_nbs:
            if k[x] in (MOUNTAIN, FOG_OBSTACLE):
                continue
            if o[x] == e:
                first = max(0, a[x] - 1)
                if first - cap > worst:
                    worst = first - cap
                gx = first + growth(x) - cap - kg
                if gx > worst:
                    worst = gx
                if first:
                    for y in g_nbs:
                        if y != x and o[y] == e:
                            comb = first + max(0, a[y] + growth(y) - 1) - cap - kg
                            if comb > worst:
                                worst = comb
            for y in adj[x]:
                if o[y] != e or a[y] < 2:
                    continue
                left = (a[y] - 1) + (a[x] if o[x] == e else -a[x])
                if left > 0:
                    v = left + growth(x) - 1 - cap - kg
                    if v > worst:
                        worst = v
        return worst

    def eval_act(cand):
        if cand is None:
            return worst_risk()
        i, j, half = cand
        si, dj, wj = a[i], a[j], o[j]
        mv = si // 2 if half else si - 1
        a[i] -= mv
        if wj == m:
            a[j] += mv
        elif mv > dj:
            o[j] = m
            a[j] = mv - dj
        else:
            a[j] = dj - mv
        rv = worst_risk()
        a[i], a[j], o[j] = si, dj, wj
        return rv

    base_r = eval_act(act)
    if base_r <= 0:
        return move_tuple

    best_r = base_r
    chosen = act
    idle_r = worst_risk()
    if idle_r < best_r:
        best_r = idle_r
        chosen = None

    for j in ring2 | {g}:
        if k[j] in (MOUNTAIN, FOG_OBSTACLE):
            continue
        for i in adj[j]:
            if o[i] != m or a[i] < 2:
                continue
            h_opts = (False, True) if (i == g and a[i] > 2) else (False,)
            for half in h_opts:
                cnd = (i, j, half)
                rv = eval_act(cnd)
                if rv < best_r:
                    best_r = rv
                    chosen = cnd

    if chosen is None:
        return None
    ci, cj, chalf = chosen
    cr, cc = bot.coords[ci]
    cd = dir_between(ci, cj)
    return (cr, cc, cd, True) if chalf else (cr, cc, cd)
