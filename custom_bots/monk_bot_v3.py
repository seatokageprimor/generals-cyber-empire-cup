from collections import deque
import heapq

INF = 10**9
DIRS = (
    (-1, 0, 'U'),
    (0, 1, 'R'),
    (1, 0, 'D'),
    (0, -1, 'L'),
)
DIR_DELTA = {d: (dr, dc) for dr, dc, d in DIRS}


class Bot:
    """光頭僧侶 v3（瘋狂快攻・專剋 GPT.py 版）：
    1. 前 12 步不動，誘導 GPT.py 切進無 secure_action 的 ScoutOpening 並發呆到 step 28。
    2. 雙波重矛直插對角線遠角與敵軍跡象區，不浪費步數吃高兵中立城。
    3. 內建先後手兩步連擊斬首 (double-move kill) 與極簡致命回防。
    """

    def __init__(self, player_id, seed):
        self.pid = player_id
        self.enemy_pid = 1 - player_id
        self.seed = seed

        self.inited = False
        self.h = 0
        self.w = 0
        self.n = 0
        self.nb = ()
        self.di = ()
        self.ring = ()

        self.kind = []
        self.seen = []
        self.who = []
        self.cnt = []
        self.last_enemy_step = []

        self.home = -1
        self.king = -1
        self.prev = None
        self.scout_goal = -1
        self.recent = deque(maxlen=6)

    def _setup(self, h, w, gr, gc):
        self.h, self.w, self.n = h, w, h * w
        self.home = gr * w + gc
        nb, di, ring = [], [], []
        for i in range(self.n):
            r, c = divmod(i, w)
            ns, ds = [], {}
            for dr, dc, d in DIRS:
                nr, nc = r + dr, c + dc
                if 0 <= nr < h and 0 <= nc < w:
                    j = nr * w + nc
                    ns.append(j)
                    ds[j] = d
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

        self.kind = [-1] * self.n
        self.seen = [-1] * self.n
        self.who = [-1] * self.n
        self.cnt = [0] * self.n
        self.last_enemy_step = [-10000] * self.n
        self.inited = True

    def _bfs(self, starts, blocked, limit=10000):
        dist = [INF] * self.n
        q = list(starts)
        for x in q:
            dist[x] = 0
        head = 0
        while head < len(q):
            i = q[head]
            head += 1
            nd = dist[i] + 1
            if nd > limit:
                break
            for j in self.nb[i]:
                if dist[j] == INF and not blocked[j]:
                    dist[j] = nd
                    q.append(j)
        return dist, q

    def _dijkstra_rush(self, start, target, blocked, own, army):
        """找出最能沿路順便吸自家兵、並避開中立城與高兵敵格的快攻路徑。"""
        best = [1e18] * self.n
        parent = [-1] * self.n
        best[start] = 0.0
        pq = [(0.0, start)]
        while pq:
            cost, i = heapq.heappop(pq)
            if cost != best[i]:
                continue
            if i == target:
                break
            for j in self.nb[i]:
                if j != target and blocked[j]:
                    continue
                if j == target:
                    sc = 1.0
                elif own[j] == self.pid:
                    sc = max(0.15, 1.0 - min(0.85, (army[j] - 1) * 0.045))
                elif self.who[j] == self.enemy_pid:
                    ea = army[j] if self.seen[j] >= 0 else self.cnt[j]
                    sc = 1.35 + min(40, ea) * 0.14
                else:
                    sc = 1.25
                nc = cost + sc
                if nc < best[j]:
                    best[j] = nc
                    parent[j] = i
                    heapq.heappush(pq, (nc, j))
        if parent[target] < 0:
            return None
        path = []
        cur = target
        while cur >= 0:
            path.append(cur)
            cur = parent[cur]
        path.reverse()
        return path

    def _sim_net(self, path, own, army, vis, growth=0):
        cur = army[path[0]]
        last = len(path) - 1
        for idx in range(1, len(path)):
            j = path[idx]
            cur -= 1
            if cur <= 0:
                return -9999
            if own[j] == self.pid:
                cur += army[j]
            else:
                ea = army[j] if vis[j] else self.cnt[j]
                if idx == last:
                    ea += growth
                cur -= ea
                if cur <= 0:
                    return cur
        return cur

    def _res(self, i, j, half=False):
        self.prev = (i, j)
        self.recent.append((i, j))
        r, c = divmod(i, self.w)
        d = self.di[i][j]
        return (r, c, d, True) if half else (r, c, d)

    def move(self, obs):
        h, w = obs['height'], obs['width']
        if not self.inited:
            gr, gc = obs['my_general']
            self._setup(h, w, gr, gc)

        s = obs['step']
        m, e = self.pid, self.enemy_pid
        n, g = self.n, self.home
        own = [v for row in obs['owner'] for v in row]
        army = [v for row in obs['army'] for v in row]
        ter = [v for row in obs['terrain'] for v in row]
        vis = [v for row in obs['visible'] for v in row]

        eg = obs['enemy_general']
        if eg is not None:
            self.king = eg[0] * w + eg[1]

        blocked = bytearray(n)
        friends = []
        enemies = []
        owned = []

        for i in range(n):
            if vis[i]:
                self.kind[i] = ter[i]
                self.seen[i] = s
                self.who[i] = own[i]
                self.cnt[i] = army[i]
                if own[i] == e:
                    self.last_enemy_step[i] = s
            elif self.seen[i] < 0:
                self.kind[i] = ter[i]

            k = self.kind[i]
            if k == 1 or k == -2 or (k == 2 and self.who[i] == -1 and self.cnt[i] >= 12):
                blocked[i] = 1

            if own[i] == m:
                owned.append(i)
                if army[i] >= 2:
                    friends.append(i)
            elif own[i] == e:
                enemies.append(i)

        # ------------------------------------------------------------------
        # 0. 【誘餌開局】前 12 步蹲家，逼 GPT.py 在 s=12 判讀為快攻並鎖入 ScoutOpening
        #    (ScoutOpening 沒有 secure_action，且會等到 s=28 才動)
        # ------------------------------------------------------------------
        if s <= 12 and self.king < 0 and not enemies and len(owned) == 1:
            return None

        if not friends:
            return None

        king = self.king

        # ------------------------------------------------------------------
        # 1. 【直接斬首】敵王城在視野內且緊鄰可一擊收頭
        # ------------------------------------------------------------------
        if king >= 0 and vis[king]:
            for i in self.nb[king]:
                if own[i] == m and army[i] - 1 > army[king]:
                    return self._res(i, king)

        # ------------------------------------------------------------------
        # 2. 【先後手兩步連擊斬首】當我們這步後動、下一步先動 (s % 2 != m)
        #    直接貼臉敵王城，下一拍在對方反應前斬首（專剋無 secure_action）
        # ------------------------------------------------------------------
        if king >= 0 and vis[king] and s % 2 != m:
            gain_k = int((s + 1) % 2 == 0) + int((s + 1) % 50 == 0)
            for j in self.nb[king]:
                if self.kind[j] in (1, -2):
                    continue
                for i in self.nb[j]:
                    if own[i] != m or i == king or army[i] < 2:
                        continue
                    f = army[i] - 1
                    left = f + (army[j] if own[j] == m else -army[j])
                    if left <= 0:
                        continue
                    inc = int((s + 1) % 2 == 0 and self.kind[j] in (2, 3)) + int((s + 1) % 50 == 0)
                    if left + inc - 1 > army[king] + gain_k:
                        return self._res(i, j)

        # ------------------------------------------------------------------
        # 3. 【極簡致命回防】只有敵軍真能威脅我王城時才回援，其餘照樣對拆
        # ------------------------------------------------------------------
        dh, _ = self._bfs([g], blocked, limit=12)
        if enemies:
            fatal = []
            for t in enemies:
                d = dh[t]
                if d <= 5 and army[t] >= max(3, army[g] + d // 2 - 1):
                    fatal.append((d, -army[t], t))
            if fatal:
                fatal.sort()
                d, _, t = fatal[0]
                for i in self.nb[t]:
                    if own[i] == m and army[i] - 1 > army[t]:
                        if i == g or d <= 3:
                            return self._res(i, t)
                helpers = [
                    i for i in friends
                    if i != g and 1 <= dh[i] <= d + 1
                ]
                if helpers:
                    helpers.sort(key=lambda i: (dh[i], -army[i]))
                    for i in helpers[:3]:
                        for j in self.nb[i]:
                            if own[j] == m and dh[j] < dh[i]:
                                return self._res(i, j)

        # ------------------------------------------------------------------
        # 4. 【多步精算斬首】已知敵王城，找最快算得贏的主力直接衝進去
        # ------------------------------------------------------------------
        if king >= 0:
            est_k = army[king] if vis[king] else self.cnt[king] + min(24, max(0, s - self.seen[king]) // 2)
            top = sorted(friends, key=lambda i: army[i], reverse=True)[:5]
            best_kill = None
            best_len = INF
            for sp in top:
                if army[sp] < 4:
                    continue
                path = self._dijkstra_rush(sp, king, blocked, own, army)
                if path and 2 <= len(path) <= 26:
                    growth = len(path) // 2 + 1
                    if self._sim_net(path, own, army, vis, growth=growth) >= 1:
                        if len(path) < best_len:
                            best_len = len(path)
                            best_kill = (path[0], path[1])
            if best_kill is not None:
                return self._res(best_kill[0], best_kill[1])

            spear = max(
                (i for i in friends if i != g or army[g] >= 12),
                key=lambda i: army[i],
                default=friends[0]
            )
            if spear != g or army[g] >= max(10, est_k // 2 + 4):
                path = self._dijkstra_rush(spear, king, blocked, own, army)
                if path and len(path) >= 2:
                    i, j = path[0], path[1]
                    if own[j] == m or army[i] - 1 > army[j]:
                        half = (i == g and army[g] >= 16 and s < 140)
                        return self._res(i, j, half=half)

        # ------------------------------------------------------------------
        # 5. 【瘋狂快攻偵察】敵王城未知時，推算最可能的遠角／敵後座標，單矛直插
        # ------------------------------------------------------------------
        recent_e = [i for i in range(n) if self.last_enemy_step[i] >= s - 100]
        target = -1
        if recent_e:
            best_s = -1e18
            for i in range(n):
                if blocked[i] or self.seen[i] >= 0:
                    continue
                if dh[i] >= INF:
                    continue
                ir, ic = divmod(i, w)
                min_ed = min(abs(ir - e_i // w) + abs(ic - e_i % w) for e_i in recent_e)
                unseen_r = sum(self.seen[x] < 0 and self.kind[x] == -1 for x in self.ring[i])
                sc = dh[i] * 1.1 - min_ed * 2.4 + unseen_r * 0.9
                if i == self.scout_goal:
                    sc += 3.0
                if sc > best_s:
                    best_s = sc
                    target = i
        else:
            gr, gc = divmod(g, w)
            tr = (h - 1) - gr
            tc = (w - 1) - gc
            best_s = -1e18
            for i in range(n):
                if blocked[i] or self.seen[i] >= 0 or dh[i] >= INF:
                    continue
                ir, ic = divmod(i, w)
                d_corner = abs(ir - tr) + abs(ic - tc)
                unseen_r = sum(self.seen[x] < 0 and self.kind[x] == -1 for x in self.ring[i])
                sc = -d_corner * 1.8 + dh[i] * 0.35 + unseen_r * 0.7
                if i == self.scout_goal:
                    sc += 3.0
                if sc > best_s:
                    best_s = sc
                    target = i

        if target >= 0:
            self.scout_goal = target

        # ------------------------------------------------------------------
        # 6. 【快攻推進】優先把正在外面的矛頭繼續往前刺；其次從王城放出新一波重矛
        # ------------------------------------------------------------------
        best_mv = None
        best_score = -1e18

        for i in friends:
            a = army[i]
            f = a - 1
            is_gen = (i == g)
            if is_gen and 13 <= s <= 24 and len(owned) >= 2 and a < 10:
                continue
            for j in self.nb[i]:
                if self.kind[j] in (1, -2):
                    continue
                if self.kind[j] == 2 and self.who[j] == -1 and self.cnt[j] >= 12:
                    continue
                if own[j] != m and f <= army[j]:
                    continue

                back = (self.prev == (j, i))
                sc = -1e18

                if own[j] != m:
                    unseen_nb = sum(self.seen[x] < 0 for x in self.ring[j])
                    foe = (own[j] == e)
                    sc = 100.0 + min(a, 30) * 1.8 + unseen_nb * 4.5 + (28.0 if foe else 0.0)
                    if foe:
                        sc += min(25.0, army[j] * 1.2)
                    if self.kind[j] == 2:
                        sc += 80.0 if foe else (55.0 if army[j] <= 8 else -20.0)
                    if target >= 0:
                        ir, ic = divmod(i, w)
                        jr, jc = divmod(j, w)
                        tr, tc = divmod(target, w)
                        if abs(jr - tr) + abs(jc - tc) < abs(ir - tr) + abs(ic - tc):
                            sc += 26.0
                    if dh[j] < INF and dh[i] < INF and dh[j] > dh[i]:
                        sc += 6.0
                else:
                    if f >= 2 and target >= 0:
                        ir, ic = divmod(i, w)
                        jr, jc = divmod(j, w)
                        tr, tc = divmod(target, w)
                        if abs(jr - tr) + abs(jc - tc) < abs(ir - tr) + abs(ic - tc):
                            sc = 35.0 + min(a, 30) * 1.4 + min(12.0, army[j] * 0.4)
                        else:
                            continue
                    else:
                        continue

                if back:
                    sc -= 40.0
                if is_gen and s >= 28 and a < 8:
                    sc -= 25.0
                if sc > best_score:
                    best_score = sc
                    best_mv = (i, j, is_gen and s >= 70 and a >= 18 and own[j] != e)

        if best_mv is not None:
            return self._res(best_mv[0], best_mv[1], half=best_mv[2])

        if target >= 0:
            spear = max(friends, key=lambda i: army[i])
            path = self._dijkstra_rush(spear, target, blocked, own, army)
            if path and len(path) >= 2:
                i, j = path[0], path[1]
                if own[j] == m or army[i] - 1 > army[j]:
                    return self._res(i, j)

        i = max(friends, key=lambda x: army[x])
        for j in self.nb[i]:
            if self.kind[j] not in (1, -2) and (own[j] == m or army[i] - 1 > army[j]):
                return self._res(i, j)
        return None
