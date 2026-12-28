#!/usr/bin/env python3
"""
hakimi_bot_v4.py — Carbon-High "Phantom Reaper" Generals.io Bot by Hakimi.

Pure Python standard library, zero external file/network I/O, zero peeking at bots/*.
Engineered from empirical telemetry on v3 & tournament physics:
1. Hub-and-Lance Turn-25 Opening (s < 50): 12-tile deep spearhead toward enemy space +
   compact hub branches around home for 23-25 tiles at step 50 and instant 6-step blitz gather.
2. Exact Candidate-General Posterior Field: eliminates visited tiles, FOG_OBSTACLE (-2),
   and tiles closer than int((H+W)*0.45); combines non-mine enemy-rear BFS (de_back) with
   earliest enemy contact coordinates to pinpoint hidden general pockets.
3. Cached Tree-Formation Engine (king / hunt / city): exact backward deficit propagation +
   greedy efficiency leaf-to-root gather + cached multi-step execution (never stalls outside cities,
   never treats chokepoint cities as permanent mountains when marching to kill).
4. Priority-Aware 2-Step Double-Move Decapitation (s % 2 != me) + Exact 2-Step Anti-Checkmate
   Shield (_secure_action) + Agile Early-Warning Reserve (prevents backdoors WITHOUT locking
   40% of army permanently at home).
5. Score-Delta Telemetry + Pre-Pulse Land Sprint (last 10 steps before every 50-step bonus) +
   10-step Candidate-Weighted Bitmask Raid & 5-step Frontier Beam Search.
"""

