"""SC2 12D 速狗 v3（純淨 Light-Cone 光錐消去 + 零煞車 78% 洪流硬推上限 64 + v2 完整骨架）
針對 v1 敗局解剖的三刀手術：
1. 解除 s < 240 零城死鎖：s < 115 專心速狗，s >= 120 沒一波捅穿立刻轉吃安全中立城補產能
2. 快攻失敗自動止損：s=50..100 順菌毯高壓捲狗；s>=100 未見敵王則無縫切 5 步擴張 Beam Search + cand_mask/de_back 搜王
3. 補回 v6 驗證有效的敵道攔截(hop+eta)、守城、anti-churn/opposition 換兵防呆與動態 home_revealed 留守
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
        self.last_flip = []
        self.churn = []
        self.arrived = []
        self.ever_enemy = bytearray()
        self.first_enemy_step = []
        self.cone_events = []      # [(tile, step), ...]
        self.cone_dists = {}       # tile -> dist_array (mountains only)
        self.mt_count = 0

        # 12D 菌毯高速公路開局狀態
        self.opening_done = False
        self.highway = []
        self.wave1_started = False
        self.wave2_pos = -1
        self.wave2_done = False
        self.flank_head = -1
        self.aim = (-1, -1)

        # 戰術與情報狀態
        self.prev = None
        self.focus = -1
        self.last_public = None
        self.enemy_income = deque(maxlen=20)
        self.open_window = -1000
        self.last_approach = -1000
        self.near_peak = 0.0
        self.home_revealed = False
        self.scout_goal = -1

        # 多步計畫快取
        self.group_plan = ()
        self.group_value = 0.0
        self.group_goal = -1
        self.group_cand = -1
        self.group_mode = ''
        self.group_started = -1000

        self.orders = ()
        self.ord_val = 0.0
        self.ord_goal = -1
        self.ord_time = -1000

        self.raid = ()
        self.raid_at = -1000
        self.raid_priority = 0.0

    def _setup(self, h, w, gr, gc):
        self.h = h
        self.w = w
        self.n = h * w
        self.home = gr * w + gc
        self.min_spawn_dist = int((h + w) * 0.45)

        aim_r = int(round((h - 1) * 0.5 + ((h - 1) * 0.5 - gr) * 0.60))
        aim_c = int(round((w - 1) * 0.5 + ((w - 1) * 0.5 - gc) * 0.60))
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
        self.last_flip = [-1000] * self.n
        self.churn = [0] * self.n
        self.arrived = [-1000] * self.n
        self.ever_enemy = bytearray(self.n)
        self.first_enemy_step = [INF] * self.n
        self.cone_events = []
        self.cone_dists = {}
        self.mt_count = 0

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
        hw_set = set(self.highway) if prefer_flank else ()
        for j in self.nb[cur]:
            if own[j] != -1 or k[j] != 0:
                continue
            jr, jc = divmod(j, w)
            open_nb = sum(1 for x in self.nb[j] if own[x] == -1 and k[x] == 0)
            unseen = sum(1 for x in self.ring[j] if self.seen[x] < 0)
            d_aim = abs(jr - aim_r) + abs(jc - aim_c)
            d_home = abs(jr - gr) + abs(jc - gc)
            if prefer_flank:
                adj_hw = sum(1 for x in self.nb[j] if x in hw_set)
                sc = -d_home * 0.30 - d_aim * 0.55 + unseen * 2.0 + open_nb * 1.4 - adj_hw * 1.6
            else:
                sc = -d_aim * 2.5 + d_home * 0.65 + unseen * 1.6 + min(2, open_nb) * 1.5
            if a[cur] >= 3 and open_nb == 0:
                sc -= 28.0
            if sc > best_sc:
                best_sc = sc
                best_j = j
        return best_j

    def _opening_12d(self, s, own, a, k, blocked, owned):
        """SC2 12D 菌毯高速公路開局（s < 50）：
        - s=8..11: 偷鋪 4 格菌毯（s=12 領地=5 騙對面反快攻偵測 + 預繳過路費）
        - s=12..25: 憋狗蓄力
        - s=26..38: 沿菌毯 0 損深插 13 格直切敵半場
        - s=39..49: 側翼副線拉滿 23~25 地，準備 s=50 菌毯捲狗爆發
        """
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
                if a[g] >= 2:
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

        # 副線吃滿 23~25 地
        head = self.flank_head
        if head >= 0 and own[head] == m and a[head] >= 2:
            j = self._pick_forward_neutral(head, own, a, k, aim_r, aim_c, gr, gc, prefer_flank=True)
            if j >= 0:
                self.flank_head = j
                return (head, j, False)
            if a[head] >= 3:
                neutrals = [i for i in range(self.n) if own[i] == -1 and k[i] == 0]
                if neutrals:
                    dn, _ = self._field(neutrals, blocked, limit=3)
                    if dn[head] <= 2:
                        for nb_j in self.nb[head]:
                            if not blocked[nb_j] and dn[nb_j] < dn[head] and (own[nb_j] == m or a[head] > a[nb_j] + 1):
                                self.flank_head = nb_j
                                return (head, nb_j, False)

        if a[g] >= 2:
            j = self._pick_forward_neutral(g, own, a, k, aim_r, aim_c, gr, gc, prefer_flank=True)
            if j >= 0:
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
                        self.flank_head = best_j
                        return (g, best_j, False)

        for i in owned:
            if i != g and a[i] >= 2:
                for j in self.nb[i]:
                    if own[j] == -1 and k[j] == 0:
                        self.flank_head = j
                        return (i, j, False)
        return None

    def _formation(self, t, mode, fort, bonus, s, own, a, who, cnt, available, halves, blocked, dh, reserve, total_army):
        """多分支樹狀捲兵引擎：支援斬首(king)、12D 菌毯捲狗(rush)、安全吃城(city)。"""
        nb, n, g, m, e = self.nb, self.n, self.home, self.me, self.enemy
        radius = 28 if mode in ('king', 'rush') else 16
        dist, order = self._field([t], blocked, radius)

        need_arrive = [INF] * n
        parent = [-1] * n
        need_arrive[t] = fort + 1

        for i in order[1:]:
            d = dist[i]
            best_v = INF
            to = -1
            for j in nb[i]:
                if dist[j] != d - 1:
                    continue
                v = need_arrive[j]
                if v < best_v:
                    best_v = v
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
                cost = cnt[i] if (who[i] == e or self.kind[i] == 2) else 0
                need_arrive[i] = best_v + cost + 1

        roots = []
        for i in order[1:]:
            if own[i] != m:
                continue
            j = parent[i]
            if j < 0:
                continue
            if i == g and not available[i] and mode != 'rush':
                continue
            d = dist[i]
            support = sum(min(48, available[b]) for b in self.ring[i] if own[b] == m)
            if support <= 1 and available[i] <= 1:
                continue
            missing = need_arrive[j] - available[i]
            if missing <= 0 and mode in ('king', 'city'):
                continue
            key = d * 0.88 + max(0, missing - min(60, support) * 0.65) * 0.40 - min(24, support) * 0.13
            if mode == 'rush' and i == g and s <= 76:
                key -= 4.2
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

            # 統計沿途既有菌毯可免稅吸到的自家兵
            road_pickup = sum(max(0, a[x] - 1) for x in road[1:-1] if own[x] == m)
            banned = set(road[1:])
            max_lev = 6 if mode in ('rush', 'king') else 5
            cands = [root]
            par_tree = {root: -1}
            lev_tree = {root: 0}
            for node in cands:
                lv = lev_tree[node]
                if lv >= max_lev:
                    continue
                if node == g and node != root and (halves[g] or not available[g]):
                    continue
                for b in nb[node]:
                    if b in par_tree or b in banned or own[b] != m:
                        continue
                    if b == g and (halves[g] or not available[g]):
                        continue
                    par_tree[b] = node
                    lev_tree[b] = lv + 1
                    cands.append(b)

            pool = {root}
            total = available[root]
            base_need = need_arrive[road[1]]
            if mode == 'king':
                wanted = base_need + min(14, dist[root] // 2 + 1)
                budget = 14
            elif mode == 'rush':
                if s <= 108:
                    target_force = max(base_need + 16, min(64, int(total_army * 0.78)))
                    wanted = max(base_need + 4, target_force - road_pickup)
                    budget = 18
                else:
                    target_force = max(base_need + 10, min(46, int(total_army * 0.34)))
                    wanted = max(base_need + 4, target_force - road_pickup)
                    budget = 9
            else:
                wanted = base_need + 2
                budget = 9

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
                        node = par_tree[node]
                    clen = len(chain)
                    if clen > spare or gain <= 0:
                        continue
                    eff = (min(wanted - total, gain) + 0.14 * min(26, gain)) / clen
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
                if eff_power < max(base_need + 4, 15):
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
                rating = 206.0 - duration * 2.4 + min(12.0, (total - base_need) * 0.18)
            elif mode == 'rush':
                rating = 162.0 + bonus - gathers * 1.05 - dist[root] * 1.28 + min(20.0, eff_power * 0.38)
            else:
                rating = 132.0 + bonus - duration * 2.6 + min(6.0, (total - base_need) * 0.16)

            if rating <= best_val:
                continue

            seq = [(b, par_tree[b]) for b in sorted(pool - {root}, key=lambda x: (-lev_tree[x], a[x], x))]
            seq.extend(zip(road, road[1:]))
            if seq:
                best_val = rating
                best_seq = tuple(seq)

        return best_val, best_seq

    def _secure_action(self, s, k, o, a, act):
        """先手精準防兩連擊偷家（s % 2 == self.me）。"""
        m, e, g, nb = self.me, self.enemy, self.home, self.nb
        if s % 2 != m:
            return act
        adj = nb[g]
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
                    g_x = first + add_growth(x) - cap - kg
                    if g_x > worst:
                        worst = g_x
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

        base_risk = try_move(act)
        if base_risk <= 0:
            return act

        best_r = base_risk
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
                    r_val = try_move(cand)
                    if r_val < best_r:
                        best_r = r_val
                        chosen = cand
        return chosen

    def _wide_move(self, obs, w, h):
        """超大地圖降級引擎，確保單步遠低於 50ms。"""
        m, e = self.me, self.enemy
        gr, gc = obs['my_general']
        eg = obs.get('enemy_general')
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
                    sc = (12 if ally else 45 + (18 if own[nr][nc] == e else 0) + (65 if ter[nr][nc] == 2 else 0))
                    sc += (d0 - d1) * (10 if eg is not None else 5) + min(15, f * 0.4)
                    if ally:
                        sc += min(16, army[nr][nc] * 0.45)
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
                if seen[i] >= 0 and own[i] != who[i] and own[i] >= 0 and who[i] >= 0:
                    self.churn[i] = min(6, self.churn[i] + 1) if s - self.last_flip[i] < 14 else 1
                    self.last_flip[i] = s
                if own[i] == e:
                    if who[i] != e or seen[i] < s - 1 or a[i] > cnt[i] + 2:
                        self.arrived[i] = s
                    self.ever_enemy[i] = 1
                    if s < self.first_enemy_step[i]:
                        self.first_enemy_step[i] = s
                        if len(self.cone_events) < 10:
                            ir, ic = divmod(i, w)
                            if all((abs(ir - ct // w) + abs(ic - ct % w)) >= 3 for ct, _ in self.cone_events):
                                self.cone_events.append((i, s))
                        else:
                            latest_idx = max(range(len(self.cone_events)), key=lambda idx: self.cone_events[idx][1])
                            if s < self.cone_events[latest_idx][1]:
                                self.cone_events[latest_idx] = (i, s)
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

        # 公開分數與經濟情報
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
            if egrow - ep >= 16 and ours_lost < (egrow - ep) * 0.55:
                self.open_window = s + 28
        self.last_public = (aa, ae)

        eco_gap = (le - la) / 25.0 + max(1, max(self.enemy_income, default=1)) - ownprod
        army_lead = aa - ae
        in_lead = (army_lead >= 10) or (la >= le + 5 and army_lead >= 0)
        # 12D 黃金快攻期：s=50..105；過後若未見敵王則視優勢程度平滑切換為穩健營運+搜王
        blitz_phase = (50 <= s <= 112) or (self.open_window >= s)

        if any(own[x] == e for x in self.ring[g]):
            self.home_revealed = True

        # =====================================================================
        # 0. 【SC2 12D 菌毯高速公路開局 (s < 50)】
        # =====================================================================
        if not self.opening_done:
            if s >= 50 or king >= 0 or enemies or any(cnt[t] <= 7 and who[t] == -1 for t in cities):
                self.opening_done = True
            else:
                op = self._opening_12d(s, own, a, k, blocked, owned)
                if op is None:
                    return None
                self.prev = (op[0], op[1])
                return self._result(op[0], op[1], op[2])

        if not friends:
            return None

        # =====================================================================
        # 1. 【直接一擊斬首】
        # =====================================================================
        if king >= 0 and vis[king]:
            for i in nb[king]:
                if own[i] == m and a[i] - 1 > a[king]:
                    return self._result(i, king, False)

        # =====================================================================
        # 2. 【v6 動態吸兵威脅投影與留守（不鎖死主力，但絕不裸奔送頭）】
        # =====================================================================
        dh, horder = self._field([g], blocked)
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
                    force = int(force * 0.75)
            factor = 1.0 if d <= 5 else max(0.28, 1.0 - (d - 5) * 0.082)
            reserve = max(reserve, int(force * factor))
            threats.append((force, d, i))

        pair = sorted(((a[t] - 1, t) for t in nb[g] if own[t] == e and a[t] >= 3), reverse=True)
        if len(pair) >= 2:
            comb = pair[0][0] + pair[1][0]
            threats.append((comb, 1, pair[0][1]))
            reserve = max(reserve, comb)

        if threats:
            close_f = max((min(95, max(0, f)) for f, d, _ in threats if d <= 9), default=0)
            if close_f >= 6:
                if s - self.last_approach > 48:
                    self.near_peak = 0.0
                self.near_peak = max(self.near_peak * 0.98, close_f)
                self.last_approach = s

        if s - self.last_approach < 52:
            reserve = max(reserve, int(self.near_peak * max(0.25, 1.0 - (s - self.last_approach) / 68.0)))
        if s >= 85 and s - self.last_approach < 90:
            reserve = max(reserve, min(18, 4 + s // 40))

        # 動態曝光留守：只在敵軍出現或近期曾逼近王城時拉高，絕不永久鎖兵
        if self.home_revealed and s >= 55 and (enemies or s - self.last_approach < 60):
            warning = min((dh[x] for x in enemies), default=14)
            hidden_edge = next((dh[x] for x in horder if k[x] not in (1, -2) and not vis[x]), 14)
            look = min(12, warning, hidden_edge)
            nearby = sorted(
                (max(0, a[x] - 1) / (1.0 + 0.35 * dh[x]) for x in friends if x != g and dh[x] <= min(4, max(1, look))),
                reverse=True
            )
            support = sum(nearby[:3])
            potential = min(56.0, 7.0 + max(0, ae - le) * 0.14)
            reserve = max(reserve, int(max(0.0, (potential - support) * max(0.24, 1.0 - look * 0.072))))

        if not threats and not self.home_revealed and 80 <= s <= 150 and king < 0:
            reserve = max(reserve, 5)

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

        # =====================================================================
        # 3. 【統一競價系統 + 提早轉城 city_mod + anti-churn/opposition 懲罰】
        # =====================================================================
        best = -100000.0
        action = None
        chosen = -1
        next_order = ()
        next_goal = -1
        penalties = {}

        def offer(score, i, j, half=False, goal=-1):
            nonlocal best, action, chosen
            if score < 200.0:
                score -= penalties.get((i, j), 0.0)
            if score > best:
                best = score
                action = (i, j, half)
                chosen = goal

        def send(score, i, j, goal=-1):
            if available[i] > 0:
                offer(score, i, j, bool(halves[i]), goal)

        # 【核心修正 1：提早轉城】s < 115 專心速狗，s >= 120 安全即可開城止血，徹底消滅 0v4 崩盤
        city_mod = {}
        for t in cities:
            if who[t] != -1:
                continue
            nearfoe = sum(1 for j in self.ring[t] if who[j] == e)
            ours = sum(1 for j in self.ring[t] if own[j] == m)
            epow = max((a[j] for j in self.ring[t] if own[j] == e), default=0)
            cost = cnt[t]
            mod = max(-24.0, min(14.0, ours * 1.8 - nearfoe * 4.5))
            if nearfoe and cost >= 15:
                mod -= min(28.0, epow * 0.85)
            if remain < cost * 2:
                mod -= 24.0
            if cost <= 12:
                mod += 16.0
            if s < 110 and cost >= 22 and eco_gap < 1.8:
                # 黃金速狗期：壓低高兵中立城，全力把兵砸到對面臉上
                mod -= 26.0
            elif s >= 125 and nearfoe == 0:
                # 速狗轉營運期：沒一波捅穿就果斷補城！
                if ownprod == 1 and (in_lead or eco_gap >= 0.4 or s >= 145):
                    mod += 10.0
                elif s >= 165 and eco_gap >= 0.8:
                    mod += 8.0
            if eco_gap >= 1.1 and nearfoe <= 1:
                mod += min(14.0, eco_gap * 2.4)
            city_mod[t] = mod

        opposition = [0] * n
        for i in enemies:
            if not vis[i]:
                continue
            f_e = a[i] - 1
            for j in nb[i]:
                if f_e > opposition[j]:
                    opposition[j] = f_e

        rich = aa > 1.25 * (ae + 5)
        for i in friends:
            f = available[i]
            if not f:
                continue
            for j in nb[i]:
                if j == king or j == g:
                    continue
                guard = a[j]
                rest = f + (guard if own[j] == m else -guard)
                hostile = opposition[j]
                fee = 0.0
                if hostile >= rest > 0 and k[j] == 2 and own[j] == -1 and guard >= 10:
                    other_f = max((available[x] for x in nb[j] if x != i), default=0)
                    if other_f < hostile - rest + 2:
                        fee += 34.0 + min(24.0, guard * 0.5)
                if own[j] != m and hostile >= rest > 0 and f >= 6:
                    fee += (0.72 if rich else 1.0) * (1.0 if s % 2 == m else 0.45) * min(18.0, 3.0 + f * 0.56)
                if own[j] == e and k[j] not in (2, 3) and s - self.last_flip[j] < 12:
                    fee += min(13.0, max(0, self.churn[j] - 1) * 3.0)
                if king >= 0 and i in nb[king] and j not in nb[king] and j != king and f >= 4 and k[j] != 2:
                    if any(own[x] == m and x != i and a[x] >= 3 for x in nb[king]):
                        fee += 24.0
                    elif a[king] <= f + 10:
                        fee += 14.0
                if fee:
                    penalties[(i, j)] = fee

        # =====================================================================
        # 4. 【兩步連擊王城斬首 + 夾擊斬首】
        # =====================================================================
        if king >= 0 and vis[king]:
            if s % 2 != m:
                gain_k = int((s + 1) % 2 == 0) + int((s + 1) % 50 == 0)
                support_e = max((a[b] - 1 for b in nb[king] if own[b] == e), default=0)
                for j in nb[king]:
                    if k[j] in (1, -2):
                        continue
                    for i in nb[j]:
                        if own[i] != m or i == king or a[i] < 2:
                            continue
                        f = a[i] - 1
                        left = f + (a[j] if own[j] == m else -a[j])
                        if left <= 0:
                            continue
                        inc = int((s + 1) % 2 == 0 and k[j] in (2, 3)) + int((s + 1) % 50 == 0)
                        margin = left + inc - 1 - a[king] - gain_k
                        if margin <= 0:
                            continue
                        remote = max((a[z] - 1 for z in nb[i] if own[z] == e and z != king), default=0)
                        if remote >= a[i] - 1:
                            continue
                        sc = 252.0 if margin > max(support_e, remote) else 212.0 + min(15.0, margin * 0.5)
                        offer(sc, i, j, False, king)

            adj_k = sorted(((available[i], i) for i in nb[king] if own[i] == m and available[i] > 0), reverse=True)
            if len(adj_k) >= 2 and adj_k[0][0] + adj_k[1][0] > a[king] + 2:
                guard_e = max((a[j] - 1 for j in nb[king] if own[j] == e), default=0)
                if sum(x[0] for x in adj_k) > a[king] + max(2, guard_e):
                    send(214.0, adj_k[0][1], king, king)

        # =====================================================================
        # 5. 【核心修正 2：完整回防、敵道攔截 (hop + eta) 與守城】
        # =====================================================================
        last = self.prev
        if threats:
            for force, d, t in threats:
                if force < a[g] - 2 or d > 8:
                    continue
                for i in nb[t]:
                    if own[i] == m and a[i] - 1 > cnt[t] and vis[t]:
                        if not (i == g and any(u != t and dd <= 3 and ff >= 3 for ff, dd, u in threats)):
                            offer(228.0 - 5.0 * d + min(22.0, force), i, t, False, g)
                for i in friends:
                    if i == g or dh[i] > min(8, d + 1):
                        continue
                    for j in nb[i]:
                        if dh[j] >= dh[i] or own[j] != m:
                            continue
                        val = a[i] - dh[i]
                        if val <= 0:
                            continue
                        urg = (174.0 if d <= 3 else 112.0) - 5.0 * d
                        if force < a[g]:
                            urg -= 28.0
                        sc = urg + min(36.0, val * 1.5) - 6.0 * dh[i]
                        if j == g and d == 1:
                            sc += 72.0
                        send(sc, i, j, g)

        if threats or (s - self.last_approach < 28 and a[g] < self.near_peak * 0.82):
            horizon = 10
            severity = 0.0
            for force, d, t in threats:
                if d > 14:
                    continue
                gap = force - a[g]
                if gap >= -max(4.0, force * 0.27):
                    severity = max(severity, (122.0 if d <= 5 else 100.0) + min(32.0, max(0.0, gap)) - max(0, d - 5) * 2.0)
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
                                val = (138.0 if d <= 6 or gap >= 2 else 100.0) + min(30.0, cnt[t]) - (0.0 if s % 2 == m else 14.0)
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
                        send(val, i, j, g)

            # 提前攔截敵軍行進路線，截斷其沿途吸兵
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
                        dist_l, ord_l = self._field([line], blocked, eta)
                        val_l = [-INF] * n
                        val_l[line] = 0
                        for x in ord_l[1:]:
                            rx = dist_l[x]
                            hi = -INF
                            via = -1
                            for y in nb[x]:
                                if dist_l[y] != rx - 1:
                                    continue
                                est = val_l[y] + (a[y] if own[y] == m else -a[y]) - 1
                                if est > hi:
                                    hi = est
                                    via = y
                            val_l[x] = hi
                            if x == g or own[x] != m or via < 0 or available[x] < 3:
                                continue
                            deliver = available[x] + hi
                            if deliver < max(4, cnt[t] * 0.42):
                                continue
                            if own[via] != m and available[x] <= a[via]:
                                continue
                            sc = (142.0 if force >= a[g] - 1 else 110.0) + min(22.0, deliver * 0.48) - rx * 3.0 - eta * 0.6
                            if own[line] == e:
                                sc += 7.0
                            if last == (via, x):
                                sc -= 21.0
                            send(sc, x, via, g)

            if s - self.last_approach < 28 and a[g] < self.near_peak * 0.82:
                severity = max(severity, 86.0 + min(18.0, self.near_peak * 0.82 - a[g]))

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
                    send(sc, i, via, g)

        # 守城：保衛自家產兵城市
        for t in cities:
            if own[t] != m or opposition[t] <= 0:
                continue
            atk = opposition[t]
            if atk < a[t] - 2:
                continue
            for i in nb[t]:
                if own[i] != m or available[i] < 2:
                    continue
                after = a[t] + available[i]
                if after < atk:
                    continue
                sc = 132.0 + min(15.0, atk * 0.25) - min(10.0, max(0, after - atk) * 0.1)
                if i == g and threats:
                    sc -= 28.0
                send(sc, i, t, t)

        mt_only = bytearray(n)
        mt_cnt = 0
        for i in range(n):
            if k[i] == 1 or k[i] == -2:
                mt_only[i] = 1
                mt_cnt += 1
        if mt_cnt != self.mt_count:
            self.mt_count = mt_cnt
            self.cone_dists.clear()

        # =====================================================================
        # 6. 【真・合法迷霧候選場 + 純淨光錐消去 (Light-Cone Pruning)】
        # =====================================================================
        frontier = [i for i in range(n) if not blocked[i] and own[i] != m and any(own[j] == m for j in nb[i])]
        df, _ = self._field(frontier, blocked)
        enemy_sight = any(who[i] == e for i in enemies) or king >= 0
        enemy_marks = [i for i in range(n) if who[i] == e and not blocked[i] and (s - seen[i] < 85 or i == king)]
        ever_e_cells = [i for i in range(n) if self.ever_enemy[i] and not blocked[i]]
        de_src = [king] if king >= 0 else (enemy_marks if enemy_marks else ever_e_cells)
        de, _ = self._field(de_src, blocked) if de_src else ([INF] * n, [])

        bits, rmask = self.bits, self.rmask
        cand_mask = 0
        hot_cand_mask = 0
        guesses = set()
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
            # 純淨光錐消去：繞山 BFS 距離 > 首見步數 + 1 的格必然不可能是敵王（零誤刪、零扭曲）
            if self.cone_events and legal_cands:
                cone_arrays = []
                for ct, cs in self.cone_events[:8]:
                    cd = self.cone_dists.get(ct)
                    if cd is None:
                        cd, _ = self._field([ct], mt_only, limit=max(1, cs + 2))
                        self.cone_dists[ct] = cd
                    cone_arrays.append((cd, cs))
                cone_filtered = [i for i in legal_cands if all(cd[i] <= cs + 1 for cd, cs in cone_arrays)]
                if cone_filtered:
                    legal_cands = cone_filtered

            num_cands = len(legal_cands)
            for i in legal_cands:
                cand_mask |= bits[i]

            if legal_cands:
                back_seeds = [i for i in range(n) if self.ever_enemy[i] and not blocked[i] and not is_mine[i]]
                if not back_seeds:
                    back_seeds = enemy_marks
                de_back, _ = self._field_avoid(back_seeds, blocked, is_mine) if back_seeds else ([INF] * n, [])

                earliest_coords = []
                if ever_e_cells:
                    earliest = sorted(ever_e_cells, key=lambda x: self.first_enemy_step[x])[:4]
                    earliest_coords = [divmod(x, w) for x in earliest]

                has_e_info = bool(de_src)
                far_r, far_c = (h - 1) - gr, (w - 1) - gc

                scored_cands = []
                for i in legal_cands:
                    ir, ic = divmod(i, w)
                    ring_c = nbits(rmask[i] & cand_mask)
                    if has_e_info:
                        bd = de_back[i]
                        sc = (48.0 - min(24, bd) * 2.15) if bd < INF else -10.0
                        sc -= min(24, de[i]) * 1.15
                        if earliest_coords:
                            ed = min(abs(ir - er) + abs(ic - ec) for er, ec in earliest_coords)
                            sc -= min(24, ed) * 0.72
                        sc += min(32, dh[i]) * 0.35 + ring_c * 1.65
                    else:
                        d_far = abs(ir - far_r) + abs(ic - far_c)
                        sc = min(32, dh[i]) * 0.60 + ring_c * 1.90 - d_far * 0.14
                    if i == self.scout_goal:
                        sc += 4.0
                    scored_cands.append((sc, i))

                scored_cands.sort(reverse=True)
                self.scout_goal = scored_cands[0][1]

                hot_n = max(6, (num_cands + 2) // 3)
                for _, ci in scored_cands[:hot_n]:
                    hot_cand_mask |= bits[ci]

                picked_cands = []
                for _, t in scored_cands:
                    if len(picked_cands) >= 2:
                        break
                    tr, tc = divmod(t, w)
                    if all(abs(tr - u // w) + abs(tc - u % w) > 4 for u in picked_cands):
                        cands_q = [u for u in self.ring[t] if not blocked[u] and own[u] != m and dh[u] < INF]
                        if not cands_q:
                            continue
                        q = max(
                            cands_q,
                            key=lambda u: nbits(rmask[u] & cand_mask) * 2.2 - dh[u] * 0.55 - (min(22, cnt[u]) * 0.75 if who[u] == e else 0.0)
                        )
                        picked_cands.append(t)
                        guesses.add(q)
                        hunt_targets.append((q, t))

        # =====================================================================
        # 7. 【快取計畫延續：group_plan (開圖即轉火) 與 orders】
        # =====================================================================
        group = ()
        group_target = -1
        group_cand = -1
        group_mode = ''
        if self.group_plan and s - self.group_started <= 28:
            aa_i, bb_i = self.group_plan[0]
            tt = self.group_goal
            cc_i = self.group_cand
            mode = self.group_mode
            valid = (
                own[aa_i] == m and available[aa_i] > 0
                and bb_i in nb[aa_i]
                and ter[bb_i] not in (1, -2)
                and (not blocked[bb_i] or bb_i == tt)
            )
            if valid and own[bb_i] != m and available[aa_i] <= a[bb_i]:
                valid = False
            if valid and mode == 'rush' and (king >= 0 or (cc_i >= 0 and seen[cc_i] >= 0)):
                valid = False
            if valid and own[tt] == m:
                valid = False
            if valid and mode == 'city' and who[tt] == -1 and city_mod.get(tt, 0) < -16:
                valid = False
            if valid:
                val = self.group_value + 8.0
                if val > best:
                    send(val, aa_i, bb_i, tt)
                    if action and action[:2] == (aa_i, bb_i) and chosen == tt:
                        group = self.group_plan
                        group_target = tt
                        group_cand = cc_i
                        group_mode = mode
            else:
                self.group_plan = ()

        if self.orders and s - self.ord_time <= 12:
            route = self.orders
            t = self.ord_goal
            if len(route) >= 2 and own[route[0]] == m and own[t] != m and (t == king or t in guesses or k[t] == 2):
                ii, jj = route[:2]
                pwr = available[ii]
                okay = pwr > 0 and jj in nb[ii] and ter[jj] not in (1, -2)
                if okay:
                    for pos, x in enumerate(route[1:]):
                        if pos:
                            pwr -= 1
                        pwr += (a[x] if own[x] == m else -(cnt[x] if (who[x] == e or k[x] == 2) else 0))
                        if pwr <= 0:
                            okay = False
                            break
                if okay:
                    val = self.ord_val + 4.0
                    if val > best:
                        send(val, ii, jj, t)
                        if chosen == t and action and action[:2] == (ii, jj):
                            next_order = route
                            next_goal = t

        # =====================================================================
        # 8. 【核心修正 3：12D 捲狗爆發 + 快攻失敗無縫轉城/營運止損】
        # =====================================================================
        pressure = any(d <= 4 and f >= max(4, a[g] - 3) for f, d, _ in threats)
        should_plan_group = (
            not group
            and not pressure
            and best < 195.0
            and (
                (50 <= s <= 125 and (s % 2 == 0 or s == 50))
                or (king >= 0 and s % 2 == 0)
                or (s % 4 == 0)
                or (self.open_window >= s and s % 2 == 0)
                or (king < 0 and (in_lead or num_cands <= 45) and s % 2 == 0)
            )
        )
        if should_plan_group:
            jobs = []
            if king >= 0:
                k_fort = cnt[king] + (min(18, (s - seen[king]) // 2) if not vis[king] else 0)
                jobs.append((king, -1, 'king', k_fort, 0.0))

            # 極致速狗：s=50..108 零煞車全軍壓上；光錐鎖定 (de_src 且候選格縮小) 再疊加鎖頭爆發直搗黃龍！
            if king < 0 and hunt_targets and (
                blitz_phase or in_lead or num_cands <= 50
            ):
                r_bonus = 0.0
                if 50 <= s <= 108:
                    r_bonus += 22.0
                elif s <= 130 and de_src and num_cands <= 38:
                    r_bonus += 10.0
                elif s <= 125 and not in_lead:
                    r_bonus -= 10.0
                if self.open_window >= s:
                    r_bonus += 14.0
                if army_lead >= 8:
                    r_bonus += min(14.0, army_lead * 0.38)
                if num_cands <= 45:
                    r_bonus += min(24.0, 420.0 / max(10, num_cands))
                if de_src:
                    r_bonus += 8.0
                for idx_h, (q_tile, c_tile) in enumerate(hunt_targets):
                    jobs.append((q_tile, c_tile, 'rush', max(1, cnt[q_tile]), r_bonus - idx_h * 4.0))

            # 安全吃城（s >= 120 起自然與掃王、擴張公平競價）
            city_jobs = []
            for t in cities:
                if who[t] == m:
                    continue
                mod = city_mod.get(t, 0.0) if who[t] == -1 else 18.0
                if mod <= -14.0:
                    continue
                near = min((dh[j] for j in nb[t]), default=INF)
                if near >= INF:
                    continue
                rt = mod - cnt[t] * 0.25 - min(40, near) * 0.65
                city_jobs.append((rt, t, mod))
            for _, t, mod in sorted(city_jobs, reverse=True)[:2]:
                jobs.append((t, -1, 'city', cnt[t], mod))

            for t, c_tile, mode, fort, bonus in jobs:
                val, seq = self._formation(
                    t, mode, fort, bonus, s, own, a, who, cnt,
                    available, halves, blocked, dh, reserve, aa
                )
                if not seq or val <= best:
                    continue
                aa_i, bb_i = seq[0]
                if own[aa_i] != m or available[aa_i] <= 0:
                    continue
                if own[bb_i] != m and available[aa_i] <= a[bb_i]:
                    continue
                send(val, aa_i, bb_i, t)
                if action and action[:2] == (aa_i, bb_i) and chosen == t:
                    group = seq
                    group_target = t
                    group_cand = c_tile
                    group_mode = mode

        # =====================================================================
        # 9. 【反向精算進攻路徑：沿途順吸自家兵直接斬首、破霧或吃城】
        # =====================================================================
        strategic = []
        if king >= 0:
            strategic.append((king, True))
        for t in sorted((t for t in cities if who[t] != m), key=lambda x: abs(x // w - gr) + abs(x % w - gc))[:3]:
            strategic.append((t, False))
        for q in guesses:
            strategic.append((q, False))

        highest = max(a[i] for i in friends)
        for t, is_king in strategic:
            is_guess = (t in guesses)
            fort = (max(1, cnt[t]) if is_guess else cnt[t]) + (min(14, (s - seen[t]) // 2) if (is_king and not vis[t]) else 0)
            front_d = min((abs(t // w - i // w) + abs(t % w - i % w) for i in owned), default=99)
            if not is_king and not is_guess and (front_d > 6 or (highest < fort * 0.45 and s < 110) or remain < 30):
                continue
            if (is_king or is_guess) and front_d > 20:
                continue

            cap = 18 if (is_king or is_guess) else 12
            states = [(t, fort + 1, 1 << t, (t,))]
            local_best = -1000.0
            for depth in range(1, cap + 1):
                nodes = {}
                for j, need, mask, trail in states:
                    for i in nb[j]:
                        if (mask >> i) & 1 or blocked[i]:
                            continue
                        if own[i] == m:
                            excess = available[i] - need
                            if excess >= 0:
                                if is_king:
                                    rating = 200.0 - 3.0 * depth + min(18.0, excess * 0.25)
                                    if depth > 1 and excess < depth * 0.6:
                                        rating -= 24.0
                                    if depth == 2 and s % 2 != m:
                                        rating += 18.0
                                elif is_guess:
                                    base_g = 166.0 if num_cands <= 16 else (138.0 if num_cands <= 40 else (120.0 if (50 <= s <= 105 and de_src) else 108.0))
                                    if in_lead:
                                        base_g += 10.0
                                    if self.open_window >= s:
                                        base_g += 12.0
                                    rating = base_g - depth * 2.2 + min(16.0, excess * 0.58)
                                else:
                                    rating = (148.0 if who[t] == e else 114.0 + city_mod.get(t, 0.0)) - 3.2 * depth + min(9.0, excess * 0.22)
                                    if remain < 150 and who[t] != e:
                                        rating -= 26.0
                                if t == self.focus:
                                    rating += 3.0
                                if last == (j, i):
                                    rating -= 16.0
                                if depth > 1 and own[j] != m and any(own[b] == e and a[b] > available[i] - a[j] + 1 for b in nb[j]):
                                    rating -= 18.0
                                if rating > best:
                                    send(rating, i, j, t)
                                    if chosen == t and action and action[:2] == (i, j):
                                        next_order = (i,) + trail
                                        next_goal = t
                                if rating > local_best:
                                    local_best = rating
                            if i == g and reserve >= 3:
                                nxt_need = max(1, need + reserve - a[i] + 2)
                            else:
                                nxt_need = max(1, need + 1 - a[i])
                        else:
                            cost = cnt[i] if (who[i] == e or k[i] == 2) else 0
                            nxt_need = need + cost + 1
                        old = nodes.get(i)
                        if old is None or old[0] > nxt_need:
                            nodes[i] = (nxt_need, mask | (1 << i), (i,) + trail)
                if not nodes:
                    break
                if local_best > (178.0 if is_king else 110.0) and depth >= 3:
                    break
                if len(nodes) > 20:
                    keys = sorted(
                        nodes,
                        key=lambda x: nodes[x][0] + (0 if own[x] == m else 3) + 0.25 * (abs(x // w - gr) + abs(x % w - gc))
                    )[:20]
                else:
                    keys = nodes
                states = [(x, nodes[x][0], nodes[x][1], nodes[x][2]) for x in keys]

        # =====================================================================
        # 10. 【10 步純合法候選格 Bitmask 掃霧突襲 (Candidate-Only Raid)】
        # =====================================================================
        cached_raid = False
        if len(self.raid) >= 2 and 0 < s - self.raid_at <= 3:
            ii, jj = self.raid[:2]
            if own[ii] == m and available[ii] > 0 and jj in nb[ii] and ter[jj] not in (1, -2):
                if own[jj] == m or available[ii] > a[jj]:
                    if not (ii == g and threats):
                        send(self.raid_priority - 1.0, ii, jj, -2)
                        cached_raid = True

        if not cached_raid and best < 185.0:
            ring_cand = [mask & cand_mask for mask in rmask] if king < 0 else [0] * n

            src_scores = []
            for i in friends:
                f = available[i]
                if f < 2:
                    continue
                toward = min(20, de[i]) if de_src else min(16, df[i])
                rt = min(32, f) * 0.88 - min(16, df[i]) * 1.18 - toward * 0.46
                if last and last[1] == i:
                    rt += 5.0
                if i == g and reserve > 2:
                    rt -= 4.0
                src_scores.append((rt, i))
            src_scores.sort(reverse=True)
            sources = [i for _, i in src_scores[:8]]
            if king >= 0:
                for i in sorted(friends, key=lambda x: de[x])[:2]:
                    if available[i] > 1 and i not in sources:
                        sources.append(i)

            sea = bool(de_src)
            if king < 0:
                fog_w = 1.75 if sea else 1.05
                if in_lead:
                    fog_w += 0.45
                if s > 150:
                    fog_w += 0.35
                if num_cands <= 35:
                    fog_w += 0.55
            else:
                fog_w = 0.08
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
                        ally = (own[j] == m)
                        is_foe = (who[j] == e)
                        guard = a[j] if vis[j] else (cnt[j] if (is_foe or k[j] == 2) else 0)
                        left = f + (a[j] if ally else -guard)
                        if left <= 0:
                            continue
                        if ally:
                            gain = -0.65 + min(6.2, (a[j] - 1) * 0.28)
                            if j == g and reserve >= 3:
                                gain -= 7.0
                        else:
                            gain = 5.8 if is_foe else 2.5
                            if is_foe:
                                gain += min(7.5, guard * 0.32)
                            if k[j] == 2:
                                gain += (30.0 if is_foe else (18.0 + min(8.0, max(-12.0, city_mod.get(j, 0.0) * 0.5)))) - min(13.0, guard * 0.18)
                            if j == king:
                                gain += 135.0
                        light = ring_cand[j] & ~saw
                        if light:
                            gain += fog_w * (nbits(light) * 1.30 + nbits(light & hot_cand_mask) * 2.20)
                        if king >= 0:
                            if de[j] < de[i]:
                                gain += 3.0 if de[j] >= 3 else 4.5
                            elif de[j] > de[i]:
                                gain -= 1.5
                        elif de_src and de[i] < INF:
                            if de[j] < de[i]:
                                gain += 1.4
                        if opposition[j] >= left and not ally and dep < 4:
                            pen_mult = 0.42 if (first and s % 2 != m) else 0.62
                            gain -= min(11.0, left * pen_mult) * (1.0 if dep < 2 else 0.58)
                        if first:
                            if last == (j, i):
                                gain -= 8.0
                            if i == g and s > 35:
                                gain -= 3.0 if not threats else 7.0
                        nv = val + gain * gamma
                        np = path + (j,)
                        rank = nv + min(24, left) * 0.22
                        merit = 41.0 + nv * 0.94
                        if king >= 0 and j == king and left > dep * 0.5:
                            merit = 224.0 - dep * 3.0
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
                wave = sorted(front.values(), reverse=True)[:24]

            if sel_path:
                i, j = sel_path[:2]
                if not (king >= 0 and sel_path[-1] == king):
                    cap_sc = 144.0 if sea else 104.0
                    if king < 0 and (in_lead or num_cands <= 35):
                        cap_sc += 12.0
                    if self.open_window >= s:
                        cap_sc += 12.0
                    win_sc = min(cap_sc, win_sc)
                if win_sc > best:
                    self.raid = sel_path
                    self.raid_at = s
                    self.raid_priority = win_sc
                send(win_sc, i, j, -2)

        # =====================================================================
        # 11. 【補回 5 步連擊擴張 Beam Search + 單步戰術擴張 + 結算衝刺】
        # =====================================================================
        until_pulse = 50 - (s % 50)
        is_pulse_rush = (until_pulse <= 9) or (remain <= 90)

        for i in friends:
            f = available[i]
            if not f:
                continue
            for j in nb[i]:
                if k[j] in (1, -2):
                    continue
                back = (last == (j, i))
                if own[j] == m:
                    if df[j] < df[i] and f >= 2:
                        sc = 28.0 + min(15.0, f * 0.48) - min(18.0, df[j] * 1.8) + min(6.0, a[j] * 0.2)
                        if de[j] < de[i] and f >= 6:
                            sc += 6.0
                        if back:
                            sc -= 26.0
                        if i == g or k[i] == 2:
                            sc -= 4.0
                        send(sc, i, j)
                    continue
                if f <= a[j]:
                    continue
                foe = (own[j] == e)
                scouts = nbits(rmask[j] & cand_mask) if king < 0 else sum(1 for x in self.ring[j] if seen[x] < 0)
                onward = sum(1 for x in nb[j] if not blocked[x] and own[x] != m)
                sc = 46.0 + min(4, onward) * 1.6 + scouts * (3.0 if king < 0 else 0.5)
                if foe:
                    sc += 22.0 + min(18.0, a[j] * 1.45)
                if k[j] == 2:
                    sc += 86.0 if foe else (62.0 + city_mod.get(j, 0.0))
                if de[j] < de[i] and f >= 5:
                    sc += 7.0
                if not enemy_sight and dh[j] < INF:
                    sc += min(9.0, dh[j] * 0.55)
                if opposition[j] > f - a[j] + 1:
                    sc -= min(17.0, f * 0.8)
                if f > 5 and onward == 0:
                    sc -= 8.0
                if is_pulse_rush:
                    sc += 26.0 if foe else 18.0
                if remain <= 25:
                    sc += 48.0 if foe else 36.0
                send(sc, i, j)

        if best < 155.0:
            ranks = []
            for i in friends:
                f = available[i]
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
                    if blocked[j] or (own[j] != m and available[i] <= a[j]):
                        continue
                    wave_e.append((i, j, j, available[i], 1 << i, 0.0))
            scale = (1.0, 0.82, 0.67, 0.55, 0.45)
            max_sc = {}
            for l in range(5):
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
                        sc_cnt = nbits(rmask[j] & cand_mask) if (l < 2 and king < 0) else 0
                        gn = 13.5 + (7.8 if own[j] == e else 0.0) + min(4, sc_cnt) * 0.75
                        if k[j] == 2:
                            gn += 15.0
                        if k[j] == 3:
                            gn += 110.0
                        if l < 2 and opposition[j] > rest:
                            gn -= min(10.0, rest * 0.6)
                    if l == 0:
                        if last == (j, start):
                            gn -= 6.0
                        if start == g and s >= 35:
                            gn -= 2.5
                    val += gn * scale[l]
                    key = (start, first)
                    if val > max_sc.get(key, -1000.0):
                        max_sc[key] = val
                    if l < 4 and rest >= 2:
                        nmask = used | (1 << j)
                        for x in nb[j]:
                            if (nmask >> x) & 1 or blocked[x]:
                                continue
                            if own[x] != m and rest - 1 <= a[x]:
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
                if is_pulse_rush and own[j] != m:
                    sc += 18.0
                if df[j] < df[i]:
                    sc += 1.5
                if de[j] < de[i] and available[i] >= 7:
                    sc += 3.5
                if own[j] == m and last == (j, i):
                    sc -= 11.0
                send(sc, i, j)

        # =====================================================================
        # 12. 【終極保險：先手防兩連擊覆寫 + 狀態更新】
        # =====================================================================
        checked = self._secure_action(s, k, own, a, action)
        if checked != action:
            action = checked
            chosen = -1
            group = ()
            next_order = ()
            self.group_plan = ()

        if action is None:
            self.focus = -1
            return None

        i, j, half = action
        if own[i] != m or a[i] < 2 or j not in nb[i] or ter[j] in (1, -2):
            return None

        if group and group[0] == (i, j) and chosen == group_target:
            if group != self.group_plan:
                self.group_started = s
                self.group_value = best
            self.group_plan = group[1:]
            self.group_goal = group_target
            self.group_cand = group_cand
            self.group_mode = group_mode
        elif self.group_plan and s - self.group_started > 12:
            self.group_plan = ()

        if next_order and next_order[:2] == (i, j) and next_goal == chosen:
            same = (self.orders == next_order)
            self.orders = next_order[1:]
            self.ord_goal = next_goal
            if not same:
                self.ord_time = s
                self.ord_val = best
        else:
            self.orders = ()

        self.focus = chosen
        if chosen == -2 and self.raid[:2] == (i, j):
            self.raid = self.raid[1:]
        else:
            self.raid = ()

        self.prev = (i, j)
        return self._result(i, j, half)
