#!/usr/bin/env python3
"""
regicide.py — Full-power S-tier ambush & counter-punch champion (choke/wide fortress & flank scout).

Builds directly on the active 1493.5 CR anti_hakimi_new chassis (NO passive turtling):
1. Immediate s=50 Initiative: re-enables hunt/blitz tree formations from s=50 (no s=102 sleep),
   keeping pace with v4/chimera_b on rush_open, standard, and choke_fort while keeping macro edges.
2. Reactive Highway Counter-Punch (Zero-Turtle): expands normally until an enemy >=12 blitz gets
   deflected or punish_until triggers, then fires a 28-step counter push straight back up the
   farthest fog-touching ever_enemy road (highway_head).
3. Direct BFS Shortest-Path + 1-Step Merge Surge: instantly converts king kills (hard_blocked
   through neutral cities when aa >= 65) and undefended enemy cities without waiting for s%2==0.
4. Self-Radar-Guarded Stealth City Chipping: tracks our own 1..5-step army drop so chipping plus
   recent skirmishes stays below chimera_b's 16-single / 26-rolling timing radar and v4's 18-drop
   punish radar; map-gated (s >= 102 on rush_open, s >= 82 elsewhere) with safe short staging.
5. Lean Map-Aware Blind Reserve + Threat-Throttled area_rate: cuts unconditional blind locking
   from 22% down to 14-17% (5 on open macro), and pulls land-sprint rate down when a heavy stack
   closes within dh <= 8.
6. BFS Obstacle/Army-Avoiding Poison-Pill Scout + 11ms Search Deadline: reliably slips around
   mountains and enemy balls to touch ring[enemy_gen] (permanently locking Hakimi's home reserve),
   while trimming Tmax cleanly from ~22.8ms down toward ~8-14ms.
"""

from collections import deque
import time

EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1
INF = 1000000

try:
    popcount = int.bit_count
except AttributeError:
    def popcount(x):
        return bin(x).count("1")