from collections import deque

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
        self.last_scores = None
        self.enemy_inc = deque(maxlen=20)
        self.punish_until = -1000
        self.last_threat_step = -1000
        self.peak_threat = 0.0
        self.home_spotted = False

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

    # ------------------------------------------------------------------
    # Board Precomputation
    # ------------------------------------------------------------------
    def _init_geometry(self, h, w, gr, gc):
        self.h = h
        self.w = w
        self.n = h * w
        self.home = gr * w + gc
        self.min_gen_dist = int((h + w) * 0.45)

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

    def _passive_growth(self, s_from, s_to):
        if s_to <= s_from:
            return 0
        return ((s_to // 2) - (s_from // 2)) + ((s_to // 50) - (s_from // 50))

    # ------------------------------------------------------------------
    # 0. Hub-and-Lance Turn-25 Opening (s < 50)
    # ------------------------------------------------------------------
    def _opening_step(self, s, own, a, k, blocked, owned):
        h, w, g, m = self.h, self.w, self.home, self.me
        wait_until = 24 if min(h, w) > 9 else 12
        if s < wait_until and len(owned) == 1:
            return None

        gr, gc = divmod(g, w)
        aim_r = (h - 1) * 0.5 + ((h - 1) * 0.5 - gr) * 0.68
        aim_c = (w - 1) * 0.5 + ((w - 1) * 0.5 - gc) * 0.68

        tip = self.snake_tip
        if tip >= 0 and own[tip] == m and a[tip] >= 2:
            best_j = -1
            best_sc = -1e18
            for j in self.nb[tip]:
                if own[j] == NEUTRAL and k[j] == EMPTY:
                    jr, jc = divmod(j, w)
                    open_nb = sum(1 for x in self.nb[j] if own[x] == NEUTRAL and k[x] == EMPTY)
                    unseen_nb = sum(1 for x in self.ring[j] if self.seen[x] < 0)
                    d_aim = abs(jr - aim_r) + abs(jc - aim_c)
                    d_home = abs(jr - gr) + abs(jc - gc)
                    if self.wave_idx <= 1:
                        sc = -d_aim * 2.25 + d_home * 0.52 + unseen_nb * 1.4
                    else:
                        # Compact hub around home so step-50 blitz gather takes <= 6 steps!
                        sc = -d_aim * 0.82 - d_home * 0.42 + unseen_nb * 1.2
                    if a[tip] >= 3 and open_nb == 0:
                        sc -= 26.0
                    elif open_nb >= 2:
                        sc += 2.2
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
                    if dn[tip] <= 3:
                        best_j = -1
                        best_d = dn[tip]
                        for j in self.nb[tip]:
                            if not blocked[j] and dn[j] < best_d and (own[j] == m or a[tip] > a[j] + 1):
                                best_d = dn[j]
                                best_j = j
                        if best_j >= 0:
                            self.snake_tip = best_j
                            return (tip, best_j, False)

        if a[g] >= 2:
            best_j = -1
            best_sc = -1e18
            for j in self.nb[g]:
                if own[j] == NEUTRAL and k[j] == EMPTY:
                    jr, jc = divmod(j, w)
                    open_nb = sum(1 for x in self.nb[j] if own[x] == NEUTRAL and k[x] == EMPTY)
                    d_aim = abs(jr - aim_r) + abs(jc - aim_c)
                    sc = -d_aim * (2.5 if self.wave_idx == 0 else 1.2) + open_nb * 3.1
                    if sc > best_sc:
                        best_sc = sc
                        best_j = j
            if best_j >= 0:
                self.wave_idx += 1
                self.snake_tip = best_j
                return (g, best_j, False)

            if a[g] >= 3 or (50 - s) <= 4:
                neutrals = [i for i in range(self.n) if own[i] == NEUTRAL and k[i] == EMPTY]
                if neutrals:
                    dn, _ = self._bfs(neutrals, blocked, limit=12)
                    best_j = -1
                    best_d = INF
                    for j in self.nb[g]:
                        if not blocked[j] and dn[j] < best_d:
                            best_d = dn[j]
                            best_j = j
                    if best_j >= 0 and best_d < INF:
                        self.wave_idx += 1
                        self.snake_tip = best_j
                        return (g, best_j, False)

        for i in owned:
            if i != g and a[i] >= 2:
                for j in self.nb[i]:
                    if own[j] == NEUTRAL and k[j] == EMPTY:
                        self.snake_tip = j
                        return (i, j, False)
        return None

    # ------------------------------------------------------------------
    # Multi-Branch Tree Formation Planner (king / hunt / city)
    # ------------------------------------------------------------------
    def _plan_formation(
        self, target, mode, fort, bonus, s, own, a, who, cnt,
        avail, halves, nav_blocked, dh, reserve, total_army
    ):
        nb, n, g, m, e = self.nb, self.n, self.home, self.me, self.enemy
        # IMPORTANT FIX: When marching to kill king (or late game with big army), do NOT treat
        # visible neutral cities as impassable mountains—let deficit math account for their garrison!
        if mode == "king" and total_army >= 65:
            blk = bytearray(self.n)
            for idx in range(n):
                if self.kind[idx] in (MOUNTAIN, FOG_OBSTACLE):
                    blk[idx] = 1
        else:
            blk = nav_blocked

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
                key -= 3.2
            roots.append((key, i))

        roots.sort()
        best_val = -INF
        best_seq = ()

        max_roots = 3 if mode == "hunt" else 4
        for _, root in roots[:max_roots]:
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
                    wanted = max(base_need + 13, min(44, int(total_army * 0.60)))
                    budget = 15
                else:
                    wanted = max(base_need + 13, min(60, int(total_army * 0.42)))
                    budget = 12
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
                if total < max(base_need + 4, 16 if s <= 115 else 20):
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
                rating = 210.0 - dur * 2.35 + min(14.0, (total - base_need) * 0.20)
            elif mode == "hunt":
                rating = 158.0 + bonus - gathers * 1.12 - dist[root] * 1.38 + min(17.0, total * 0.34)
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
    # Exact Two-Way Anti-Decapitation Insurance
    # ------------------------------------------------------------------
    def _secure_action(self, s, k, o, a, act):
        m, e, g, nb = self.me, self.enemy, self.home, self.nb
        adj = nb[g]

        # When moving SECOND (s % 2 != m): never walk out of home leaving it lethal to an adjacent enemy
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

        # When moving FIRST (s % 2 == m): enemy moves next AND moves first on s+1 (double-move window!)
        ring2 = set(adj)
        for x in adj:
            ring2.update(nb[x])
        ring2.discard(g)
        if not any(o[x] == e and a[x] >= 2 for x in ring2):
            return act

        t_gen = int((s + 1) % 2 == 0)
        t_land = int((s + 1) % 50 == 0)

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

    # ------------------------------------------------------------------
    # Main Decision Engine
    # ------------------------------------------------------------------
    def move(self, obs):
        try:
            return self._move(obs)
        except Exception:
            return None

    def _move(self, obs):
        w, h = obs["width"], obs["height"]
        if self.n == 0 or w != self.w or h != self.h:
            self._init_geometry(h, w, *obs["my_general"])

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

        eg = obs["enemy_general"]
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
            if own[i] == m:
                owned.append(i)
                is_mine[i] = 1
                if a[i] >= 2:
                    friends.append(i)
            elif own[i] == e or (who[i] == e and s - seen[i] <= 7 and cnt[i] > 3):
                enemies.append(i)

        # Global score telemetry: detect enemy city-crash windows & economy differential
        pub = obs["scores"]
        la, aa = pub[m]["land"], pub[m]["army"]
        le, ae = pub[e]["land"], pub[e]["army"]
        my_prod = 1 + sum(1 for c_i in cities if who[c_i] == m)
        if self.last_scores is not None:
            old_aa, old_ae = self.last_scores
            ep = ae - old_ae - (le if s % 50 == 0 else 0)
            if s % 2 == 0:
                self.enemy_inc.append(max(0, ep))
            egrow = max(self.enemy_inc, default=1) if s % 2 == 0 else 0
            my_loss = old_aa - aa + (la if s % 50 == 0 else 0) + (my_prod if s % 2 == 0 else 0)
            if egrow - ep >= 18 and my_loss < (egrow - ep) * 0.55:
                self.punish_until = s + 28
        self.last_scores = (aa, ae)

        eco_gap = (le - la) / 25.0 + max(1, max(self.enemy_inc, default=1)) - my_prod
        army_lead = aa - ae
        enemy_mobile = max(0, ae - le)
        in_lead = (army_lead >= 12) or (la >= le + 6 and army_lead >= -3)

        if any(own[x] == e for x in self.ring[g]):
            self.home_spotted = True

        # ------------------------------------------------------------------
        # 0. Opening Phase (s < 50)
        # ------------------------------------------------------------------
        if not self.open_done:
            if s >= 50 or king >= 0 or enemies or any(cnt[c_i] <= 8 and who[c_i] == NEUTRAL for c_i in cities):
                self.open_done = True
            else:
                op = self._opening_step(s, own, a, k, blocked, owned)
                if op is None:
                    return None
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
        # 2. Threat Projection & Agile Reserve (NO over-locking paralysis!)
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
                    force = int(force * 0.76)
            factor = 1.0 if d <= 5 else max(0.28, 1.0 - (d - 5) * 0.080)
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

        # Agile insurance when home_spotted: enough to survive fog ambush, capped at 24% of total army so offense stays lethal!
        if self.home_spotted and s >= 55:
            warn_d = min((dh[x] for x in enemies), default=14)
            look = min(11, warn_d, hidden_edge)
            pot = min(58.0, 8.0 + enemy_mobile * (0.24 if look <= 5 else 0.16))
            rev_r = int(max(6.0, (pot - nearby_sup * 0.65) * max(0.32, 1.0 - look * 0.062)))
            rev_r = min(rev_r, max(8, int(aa * 0.24)))
            reserve = max(reserve, rev_r)
        elif not threats and s >= 74:
            if king < 0 and in_lead and hidden_edge <= 4:
                # Tiny blind-side insurance when winning & blind near home
                reserve = max(reserve, min(14, max(5, int(enemy_mobile * 0.12 - nearby_sup * 0.4))))
            elif 76 <= s <= 155 and king < 0:
                reserve = max(reserve, 5)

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
        # 3. Unified Bidding System
        # ------------------------------------------------------------------
        best = -100000.0
        action = None
        chosen = -1
        next_march = ()
        next_m_goal = -1
        penalties = {}

        def offer(sc, i, j, half=False, goal=-1):
            nonlocal best, action, chosen
            if sc < 202.0:
                sc -= penalties.get((i, j), 0.0)
            if sc > best:
                best = sc
                action = (i, j, half)
                chosen = goal

        def bid(sc, i, j, goal=-1):
            if avail[i] > 0:
                offer(sc, i, j, bool(halves[i]), goal)

        # Balanced City Valuation: skip expensive neutral cities ONLY during s=50..108 blitz (unless eco behind);
        # convert advantage smoothly into cities once s >= 110 so we NEVER lose 0-city macro games!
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
            if cost <= 10:
                mod += 16.0
            if 50 <= s <= 108 and cost >= 35 and eco_gap < 1.2:
                mod -= 19.0
            if eco_gap >= 1.0 and near_foe <= 1:
                mod += min(14.0, eco_gap * 2.5)
            if s >= 125 and near_foe == 0 and army_lead >= 18 and cost <= 48:
                mod += 6.5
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
        # 4. Priority-Aware 2-Step Double-Move Decapitation & Pincer Kill
        # ------------------------------------------------------------------
        if king >= 0 and vis[king]:
            if s % 2 != m:
                gain_k = int((s + 1) % 2 == 0) + int((s + 1) % 50 == 0)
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
                        inc = int((s + 1) % 2 == 0 and k[j] in (CITY, GENERAL)) + int((s + 1) % 50 == 0)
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
        # 5. Home Defense, Counter-Snap & Enemy Road Interception
        # ------------------------------------------------------------------
        last = self.prev
        if threats:
            for force, d, t in threats:
                if force < a[g] - 2 or d > 8:
                    continue
                for i in nb[t]:
                    if own[i] == m and (a[i] - 1) > cnt[t] and vis[t]:
                        if not (i == g and any(u != t and dd <= 3 and ff >= 3 for ff, dd, u in threats)):
                            offer(230.0 - 5.0 * d + min(22.0, force), i, t, False, g)
                for i in friends:
                    if i == g or dh[i] > min(8, d + 1):
                        continue
                    for j in nb[i]:
                        if dh[j] >= dh[i] or own[j] != m:
                            continue
                        val = a[i] - dh[i]
                        if val <= 0:
                            continue
                        urg = (176.0 if d <= 3 else 114.0) - 5.0 * d
                        if force < a[g]:
                            urg -= 27.0
                        sc = urg + min(36.0, val * 1.5) - 6.0 * dh[i]
                        if j == g and d <= 2:
                            sc += 70.0
                        bid(sc, i, j, g)

        if threats or (s - self.last_threat_step < 28 and a[g] < self.peak_threat * 0.82):
            horizon = 10
            severity = 0.0
            for force, d, t in threats:
                if d > 14:
                    continue
                gap = force - a[g]
                if gap >= -max(4.0, force * 0.27):
                    severity = max(severity, (124.0 if d <= 5 else 101.0) + min(32.0, max(0.0, gap)) - max(0, d - 5) * 2.0)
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
                                val = (139.0 if d <= 6 or gap >= 2 else 100.0) + min(30.0, cnt[t]) - (0.0 if s % 2 == m else 14.0)
                            elif s % 2 == m and d <= 5 and gap >= -2 and f >= min(7, cnt[t] * 0.45):
                                val = 136.0 + min(16.0, f)
                            else:
                                continue
                        else:
                            if f < min(5, cnt[t] * 0.45):
                                continue
                            val = 86.0 + min(24.0, f * 0.9) + (12.0 if own[j] == e else 0.0) - off * 4.0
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
                            sc = (143.0 if force >= a[g] - 1 else 110.0) + min(22.0, deliver * 0.48) - rx * 3.0 - eta * 0.6
                            if own[line] == e:
                                sc += 7.0
                            if last == (via, x):
                                sc -= 21.0
                            bid(sc, x, via, g)

            if s - self.last_threat_step < 28 and a[g] < self.peak_threat * 0.82:
                severity = max(severity, 87.0 + min(18.0, self.peak_threat * 0.82 - a[g]))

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

        # Protect owned cities under immediate threat
        for c_i in cities:
            if own[c_i] == m and opposition[c_i] > 0 and opposition[c_i] >= a[c_i] - 2:
                atk = opposition[c_i]
                for i in nb[c_i]:
                    if own[i] == m and avail[i] >= 2 and (a[c_i] + avail[i]) >= atk:
                        sc = 132.0 + min(15.0, atk * 0.25) - min(10.0, max(0, a[c_i] + avail[i] - atk) * 0.1)
                        if i == g and threats:
                            sc -= 30.0
                        bid(sc, i, c_i, c_i)

        # ------------------------------------------------------------------
        # 6. Candidate-General Posterior Field (Eliminates meK=0 losses!)
        # ------------------------------------------------------------------
        frontier = [i for i in range(n) if not blocked[i] and own[i] != m and any(own[j] == m for j in nb[i])]
        df, _ = self._bfs(frontier, blocked)
        enemy_sight = any(who[i] == e for i in enemies) or king >= 0
        enemy_marks = [i for i in range(n) if who[i] == e and not blocked[i] and (s - seen[i] < 85 or i == king)]
        ever_e = [i for i in range(n) if self.ever_enemy[i] and not blocked[i]]
        de_src = [king] if king >= 0 else (enemy_marks if enemy_marks else ever_e)
        de, _ = self._bfs(de_src, blocked) if de_src else ([INF] * n, [])

        bits, rmask = self.bits, self.rmask
        cand_mask = 0
        hot_mask = 0
        guesses = set()
        hunt_targets = []
        num_cands = 0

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

            if legal_cands:
                back_seeds = [i for i in range(n) if self.ever_enemy[i] and not blocked[i] and not is_mine[i]]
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
        # 7. Continue Cached Formation / March Plans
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
            if ok and md == "hunt" and (king >= 0 or (cc_i >= 0 and seen[cc_i] >= 0)):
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
        # 8. Plan New Tree Formations (Decapitate / Turn-25 & Lead Hunt / Cities)
        # ------------------------------------------------------------------
        under_pressure = any(d <= 4 and f >= max(4, a[g] - 3) for f, d, _ in threats)
        do_plan = (
            not cur_plan
            and not under_pressure
            and best < 196.0
            and (
                (50 <= s <= 135 and (s % 2 == 0 or s == 50))
                or (king >= 0 and s % 2 == 0)
                or (king < 0 and (in_lead or num_cands <= 45) and s % 2 == 0)
                or (s % 4 == 0)
                or (self.punish_until >= s and s % 2 == 0)
            )
        )
        if do_plan:
            jobs = []
            if king >= 0:
                k_fort = cnt[king] + (self._passive_growth(max(0, seen[king]), s) if not vis[king] else 0)
                jobs.append((king, -1, "king", k_fort, 0.0))

            if king < 0 and hunt_targets and (50 <= s <= 135 or self.punish_until >= s or in_lead or num_cands <= 50):
                hb = 0.0
                if 50 <= s <= 96:
                    hb += 10.5
                if self.punish_until >= s:
                    hb += 12.0
                if army_lead >= 10:
                    hb += min(11.0, army_lead * 0.35)
                if num_cands <= 40:
                    hb += min(18.0, 360.0 / max(10, num_cands))
                if enemy_marks:
                    hb += 5.5
                for idx_h, (qt, ct) in enumerate(hunt_targets):
                    jobs.append((qt, ct, "hunt", max(1, cnt[qt]), hb - idx_h * 4.5))

            c_jobs = []
            for c_i in cities:
                if who[c_i] == m:
                    continue
                mod = city_mod.get(c_i, 0.0) if who[c_i] == NEUTRAL else 19.0
                if mod <= -14.0:
                    continue
                near = min((dh[j] for j in nb[c_i]), default=INF)
                if near < INF:
                    c_jobs.append((mod - cnt[c_i] * 0.25 - min(40, near) * 0.65, c_i, mod))
            for _, c_i, mod in sorted(c_jobs, reverse=True)[:2]:
                jobs.append((c_i, -1, "city", cnt[c_i], mod))

            for t, c_tile, md, fort, bonus in jobs:
                val, seq = self._plan_formation(
                    t, md, fort, bonus, s, own, a, who, cnt,
                    avail, halves, blocked, dh, reserve, aa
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
        # 9. Reverse Single-Stack Pickup Path Search (King / Cities / Guesses)
        # ------------------------------------------------------------------
        targets_9 = []
        if king >= 0:
            targets_9.append((king, True))
        for c_i in sorted((c_i for c_i in cities if who[c_i] != m), key=lambda x: abs(x // w - gr) + abs(x % w - gc))[:3]:
            targets_9.append((c_i, False))
        for q in guesses:
            targets_9.append((q, False))

        max_a = max(a[i] for i in friends)
        for t, is_k in targets_9:
            is_g = (t in guesses)
            fort = (max(1, cnt[t]) if is_g else cnt[t]) + (self._passive_growth(max(0, seen[t]), s) if (is_k and not vis[t]) else 0)
            fd = min((abs(t // w - i // w) + abs(t % w - i % w) for i in owned), default=99)
            if not is_k and not is_g and (fd > 7 or (max_a < fort * 0.45 and s < 108) or remain < 30):
                continue
            if (is_k or is_g) and fd > 20:
                continue

            # Allow smashing through chokepoint cities if marching on king with massive army
            blk_9 = hard_blocked if (is_k and aa >= 70) else blocked
            cap = 20 if is_k else (18 if is_g else 12)
            states = [(t, fort + 1, 1 << t, (t,))]
            loc_best = -1000.0
            for dep in range(1, cap + 1):
                nodes = {}
                for j, need, mask, trail in states:
                    for i in nb[j]:
                        if (mask >> i) & 1 or blk_9[i]:
                            continue
                        if own[i] == m:
                            exc = avail[i] - need
                            if exc >= 0:
                                if is_k:
                                    rt = 204.0 - 2.9 * dep + min(18.0, exc * 0.25)
                                    if dep > 1 and exc < dep * 0.6:
                                        rt -= 22.0
                                    if dep == 2 and s % 2 != m:
                                        rt += 17.0
                                elif is_g:
                                    bg = 154.0 if num_cands <= 16 else (126.0 if num_cands <= 42 else 108.0)
                                    if in_lead:
                                        bg += 10.0
                                    if self.punish_until >= s:
                                        bg += 10.0
                                    rt = bg - dep * 2.2 + min(17.0, exc * 0.58)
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
                if len(nodes) > 20:
                    keys = sorted(
                        nodes,
                        key=lambda x: nodes[x][0] + (0 if own[x] == m else 3) + 0.25 * (abs(x // w - gr) + abs(x % w - gc))
                    )[:20]
                else:
                    keys = nodes
                states = [(x, nodes[x][0], nodes[x][1], nodes[x][2]) for x in keys]

        # ------------------------------------------------------------------
        # 10. 10-Step Candidate-Focused Bitmask Raid Search
        # ------------------------------------------------------------------
        used_raid_cache = False
        if len(self.raid_seq) >= 2 and 0 < s - self.raid_step <= 3:
            ui, vi = self.raid_seq[:2]
            if own[ui] == m and avail[ui] > 0 and vi in nb[ui] and ter[vi] not in (MOUNTAIN, FOG_OBSTACLE):
                if own[vi] == m or avail[ui] > a[vi]:
                    if not (ui == g and threats):
                        bid(self.raid_val - 1.0, ui, vi, -2)
                        used_raid_cache = True

        if not used_raid_cache and best < 188.0:
            # Score ONLY legal candidate general cells (plus light general fog bonus early for land discovery)
            unknown_all = 0
            for i in range(n):
                if seen[i] < 0 and k[i] == FOG:
                    unknown_all |= bits[i]
            ring_all = [mk & unknown_all for mk in rmask]
            ring_cnd = [mk & cand_mask for mk in rmask] if king < 0 else [0] * n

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
            sources = [i for _, i in src_sc[:8]]
            if king >= 0:
                for i in sorted(friends, key=lambda x: de[x])[:2]:
                    if avail[i] > 1 and i not in sources:
                        sources.append(i)

            sea = bool(de_src)
            fog_w = (1.55 if sea else 0.90) if king < 0 else 0.06
            if king < 0 and (in_lead or s > 150):
                fog_w += 0.45
            if king < 0 and num_cands <= 36:
                fog_w += 0.55

            gammas = (1.0, 0.96, 0.92, 0.88, 0.84, 0.80, 0.76, 0.72, 0.68, 0.64)
            win_sc = -9999.0
            sel_path = ()
            wave = [(0.0, 0.0, i, avail[i] + 1, bits[i], 0, (i,)) for i in sources]

            for dep in range(10):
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
                            gain = 5.3 if is_foe else 2.55
                            if is_foe:
                                gain += min(7.0, guard * 0.30)
                            if k[j] == CITY:
                                gain += (29.0 if is_foe else 17.5) - min(13.5, guard * 0.18)
                            if j == king:
                                gain += 135.0
                        light_all = ring_all[j] & ~saw
                        if light_all:
                            c_new = ring_cnd[j] & ~saw
                            h_new = c_new & hot_mask
                            gain += fog_w * (
                                popcount(light_all) * 0.35
                                + popcount(c_new) * 1.15
                                + popcount(h_new) * 1.95
                            )
                        if king >= 0:
                            if de[j] < de[i]:
                                gain += 3.1 if de[j] >= 3 else 4.6
                            elif de[j] > de[i]:
                                gain -= 1.5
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
                        pr = front.get(j)
                        if pr is None or rk > pr[0]:
                            front[j] = (rk, nv, j, left, mask | bj, saw | light_all, np)
                if not front:
                    break
                wave = sorted(front.values(), reverse=True)[:24]

            if sel_path:
                ui, vi = sel_path[:2]
                if not (king >= 0 and sel_path[-1] == king):
                    cap_sc = 148.0 if (king < 0 and (in_lead or num_cands <= 38)) else (137.0 if sea else 98.0)
                    if self.punish_until >= s:
                        cap_sc += 11.0
                    win_sc = min(cap_sc, win_sc)
                if win_sc > best:
                    self.raid_seq = sel_path
                    self.raid_step = s
                    self.raid_val = win_sc
                bid(win_sc, ui, vi, -2)

        # ------------------------------------------------------------------
        # 11. Pre-Pulse Land Sprint + Early-Warning Blind-Spot Clear + 5-Step Beam
        # ------------------------------------------------------------------
        until_pulse = 50 - (s % 50)
        is_pulse_sprint = (until_pulse <= 11) or (remain <= 90)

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
                    sc += 20.5 + min(18.0, a[j] * 1.4)
                if k[j] == CITY:
                    sc += 85.0 if foe else (62.0 + city_mod.get(j, 0.0))
                # Peel home blind spots with small tiles so backdoors are spotted 4+ steps early!
                if not foe and k[j] == EMPTY and dh[j] <= 2 and 52 <= s <= 220 and f <= 7:
                    blind_nb = sum(1 for x in self.ring[j] if not vis[x])
                    if blind_nb >= 2:
                        sc += 22.0 + blind_nb * 2.5
                if de[j] < de[i] and f >= 5:
                    sc += 7.0
                if not enemy_sight and dh[j] < INF:
                    sc += min(9.0, dh[j] * 0.55)
                if opposition[j] > f - a[j] + 1:
                    sc -= min(17.0, f * 0.8)
                if f > 5 and onward == 0:
                    sc -= 8.0
                if is_pulse_sprint:
                    sc += 27.0 if foe else 19.5
                if remain <= 25:
                    sc += 48.0 if foe else 36.0
                bid(sc, i, j)

        if best < 156.0:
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
            for _, i in ranks[:9]:
                for j in nb[i]:
                    if blocked[j] or (own[j] != m and avail[i] <= a[j]):
                        continue
                    wave_e.append((i, j, j, avail[i], 1 << i, 0.0))
            scale = (1.0, 0.82, 0.67, 0.55, 0.45)
            max_sc = {}
            for lv in range(5):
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
                            gn += 15.0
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
                    if lv < 4 and rest >= 2:
                        nmask = used | (1 << j)
                        for x in nb[j]:
                            if (nmask >> x) & 1 or blocked[x]:
                                continue
                            if own[x] != m and (rest - 1) <= a[x]:
                                continue
                            nxt_w.append((start, first, x, rest - 1, nmask, val))
                if len(nxt_w) > 30:
                    nxt_w.sort(key=lambda z: z[5] + min(12, z[3]) * 0.2 + (3.0 if own[z[2]] != m else 0.0), reverse=True)
                    wave_e = nxt_w[:30]
                else:
                    wave_e = nxt_w
                if not wave_e:
                    break
            for (i, j), v in max_sc.items():
                sc = 36.0 + v * 0.60
                if is_pulse_sprint and own[j] != m:
                    sc += 19.0
                if df[j] < df[i]:
                    sc += 1.5
                if de[j] < de[i] and avail[i] >= 7:
                    sc += 3.5
                if own[j] == m and last == (j, i):
                    sc -= 11.0
                bid(sc, i, j)

        # ------------------------------------------------------------------
        # 12. Final Two-Way Anti-Checkmate Shield & Cache Commit
        # ------------------------------------------------------------------
        checked = self._secure_action(s, k, own, a, action)
        if checked != action:
            action = checked
            chosen = -1
            cur_plan = ()
            next_march = ()
            self.plan_seq = ()

        if action is None:
            self.focus = -1
            return None

        i, j, half = action
        if own[i] != m or a[i] < 2 or j not in nb[i] or ter[j] in (MOUNTAIN, FOG_OBSTACLE):
            return None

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

        self.prev = (i, j)
        return self._out(i, j, half)
