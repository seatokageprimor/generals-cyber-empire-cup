"""SC2 12D 速狗極致快攻版 (zergling_12d_bot.py)
核心時間差：
1. s=8..11 偷鋪 4 格菌毯高速公路（s=12 領地=5 騙過對面反快攻警戒，並預繳過路費）
2. s=26..38 第二波沿菌毯免稅深插 13 格切入敵半場；s=39..49 副線吃滿 23~24 地保經濟
3. s=50 全圖+1 瞬間順菌毯一路「捲狗」，s=62~70 砸出 25~35 兵速狗大隊硬穿老家
4. 全程無視高兵中立城，鎖死 scores 撞城真空期 + s%2 先後手兩連擊斬首 + 極簡防爆保險
"""
from collections import deque

INF = 1000000

try:
    nbits = int.bit_count
except AttributeError:
    def nbits(x):
        return bin(x).count('1')


def _flatten(rows):
    return [v for row in rows for v in row]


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
        self.min_spawn_dist = 0

        self.nb = ()
        self.di = ()
        self.ring = ()
        self.bits = ()
        self.rmask = ()

        self.kind = []
        self.seen = []
        self.who = []
        self.cnt = []
        self.ever_enemy = bytearray()
        self.first_enemy_step = []
        self.arrived = []

        self.opening_done = False
        self.highway = []
        self.wave1_started = False
        self.wave2_pos = -1
        self.wave2_done = False
        self.flank_head = -1
        self.flank_waves = 0
        self.aim = (-1, -1)

        self.prev = None
        self.last_public = None
        self.enemy_income = deque(maxlen=16)
        self.all_in_until = -1000
        self.home_revealed = False
        self.last_approach = -1000
        self.near_peak = 0.0
        self.scout_goal = -1

        self.plan = ()
        self.plan_goal = -1
        self.plan_cand = -1
        self.plan_mode = ''
        self.plan_val = 0.0
        self.plan_started = -1000

        self.raid = ()
        self.raid_at = -1000
        self.raid_val = 0.0

    def _setup(self, h, w, gr, gc):
        self.h = h
        self.w = w
        self.n = h * w
        self.home = gr * w + gc
        self.min_spawn_dist = int((h + w) * 0.45)

        aim_r = int(round((h - 1) * 0.5 + ((h - 1) * 0.5 - gr) * 0.58))
        aim_c = int(round((w - 1) * 0.5 + ((w - 1) * 0.5 - gc) * 0.58))
        self.aim = (max(0, min(h - 1, aim_r)), max(0, min(w - 1, aim_c)))
        self.highway = [self.home]

        nb, di, ring = [], [], []
        for i in range(self.n):
            r, c = divmod(i, w)
            ns, ds = [], {}
            if r > 0:
                ns.append(i - w)
                ds[i - w] = 'U'
            if c + 1 < w:
                ns.append(i + 1)
                ds[i + 1] = 'R'
            if r + 1 < h:
                ns.append(i + w)
                ds[i + w] = 'D'
            if c > 0:
                ns.append(i - 1)
                ds[i - 1] = 'L'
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
        self.rmask = tuple(sum(self.bits[x] for x in row) for row in ring)

        self.kind = [-1] * self.n
        self.seen = [-1] * self.n
        self.who = [-1] * self.n
        self.cnt = [0] * self.n
        self.ever_enemy = bytearray(self.n)
        self.first_enemy_step = [INF] * self.n
        self.arrived = [-1000] * self.n

    def _field(self, starts, blocked, limit=10000):
        d = [INF] * self.n
        q = list(starts)
        for i in q:
            d[i] = 0
        nb = self.nb
        for i in q:
            v = d[i] + 1
            if v > limit:
                break
            for j in nb[i]:
                if d[j] == INF and not blocked[j]:
                    d[j] = v
                    q.append(j)
        return d, q

    def _field_avoid(self, starts, blocked, avoid, limit=10000):
        d = [INF] * self.n
        q = list(starts)
        for i in q:
            d[i] = 0
        nb = self.nb
        for i in q:
            v = d[i] + 1
            if v > limit:
                break
            for j in nb[i]:
                if d[j] == INF and not blocked[j] and not avoid[j]:
                    d[j] = v
                    q.append(j)
        return d, q

    def _result(self, i, j, half=False):
        r, c = divmod(i, self.w)
        d = self.di[i][j]
        return (r, c, d, True) if half else (r, c, d)

    def _pick_forward_neutral(self, cur, own, a, k, aim_r, aim_c, gr, gc, prefer_flank=False):
        w = self.w
        best_j = -1
        best_sc = -1e18
        for j in self.nb[cur]:
            if own[j] != -1 or k[j] != 0:
                continue
            jr, jc = divmod(j, w)
            open_nb = sum(1 for x in self.nb[j] if own[x] == -1 and k[x] == 0)
            unseen = sum(1 for x in self.ring[j] if self.seen[x] < 0)
            d_aim = abs(jr - aim_r) + abs(jc - aim_c)
            d_home = abs(jr - gr) + abs(jc - gc)
            if prefer_flank:
                sc = -d_home * 0.35 - d_aim * 0.65 + unseen * 1.8 + open_nb * 1.2
            else:
                sc = -d_aim * 2.4 + d_home * 0.65 + unseen * 1.5 + min(2, open_nb) * 1.4
            if a[cur] >= 3 and open_nb == 0:
                sc -= 26.0
            if sc > best_sc:
                best_sc = sc
                best_j = j
        return best_j

    def _opening_12d(self, s, own, a, k, blocked, owned):
        h, w, g, m = self.h, self.w, self.home, self.me
        gr, gc = divmod(g, w)
        aim_r, aim_c = self.aim
        small_map = min(h, w) <= 9
        w1_start = 4 if small_map else 8
        w2_start = 16 if small_map else 26

        if s < w1_start and len(owned) == 1:
            return None

        if not self.wave1_started:
            if a[g] >= 2:
                j = self._pick_forward_neutral(g, own, a, k, aim_r, aim_c, gr, gc)
                if j >= 0:
                    self.wave1_started = True
                    self.highway = [g, j]
                    return (g, j, False)
            return None

        if s < w2_start:
            tip = self.highway[-1]
            if tip != g and own[tip] == m and a[tip] >= 2:
                j = self._pick_forward_neutral(tip, own, a, k, aim_r, aim_c, gr, gc)
                if j >= 0:
                    self.highway.append(j)
                    return (tip, j, False)
            return None

        if not self.wave2_done:
            if self.wave2_pos < 0:
                if a[g] >= 2 and len(self.highway) >= 2 and own[self.highway[1]] == m:
                    self.wave2_pos = self.highway[1]
                    return (g, self.highway[1], False)
                elif a[g] >= 2:
                    j = self._pick_forward_neutral(g, own, a, k, aim_r, aim_c, gr, gc)
                    if j >= 0:
                        self.highway = [g, j]
                        self.wave2_pos = j
                        return (g, j, False)
                    self.wave2_done = True
            else:
                cur = self.wave2_pos
                if own[cur] != m or a[cur] < 2:
                    self.wave2_done = True
                else:
                    if cur in self.highway:
                        idx = self.highway.index(cur)
                        if idx + 1 < len(self.highway):
                            nxt = self.highway[idx + 1]
                            if not blocked[nxt] and (own[nxt] == m or a[cur] > a[nxt] + 1):
                                self.wave2_pos = nxt
                                return (cur, nxt, False)
                    j = self._pick_forward_neutral(cur, own, a, k, aim_r, aim_c, gr, gc)
                    if j >= 0:
                        self.highway.append(j)
                        self.wave2_pos = j
                        return (cur, j, False)
                    if a[cur] >= 3:
                        neutrals = [i for i in range(self.n) if own[i] == -1 and k[i] == 0]
                        if neutrals:
                            dn, _ = self._field(neutrals, blocked, limit=4)
                            if dn[cur] <= 3:
                                best_j = -1
                                best_d = dn[cur]
                                for nb_j in self.nb[cur]:
                                    if not blocked[nb_j] and dn[nb_j] < best_d and (own[nb_j] == m or a[cur] > a[nb_j] + 1):
                                        best_d = dn[nb_j]
                                        best_j = nb_j
                                if best_j >= 0:
                                    self.highway.append(best_j)
                                    self.wave2_pos = best_j
                                    return (cur, best_j, False)
                    self.wave2_done = True

        head = self.flank_head
        if head >= 0 and own[head] == m and a[head] >= 2:
            j = self._pick_forward_neutral(head, own, a, k, aim_r, aim_c, gr, gc, prefer_flank=True)
            if j >= 0:
                self.flank_head = j
                return (head, j, False)

        if a[g] >= 2:
            j = self._pick_forward_neutral(g, own, a, k, aim_r, aim_c, gr, gc, prefer_flank=True)
            if j >= 0:
                self.flank_waves += 1
                self.flank_head = j
                return (g, j, False)
            if a[g] >= 3 or (50 - s) <= 4:
                neutrals = [i for i in range(self.n) if own[i] == -1 and k[i] == 0]
                if neutrals:
                    dn, _ = self._field(neutrals, blocked, limit=10)
                    best_j = -1
                    best_d = INF
                    for nb_j in self.nb[g]:
                        if not blocked[nb_j] and dn[nb_j] < best_d:
                            best_d = dn[nb_j]
                            best_j = nb_j
                    if best_j >= 0 and best_d < INF:
                        self.flank_waves += 1
                        self.flank_head = best_j
                        return (g, best_j, False)

        for i in owned:
            if i != g and a[i] >= 2:
                for j in self.nb[i]:
                    if own[j] == -1 and k[j] == 0:
                        self.flank_head = j
                        return (i, j, False)
        return None

    def _zergling_flood(self, t, mode, fort, bonus, s, own, a, who, cnt, available, halves, blocked, reserve, total_army):
        nb, n, g, m, e = self.nb, self.n, self.home, self.me, self.enemy
        radius = 30 if mode in ('king', 'rush') else 16
        dist, order = self._field([t], blocked, radius)

        need = [INF] * n
        parent = [-1] * n
        need[t] = fort + 1
        for i in order[1:]:
            d = dist[i]
            bv = INF
            to = -1
            for j in nb[i]:
                if dist[j] != d - 1:
                    continue
                v = need[j]
                if v < bv:
                    bv = v
                    to = j
            if to < 0:
                continue
            parent[i] = to
            if own[i] == m:
                if i == g and (reserve > 1 or halves[i]):
                    need[i] = max(1, bv + max(1, reserve) - a[i])
                else:
                    need[i] = max(1, bv + 1 - a[i])
            else:
                cost = cnt[i] if (who[i] == e or self.kind[i] == 2) else 0
                need[i] = bv + cost + 1

        roots = []
        for i in order[1:]:
            if own[i] != m:
                continue
            j = parent[i]
            if j < 0 or (i == g and not available[i]):
                continue
            d = dist[i]
            sup = sum(min(50, available[b]) for b in self.ring[i] if own[b] == m)
            if sup <= 1 and available[i] <= 1:
                continue
            missing = need[j] - available[i]
            key = d * 0.85 + max(0, missing - min(65, sup) * 0.65) * 0.38 - min(28, sup) * 0.14
            if mode == 'rush' and i == g and s <= 75:
                key -= 4.5
            roots.append((key, i))

        roots.sort()
        best_val = -INF
        best_seq = ()

        for _, root in roots[:4]:
            road = [root]
            cur = root
            while cur != t and parent[cur] >= 0 and len(road) <= radius:
                cur = parent[cur]
                road.append(cur)
            if road[-1] != t or len(road) < 2:
                continue

            road_pickup = sum(max(0, a[x] - 1) for x in road[1:-1] if own[x] == m)
            banned = set(road[1:])

            max_lev = 6 if mode in ('king', 'rush') else 4
            cands = [root]
            par_t = {root: -1}
            lev_t = {root: 0}
            for node in cands:
                lv = lev_t[node]
                if lv >= max_lev:
                    continue
                if node == g and node != root and (halves[g] or not available[g]):
                    continue
                for b in nb[node]:
                    if b in par_t or b in banned or own[b] != m:
                        continue
                    if b == g and (halves[g] or not available[g]):
                        continue
                    par_t[b] = node
                    lev_t[b] = lv + 1
                    cands.append(b)

            pool = {root}
            total = available[root]
            base_need = need[road[1]]

            if mode == 'king':
                wanted = base_need + min(15, dist[root] // 2 + 2)
                budget = 16
            elif mode == 'rush':
                target_force = max(base_need + 10, min(46, int(total_army * 0.50)))
                wanted = max(base_need + 4, target_force - road_pickup)
                budget = 12 if s <= 110 else 10
            else:
                wanted = base_need + 2
                budget = 8

            while total < wanted and len(pool) - 1 < budget:
                winner = ()
                best_eff = 0.0
                spare = budget - (len(pool) - 1)
                for b in cands[1:]:
                    if b in pool or available[b] <= 0:
                        continue
                    chain = []
                    gain = 0
                    node = b
                    while node not in pool:
                        chain.append(node)
                        gain += available[node]
                        node = par_t[node]
                    clen = len(chain)
                    if clen > spare or gain <= 0:
                        continue
                    eff = (min(wanted - total, gain) + 0.16 * min(30, gain)) / clen
                    if eff > best_eff:
                        best_eff = eff
                        winner = chain
                if not winner:
                    break
                for b in winner:
                    pool.add(b)
                    total += available[b]

            eff_power = total + road_pickup
            if mode == 'rush':
                if eff_power < max(base_need + 3, 14 if s <= 95 else 18):
                    continue
            else:
                if total < wanted:
                    continue

            if root == g and halves[g]:
                if available[root] + (total - available[root]) // 2 < base_need:
                    continue

            gathers = len(pool) - 1
            duration = gathers + dist[root]
            if mode == 'king':
                rating = 216.0 - duration * 2.3 + min(15.0, (total - base_need) * 0.22)
            elif mode == 'rush':
                rating = 164.0 + bonus - gathers * 1.25 - dist[root] * 1.25 + min(18.0, eff_power * 0.34)
            else:
                rating = 128.0 + bonus - duration * 2.6 + min(6.0, (total - base_need) * 0.15)

            if rating <= best_val:
                continue

            seq = [(b, par_t[b]) for b in sorted(pool - {root}, key=lambda x: (-lev_t[x], a[x], x))]
            seq.extend(zip(road, road[1:]))
            if seq:
                best_val = rating
                best_seq = tuple(seq)

        return best_val, best_seq

    def _secure_action(self, s, k, o, a, act):
        m, e, g, nb = self.me, self.enemy, self.home, self.nb
        adj = nb[g]

        if s % 2 != m:
            if act is not None and act[0] == g:
                i, j, half = act
                rem_g = a[g] - (a[g] // 2 if half else a[g] - 1)
                for x in adj:
                    if o[x] == e and a[x] >= 2:
                        if x != j and a[x] - 1 >= rem_g:
                            return None
                        if x == j and a[x] >= a[g] - 1:
                            return None
            return act

        ring2 = set(adj)
        for x in adj:
            ring2.update(nb[x])
        ring2.discard(g)
        if not any(o[x] == e and a[x] >= 2 for x in ring2):
            return act

        t_gen = int((s + 1) % 2 == 0)
        t_land = int((s + 1) % 50 == 0)

        def add_growth(x):
            return (t_gen if k[x] in (2, 3) else 0) + t_land

        kg = add_growth(g)

        def risk():
            cap = a[g]
            worst = -INF
            for x in adj:
                if k[x] in (1, -2):
                    continue
                if o[x] == e:
                    first = max(0, a[x] - 1)
                    if first - cap > worst:
                        worst = first - cap
                    gx = first + add_growth(x) - cap - kg
                    if gx > worst:
                        worst = gx
                    if first:
                        for y in adj:
                            if y != x and o[y] == e:
                                comb = first + max(0, a[y] + add_growth(y) - 1) - cap - kg
                                if comb > worst:
                                    worst = comb
                for y in nb[x]:
                    if o[y] != e or a[y] < 2:
                        continue
                    left = (a[y] - 1) + (a[x] if o[x] == e else -a[x])
                    if left > 0:
                        v = left + add_growth(x) - 1 - cap - kg
                        if v > worst:
                            worst = v
            return worst

        def try_move(action):
            if action is None:
                return risk()
            i, j, half = action
            src, dst, who_j = a[i], a[j], o[j]
            mv = src // 2 if half else src - 1
            a[i] -= mv
            if who_j == m:
                a[j] += mv
            elif mv > dst:
                o[j] = m
                a[j] = mv - dst
            else:
                a[j] = dst - mv
            val = risk()
            a[i] = src
            a[j] = dst
            o[j] = who_j
            return val

        base_r = try_move(act)
        if base_r <= 0:
            return act

        best_r = base_r
        chosen = act
        idle_r = risk()
        if idle_r < best_r:
            best_r = idle_r
            chosen = None

        for j in ring2 | {g}:
            if k[j] in (1, -2):
                continue
            for i in nb[j]:
                if o[i] != m or a[i] < 2:
                    continue
                for half in ((False, True) if (i == g and a[i] > 2) else (False,)):
                    cand = (i, j, half)
                    rv = try_move(cand)
                    if rv < best_r:
                        best_r = rv
                        chosen = cand
        return chosen

    def _wide_move(self, obs, w, h):
        m, e = self.me, self.enemy
        gr, gc = obs['my_general']
        eg = obs['enemy_general']
        own, army, ter = obs['owner'], obs['army'], obs['terrain']
        target = tuple(eg) if eg is not None else (h - 1 - gr, w - 1 - gc)
        best_sc = -INF
        best_mv = None
        for r in range(h):
            for c in range(w):
                if own[r][c] != m or army[r][c] < 2:
                    continue
                f = army[r][c] - 1
                for dr, dc, d in ((-1, 0, 'U'), (0, 1, 'R'), (1, 0, 'D'), (0, -1, 'L')):
                    nr, nc = r + dr, c + dc
                    if not (0 <= nr < h and 0 <= nc < w) or ter[nr][nc] in (1, -2):
                        continue
                    ally = own[nr][nc] == m
                    if not ally and f <= army[nr][nc]:
                        continue
                    if eg is not None and (nr, nc) == tuple(eg):
                        return (r, c, d)
                    d0 = abs(r - target[0]) + abs(c - target[1])
                    d1 = abs(nr - target[0]) + abs(nc - target[1])
                    sc = (12 if ally else 46 + (22 if own[nr][nc] == e else 0)) + (d0 - d1) * 7 + min(15, f * 0.4)
                    if sc > best_sc:
                        best_sc = sc
                        best_mv = (r, c, d)
        return best_mv

    def move(self, obs):
        w, h = obs['width'], obs['height']
        if w * h > 900:
            return self._wide_move(obs, w, h)
        if self.n == 0:
            self._setup(h, w, *obs['my_general'])

        n, nb, g = self.n, self.nb, self.home
        gr, gc = divmod(g, w)
        m, e = self.me, self.enemy
        s = obs['step']
        remain = obs.get('max_steps', 1600) - s

        vis = _flatten(obs['visible'])
        own = _flatten(obs['owner'])
        a = _flatten(obs['army'])
        ter = _flatten(obs['terrain'])
        k, seen, who, cnt = self.kind, self.seen, self.who, self.cnt

        eg = obs.get('enemy_general')
        if eg is not None:
            self.king = eg[0] * w + eg[1]
        king = self.king

        cities = []
        friends = []
        enemies = []
        owned = []
        blocked = bytearray(n)
        is_mine = bytearray(n)

        for i in range(n):
            if vis[i]:
                if own[i] == e:
                    if who[i] != e or seen[i] < s - 1 or a[i] > cnt[i] + 2:
                        self.arrived[i] = s
                    self.ever_enemy[i] = 1
                    if s < self.first_enemy_step[i]:
                        self.first_enemy_step[i] = s
                k[i] = ter[i]
                seen[i] = s
                who[i] = own[i]
                cnt[i] = a[i]
                if ter[i] == 3 and own[i] == e:
                    self.king = i
                    king = i
            elif seen[i] < 0:
                k[i] = ter[i]

            if k[i] == 1 or k[i] == -2 or (k[i] == 2 and who[i] == -1 and cnt[i] >= 5):
                blocked[i] = 1
            if k[i] == 2:
                cities.append(i)
            if own[i] == m:
                owned.append(i)
                is_mine[i] = 1
                if a[i] >= 2:
                    friends.append(i)
            elif own[i] == e or (who[i] == e and s - seen[i] <= 6 and cnt[i] > 3):
                enemies.append(i)

        scores = obs.get('scores')
        if scores:
            la, aa = scores[m]['land'], scores[m]['army']
            le, ae = scores[e]['land'], scores[e]['army']
        else:
            la, aa = len(owned), sum(a[i] for i in owned)
            le, ae = la, aa

        ownprod = 1 + sum(1 for t in cities if who[t] == m)
        if self.last_public is not None:
            olda, olde = self.last_public
            ep = ae - olde - (le if s % 50 == 0 else 0)
            if s % 2 == 0:
                self.enemy_income.append(max(0, ep))
            egrow = max(self.enemy_income, default=1) if s % 2 == 0 else 0
            ours_lost = olda - aa + (la if s % 50 == 0 else 0) + (ownprod if s % 2 == 0 else 0)
            if egrow - ep >= 15 and ours_lost < (egrow - ep) * 0.55:
                self.all_in_until = s + 40
        self.last_public = (aa, ae)

        eco_gap = (le - la) / 25.0 + max(1, max(self.enemy_income, default=1)) - ownprod
        enemy_mobile = max(0, ae - le)
        in_all_in = (s <= self.all_in_until) or (50 <= s <= 120) or (aa >= ae + 10)

        if any(own[x] == e for x in self.ring[g]):
            self.home_revealed = True

        if not self.opening_done:
            if s >= 50 or king >= 0 or enemies or any(cnt[t] <= 6 and who[t] == -1 for t in cities):
                self.opening_done = True
            else:
                op = self._opening_12d(s, own, a, k, blocked, owned)
                if op is None:
                    return None
                self.prev = (op[0], op[1])
                return self._result(op[0], op[1], op[2])

        if not friends:
            return None

        if king >= 0 and vis[king]:
            for i in nb[king]:
                if own[i] == m and a[i] - 1 > a[king]:
                    return self._result(i, king, False)

            if s % 2 != m:
                gain_k = int((s + 1) % 2 == 0) + int((s + 1) % 50 == 0)
                best_2hit = None
                best_margin = 0
                for j in nb[king]:
                    if k[j] in (1, -2):
                        continue
                    for i in nb[j]:
                        if own[i] != m or i == king or a[i] < 2:
                            continue
                        left = (a[i] - 1) + (a[j] if own[j] == m else -a[j])
                        if left <= 0:
                            continue
                        inc = int((s + 1) % 2 == 0 and k[j] in (2, 3)) + int((s + 1) % 50 == 0)
                        margin = left + inc - 1 - a[king] - gain_k
                        if margin > best_margin:
                            best_margin = margin
                            best_2hit = (i, j)
                if best_2hit is not None:
                    self.prev = best_2hit
                    return self._result(best_2hit[0], best_2hit[1], False)

        dh, horder = self._field([g], blocked)
        arrival = [-INF] * n
        hop = [-1] * n
        arrival[g] = 0
        for i in horder[1:]:
            if dh[i] > 14:
                break
            mx = -INF
            via = -1
            for j in nb[i]:
                if dh[j] >= dh[i]:
                    continue
                if j == g:
                    take = -1
                elif who[j] == e:
                    take = min(cnt[j], 85) - 1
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
            if not (1 <= d <= 14) or cnt[i] < 3:
                continue
            force = max(0, cnt[i] + arrival[i] - (d - 1) // 2)
            if force <= 1:
                continue
            factor = 1.0 if d <= 5 else max(0.28, 1.0 - (d - 5) * 0.085)
            reserve = max(reserve, int(force * factor))
            threats.append((force, d, i))

        if threats:
            close_f = max((min(95, max(0, f)) for f, d, _ in threats if d <= 8), default=0)
            if close_f >= 6:
                if s - self.last_approach > 45:
                    self.near_peak = 0.0
                self.near_peak = max(self.near_peak * 0.98, close_f)
                self.last_approach = s

        if s - self.last_approach < 45:
            reserve = max(reserve, int(self.near_peak * max(0.25, 1.0 - (s - self.last_approach) / 62.0)))

        if self.home_revealed and s >= 55:
            pot = min(75.0, 9.0 + enemy_mobile * 0.38)
            reserve = max(reserve, min(int(aa * 0.36), int(pot)))
        elif s >= 95 and king < 0 and not in_all_in:
            reserve = max(reserve, min(14, 4 + enemy_mobile // 14))

        available = [0] * n
        halves = bytearray(n)
        for i in friends:
            available[i] = a[i] - 1
        if reserve > 1 and a[g] >= 2:
            if a[g] - a[g] // 2 >= reserve:
                available[g] = a[g] // 2
                halves[g] = 1
            else:
                available[g] = 0

        best = -100000.0
        action = None
        chosen = -1
        last = self.prev

        def send(score, i, j, goal=-1, force_full=False):
            nonlocal best, action, chosen
            if force_full:
                if a[i] < 2:
                    return
                half = False
            else:
                if available[i] <= 0:
                    return
                half = bool(halves[i])
            if score > best:
                best = score
                action = (i, j, half)
                chosen = goal

        opposition = [0] * n
        for i in enemies:
            if vis[i]:
                fe = a[i] - 1
                for j in nb[i]:
                    if fe > opposition[j]:
                        opposition[j] = fe

        if threats:
            for force, d, t in threats:
                if force < a[g] - 2 or d > 8:
                    continue
                for i in nb[t]:
                    if own[i] == m and a[i] - 1 > cnt[t] and vis[t]:
                        send(230.0 - 5.0 * d + min(22.0, force), i, t, g, force_full=True)
                for i in friends:
                    if i == g or dh[i] > min(8, d + 1):
                        continue
                    for j in nb[i]:
                        if dh[j] >= dh[i] or own[j] != m:
                            continue
                        val = a[i] - dh[i]
                        if val <= 0:
                            continue
                        urg = (182.0 if d <= 3 else 118.0) - 5.0 * d
                        if force < a[g]:
                            urg -= 28.0
                        sc = urg + min(38.0, val * 1.5) - 5.5 * dh[i]
                        if j == g and d <= 2:
                            sc += 72.0
                        send(sc, i, j, g)

        if self.home_revealed and a[g] < reserve - 3 and s >= 65:
            for i in friends:
                if i == g or dh[i] > 4 or available[i] < 2:
                    continue
                for j in nb[i]:
                    if own[j] == m and dh[j] < dh[i]:
                        sc = 158.0 + min(25.0, (reserve - a[g]) * 1.0) + min(15.0, available[i] * 0.5) - dh[i] * 4.0
                        if last == (j, i):
                            sc -= 20.0
                        send(sc, i, j, g)

        frontier = [i for i in range(n) if not blocked[i] and own[i] != m and any(own[j] == m for j in nb[i])]
        df, _ = self._field(frontier, blocked)
        enemy_marks = [i for i in range(n) if who[i] == e and not blocked[i] and (s - seen[i] < 95 or i == king)]
        ever_e = [i for i in range(n) if self.ever_enemy[i] and not blocked[i]]
        de_src = [king] if king >= 0 else (enemy_marks if enemy_marks else ever_e)
        de, _ = self._field(de_src, blocked) if de_src else ([INF] * n, [])

        bits, rmask = self.bits, self.rmask
        cand_mask = 0
        hot_cand_mask = 0
        hunt_targets = []
        num_cands = 0

        if king < 0:
            legal_cands = [
                i for i in range(n)
                if seen[i] < 0 and k[i] == -1 and dh[i] < INF
                and (abs(i // w - gr) + abs(i % w - gc)) >= self.min_spawn_dist
            ]
            if not legal_cands:
                legal_cands = [i for i in range(n) if seen[i] < 0 and k[i] == -1 and dh[i] < INF]

            num_cands = len(legal_cands)
            for i in legal_cands:
                cand_mask |= bits[i]

            if legal_cands:
                back_seeds = [i for i in range(n) if self.ever_enemy[i] and not blocked[i] and not is_mine[i]]
                if not back_seeds:
                    back_seeds = enemy_marks
                de_back, _ = self._field_avoid(back_seeds, blocked, is_mine) if back_seeds else ([INF] * n, [])

                earliest_coords = []
                if ever_e:
                    earliest = sorted(ever_e, key=lambda x: self.first_enemy_step[x])[:4]
                    earliest_coords = [divmod(x, w) for x in earliest]

                has_e = bool(de_src)
                aim_r, aim_c = self.aim
                scored = []
                for i in legal_cands:
                    ir, ic = divmod(i, w)
                    rc = nbits(rmask[i] & cand_mask)
                    if has_e:
                        bd = de_back[i]
                        sc = (50.0 - min(24, bd) * 2.2) if bd < INF else -10.0
                        sc -= min(24, de[i]) * 1.2
                        if earliest_coords:
                            ed = min(abs(ir - er) + abs(ic - ec) for er, ec in earliest_coords)
                            sc -= min(24, ed) * 0.75
                        sc += min(32, dh[i]) * 0.35 + rc * 1.6
                    else:
                        sc = min(32, dh[i]) * 0.55 + rc * 1.8 - (abs(ir - aim_r) + abs(ic - aim_c)) * 0.25
                    if i == self.scout_goal:
                        sc += 4.5
                    scored.append((sc, i))

                scored.sort(reverse=True)
                self.scout_goal = scored[0][1]
                hot_n = max(6, (num_cands + 2) // 3)
                for _, ci in scored[:hot_n]:
                    hot_cand_mask |= bits[ci]

                picked = []
                for _, t in scored:
                    if len(picked) >= 2:
                        break
                    tr, tc = divmod(t, w)
                    if all(abs(tr - u // w) + abs(tc - u % w) > 4 for u in picked):
                        entries = [u for u in self.ring[t] if not blocked[u] and own[u] != m and dh[u] < INF]
                        if not entries:
                            continue
                        q = max(
                            entries,
                            key=lambda u: nbits(rmask[u] & cand_mask) * 2.2 - dh[u] * 0.5 - (min(22, cnt[u]) * 0.7 if who[u] == e else 0.0)
                        )
                        picked.append(t)
                        hunt_targets.append((q, t))

        if king >= 0:
            fort = cnt[king] + (min(14, (s - seen[king]) // 2) if not vis[king] else 0)
            states = [(king, fort + 1, 1 << king, (king,))]
            for depth in range(1, 21):
                nodes = {}
                for j, need_v, mask, trail in states:
                    for i in nb[j]:
                        if (mask >> i) & 1 or blocked[i]:
                            continue
                        if own[i] == m:
                            excess = available[i] - need_v
                            if excess >= 0:
                                rating = 214.0 - 2.6 * depth + min(18.0, excess * 0.28)
                                if depth > 1 and excess < depth * 0.55:
                                    rating -= 20.0
                                if depth == 2 and s % 2 != m:
                                    rating += 20.0
                                if last == (j, i):
                                    rating -= 14.0
                                send(rating, i, j, king)
                            nxt_need = max(1, need_v + (reserve if i == g and reserve >= 3 else 1) - a[i])
                        else:
                            cost = cnt[i] if (who[i] == e or k[i] == 2) else 0
                            nxt_need = need_v + cost + 1
                        old = nodes.get(i)
                        if old is None or old[0] > nxt_need:
                            nodes[i] = (nxt_need, mask | (1 << i), (i,) + trail)
                if not nodes or (best >= 200.0 and depth >= 3):
                    break
                keys = sorted(nodes, key=lambda x: nodes[x][0] + (0 if own[x] == m else 3))[:20]
                states = [(x, nodes[x][0], nodes[x][1], nodes[x][2]) for x in keys]

        active_plan = ()
        plan_goal = -1
        plan_cand = -1
        plan_mode = ''
        if self.plan and s - self.plan_started <= 26:
            u, v = self.plan[0]
            tt, cc, mode = self.plan_goal, self.plan_cand, self.plan_mode
            valid = (
                own[u] == m and available[u] > 0
                and v in nb[u] and ter[v] not in (1, -2)
                and (not blocked[v] or v == tt)
                and own[tt] != m
            )
            if valid and own[v] != m and available[u] <= a[v]:
                valid = False
            if valid and mode == 'rush' and (king >= 0 or (cc >= 0 and seen[cc] >= 0)):
                valid = False
            if valid:
                val = self.plan_val + 8.0
                if val > best:
                    send(val, u, v, tt)
                    if action and action[:2] == (u, v) and chosen == tt:
                        active_plan = self.plan
                        plan_goal, plan_cand, plan_mode = tt, cc, mode
            else:
                self.plan = ()

        pressure = any(d <= 4 and f >= max(4, a[g] - 3) for f, d, _ in threats)
        if not active_plan and not pressure and best < 200.0 and (s % 2 == 0 or s == 50):
            jobs = []
            if king >= 0:
                k_fort = cnt[king] + (min(16, (s - seen[king]) // 2) if not vis[king] else 0)
                jobs.append((king, -1, 'king', k_fort, 0.0))
            elif hunt_targets:
                r_bonus = 14.0 if in_all_in else 6.0
                if 50 <= s <= 85:
                    r_bonus += 14.0
                if num_cands <= 40:
                    r_bonus += min(20.0, 380.0 / max(10, num_cands))
                for idx_h, (qt, ct) in enumerate(hunt_targets):
                    jobs.append((qt, ct, 'rush', max(1, cnt[qt]), r_bonus - idx_h * 5.0))

            if (s >= 240 and eco_gap >= 1.0) or any(cnt[t] <= 12 and who[t] == -1 for t in cities):
                for t in cities:
                    if who[t] == m:
                        continue
                    if who[t] == -1 and cnt[t] > (12 if s < 240 else 44):
                        continue
                    jobs.append((t, -1, 'city', cnt[t], 14.0 if who[t] == e else 4.0))

            for t, ct, mode, fort, bonus in jobs:
                val, seq = self._zergling_flood(
                    t, mode, fort, bonus, s, own, a, who, cnt,
                    available, halves, blocked, reserve, aa
                )
                if not seq or val <= best:
                    continue
                u, v = seq[0]
                if own[u] != m or available[u] <= 0 or (own[v] != m and available[u] <= a[v]):
                    continue
                send(val, u, v, t)
                if action and action[:2] == (u, v) and chosen == t:
                    active_plan = seq
                    plan_goal, plan_cand, plan_mode = t, ct, mode

        cached_raid = False
        if len(self.raid) >= 2 and 0 < s - self.raid_at <= 3:
            u, v = self.raid[:2]
            if own[u] == m and available[u] > 0 and v in nb[u] and ter[v] not in (1, -2):
                if own[v] == m or available[u] > a[v]:
                    if not (u == g and (threats or self.home_revealed)):
                        send(self.raid_val - 1.0, u, v, -2)
                        cached_raid = True

        if not cached_raid and best < 192.0:
            ring_cand = [mask & cand_mask for mask in rmask] if king < 0 else [0] * n
            src_sc = []
            for i in friends:
                f = available[i]
                if f < 2:
                    continue
                toward = min(20, de[i]) if de_src else min(16, df[i])
                rt = min(36, f) * 0.95 - min(16, df[i]) * 1.1 - toward * 0.50
                if last and last[1] == i:
                    rt += 6.0
                if i == g and (reserve > 2 or self.home_revealed):
                    rt -= 8.0
                src_sc.append((rt, i))
            src_sc.sort(reverse=True)
            sources = [i for _, i in src_sc[:8]]

            fog_w = (2.1 if de_src else 1.35) if king < 0 else 0.05
            if king < 0 and num_cands <= 35:
                fog_w += 0.75
            factors = (1.0, 0.96, 0.92, 0.88, 0.84, 0.80, 0.76, 0.72, 0.68, 0.64)

            win_sc = -9999.0
            sel_path = ()
            wave = [(0.0, 0.0, i, available[i] + 1, bits[i], 0, (i,)) for i in sources]
            for dep in range(10):
                front = {}
                gamma = factors[dep]
                first = (dep == 0)
                for _, val, i, cur_a, mask, saw, path in wave:
                    f = cur_a - 1
                    if f <= 0:
                        continue
                    for j in nb[i]:
                        bj = bits[j]
                        if (mask & bj) or k[j] in (1, -2):
                            continue
                        ally = own[j] == m
                        is_foe = who[j] == e
                        guard = a[j] if vis[j] else (cnt[j] if (is_foe or k[j] == 2) else 0)
                        left = f + (a[j] if ally else -guard)
                        if left <= 0:
                            continue
                        if ally:
                            gain = -0.5 + min(7.0, (a[j] - 1) * 0.30)
                            if j == g and reserve >= 3:
                                gain -= 8.0
                        else:
                            gain = 6.8 if is_foe else 2.2
                            if is_foe:
                                gain += min(9.0, guard * 0.35)
                            if k[j] == 2:
                                gain += (34.0 if is_foe else (14.0 if guard <= 12 else -18.0))
                            if j == king:
                                gain += 140.0
                        light = ring_cand[j] & ~saw
                        if light:
                            gain += fog_w * (nbits(light) * 1.35 + nbits(light & hot_cand_mask) * 2.35)
                        if de_src and de[i] < INF:
                            if de[j] < de[i]:
                                gain += 3.2 if king >= 0 else 1.8
                        if opposition[j] >= left and not ally and dep < 3:
                            pen_mult = 0.35 if (first and s % 2 != m) else 0.65
                            gain -= min(10.0, left * pen_mult)
                        if first and last == (j, i):
                            gain -= 8.0
                        nv = val + gain * gamma
                        np = path + (j,)
                        rank = nv + min(28, left) * 0.24
                        merit = 44.0 + nv * 0.95
                        if king >= 0 and j == king and left > dep * 0.5:
                            merit = 226.0 - dep * 3.0
                        if merit > win_sc:
                            win_sc = merit
                            sel_path = np
                        if left <= 1 or j == king:
                            continue
                        prior = front.get(j)
                        if prior is None or rank > prior[0]:
                            front[j] = (rank, nv, j, left, mask | bj, saw | light, np)
                if not front:
                    break
                wave = sorted(front.values(), reverse=True)[:22]

            if sel_path:
                u, v = sel_path[:2]
                if not (king >= 0 and sel_path[-1] == king):
                    win_sc = min(162.0 if in_all_in else 146.0, win_sc)
                if win_sc > best:
                    self.raid = sel_path
                    self.raid_at = s
                    self.raid_val = win_sc
                send(win_sc, u, v, -2)

        until_pulse = 50 - (s % 50)
        is_rush_tick = (until_pulse <= 8) or (remain <= 80)

        for i in friends:
            f = available[i]
            if not f:
                continue
            for j in nb[i]:
                if k[j] in (1, -2):
                    continue
                back = last == (j, i)
                if own[j] == m:
                    if df[j] < df[i] and f >= 2:
                        sc = 30.0 + min(16.0, f * 0.5) - min(18.0, df[j] * 1.7) + min(7.0, a[j] * 0.22)
                        if de_src and de[j] < de[i]:
                            sc += 7.0
                        if back:
                            sc -= 26.0
                        send(sc, i, j)
                    continue
                if f <= a[j]:
                    continue
                foe = own[j] == e
                if not foe and k[j] == 2 and a[j] >= 18 and s < 240:
                    continue
                scouts = nbits(rmask[j] & cand_mask) if king < 0 else sum(1 for x in self.ring[j] if seen[x] < 0)
                sc = 48.0 + scouts * 3.4
                if foe:
                    sc += 28.0 + min(22.0, a[j] * 1.6)
                    if s % 2 != m:
                        sc += 10.0
                if k[j] == 2:
                    sc += 90.0 if foe else 45.0
                if de_src and de[j] < de[i] and f >= 4:
                    sc += 9.0
                if is_rush_tick:
                    sc += 28.0 if foe else 18.0
                if remain <= 25:
                    sc += 50.0 if foe else 36.0
                if back:
                    sc -= 18.0
                send(sc, i, j)

        checked = self._secure_action(s, k, own, a, action)
        if checked != action:
            action = checked
            chosen = -1
            active_plan = ()
            self.plan = ()

        if action is None:
            return None

        i, j, half = action
        if own[i] != m or a[i] < 2 or j not in nb[i] or ter[j] in (1, -2):
            return None

        if active_plan and active_plan[0] == (i, j) and chosen == plan_goal:
            if active_plan != self.plan:
                self.plan_started = s
                self.plan_val = best
            self.plan = active_plan[1:]
            self.plan_goal = plan_goal
            self.plan_cand = plan_cand
            self.plan_mode = plan_mode
        elif self.plan and s - self.plan_started > 10:
            self.plan = ()

        if chosen == -2 and self.raid[:2] == (i, j):
            self.raid = self.raid[1:]
        else:
            self.raid = ()

        self.prev = (i, j)
        return self._result(i, j, half)