def _flat(grid):
    return [v for row in grid for v in row]


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.enemy = 1 - player_id
        self.seed = seed

        self.n = 0
        self.h = 0
        self.w = 0
        self.home = -1
        self.king = -1
        self.min_gen_dist = 10
        self.flank_aim = (0.0, 0.0)
        self.map_type = "standard"
        self.cfg_stealth_start = 82
        self.cfg_blind_res_cap = 0.17
        self.cfg_early_wave_frac = 0.54
        self.cfg_early_wave_cap = 46

        self.nb = ()
        self.di = ()
        self.ring = ()
        self.bits = ()
        self.rmask = ()

        self.kind = []
        self.seen = []
        self.who = []
        self.cnt = []
        self.last_flip = []
        self.churn = []
        self.arrived = []
        self.ever_enemy = bytearray()
        self.first_e_step = []

        self.prev = None
        self.focus = -1

        # Auto-calibrated parity & global score telemetry
        self.growth_parity = None
        self.tick_parity = None
        self.prev_scores = None  # (la, aa, le, ae)
        self.score_hist = deque(maxlen=8)  # (s, aa, ae)
        self.enemy_inc = deque(maxlen=20)
        self.city_samples = deque(maxlen=4)
        self.enemy_est_cities = 0
        self.punish_until = -1000
        self.last_threat_step = -1000
        self.peak_threat = 0.0
        self.home_spotted = False
        self.enemy_ring_touched = False

        # Reactive Highway Counter-Punch (non-turtling)
        self.saw_big_blitz = False
        self.counter_until = -1000
        self.highway_head = -1
        self.highway_goal = -1

        # Stealth backfield city-chipping state
        self.chip_city = -1
        self.last_chip_step = -1000

        # Adaptive land capture rate
        self.area_rate = 0.62
        self.prev_target = -1
        self.prev_capture = False

        # Opening state
        self.snake_tip = -1
        self.wave_idx = 0
        self.open_done = False

        # Multi-step plan caches
        self.plan_seq = ()
        self.plan_val = 0.0
        self.plan_goal = -1
        self.plan_cand = -1
        self.plan_mode = ""
        self.plan_birth = -1000

        self.march_seq = ()
        self.march_val = 0.0
        self.march_goal = -1
        self.march_birth = -1000

        self.raid_seq = ()
        self.raid_step = -1000
        self.raid_val = 0.0

        self.hunt_anchor = -1
        self.move_deadline = 0.0

    # ------------------------------------------------------------------
    # Board Precomputation, Map Profiling & Off-Axis Flank Aim
    # ------------------------------------------------------------------
    def _init_geometry(self, h, w, gr, gc, raw_t):
        self.h = h
        self.w = w
        self.n = h * w
        self.home = gr * w + gc
        self.min_gen_dist = int((h + w) * 0.45)

        obs_cnt = 0
        for r in range(h):
            row = raw_t[r]
            for c in range(w):
                if row[c] in (MOUNTAIN, CITY, FOG_OBSTACLE):
                    obs_cnt += 1
        obs_rate = obs_cnt / max(1, self.n)

        if self.n <= 315 and obs_rate < 0.185:
            self.map_type = "rush_open"
            self.cfg_stealth_start = 102
            self.cfg_blind_res_cap = 0.12
            self.cfg_early_wave_frac = 0.64
            self.cfg_early_wave_cap = 54
        elif obs_rate >= 0.275:
            self.map_type = "choke_fort"
            self.cfg_stealth_start = 84
            self.cfg_blind_res_cap = 0.16
            self.cfg_early_wave_frac = 0.54
            self.cfg_early_wave_cap = 46
        elif self.n >= 400:
            self.map_type = "macro_rich" if obs_rate < 0.208 else "macro_wide"
            self.cfg_stealth_start = 80
            self.cfg_blind_res_cap = 0.14
            self.cfg_early_wave_frac = 0.52
            self.cfg_early_wave_cap = 48
        else:
            self.map_type = "standard"
            self.cfg_stealth_start = 84
            self.cfg_blind_res_cap = 0.13
            self.cfg_early_wave_frac = 0.60
            self.cfg_early_wave_cap = 52

        # Perpendicular flank aim away from Hakimi's predictable center-diagonal lance
        mr, mc = (h - 1) - gr, (w - 1) - gc
        dr, dc = mr - gr, mc - gc
        p1r = max(1.0, min(h - 2.0, (h - 1) * 0.5 - dc * 0.55))
        p1c = max(1.0, min(w - 2.0, (w - 1) * 0.5 + dr * 0.55))
        p2r = max(1.0, min(h - 2.0, (h - 1) * 0.5 + dc * 0.55))
        p2c = max(1.0, min(w - 2.0, (w - 1) * 0.5 - dr * 0.55))
        d1 = abs(p1r - gr) + abs(p1c - gc)
        d2 = abs(p2r - gr) + abs(p2c - gc)
        if d1 > d2 + 1.5:
            self.flank_aim = (p1r, p1c)
        elif d2 > d1 + 1.5:
            self.flank_aim = (p2r, p2c)
        elif self.seed % 2 == 0:
            self.flank_aim = (p1r, p1c)
        else:
            self.flank_aim = (p2r, p2c)

        nb, di, ring = [], [], []
        for i in range(self.n):
            r, c = divmod(i, w)
            ns, ds = [], {}
            if r > 0:
                ns.append(i - w)
                ds[i - w] = "U"
            if c + 1 < w:
                ns.append(i + 1)
                ds[i + 1] = "R"
            if r + 1 < h:
                ns.append(i + w)
                ds[i + w] = "D"
            if c > 0:
                ns.append(i - 1)
                ds[i - 1] = "L"
            nb.append(tuple(ns))
            di.append(ds)
            ring.append(tuple(
                rr * w + cc
                for rr in range(max(0, r - 1), min(h, r + 2))
                for cc in range(max(0, c - 1), min(w, c + 2))
            ))

        self.nb = tuple(nb)
        self.di = tuple(di)
        self.ring = tuple(ring)
        self.bits = tuple(1 << i for i in range(self.n))
        self.rmask = tuple(sum(self.bits[x] for x in rg) for rg in ring)

        self.kind = [FOG] * self.n
        self.seen = [-1] * self.n
        self.who = [NEUTRAL] * self.n
        self.cnt = [0] * self.n
        self.last_flip = [-1000] * self.n
        self.churn = [0] * self.n
        self.arrived = [-1000] * self.n
        self.ever_enemy = bytearray(self.n)
        self.first_e_step = [INF] * self.n

    def _bfs(self, starts, blocked, limit=10000):
        dist = [INF] * self.n
        q = list(starts)
        for x in q:
            dist[x] = 0
        nb = self.nb
        for u in q:
            nd = dist[u] + 1
            if nd > limit:
                break
            for v in nb[u]:
                if dist[v] == INF and not blocked[v]:
                    dist[v] = nd
                    q.append(v)
        return dist, q

    def _bfs_avoid(self, starts, blocked, avoid, limit=10000):
        dist = [INF] * self.n
        q = list(starts)
        for x in q:
            dist[x] = 0
        nb = self.nb
        for u in q:
            nd = dist[u] + 1
            if nd > limit:
                break
            for v in nb[u]:
                if dist[v] == INF and not blocked[v] and not avoid[v]:
                    dist[v] = nd
                    q.append(v)
        return dist, q

    def _out(self, i, j, half=False):
        r, c = divmod(i, self.w)
        d = self.di[i][j]
        return (r, c, d, True) if half else (r, c, d)

    def _is_growth(self, s):
        gp = self.growth_parity if self.growth_parity is not None else 0
        return (s % 2) == gp

    def _is_tick(self, s):
        tp = self.tick_parity if self.tick_parity is not None else 0
        return (s % 50) == tp

    def _passive_growth(self, s_from, s_to):
        if s_to <= s_from:
            return 0
        gp = self.growth_parity if self.growth_parity is not None else 0
        tp = self.tick_parity if self.tick_parity is not None else 0
        if gp == 0:
            gen_g = (s_to // 2) - (s_from // 2)
        else:
            gen_g = ((s_to + 1) // 2) - ((s_from + 1) // 2)
        if tp == 0:
            land_g = (s_to // 50) - (s_from // 50)
        else:
            land_g = ((s_to - tp) // 50) - ((s_from - tp) // 50)
        return max(0, gen_g + land_g)

    # ------------------------------------------------------------------
    # 0. Flank-Fakeout Turn-25 Hub Opening (s < 50)
    # ------------------------------------------------------------------
    def _opening_step(self, s, own, a, k, blocked, owned):
        h, w, g, m = self.h, self.w, self.home, self.me
        wait_until = 24 if min(h, w) > 9 else 12
        if s < wait_until and len(owned) == 1:
            return None

        gr, gc = divmod(g, w)
        cr, cc = (h - 1) * 0.5, (w - 1) * 0.5
        fr, fc = self.flank_aim
        aim_r = fr * 0.72 + (cr + (cr - gr) * 0.50) * 0.28
        aim_c = fc * 0.72 + (cc + (cc - gc) * 0.50) * 0.28
        nb = self.nb

        tip = self.snake_tip
        if tip >= 0 and own[tip] == m and a[tip] >= 2:
            best_j = -1
            best_sc = -1e18
            rem_a = a[tip]
            for j in nb[tip]:
                if own[j] == NEUTRAL and k[j] == EMPTY:
                    jr, jc = divmod(j, w)
                    open_nbs = [x for x in nb[j] if own[x] == NEUTRAL and k[x] == EMPTY]
                    open_cnt = len(open_nbs)
                    unseen_nb = sum(1 for x in self.ring[j] if self.seen[x] < 0)
                    d_aim = abs(jr - aim_r) + abs(jc - aim_c)
                    d_home = abs(jr - gr) + abs(jc - gc)
                    if self.wave_idx <= 1:
                        sc = -d_aim * 2.15 + d_home * 0.50 + unseen_nb * 1.45
                    else:
                        sc = -d_aim * 0.55 - d_home * 0.52 + unseen_nb * 1.30
                    if rem_a >= 3 and open_cnt == 0:
                        sc -= 28.0
                    elif rem_a >= 4 and open_cnt == 1:
                        nx = open_nbs[0]
                        if sum(1 for y in nb[nx] if y != j and own[y] == NEUTRAL and k[y] == EMPTY) == 0:
                            sc -= 16.0
                    elif open_cnt >= 2:
                        sc += 2.3
                    if sc > best_sc:
                        best_sc = sc
                        best_j = j
            if best_j >= 0:
                self.snake_tip = best_j
                return (tip, best_j, False)

            if a[tip] >= 3:
                neutrals = [i for i in range(self.n) if own[i] == NEUTRAL and k[i] == EMPTY]
                if neutrals:
                    dn, _ = self._bfs(neutrals, blocked, limit=4)
                    if dn[tip] <= 3 and a[tip] - 1 >= dn[tip]:
                        best_j = -1
                        best_d = dn[tip]
                        for j in nb[tip]:
                            if not blocked[j] and dn[j] < best_d and (own[j] == m or a[tip] > a[j] + 1):
                                best_d = dn[j]
                                best_j = j
                        if best_j >= 0:
                            self.snake_tip = best_j
                            return (tip, best_j, False)

        if a[g] >= 2:
            best_j = -1
            best_sc = -1e18
            for j in nb[g]:
                if own[j] == NEUTRAL and k[j] == EMPTY:
                    jr, jc = divmod(j, w)
                    open_cnt = sum(1 for x in nb[j] if own[x] == NEUTRAL and k[x] == EMPTY)
                    d_aim = abs(jr - aim_r) + abs(jc - aim_c)
                    sc = -d_aim * (2.3 if self.wave_idx == 0 else 1.0) + open_cnt * 3.1
                    if sc > best_sc:
                        best_sc = sc
                        best_j = j
            if best_j >= 0:
                self.wave_idx += 1
                self.snake_tip = best_j
                return (g, best_j, False)

            neutrals = [i for i in range(self.n) if own[i] == NEUTRAL and k[i] == EMPTY]
            if neutrals:
                dn, _ = self._bfs(neutrals, blocked, limit=10)
                best_j = -1
                best_d = INF
                for j in nb[g]:
                    if not blocked[j] and dn[j] < best_d:
                        best_d = dn[j]
                        best_j = j
                steps_needed = best_d + 1
                if best_j >= 0 and best_d < INF and a[g] - 1 >= steps_needed:
                    rem_steps = 50 - s
                    if best_d >= 1 and rem_steps >= steps_needed + 6 and a[g] < steps_needed + 5 and s <= 38:
                        return None
                    if rem_steps >= steps_needed:
                        self.wave_idx += 1
                        self.snake_tip = best_j
                        return (g, best_j, False)

        for i in owned:
            if i != g and a[i] >= 2:
                for j in nb[i]:
                    if own[j] == NEUTRAL and k[j] == EMPTY:
                        self.snake_tip = j
                        return (i, j, False)
        return None

    # ------------------------------------------------------------------
    # Multi-Branch Tree Formation Planner (king / hunt / city)
    # ------------------------------------------------------------------
    def _plan_formation(
        self, target, mode, fort, bonus, s, own, a, who, cnt,
        avail, halves, nav_blocked, hard_blocked, dh, reserve, total_army, in_counter
    ):
        nb, n, g, m, e = self.nb, self.n, self.home, self.me, self.enemy
        blk = hard_blocked if (mode == "king" and total_army >= 65) else nav_blocked

        radius = 28 if mode in ("king", "hunt") else 16
        dist, order = self._bfs([target], blk, radius)
        if len(order) <= 1:
            return -INF, ()

        need_arrive = [INF] * n
        parent = [-1] * n
        need_arrive[target] = fort + 1

        for i in order[1:]:
            d = dist[i]
            best_v = INF
            to = -1
            for j in nb[i]:
                if dist[j] == d - 1 and need_arrive[j] < best_v:
                    best_v = need_arrive[j]
                    to = j
            if to < 0:
                continue
            parent[i] = to
            if own[i] == m:
                if i == g and (reserve > 1 or halves[i]):
                    need_arrive[i] = max(1, best_v + max(1, reserve) - a[i])
                else:
                    need_arrive[i] = max(1, best_v + 1 - a[i])
            else:
                cost = cnt[i] if (who[i] == e or self.kind[i] == CITY) else 0
                need_arrive[i] = best_v + cost + 1

        roots = []
        for i in order[1:]:
            if own[i] != m or parent[i] < 0:
                continue
            if i == g and not avail[i] and mode != "hunt":
                continue
            d = dist[i]
            sup = sum(min(52, avail[b]) for b in self.ring[i] if own[b] == m)
            if sup <= 1 and avail[i] <= 1:
                continue
            miss = need_arrive[parent[i]] - avail[i]
            if miss <= 0 and mode in ("king", "city"):
                continue
            key = d * 0.90 + max(0, miss - min(64, sup) * 0.65) * 0.41 - min(26, sup) * 0.13
            if mode == "hunt" and i == g and s <= 76:
                key -= 3.0
            roots.append((key, i))

        roots.sort()
        best_val = -INF
        best_seq = ()
        max_roots = 2 if n > 380 else 3

        for _, root in roots[:max_roots]:
            if time.perf_counter() > self.move_deadline:
                break
            road = [root]
            cur = root
            while cur != target and parent[cur] >= 0 and len(road) <= radius:
                cur = parent[cur]
                road.append(cur)
            if road[-1] != target or len(road) < 2:
                continue

            banned = set(road[1:])
            max_lev = 6 if mode in ("hunt", "king") else 5
            cands = [root]
            par_t = {root: -1}
            lev_t = {root: 0}
            for node in cands:
                lv = lev_t[node]
                if lv >= max_lev:
                    continue
                if node == g and node != root and (halves[g] or not avail[g]):
                    continue
                for b in nb[node]:
                    if b in par_t or b in banned or own[b] != m:
                        continue
                    if b == g and (halves[g] or not avail[g]):
                        continue
                    par_t[b] = node
                    lev_t[b] = lv + 1
                    cands.append(b)

            pool = {root}
            total = avail[root]
            base_need = need_arrive[road[1]]

            if mode == "king":
                wanted = base_need + self._passive_growth(s, s + dist[root] + 4) + 2
                budget = 16
            elif mode == "hunt":
                if s <= 105:
                    wanted = max(base_need + 13, min(self.cfg_early_wave_cap, int(total_army * self.cfg_early_wave_frac)))
                    budget = 15
                elif in_counter:
                    wanted = max(base_need + 13, min(62, int(total_army * 0.46)))
                    budget = 13
                else:
                    wanted = max(base_need + 13, min(58, int(total_army * 0.39)))
                    budget = 11
            else:
                wanted = base_need + 2
                budget = 9

            while total < wanted and len(pool) - 1 < budget:
                win_chain = ()
                best_eff = 0.0
                spare = budget - (len(pool) - 1)
                for b in cands[1:]:
                    if b in pool or avail[b] <= 0:
                        continue
                    chain = []
                    gain = 0
                    node = b
                    while node not in pool:
                        chain.append(node)
                        gain += avail[node]
                        node = par_t[node]
                    clen = len(chain)
                    if clen > spare or gain <= 0:
                        continue
                    eff = (min(wanted - total, gain) + 0.15 * min(28, gain)) / clen
                    if eff > best_eff:
                        best_eff = eff
                        win_chain = chain
                if not win_chain:
                    break
                for b in win_chain:
                    pool.add(b)
                    total += avail[b]

            if mode == "hunt":
                if total < max(base_need + 4, 16 if s <= 115 else 19):
                    continue
            else:
                if total < wanted:
                    continue

            if root == g and halves[g]:
                eff_tot = avail[root] + (total - avail[root]) // 2
                if eff_tot < base_need:
                    continue

            gathers = len(pool) - 1
            dur = gathers + dist[root]
            if mode == "king":
                rating = 214.0 - dur * 2.35 + min(15.0, (total - base_need) * 0.20)
            elif mode == "hunt":
                rating = 156.0 + bonus - gathers * 1.15 - dist[root] * 1.38 + min(17.0, total * 0.34)
            else:
                rating = 132.0 + bonus - dur * 2.65 + min(7.0, (total - base_need) * 0.16)

            if rating <= best_val:
                continue

            seq = [(b, par_t[b]) for b in sorted(pool - {root}, key=lambda x: (-lev_t[x], a[x], x))]
            seq.extend(zip(road, road[1:]))
            if seq:
                best_val = rating
                best_seq = tuple(seq)

        return best_val, best_seq

    # ------------------------------------------------------------------
    # Exact Two-Way Anti-Checkmate Shield
    # ------------------------------------------------------------------
    def _secure_action(self, s, k, o, a, act):
        m, e, g, nb = self.me, self.enemy, self.home, self.nb
        adj = nb[g]

        if s % 2 != m:
            if act is not None and act[0] == g:
                _, j, half = act
                rem_g = a[g] - (a[g] // 2 if half else a[g] - 1)
                for x in adj:
                    if o[x] == e and a[x] >= 2:
                        if x != j and (a[x] - 1) >= rem_g:
                            return None
                        if x == j and a[x] >= (a[g] - 1):
                            return None
            return act

        ring2 = set(adj)
        for x in adj:
            ring2.update(nb[x])
        ring2.discard(g)
        if not any(o[x] == e and a[x] >= 2 for x in ring2):
            return act

        t_gen = int(self._is_growth(s + 1))
        t_land = int(self._is_tick(s + 1))

        def growth(x):
            return (t_gen if k[x] in (CITY, GENERAL) else 0) + t_land

        kg = growth(g)

        def worst_risk():
            cap = a[g]
            worst = -INF
            for x in adj:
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
                        for y in adj:
                            if y != x and o[y] == e:
                                comb = first + max(0, a[y] + growth(y) - 1) - cap - kg
                                if comb > worst:
                                    worst = comb
                for y in nb[x]:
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
            return act

        best_r = base_r
        chosen = act
        idle_r = worst_risk()
        if idle_r < best_r:
            best_r = idle_r
            chosen = None

        for j in ring2 | {g}:
            if k[j] in (MOUNTAIN, FOG_OBSTACLE):
                continue
            for i in nb[j]:
                if o[i] != m or a[i] < 2:
                    continue
                h_opts = (False, True) if (i == g and a[i] > 2) else (False,)
                for half in h_opts:
                    cnd = (i, j, half)
                    rv = eval_act(cnd)
                    if rv < best_r:
                        best_r = rv
                        chosen = cnd
        return chosen

    def _wide_move(self, obs, w, h):
        m, e = self.me, self.enemy
        gr, gc = obs["my_general"]
        eg = obs.get("enemy_general")
        own = obs["owner"]
        army = obs["army"]
        ter = obs["terrain"]
        target = tuple(eg) if eg is not None else (h - 1 - gr, w - 1 - gc)
        best_sc = -INF
        best_mv = None
        for r in range(h):
            for c in range(w):
                if own[r][c] != m or army[r][c] < 2:
                    continue
                f = army[r][c] - 1
                for dr, dc, d in ((-1, 0, "U"), (0, 1, "R"), (1, 0, "D"), (0, -1, "L")):
                    nr, nc = r + dr, c + dc
                    if not (0 <= nr < h and 0 <= nc < w) or ter[nr][nc] in (MOUNTAIN, FOG_OBSTACLE):
                        continue
                    ally = (own[nr][nc] == m)
                    if not ally and f <= army[nr][nc]:
                        continue
                    if eg is not None and (nr, nc) == tuple(eg):
                        return (r, c, d)
                    d0 = abs(r - target[0]) + abs(c - target[1])
                    d1 = abs(nr - target[0]) + abs(nc - target[1])
                    sc = 12 if ally else 45 + (18 if own[nr][nc] == e else 0) + (65 if ter[nr][nc] == CITY else 0)
                    sc += (d0 - d1) * (10 if eg is not None else 5) + min(15, f * 0.4)
                    if ally:
                        sc += min(16, army[nr][nc] * 0.45)
                    if sc > best_sc:
                        best_sc = sc
                        best_mv = (r, c, d)
        return best_mv

    # ------------------------------------------------------------------
    # Main Decision Engine
    # ------------------------------------------------------------------
    def move(self, obs):
        try:
            return self._move(obs)
        except Exception:
            return None

    def _move(self, obs):
        self.move_deadline = time.perf_counter() + 0.011
        w, h = obs["width"], obs["height"]
        if w * h > 900:
            return self._wide_move(obs, w, h)
        if self.n == 0 or w != self.w or h != self.h:
            self._init_geometry(h, w, *obs["my_general"], obs["terrain"])

        if not obs.get("last_move_ok", True):
            self.plan_seq = ()
            self.march_seq = ()
            self.raid_seq = ()

        n, nb, g = self.n, self.nb, self.home
        gr, gc = divmod(g, w)
        m, e = self.me, self.enemy
        s = obs["step"]
        max_steps = obs.get("max_steps", 1600)
        remain = max_steps - s

        vis = _flat(obs["visible"])
        own = _flat(obs["owner"])
        a = _flat(obs["army"])
        ter = _flat(obs["terrain"])
        k, seen, who, cnt = self.kind, self.seen, self.who, self.cnt

        eg = obs.get("enemy_general")
        if eg is not None:
            self.king = eg[0] * w + eg[1]
        king = self.king

        cities = []
        friends = []
        enemies = []
        owned = []
        blocked = bytearray(n)
        hard_blocked = bytearray(n)
        is_mine = bytearray(n)

        vis_enemy_cities = 0
        for i in range(n):
            if vis[i]:
                if seen[i] >= 0 and own[i] != who[i] and own[i] >= 0 and who[i] >= 0:
                    self.churn[i] = min(6, self.churn[i] + 1) if s - self.last_flip[i] < 14 else 1
                    self.last_flip[i] = s
                if own[i] == e:
                    if who[i] != e or seen[i] < s - 1 or a[i] > cnt[i] + 2:
                        self.arrived[i] = s
                    self.ever_enemy[i] = 1
                    if s < self.first_e_step[i]:
                        self.first_e_step[i] = s
                    if a[i] >= 12 and ter[i] != GENERAL:
                        self.saw_big_blitz = True
                k[i] = ter[i]
                seen[i] = s
                who[i] = own[i]
                cnt[i] = a[i]
                if ter[i] == GENERAL and own[i] == e:
                    self.king = i
                    king = i
            elif seen[i] < 0:
                k[i] = ter[i]

            if k[i] == MOUNTAIN or k[i] == FOG_OBSTACLE:
                hard_blocked[i] = 1
                blocked[i] = 1
            elif k[i] == CITY and who[i] == NEUTRAL and cnt[i] >= 8:
                blocked[i] = 1

            if k[i] == CITY:
                cities.append(i)
                if who[i] == e:
                    vis_enemy_cities += 1
            if own[i] == m:
                owned.append(i)
                is_mine[i] = 1
                if a[i] >= 2:
                    friends.append(i)
            elif own[i] == e or (who[i] == e and s - seen[i] <= 7 and cnt[i] > 3):
                enemies.append(i)

        if self.prev_target >= 0:
            cap_ok = self.prev_capture and own[self.prev_target] == m
            self.area_rate = 0.88 * self.area_rate + 0.12 * float(cap_ok)
        self.prev_target = -1

        # Auto-calibrate growth/tick parities + public score telemetry
        pub = obs.get("scores")
        if pub:
            la, aa = pub[m]["land"], pub[m]["army"]
            le, ae = pub[e]["land"], pub[e]["army"]
        else:
            la, aa = len(owned), sum(a[i] for i in owned)
            le, ae = la, aa
        my_cities_cnt = sum(1 for c_i in cities if who[c_i] == m)
        my_prod = 1 + my_cities_cnt

        recent_my_drop = 0
        for ps, paa, _ in self.score_hist:
            if 1 <= s - ps <= 5 and (paa - aa) > recent_my_drop:
                recent_my_drop = paa - aa

        if self.prev_scores is not None:
            pm_l, pm_a, pe_l, pe_a = self.prev_scores
            dm_a = aa - pm_a
            de_l = le - pe_l
            de_a = ae - pe_a
            if self.growth_parity is None and s <= 4:
                if dm_a == 1:
                    self.growth_parity = s % 2
                elif dm_a >= 2 and pm_l == 1 and la == 1:
                    self.growth_parity = s % 2
                    self.tick_parity = s % 50
            if self.tick_parity is None and 49 <= s <= 52 and dm_a >= max(8, pm_l - 3):
                self.tick_parity = s % 50

            is_g = self._is_growth(s)
            is_t = self._is_tick(s)
            ep = de_a - (pe_l if is_t else 0)
            exp_my = (my_prod if is_g else 0) + (pm_l if is_t else 0)
            if is_g and not is_t:
                self.enemy_inc.append(max(0, ep))
                if abs(dm_a - exp_my) <= 1 and de_l >= 0 and 1 <= de_a <= 16:
                    inf_c = de_a - 1
                    self.city_samples.append(inf_c)
                    if len(self.city_samples) >= 2 and self.city_samples[-1] == self.city_samples[-2]:
                        self.enemy_est_cities = max(vis_enemy_cities, inf_c)
            if vis_enemy_cities > self.enemy_est_cities:
                self.enemy_est_cities = vis_enemy_cities

            if not is_t:
                egrow = (1 + self.enemy_est_cities) if is_g else 0
                my_loss = exp_my - dm_a
                if (egrow - ep) >= 16 and my_loss < (egrow - ep) * 0.55 and 0 <= de_l <= 1:
                    self.punish_until = max(self.punish_until, s + 28)

        if len(self.score_hist) >= 3 and (s % 50) >= 5:
            ps, paa, pae = self.score_hist[0]
            if 2 <= s - ps <= 5:
                e_drop = pae - ae
                a_drop = paa - aa
                if e_drop >= 26 and a_drop < e_drop * 0.45:
                    self.punish_until = max(self.punish_until, s + 28)
        self.score_hist.append((s, aa, ae))
        self.prev_scores = (la, aa, le, ae)

        enemy_est_prod = 1 + max(self.enemy_est_cities, max(self.enemy_inc, default=1) - 1)
        eco_gap = (le - la) / 25.0 + enemy_est_prod - my_prod
        army_lead = aa - ae
        enemy_mobile = max(0, ae - le)
        in_lead = (army_lead >= 12) or (la >= le + 6 and army_lead >= -2)
        in_punish = (self.punish_until >= s)

        if any(own[x] == e for x in self.ring[g]):
            self.home_spotted = True
        if king >= 0 and any(own[x] == m for x in self.ring[king]):
            self.enemy_ring_touched = True

        # ------------------------------------------------------------------
        # 0. Flank-Fakeout Hub Opening (s < 50)
        # ------------------------------------------------------------------
        if not self.open_done:
            if s >= 50 or king >= 0 or enemies or any(cnt[c_i] <= 8 and who[c_i] == NEUTRAL for c_i in cities):
                self.open_done = True
            else:
                op = self._opening_step(s, own, a, k, blocked, owned)
                if op is None:
                    return None
                self.prev_target = op[1]
                self.prev_capture = (own[op[1]] != m)
                self.prev = (op[0], op[1])
                return self._out(op[0], op[1], op[2])

        if not friends:
            return None

        # ------------------------------------------------------------------
        # 1. Instant 1-Step Decapitation
        # ------------------------------------------------------------------
        if king >= 0 and vis[king]:
            for i in nb[king]:
                if own[i] == m and (a[i] - 1) > a[king]:
                    return self._out(i, king, False)

        # ------------------------------------------------------------------
        # 2. Threat Projection, Reactive Counter Trigger & Lean Reserve
        # ------------------------------------------------------------------
        dh, horder = self._bfs([g], blocked)
        arrival = [-INF] * n
        hop = [-1] * n
        arrival[g] = 0
        for i in horder[1:]:
            if dh[i] > 16:
                break
            mx = -INF
            via = -1
            for j in nb[i]:
                if dh[j] >= dh[i]:
                    continue
                if j == g:
                    take = -1
                elif who[j] == e:
                    take = min(cnt[j], 88) - 1
                elif own[j] == m:
                    take = -1 - a[j]
                else:
                    take = -1
                v = arrival[j] + take
                if v > mx:
                    mx = v
                    via = j
            arrival[i] = mx
            hop[i] = via

        # Trigger reactive counter-punch once a visible >=12 blitz vanishes/gets wiped!
        big_live_near = any(vis[x] and a[x] >= 12 and 1 <= dh[x] <= 7 for x in enemies)
        if self.saw_big_blitz and not big_live_near and s >= 60 and army_lead >= 6:
            self.counter_until = max(self.counter_until, s + 28)
            self.saw_big_blitz = False
        elif in_punish and s >= 54 and aa >= ae - 6:
            self.counter_until = max(self.counter_until, s + 28)

        threats = []
        reserve = 0
        for i in enemies:
            d = dh[i]
            if not (1 <= d <= 16) or cnt[i] < 3:
                continue
            force = max(0, cnt[i] + arrival[i] - (d - 1) // 2)
            if force <= 1:
                continue
            if i == king and d > 6:
                force = max(1, force - d // 2)
            active = (s - self.arrived[i]) <= 5
            if d >= 6:
                if i == king:
                    force = int(force * 0.58)
                elif not active:
                    force = int(force * 0.78)
            factor = 1.0 if d <= 5 else max(0.30, 1.0 - (d - 5) * 0.078)
            reserve = max(reserve, int(force * factor))
            threats.append((force, d, i))

        pair = sorted(((a[t] - 1, t) for t in nb[g] if own[t] == e and a[t] >= 3), reverse=True)
        if len(pair) >= 2:
            comb = pair[0][0] + pair[1][0]
            threats.append((comb, 1, pair[0][1]))
            reserve = max(reserve, comb)

        if threats:
            close_f = max((min(98, max(0, f)) for f, d, _ in threats if d <= 9), default=0)
            if close_f >= 6:
                if s - self.last_threat_step > 48:
                    self.peak_threat = 0.0
                self.peak_threat = max(self.peak_threat * 0.98, close_f)
                self.last_threat_step = s

        if s - self.last_threat_step < 52:
            reserve = max(reserve, int(self.peak_threat * max(0.25, 1.0 - (s - self.last_threat_step) / 68.0)))

        hidden_edge = next((dh[x] for x in horder if k[x] not in (MOUNTAIN, FOG_OBSTACLE) and not vis[x]), 14)
        nearby_sup = sum(
            sorted(
                (max(0, a[x] - 1) / (1.0 + 0.35 * dh[x]) for x in friends if x != g and dh[x] <= 3),
                reverse=True
            )[:3]
        )

        # Leaner blind insurance so our s=50..114 offense stays punchy against v4 / chimera_b!
        if self.home_spotted and s >= 54:
            warn_d = min((dh[x] for x in enemies), default=14)
            look = min(11, warn_d, hidden_edge)
            cap_pct = 0.16 if s <= self.counter_until else 0.22
            pot = min(56.0, 9.0 + enemy_mobile * (0.24 if look <= 5 else 0.16))
            rev_r = int(max(6.0, (pot - nearby_sup * 0.65) * max(0.30, 1.0 - look * 0.064)))
            rev_r = min(rev_r, max(8, int(aa * cap_pct)))
            reserve = max(reserve, rev_r)
        elif 56 <= s <= 114 and king < 0:
            if hidden_edge <= 6 or enemies:
                blitz_cap = min(17, max(7, int(enemy_mobile * 0.16 - nearby_sup * 0.50)))
                reserve = max(reserve, min(blitz_cap, int(aa * self.cfg_blind_res_cap)))
            elif self.map_type not in ("macro_rich", "macro_wide"):
                reserve = max(reserve, min(8, int(aa * 0.12)))
            else:
                reserve = max(reserve, 5)
        elif not threats and s >= 115 and king < 0 and in_lead and hidden_edge <= 4:
            reserve = max(reserve, min(14, max(5, int(enemy_mobile * 0.12 - nearby_sup * 0.4))))

        avail = [0] * n
        halves = bytearray(n)
        for i in friends:
            avail[i] = a[i] - 1
        if reserve > 1 and a[g] >= 2:
            if a[g] - (a[g] // 2) >= reserve:
                avail[g] = a[g] // 2
                halves[g] = 1
            else:
                avail[g] = 0

        # ------------------------------------------------------------------
        # 3. Distance Fields, Candidate Posterior & Ever-Enemy Highway Head
        # ------------------------------------------------------------------
        frontier = [i for i in range(n) if not blocked[i] and own[i] != m and any(own[j] == m for j in nb[i])]
        df, _ = self._bfs(frontier, blocked)
        enemy_sight = any(who[i] == e for i in enemies) or king >= 0
        enemy_marks = [i for i in range(n) if who[i] == e and not blocked[i] and (s - seen[i] < 85 or i == king)]
        ever_e = [i for i in range(n) if self.ever_enemy[i] and not hard_blocked[i]]
        de_src = [king] if king >= 0 else (enemy_marks if enemy_marks else ever_e)
        de, _ = self._bfs(de_src, blocked) if de_src else ([INF] * n, [])

        bits, rmask = self.bits, self.rmask
        cand_mask = 0
        hot_mask = 0
        guesses = set()
        hunt_targets = []
        num_cands = 0
        in_counter = (s <= self.counter_until and king < 0 and bool(ever_e))
        self.highway_head = -1
        self.highway_goal = -1

        if king < 0:
            legal_cands = [
                i for i in range(n)
                if seen[i] < 0 and k[i] == FOG and dh[i] < INF
                and (abs(i // w - gr) + abs(i % w - gc)) >= self.min_gen_dist
            ]
            if not legal_cands:
                legal_cands = [i for i in range(n) if seen[i] < 0 and k[i] == FOG and dh[i] < INF]
            num_cands = len(legal_cands)
            for i in legal_cands:
                cand_mask |= bits[i]

            if ever_e:
                hw_best = -1e9
                for i in ever_e:
                    if dh[i] >= INF:
                        continue
                    fog_adj = popcount(rmask[i] & cand_mask)
                    if fog_adj == 0 and not in_counter:
                        continue
                    if own[i] == m and not any(own[x] != m and not blocked[x] for x in nb[i]):
                        continue
                    hsc = dh[i] * 2.1 + fog_adj * 3.8 - min(200, self.first_e_step[i]) * 0.14
                    if hsc > hw_best:
                        hw_best = hsc
                        self.highway_head = i

            if legal_cands:
                back_seeds = [i for i in range(n) if self.ever_enemy[i] and not hard_blocked[i] and not is_mine[i]]
                if not back_seeds:
                    back_seeds = enemy_marks
                de_back, _ = self._bfs_avoid(back_seeds, hard_blocked, is_mine) if back_seeds else ([INF] * n, [])

                early_pts = []
                if ever_e:
                    early_pts = [divmod(x, w) for x in sorted(ever_e, key=lambda x: self.first_e_step[x])[:4]]

                fr = (h - 1) * 0.5 + ((h - 1) * 0.5 - gr) * 0.68
                fc = (w - 1) * 0.5 + ((w - 1) * 0.5 - gc) * 0.68
                has_e = bool(de_src)

                scored = []
                for i in legal_cands:
                    ir, ic = divmod(i, w)
                    ring_c = popcount(rmask[i] & cand_mask)
                    if has_e:
                        bd = de_back[i]
                        sc = (44.0 - min(24, bd) * 2.05) if bd < INF else -8.0
                        sc -= min(24, de[i]) * 1.15
                        if early_pts:
                            ed = min(abs(ir - er) + abs(ic - ec) for er, ec in early_pts)
                            sc -= min(24, ed) * 0.65
                        if self.highway_head >= 0:
                            hr, hc = divmod(self.highway_head, w)
                            sc -= min(24, abs(ir - hr) + abs(ic - hc)) * (1.10 if in_counter else 0.40)
                        sc += min(30, dh[i]) * 0.34 + ring_c * 1.60
                    else:
                        sc = -0.52 * (abs(ir - fr) + abs(ic - fc)) + min(30, dh[i]) * 0.30 + ring_c * 1.75
                    if i == self.hunt_anchor:
                        sc += 3.5
                    scored.append((sc, i))

                scored.sort(reverse=True)
                self.hunt_anchor = scored[0][1]

                hot_n = max(6, (num_cands + 2) // 3)
                for _, ci in scored[:hot_n]:
                    hot_mask |= bits[ci]

                picked = []
                if in_counter and self.highway_head >= 0:
                    hw = self.highway_head
                    if own[hw] != m:
                        self.highway_goal = hw
                        guesses.add(hw)
                        hunt_targets.append((hw, hw))
                        picked.append(hw)
                    else:
                        hw_nbs = [u for u in nb[hw] if own[u] != m and not blocked[u]]
                        if hw_nbs:
                            hq = max(hw_nbs, key=lambda u: popcount(rmask[u] & cand_mask))
                            self.highway_goal = hq
                            guesses.add(hq)
                            hunt_targets.append((hq, hq))
                            picked.append(hq)

                for _, t in scored:
                    if len(picked) >= 2:
                        break
                    tr, tc = divmod(t, w)
                    if all(abs(tr - u // w) + abs(tc - u % w) > 4 for u in picked):
                        ring_open = [u for u in self.ring[t] if not blocked[u] and own[u] != m and dh[u] < INF]
                        if not ring_open:
                            continue
                        q = max(
                            ring_open,
                            key=lambda u: popcount(rmask[u] & cand_mask) * 2.1 - dh[u] * 0.58 - (min(22, cnt[u]) * 0.80 if who[u] == e else 0.0)
                        )
                        picked.append(t)
                        guesses.add(q)
                        hunt_targets.append((q, t))

        # ------------------------------------------------------------------
        # 4. Unified Bidding System & Opposition Penalties
        # ------------------------------------------------------------------
        best = -100000.0
        action = None
        chosen = -1
        next_march = ()
        next_m_goal = -1
        penalties = {}
        is_chip_bid = False

        def offer(sc, i, j, half=False, goal=-1, chip_mark=False):
            nonlocal best, action, chosen, is_chip_bid
            if sc < 202.0 and not chip_mark:
                sc -= penalties.get((i, j), 0.0)
            if sc > best:
                best = sc
                action = (i, j, half)
                chosen = goal
                is_chip_bid = chip_mark

        def bid(sc, i, j, goal=-1):
            if avail[i] > 0:
                offer(sc, i, j, bool(halves[i]), goal, False)

        # Stealth backfield city chipping with 5-step self-radar safety guard
        safe_cap = max(8, min(14, 15 - max(0, enemy_est_prod - my_prod)))
        chip_max = min(safe_cap, 24 - recent_my_drop)
        stealth_cities = set()
        if s >= self.cfg_stealth_start - 12:
            for c_i in cities:
                if who[c_i] != NEUTRAL:
                    continue
                cost = cnt[c_i]
                near_foe = any(who[j] == e for j in self.ring[c_i])
                if (
                    not near_foe
                    and 15 <= cost <= 54
                    and dh[c_i] <= 11
                    and de[c_i] >= 9
                    and not (s >= 150 and aa >= ae * 1.45 + 65)
                ):
                    stealth_cities.add(c_i)

        city_mod = {}
        for c_i in cities:
            if who[c_i] != NEUTRAL:
                continue
            near_foe = sum(1 for j in self.ring[c_i] if who[j] == e)
            ours = sum(1 for j in self.ring[c_i] if own[j] == m)
            epow = max((a[j] for j in self.ring[c_i] if own[j] == e), default=0)
            cost = cnt[c_i]
            mod = max(-24.0, min(15.0, ours * 1.85 - near_foe * 4.5))
            if near_foe and cost >= 15:
                mod -= min(28.0, epow * 0.85)
            if remain < cost * 2:
                mod -= 24.0
            if cost <= 13:
                mod += 20.0
            if c_i not in stealth_cities and cost >= 24 and 50 <= s <= 122 and eco_gap < 1.2 and aa < ae + 45:
                mod -= 21.0
            elif c_i in stealth_cities and s >= self.cfg_stealth_start:
                mod -= 26.0
            if eco_gap >= 1.0 and near_foe <= 1 and s >= 115:
                mod += min(14.0, eco_gap * 2.5)
            city_mod[c_i] = mod

        opposition = [0] * n
        for i in enemies:
            if vis[i]:
                fe = a[i] - 1
                for j in nb[i]:
                    if fe > opposition[j]:
                        opposition[j] = fe

        rich = aa > 1.25 * (ae + 5)
        for i in friends:
            f = avail[i]
            if not f:
                continue
            for j in nb[i]:
                if j == king or j == g:
                    continue
                guard = a[j]
                rest = f + (guard if own[j] == m else -guard)
                hostile = opposition[j]
                fee = 0.0
                if hostile >= rest > 0 and k[j] == CITY and own[j] == NEUTRAL and guard >= 10:
                    oth = max((avail[x] for x in nb[j] if x != i), default=0)
                    if oth < hostile - rest + 2:
                        fee += 35.0 + min(24.0, guard * 0.5)
                if own[j] != m and hostile >= rest > 0 and f >= 6:
                    fee += (0.72 if rich else 1.0) * (1.0 if s % 2 == m else 0.45) * min(18.0, 3.0 + f * 0.56)
                if own[j] == e and k[j] not in (CITY, GENERAL) and s - self.last_flip[j] < 12:
                    fee += min(13.0, max(0, self.churn[j] - 1) * 3.0)
                if king >= 0 and i in nb[king] and j not in nb[king] and j != king and f >= 4 and k[j] != CITY:
                    if any(own[x] == m and x != i and a[x] >= 3 for x in nb[king]):
                        fee += 24.0
                    elif a[king] <= f + 10:
                        fee += 14.0
                if fee:
                    penalties[(i, j)] = fee

        # ------------------------------------------------------------------
        # 5. Priority-Aware 2-Step Double-Move Decapitation & Pincer Kill
        # ------------------------------------------------------------------
        if king >= 0 and vis[king]:
            if s % 2 != m:
                gain_k = int(self._is_growth(s + 1)) + int(self._is_tick(s + 1))
                sup_e = max((a[b] - 1 for b in nb[king] if own[b] == e), default=0)
                for j in nb[king]:
                    if k[j] in (MOUNTAIN, FOG_OBSTACLE):
                        continue
                    for i in nb[j]:
                        if own[i] != m or i == king or a[i] < 2:
                            continue
                        f = a[i] - 1
                        left = f + (a[j] if own[j] == m else -a[j])
                        if left <= 0:
                            continue
                        inc = int(self._is_growth(s + 1) and k[j] in (CITY, GENERAL)) + int(self._is_tick(s + 1))
                        margin = left + inc - 1 - a[king] - gain_k
                        if margin <= 0:
                            continue
                        rem_e = max((a[z] - 1 for z in nb[i] if own[z] == e and z != king), default=0)
                        if rem_e >= a[i] - 1:
                            continue
                        sc = 254.0 if margin > max(sup_e, rem_e) else 212.0 + min(15.0, margin * 0.5)
                        offer(sc, i, j, False, king)

            adj_k = sorted(((avail[i], i) for i in nb[king] if own[i] == m and avail[i] > 0), reverse=True)
            if len(adj_k) >= 2 and adj_k[0][0] + adj_k[1][0] > a[king] + 2:
                guard_e = max((a[j] - 1 for j in nb[king] if own[j] == e), default=0)
                if sum(x[0] for x in adj_k) > a[king] + max(2, guard_e):
                    bid(214.0, adj_k[0][1], king, king)

        # ------------------------------------------------------------------
        # 6. Anti-Blitz Home Defense, Road Interception & City Guard
        # ------------------------------------------------------------------
        last = self.prev
        if threats:
            for force, d, t in threats:
                if force < a[g] - 2 or d > 8:
                    continue
                for i in nb[t]:
                    if own[i] == m and (a[i] - 1) > cnt[t] and vis[t]:
                        if not (i == g and any(u != t and dd <= 3 and ff >= 3 for ff, dd, u in threats)):
                            offer(232.0 - 5.0 * d + min(22.0, force), i, t, False, g)
                for i in friends:
                    if i == g or dh[i] > min(8, d + 1):
                        continue
                    for j in nb[i]:
                        if dh[j] >= dh[i] or own[j] != m:
                            continue
                        val = a[i] - dh[i]
                        if val <= 0:
                            continue
                        urg = (178.0 if d <= 3 else 118.0) - 5.0 * d
                        if force < a[g]:
                            urg -= 26.0
                        sc = urg + min(36.0, val * 1.5) - 6.0 * dh[i]
                        if j == g and d <= 2:
                            sc += 72.0
                        bid(sc, i, j, g)

        if threats or (s - self.last_threat_step < 28 and a[g] < self.peak_threat * 0.84):
            horizon = 10
            severity = 0.0
            for force, d, t in threats:
                if d > 14:
                    continue
                gap = force - a[g]
                if gap >= -max(4.0, force * 0.28):
                    severity = max(severity, (126.0 if d <= 5 else 104.0) + min(32.0, max(0.0, gap)) - max(0, d - 5) * 2.0)
                    horizon = min(horizon, d)
                if d > 12 or cnt[t] < 6 or (d >= 7 and s - self.arrived[t] > 4):
                    continue
                path = [t]
                cur = t
                for _ in range(min(4, d)):
                    cur = hop[cur]
                    if cur < 0:
                        break
                    path.append(cur)
                for off, j in enumerate(path):
                    if j == g:
                        continue
                    for i in nb[j]:
                        if own[i] != m or i == g:
                            continue
                        f = a[i] - 1
                        if f < 2:
                            continue
                        if own[j] == e and f <= a[j] and off > 0:
                            continue
                        if off == 0:
                            if f > cnt[t]:
                                val = (142.0 if d <= 6 or gap >= 2 else 102.0) + min(30.0, cnt[t]) - (0.0 if s % 2 == m else 14.0)
                            elif s % 2 == m and d <= 5 and gap >= -2 and f >= min(7, cnt[t] * 0.45):
                                val = 138.0 + min(16.0, f)
                            else:
                                continue
                        else:
                            if f < min(5, cnt[t] * 0.45):
                                continue
                            val = 88.0 + min(24.0, f * 0.9) + (12.0 if own[j] == e else 0.0) - off * 4.0
                            if gap > 0 and d <= 8:
                                val += 30.0
                            if i in path and own[j] == m:
                                val -= 12.0
                        if last == (j, i):
                            val -= 19.0
                        bid(val, i, j, g)

            if threats:
                rel = sorted(
                    ((force - a[g] + max(0, 8 - d), force, d, t)
                     for force, d, t in threats
                     if 3 <= d <= 12 and force >= max(7, a[g] * 0.65) and (d < 7 or s - self.arrived[t] <= 5)),
                    reverse=True
                )
                if rel:
                    _, force, d, t = rel[0]
                    line = t
                    for eta in range(1, min(d, 6)):
                        line = hop[line]
                        if eta < 2 or line < 0 or line == g:
                            continue
                        dist_l, ord_l = self._bfs([line], blocked, eta)
                        val_l = [-INF] * n
                        val_l[line] = 0
                        for x in ord_l[1:]:
                            rx = dist_l[x]
                            hi = -INF
                            via = -1
                            for y in nb[x]:
                                if dist_l[y] == rx - 1:
                                    est = val_l[y] + (a[y] if own[y] == m else -a[y]) - 1
                                    if est > hi:
                                        hi = est
                                        via = y
                            val_l[x] = hi
                            if x == g or own[x] != m or via < 0 or avail[x] < 3:
                                continue
                            deliver = avail[x] + hi
                            if deliver < max(4, cnt[t] * 0.42):
                                continue
                            if own[via] != m and avail[x] <= a[via]:
                                continue
                            sc = (145.0 if force >= a[g] - 1 else 112.0) + min(22.0, deliver * 0.48) - rx * 3.0 - eta * 0.6
                            if own[line] == e:
                                sc += 7.0
                            if last == (via, x):
                                sc -= 21.0
                            bid(sc, x, via, g)

            if s - self.last_threat_step < 28 and a[g] < self.peak_threat * 0.84:
                severity = max(severity, 88.0 + min(18.0, self.peak_threat * 0.84 - a[g]))

            if severity > 0.0:
                pickups = [-INF] * n
                pickups[g] = 0
                for i in horder[1:]:
                    d = dh[i]
                    if d > min(12, horizon + 1):
                        break
                    if own[i] != m:
                        continue
                    mx = -INF
                    via = -1
                    for j in nb[i]:
                        if dh[j] < d and pickups[j] > mx:
                            mx = pickups[j]
                            via = j
                    if via < 0:
                        continue
                    pile = max(0, a[i] - 1)
                    pickups[i] = mx + pile
                    if pile < 1 or d > horizon:
                        continue
                    delivery = mx + pile
                    sc = severity + min(36.0, delivery * 1.4 / (1.0 + d * 0.18)) - d * 1.9
                    if delivery <= 2:
                        sc -= 12.0
                    if last == (via, i):
                        sc -= 19.0
                    bid(sc, i, via, g)

        for c_i in cities:
            if own[c_i] == m and opposition[c_i] > 0 and opposition[c_i] >= a[c_i] - 2:
                atk = opposition[c_i]
                for i in nb[c_i]:
                    if own[i] == m and avail[i] >= 2 and (a[c_i] + avail[i]) >= atk:
                        sc = 135.0 + min(15.0, atk * 0.25) - min(10.0, max(0, a[c_i] + avail[i] - atk) * 0.1)
                        if i == g and threats:
                            sc -= 30.0
                        bid(sc, i, c_i, c_i)

        # ------------------------------------------------------------------
        # 7. Self-Radar-Guarded Stealth City Chipping Engine
        # ------------------------------------------------------------------
        pressure = any(d <= 5 and f >= max(4, a[g] - 3) for f, d, _ in threats)
        tick_mod = s % 50
        can_chip_now = (
            s >= self.cfg_stealth_start
            and remain >= 140
            and not pressure
            and not threats
            and not in_counter
            and (s - self.last_chip_step) >= 7
            and tick_mod >= 5 and tick_mod <= 48
            and chip_max >= 9
            and aa >= ae * 0.85
            and (self.chip_city in stealth_cities or bool(stealth_cities))
        )
        if can_chip_now:
            if self.chip_city not in stealth_cities:
                self.chip_city = min(
                    stealth_cities,
                    key=lambda c_i: cnt[c_i] * 0.9 + dh[c_i] * 2.5 - min(14, de[c_i]) * 0.6
                )
            cc = self.chip_city
            if cc >= 0 and who[cc] == NEUTRAL and vis[cc]:
                c_hp = cnt[cc]
                chip_cand = None
                chip_sc = -1e9
                for i in nb[cc]:
                    if own[i] != m or a[i] < 10:
                        continue
                    if i == g and reserve > 1 and (a[i] - a[i] // 2) < reserve:
                        continue
                    for half in (False, True):
                        if i == g and halves[g] and not half:
                            continue
                        send = (a[i] // 2) if half else (a[i] - 1)
                        if send < 8 or send > chip_max:
                            continue
                        if c_hp > chip_max and send < min(10, chip_max - 1):
                            continue
                        finishes = (send > c_hp)
                        if c_hp <= chip_max and not finishes:
                            continue
                        sc = 128.0 + (26.0 if finishes else 0.0) + send * 0.8 - (8.0 if i == g else 0.0)
                        if my_cities_cnt < self.enemy_est_cities:
                            sc += 10.0
                        if sc > chip_sc:
                            chip_sc = sc
                            chip_cand = (i, cc, half)
                if chip_cand is not None:
                    offer(chip_sc, chip_cand[0], chip_cand[1], chip_cand[2], cc, True)
                elif self.map_type != "rush_open" and king < 0 and not any(own[i] == m and a[i] >= 10 for i in nb[cc]):
                    adj_pads = [x for x in nb[cc] if own[x] == m]
                    if adj_pads and not self.plan_seq:
                        pad = max(adj_pads, key=lambda x: a[x])
                        if a[pad] < min(14, safe_cap + 1):
                            d_pad, _ = self._bfs([pad], blocked, 5)
                            best_sup = -1
                            best_hop = -1
                            best_ss = -1e9
                            for u in friends:
                                if u == pad or d_pad[u] > 4 or d_pad[u] < 1 or u == g:
                                    continue
                                if not (5 <= avail[u] <= 15):
                                    continue
                                nxt_u = next((v for v in nb[u] if d_pad[v] == d_pad[u] - 1 and own[v] == m), -1)
                                if nxt_u >= 0 and last != (nxt_u, u):
                                    ssc = 112.0 - d_pad[u] * 3.0 + min(12, avail[u]) * 0.5
                                    if ssc > best_ss:
                                        best_ss = ssc
                                        best_sup = u
                                        best_hop = nxt_u
                            if best_sup >= 0:
                                bid(best_ss, best_sup, best_hop, cc)
        elif self.chip_city >= 0:
            cc = self.chip_city
            if who[cc] == NEUTRAL and vis[cc] and cnt[cc] <= 13 and not pressure:
                for i in nb[cc]:
                    if own[i] == m and a[i] - 1 > cnt[cc]:
                        offer(154.0, i, cc, False, cc, (a[i] - 1 <= safe_cap))
            elif who[cc] != NEUTRAL:
                self.chip_city = -1

        # ------------------------------------------------------------------
        # 8. Continue Cached Formation / March Plans
        # ------------------------------------------------------------------
        cur_plan = ()
        cur_p_goal = -1
        cur_p_cand = -1
        cur_p_mode = ""

        if self.plan_seq and s - self.plan_birth <= 28:
            ui, vi = self.plan_seq[0]
            tt = self.plan_goal
            cc_i = self.plan_cand
            md = self.plan_mode
            ok = (
                own[ui] == m and avail[ui] > 0
                and vi in nb[ui]
                and ter[vi] not in (MOUNTAIN, FOG_OBSTACLE)
                and (not blocked[vi] or vi == tt or md == "king")
            )
            if ok and own[vi] != m and avail[ui] <= a[vi]:
                ok = False
            if ok and md == "hunt" and (king >= 0 or (cc_i >= 0 and seen[cc_i] >= 0 and cc_i != self.highway_goal)):
                ok = False
            if ok and own[tt] == m:
                ok = False
            if ok and md == "city" and who[tt] == NEUTRAL and city_mod.get(tt, 0.0) < -16.0:
                ok = False
            if ok:
                val = self.plan_val + 8.0
                if val > best:
                    bid(val, ui, vi, tt)
                    if action and action[:2] == (ui, vi) and chosen == tt:
                        cur_plan = self.plan_seq
                        cur_p_goal = tt
                        cur_p_cand = cc_i
                        cur_p_mode = md
            else:
                self.plan_seq = ()

        if self.march_seq and s - self.march_birth <= 12:
            rt = self.march_seq
            t = self.march_goal
            if len(rt) >= 2 and own[rt[0]] == m and own[t] != m and (t == king or t in guesses or k[t] == CITY):
                ui, vi = rt[:2]
                pwr = avail[ui]
                ok = pwr > 0 and vi in nb[ui] and ter[vi] not in (MOUNTAIN, FOG_OBSTACLE)
                if ok:
                    for pos, x in enumerate(rt[1:]):
                        if pos:
                            pwr -= 1
                        pwr += (a[x] if own[x] == m else -(cnt[x] if (who[x] == e or k[x] == CITY) else 0))
                        if pwr <= 0:
                            ok = False
                            break
                if ok:
                    val = self.march_val + 4.0
                    if val > best:
                        bid(val, ui, vi, t)
                        if chosen == t and action and action[:2] == (ui, vi):
                            next_march = rt
                            next_m_goal = t

        # ------------------------------------------------------------------
        # 9. Direct BFS Shortest-Path Surge + 1-Step Merge (from chimera_b!)
        # ------------------------------------------------------------------
        if not pressure and best < 194.0 and time.perf_counter() < self.move_deadline:
            direct_targets = []
            if king >= 0:
                direct_targets.append((king, True))
            if remain > 25:
                unowned_c = [t for t in cities if who[t] != m and t not in stealth_cities]
                if len(unowned_c) > 2:
                    unowned_c.sort(key=lambda t: (0 if who[t] == e else 6) + dh[t] + cnt[t] * 0.05)
                    unowned_c = unowned_c[:2]
                for t in unowned_c:
                    direct_targets.append((t, False))

            for t, is_king in direct_targets:
                if time.perf_counter() > self.move_deadline:
                    break
                foe_t = (who[t] == e)
                dest_a = cnt[t] + (self._passive_growth(max(0, seen[t]), s) if (is_king and not vis[t]) else 0)
                rad = 28 if is_king else 13
                blk_dt = hard_blocked if (is_king and aa >= 65) else blocked
                dist_t, ord_t = self._bfs([t], blk_dt, rad)
                need_t = [INF] * n
                nxt_t = [-1] * n
                need_t[t] = dest_a + 1
                for i in ord_t[1:]:
                    d = dist_t[i]
                    sn = INF
                    pk = -1
                    for j in nb[i]:
                        if dist_t[j] == d - 1 and need_t[j] < sn:
                            sn = need_t[j]
                            pk = j
                    if pk < 0:
                        continue
                    nxt_t[i] = pk
                    if own[i] == m:
                        gn_i = a[i] - 1
                        if i == g and reserve > 1:
                            gn_i = max(0, min(gn_i, avail[g]) - 1)
                        need_t[i] = max(1, sn - gn_i)
                    else:
                        toll = cnt[i] if (who[i] != NEUTRAL or k[i] == CITY) else 0
                        need_t[i] = sn + 1 + toll

                for i in friends:
                    d = dist_t[i]
                    if not (0 < d <= rad) or not avail[i]:
                        continue
                    j = nxt_t[i]
                    if j < 0:
                        continue
                    f = avail[i]
                    if own[j] != m and f <= a[j]:
                        continue
                    surplus = f - need_t[j]
                    if surplus < 0:
                        if surplus >= -max(40, dest_a // 2) and (i == g or k[i] == CITY or a[i] >= 6):
                            for b in nb[i]:
                                if own[b] != m or avail[b] < 2 or dist_t[b] < d:
                                    continue
                                added = avail[b]
                                after = surplus + added
                                if after < 0 and added < max(3, -surplus // 4):
                                    continue
                                sc = (116.0 if is_king else 98.0 + city_mod.get(t, 0.0)) - 2.4 * d + min(12.0, added * 0.28) + max(-32.0, min(0.0, after) * 1.3)
                                if b == g:
                                    sc -= 12.0
                                if last == (i, b):
                                    sc -= 29.0
                                bid(sc, b, i, t)
                        continue
                    if is_king:
                        cushion = min(13, d // 2 + 1)
                        sc = 185.0 - min(77.0, d * 3.0) + min(16.0, surplus * 0.35)
                        if surplus < cushion and d > 1:
                            sc -= 34.0
                    else:
                        sc = (138.0 if foe_t else 107.0 + city_mod.get(t, 0.0)) - 3.2 * d + min(8.0, surplus * 0.22)
                        if not foe_t and remain < 180:
                            sc -= 22.0
                        if not foe_t and s < 85:
                            sc -= 12.0
                        if not foe_t and d > 1 and any(own[x] == e and a[x] >= f for x in nb[j]):
                            sc -= 56.0
                    if last == (j, i):
                        sc -= 19.0
                    if self.focus == t:
                        sc += 4.0
                    bid(sc, i, j, t)

        # ------------------------------------------------------------------
        # 10. Plan New Tree Formations (Immediate s=50 Initiative!)
        # ------------------------------------------------------------------
        do_plan = (
            not cur_plan
            and not pressure
            and best < 196.0
            and time.perf_counter() < self.move_deadline
            and (
                (50 <= s <= 135 and (s % 2 == 0 or s == 50))
                or (king >= 0 and s % 2 == 0)
                or (in_punish and s % 2 == 0)
                or (in_counter and s % 2 == 0)
                or (king < 0 and (in_lead or num_cands <= 45) and s % 2 == 0)
                or (s % 4 == 0)
            )
        )
        if do_plan:
            jobs = []
            if king >= 0:
                k_fort = cnt[king] + (self._passive_growth(max(0, seen[king]), s) if not vis[king] else 0)
                jobs.append((king, -1, "king", k_fort, 0.0))

            if king < 0 and hunt_targets and (50 <= s <= 135 or in_punish or in_counter or in_lead or num_cands <= 45):
                hb = 0.0
                if 50 <= s <= 98:
                    hb += 10.5
                if in_counter:
                    hb += 18.0
                if in_punish:
                    hb += 14.0
                if army_lead >= 10:
                    hb += min(12.0, army_lead * 0.35)
                if num_cands <= 40:
                    hb += min(18.0, 340.0 / max(10, num_cands))
                if enemy_marks:
                    hb += 6.0
                for idx_h, (qt, ct) in enumerate(hunt_targets):
                    jobs.append((qt, ct, "hunt", max(1, cnt[qt]), hb - idx_h * 4.5))

            c_jobs = []
            for c_i in cities:
                if who[c_i] == m or c_i in stealth_cities:
                    continue
                mod = city_mod.get(c_i, 0.0) if who[c_i] == NEUTRAL else 20.0
                if mod <= -14.0:
                    continue
                near = min((dh[j] for j in nb[c_i]), default=INF)
                if near < INF:
                    c_jobs.append((mod - cnt[c_i] * 0.25 - min(40, near) * 0.65, c_i, mod))
            for _, c_i, mod in sorted(c_jobs, reverse=True)[:2]:
                jobs.append((c_i, -1, "city", cnt[c_i], mod))

            for t, c_tile, md, fort, bonus in jobs:
                if time.perf_counter() > self.move_deadline:
                    break
                val, seq = self._plan_formation(
                    t, md, fort, bonus, s, own, a, who, cnt,
                    avail, halves, blocked, hard_blocked, dh, reserve, aa, in_counter
                )
                if not seq or val <= best:
                    continue
                ui, vi = seq[0]
                if own[ui] != m or avail[ui] <= 0:
                    continue
                if own[vi] != m and avail[ui] <= a[vi]:
                    continue
                bid(val, ui, vi, t)
                if action and action[:2] == (ui, vi) and chosen == t:
                    cur_plan = seq
                    cur_p_goal = t
                    cur_p_cand = c_tile
                    cur_p_mode = md

        # ------------------------------------------------------------------
        # 11. Reverse Single-Stack Pickup Path Search (Hard-Blocked King Kill)
        # ------------------------------------------------------------------
        if best < 194.0 and time.perf_counter() < self.move_deadline:
            targets_11 = []
            if king >= 0:
                targets_11.append((king, True))
            for c_i in sorted(
                (c_i for c_i in cities if who[c_i] != m and c_i not in stealth_cities),
                key=lambda x: abs(x // w - gr) + abs(x % w - gc)
            )[:2]:
                targets_11.append((c_i, False))
            for q in guesses:
                targets_11.append((q, False))

            max_a = max(a[i] for i in friends)
            for t, is_k in targets_11:
                if time.perf_counter() > self.move_deadline:
                    break
                is_g = (t in guesses)
                fort = (max(1, cnt[t]) if is_g else cnt[t]) + (self._passive_growth(max(0, seen[t]), s) if (is_k and not vis[t]) else 0)
                fd = min((abs(t // w - i // w) + abs(t % w - i % w) for i in owned), default=99)
                if not is_k and not is_g and (fd > 7 or (max_a < fort * 0.45 and s < 115) or remain < 30):
                    continue
                if (is_k or is_g) and fd > 20:
                    continue

                blk_11 = hard_blocked if ((is_k and aa >= 60) or (is_g and t == self.highway_goal and aa >= 65)) else blocked
                cap = 18 if is_k else (16 if is_g else 11)
                states = [(t, fort + 1, 1 << t, (t,))]
                loc_best = -1000.0
                for dep in range(1, cap + 1):
                    if time.perf_counter() > self.move_deadline:
                        break
                    nodes = {}
                    for j, need, mask, trail in states:
                        for i in nb[j]:
                            if (mask >> i) & 1 or blk_11[i]:
                                continue
                            if own[i] == m:
                                exc = avail[i] - need
                                if exc >= 0:
                                    if is_k:
                                        rt = 206.0 - 2.9 * dep + min(18.0, exc * 0.25)
                                        if dep > 1 and exc < dep * 0.6:
                                            rt -= 22.0
                                        if dep == 2 and s % 2 != m:
                                            rt += 17.0
                                    elif is_g:
                                        bg = 152.0 if num_cands <= 16 else (126.0 if num_cands <= 42 else 108.0)
                                        if in_counter and t == self.highway_goal:
                                            bg += 18.0
                                        elif in_lead:
                                            bg += 10.0
                                        if in_punish:
                                            bg += 12.0
                                        rt = bg - dep * 2.2 + min(16.0, exc * 0.56)
                                    else:
                                        rt = (149.0 if who[t] == e else 113.0 + city_mod.get(t, 0.0)) - 3.2 * dep + min(9.0, exc * 0.22)
                                        if remain < 150 and who[t] != e:
                                            rt -= 26.0
                                    if t == self.focus:
                                        rt += 3.0
                                    if last == (j, i):
                                        rt -= 16.0
                                    if dep > 1 and own[j] != m and any(own[b] == e and a[b] > avail[i] - a[j] + 1 for b in nb[j]):
                                        rt -= 18.0
                                    if rt > best:
                                        bid(rt, i, j, t)
                                        if chosen == t and action and action[:2] == (i, j):
                                            next_march = (i,) + trail
                                            next_m_goal = t
                                    if rt > loc_best:
                                        loc_best = rt
                                if i == g and reserve >= 3:
                                    nxt_need = max(1, need + reserve - a[i] + 2)
                                else:
                                    nxt_need = max(1, need + 1 - a[i])
                            else:
                                cost = cnt[i] if (who[i] == e or k[i] == CITY) else 0
                                nxt_need = need + cost + 1
                            old = nodes.get(i)
                            if old is None or old[0] > nxt_need:
                                nodes[i] = (nxt_need, mask | (1 << i), (i,) + trail)
                    if not nodes:
                        break
                    if loc_best > (182.0 if is_k else 112.0) and dep >= 3:
                        break
                    if len(nodes) > 14:
                        keys = sorted(
                            nodes,
                            key=lambda x: nodes[x][0] + (0 if own[x] == m else 3) + 0.25 * (abs(x // w - gr) + abs(x % w - gc))
                        )[:14]
                    else:
                        keys = nodes
                    states = [(x, nodes[x][0], nodes[x][1], nodes[x][2]) for x in keys]

        # ------------------------------------------------------------------
        # 12. BFS Poison-Pill Flank Scout + Lightweight 9-Step Bitmask Raid
        # ------------------------------------------------------------------
        if (
            king < 0
            and not self.enemy_ring_touched
            and not pressure
            and 50 <= s <= 240
            and best < 138.0
            and hunt_targets
            and time.perf_counter() < self.move_deadline
        ):
            pill_target = hunt_targets[0][0]
            pill_blk = bytearray(blocked)
            for ex in enemies:
                if vis[ex] and a[ex] >= 10:
                    pill_blk[ex] = 1
            pill_blk[pill_target] = 0
            d_pill, _ = self._bfs([pill_target], pill_blk, limit=22)

            best_ps = -1e9
            best_pm = None
            for i in friends:
                if i == g or not (2 <= avail[i] <= 10) or df[i] > 5:
                    continue
                di_p = d_pill[i]
                if di_p >= INF or di_p == 0:
                    continue
                for j in nb[i]:
                    if pill_blk[j] or d_pill[j] >= di_p:
                        continue
                    if own[j] != m and avail[i] <= a[j]:
                        continue
                    if opposition[j] > avail[i] - a[j] + 1:
                        continue
                    jr, jc = divmod(j, w)
                    edge_b = 1 if (jr <= 2 or jr >= h - 3 or jc <= 2 or jc >= w - 3) else 0
                    fog_b = popcount(rmask[j] & hot_mask)
                    sc = 115.0 + fog_b * 3.8 + edge_b * 6.5 - min(20, d_pill[j]) * 1.1
                    if own[j] == e:
                        sc += 4.5
                    if last == (j, i):
                        sc -= 14.0
                    if sc > best_ps:
                        best_ps = sc
                        best_pm = (i, j)
            if best_pm is not None:
                bid(best_ps, best_pm[0], best_pm[1], -2)

        used_raid_cache = False
        if len(self.raid_seq) >= 2 and 0 < s - self.raid_step <= 3:
            ui, vi = self.raid_seq[:2]
            if own[ui] == m and avail[ui] > 0 and vi in nb[ui] and ter[vi] not in (MOUNTAIN, FOG_OBSTACLE):
                if own[vi] == m or avail[ui] > a[vi]:
                    if not (ui == g and threats):
                        bid(self.raid_val - 1.0, ui, vi, -2)
                        used_raid_cache = True

        if not used_raid_cache and best < 182.0 and time.perf_counter() < self.move_deadline:
            if king < 0:
                unknown_all = 0
                for i in range(n):
                    if seen[i] < 0 and k[i] == FOG:
                        unknown_all |= bits[i]
                ring_all = [mk & unknown_all for mk in rmask]
                ring_cnd = [mk & cand_mask for mk in rmask]
            else:
                ring_all = ()
                ring_cnd = ()

            src_sc = []
            for i in friends:
                f = avail[i]
                if f < 2:
                    continue
                tw = min(20, de[i]) if enemy_marks else min(16, df[i])
                rt = min(32, f) * 0.88 - min(16, df[i]) * 1.20 - tw * 0.45
                if last and last[1] == i:
                    rt += 5.0
                if i == g and reserve > 2:
                    rt -= 5.0
                src_sc.append((rt, i))
            src_sc.sort(reverse=True)
            sources = [i for _, i in src_sc[:6]]
            if king >= 0:
                for i in sorted(friends, key=lambda x: de[x])[:2]:
                    if avail[i] > 1 and i not in sources:
                        sources.append(i)

            sea = bool(de_src)
            fog_w = (1.50 if sea else 0.90) if king < 0 else 0.0
            if king < 0 and (in_lead or in_counter or s > 150):
                fog_w += 0.45
            if king < 0 and num_cands <= 36:
                fog_w += 0.55

            gammas = (1.0, 0.96, 0.92, 0.88, 0.84, 0.80, 0.76, 0.72, 0.68)
            win_sc = -9999.0
            sel_path = ()
            wave = [(0.0, 0.0, i, avail[i] + 1, bits[i], 0, (i,)) for i in sources]

            for dep in range(9):
                if time.perf_counter() > self.move_deadline:
                    break
                front = {}
                gm = gammas[dep]
                first = (dep == 0)
                for _, val, i, cur_a, mask, saw, path in wave:
                    f = cur_a - 1
                    if f <= 0:
                        continue
                    for j in nb[i]:
                        bj = bits[j]
                        if (mask & bj) or k[j] in (MOUNTAIN, FOG_OBSTACLE):
                            continue
                        ally = (own[j] == m)
                        is_foe = (who[j] == e)
                        guard = a[j] if vis[j] else (cnt[j] if (is_foe or k[j] == CITY) else 0)
                        left = f + (a[j] if ally else -guard)
                        if left <= 0:
                            continue
                        if ally:
                            gain = -0.65 + min(6.2, (a[j] - 1) * 0.28)
                            if j == g and reserve >= 3:
                                gain -= 7.5
                        else:
                            gain = 5.5 if is_foe else 2.65
                            if is_foe:
                                gain += min(7.2, guard * 0.30)
                            if k[j] == CITY:
                                if j in stealth_cities:
                                    gain -= 12.0
                                else:
                                    gain += (29.0 if is_foe else 17.5) - min(13.5, guard * 0.18)
                            if j == king:
                                gain += 135.0
                        light_all = (ring_all[j] & ~saw) if king < 0 else 0
                        if light_all:
                            c_new = ring_cnd[j] & ~saw
                            h_new = c_new & hot_mask
                            gain += fog_w * (
                                popcount(light_all) * 0.38
                                + popcount(c_new) * 1.15
                                + popcount(h_new) * 2.0
                            )
                        if king >= 0:
                            if de[j] < de[i]:
                                gain += 3.2 if de[j] >= 3 else 4.8
                            elif de[j] > de[i]:
                                gain -= 1.5
                        elif in_counter and self.highway_goal >= 0:
                            hr, hc = divmod(self.highway_goal, w)
                            d0 = abs(i // w - hr) + abs(i % w - hc)
                            d1 = abs(j // w - hr) + abs(j % w - hc)
                            if d1 < d0:
                                gain += 2.8 if self.ever_enemy[j] else 1.7
                        elif de_src and de[i] < INF and de[j] < de[i]:
                            gain += 1.35
                        if opposition[j] >= left and not ally and dep < 4:
                            gain -= min(11.0, left * 0.62) * (1.0 if dep < 2 else 0.58)
                        if first:
                            if last == (j, i):
                                gain -= 8.0
                            if i == g and s > 35:
                                gain -= 3.5 if not threats else 8.5
                        nv = val + gain * gm
                        np = path + (j,)
                        rk = nv + min(25, left) * 0.22
                        merit = 41.0 + nv * 0.94
                        if king >= 0 and j == king and left > dep * 0.5:
                            merit = 224.0 - dep * 3.0
                        if merit > win_sc:
                            win_sc = merit
                            sel_path = np
                        if left <= 1 or j == king:
                            continue
                        pr_e = front.get(j)
                        if pr_e is None or rk > pr_e[0]:
                            front[j] = (rk, nv, j, left, mask | bj, saw | light_all, np)
                if not front:
                    break
                wave = sorted(front.values(), reverse=True)[:16]

            if sel_path:
                ui, vi = sel_path[:2]
                if not (king >= 0 and sel_path[-1] == king):
                    cap_sc = 150.0 if in_counter else (146.0 if (king < 0 and (in_lead or num_cands <= 38)) else (136.0 if sea else 102.0))
                    if in_punish:
                        cap_sc += 12.0
                    win_sc = min(cap_sc, win_sc)
                if win_sc > best:
                    self.raid_seq = sel_path
                    self.raid_step = s
                    self.raid_val = win_sc
                bid(win_sc, ui, vi, -2)

        # ------------------------------------------------------------------
        # 13. Threat-Throttled Pulse Land Engine + Single-Step + 4-Step Beam
        # ------------------------------------------------------------------
        until_pulse = 50 - (s % 50)
        is_pulse_sprint = (until_pulse <= 12) or (remain <= 90)
        area_diff = le - la
        enemy_close_heavy = any(vis[x] and a[x] >= 10 and dh[x] <= 8 for x in enemies)

        if not pressure and s >= 50 and best < 156.0:
            goal_rate = 0.70 if s < 115 else (0.58 if s < 220 else (0.45 if s < 350 else 0.30))
            if enemy_close_heavy:
                goal_rate -= 0.14
            elif army_lead < -10:
                goal_rate -= 0.08
            if eco_gap > 1.0 and la < le:
                goal_rate += 0.05
            if area_diff > 4:
                goal_rate += min(0.14, area_diff * 0.004)
            elif area_diff < -24:
                goal_rate -= 0.08
            if until_pulse <= 12 and not enemy_close_heavy:
                goal_rate += 0.10
            if remain < 100:
                goal_rate = 0.80
            deficit = goal_rate - self.area_rate
            if deficit > -0.04 or remain < 45 or (50 <= s <= 105 and la < 52 and not enemy_close_heavy):
                subsidy = min(
                    120.0,
                    98.0 + max(0.0, deficit) * 56.0
                    + (9.0 if until_pulse <= 12 and not enemy_close_heavy else 0.0)
                    + (7.0 if 50 <= s <= 105 and la < 52 and not enemy_close_heavy else 0.0)
                    + min(11.0, max(0, area_diff) * 0.22)
                )
                if remain < 65:
                    subsidy += 14.0
                for i in friends:
                    f = avail[i]
                    if not f:
                        continue
                    for j in nb[i]:
                        if own[j] == m or blocked[j] or f <= a[j]:
                            continue
                        foe = (own[j] == e)
                        if opposition[j] > f - a[j] and (not foe or f > 5):
                            continue
                        if k[j] == CITY and who[j] == NEUTRAL and cnt[j] >= 14:
                            continue
                        fee = 0.0
                        if i == g or k[i] == CITY:
                            fee = 11.0 if f < 15 else 15.0
                        if self.plan_seq and (i == self.plan_seq[0][0] or j == self.plan_goal):
                            fee += 7.0
                        if king >= 0 and de[i] < 6:
                            fee += 10.0
                        free_nb = sum(1 for x in nb[j] if k[x] not in (MOUNTAIN, FOG_OBSTACLE) and own[x] != m and not blocked[x])
                        merit = subsidy - fee + min(3, free_nb) * 1.1 + (10.5 if foe else 0.0)
                        if king < 0:
                            merit += min(5.0, popcount(rmask[j] & cand_mask) * 0.85)
                        if foe:
                            merit += min(5.0, a[j] * 0.5)
                        if f > 9 and free_nb == 0:
                            merit -= 8.0
                        if not foe and de_src and de[j] < de[i]:
                            merit += 2.0
                        if last == (j, i):
                            merit -= 8.0
                        bid(merit, i, j)

        for i in friends:
            f = avail[i]
            if not f:
                continue
            for j in nb[i]:
                if k[j] in (MOUNTAIN, FOG_OBSTACLE):
                    continue
                back = (last == (j, i))
                if own[j] == m:
                    if df[j] < df[i] and f >= 2:
                        sc = 28.0 + min(15.0, f * 0.48) - min(18.0, df[j] * 1.8) + min(6.0, a[j] * 0.2)
                        if de[j] < de[i] and f >= 6:
                            sc += 6.0
                        if back:
                            sc -= 26.0
                        if i == g or k[i] == CITY:
                            sc -= 4.5
                        bid(sc, i, j)
                    continue
                if f <= a[j]:
                    continue
                foe = (own[j] == e)
                scouts = popcount(rmask[j] & cand_mask) if king < 0 else sum(1 for x in self.ring[j] if seen[x] < 0)
                onward = sum(1 for x in nb[j] if not blocked[x] and own[x] != m)
                sc = 46.0 + min(4, onward) * 1.6 + scouts * (3.0 if king < 0 else 0.5)
                if foe:
                    sc += 21.0 + min(18.0, a[j] * 1.4)
                if in_counter and self.ever_enemy[j]:
                    sc += 11.0
                if k[j] == CITY:
                    sc += 85.0 if foe else (62.0 + city_mod.get(j, 0.0))
                if not foe and k[j] == EMPTY and dh[j] <= 2 and 52 <= s <= 220 and f <= 7:
                    blind_nb = sum(1 for x in self.ring[j] if not vis[x])
                    if blind_nb >= 2:
                        sc += 23.0 + blind_nb * 2.5
                if de[j] < de[i] and f >= 5:
                    sc += 7.0
                if not enemy_sight and dh[j] < INF:
                    sc += min(9.0, dh[j] * 0.55)
                if opposition[j] > f - a[j] + 1:
                    sc -= min(17.0, f * 0.8)
                if f > 5 and onward == 0:
                    sc -= 8.0
                if is_pulse_sprint and not enemy_close_heavy:
                    sc += 27.0 if foe else 20.0
                if remain <= 25:
                    sc += 48.0 if foe else 36.0
                bid(sc, i, j)

        if best < 156.0 and time.perf_counter() < self.move_deadline:
            ranks = []
            for i in friends:
                f = avail[i]
                if f < 2 or df[i] > 7:
                    continue
                v = min(16, f) * 1.15 - min(7, df[i]) * 2.8
                if de[i] < 8:
                    v += 2.5
                if last and last[1] == i:
                    v += 3.5
                ranks.append((v, i))
            ranks.sort(reverse=True)
            wave_e = []
            for _, i in ranks[:7]:
                for j in nb[i]:
                    if blocked[j] or (own[j] != m and avail[i] <= a[j]):
                        continue
                    wave_e.append((i, j, j, avail[i], 1 << i, 0.0))
            scale = (1.0, 0.82, 0.67, 0.55)
            max_sc = {}
            for lv in range(4):
                if time.perf_counter() > self.move_deadline:
                    break
                nxt_w = []
                for start, first, j, pwr, used, val in wave_e:
                    ally = (own[j] == m)
                    rest = pwr + (a[j] if ally else -a[j])
                    if rest <= 0:
                        continue
                    if ally:
                        gn = 1.0 + min(6.0, a[j] * 0.30)
                        if j == g and reserve > 2:
                            gn -= 13.0
                    else:
                        sc_cnt = popcount(rmask[j] & cand_mask) if (lv < 2 and king < 0) else 0
                        gn = 13.5 + (7.5 if own[j] == e else 0.0) + min(4, sc_cnt) * 0.75
                        if k[j] == CITY:
                            gn += -8.0 if j in stealth_cities else 15.0
                        if k[j] == GENERAL:
                            gn += 112.0
                        if lv < 2 and opposition[j] > rest:
                            gn -= min(10.0, rest * 0.6)
                    if lv == 0:
                        if last == (j, start):
                            gn -= 6.0
                        if start == g and s >= 35:
                            gn -= 2.5
                    val += gn * scale[lv]
                    key = (start, first)
                    if val > max_sc.get(key, -1000.0):
                        max_sc[key] = val
                    if lv < 3 and rest >= 2:
                        nmask = used | (1 << j)
                        for x in nb[j]:
                            if (nmask >> x) & 1 or blocked[x]:
                                continue
                            if own[x] != m and (rest - 1) <= a[x]:
                                continue
                            nxt_w.append((start, first, x, rest - 1, nmask, val))
                if len(nxt_w) > 22:
                    nxt_w.sort(key=lambda z: z[5] + min(12, z[3]) * 0.2 + (3.0 if own[z[2]] != m else 0.0), reverse=True)
                    wave_e = nxt_w[:22]
                else:
                    wave_e = nxt_w
                if not wave_e:
                    break
            for (i, j), v in max_sc.items():
                sc = 36.0 + v * 0.60
                if is_pulse_sprint and own[j] != m and not enemy_close_heavy:
                    sc += 19.0
                if df[j] < df[i]:
                    sc += 1.5
                if de[j] < de[i] and avail[i] >= 7:
                    sc += 3.5
                if own[j] == m and last == (j, i):
                    sc -= 11.0
                bid(sc, i, j)

        # ------------------------------------------------------------------
        # 14. Final Two-Way Anti-Checkmate Shield & Cache Commit
        # ------------------------------------------------------------------
        checked = self._secure_action(s, k, own, a, action)
        if checked != action:
            action = checked
            chosen = -1
            is_chip_bid = False
            cur_plan = ()
            next_march = ()
            self.plan_seq = ()

        if action is None:
            self.focus = -1
            return None

        i, j, half = action
        if own[i] != m or a[i] < 2 or j not in nb[i] or ter[j] in (MOUNTAIN, FOG_OBSTACLE):
            return None

        if is_chip_bid and j == self.chip_city and ter[j] == CITY and who[j] == NEUTRAL:
            self.last_chip_step = s

        if cur_plan and cur_plan[0] == (i, j) and chosen == cur_p_goal:
            if cur_plan != self.plan_seq:
                self.plan_birth = s
                self.plan_val = best
            self.plan_seq = cur_plan[1:]
            self.plan_goal = cur_p_goal
            self.plan_cand = cur_p_cand
            self.plan_mode = cur_p_mode
        elif self.plan_seq and s - self.plan_birth > 12:
            self.plan_seq = ()

        if next_march and next_march[:2] == (i, j) and next_m_goal == chosen:
            same = (self.march_seq == next_march)
            self.march_seq = next_march[1:]
            self.march_goal = next_m_goal
            if not same:
                self.march_birth = s
                self.march_val = best
        else:
            self.march_seq = ()

        self.focus = chosen
        if chosen == -2 and self.raid_seq[:2] == (i, j):
            self.raid_seq = self.raid_seq[1:]
        else:
            self.raid_seq = ()

        self.prev_target = j
        self.prev_capture = (own[j] != m)
        self.prev = (i, j)
        return self._out(i, j, half)
