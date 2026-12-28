#!/usr/bin/env python3
"""
hakimi_bot_v3.py — Grandmaster Tempo-Rush & Leaf-to-Root Tree-Sweep Bot by Hakimi.

Pure Python standard library, zero external I/O, zero peeking at opponent bots.
Core upgrades over v2:
1. Exact 50-step opening planner: multi-branch expansion from General hitting ~23-25 tiles
   before the step-50 global +1 bonus while sending Wave 1 deep toward enemy space.
2. Live score-delta telemetry (from obs["scores"]): detects when the enemy spends ~40-50
   troops capturing a neutral city in fog and immediately triggers an all-in punish window.
3. Posterior Candidate-General map: crosses off visited tiles, FOG_OBSTACLE (-2), and tiles
   violating the map generator's minimum General Manhattan distance; tracks deepest enemy sightings.
4. Priority-aware (step % 2) 1-step & 2-step double-move decapitation + exact fog king growth
   Dijkstra lethal pathfinder.
5. Leaf-to-Root BFS Feeder Tree gathering: cascades post-50-step troop surges from outer leaves
   into a single high-mass spearhead without fragmentation or ping-pong oscillation.
6. True BFS path-distance home defense + crown minimum garrison floor.
7. Adaptive mid-game neutral city conversion once an army cushion is established.
"""

from collections import deque
import heapq

EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1
INF = 10 ** 9

DIRS = (
    ("U", -1, 0),
    ("D", 1, 0),
    ("L", 0, -1),
    ("R", 0, 1),
)


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.enemy = 1 - player_id
        self.seed = seed

        self.inited = False
        self.H = 0
        self.W = 0
        self.N = 0
        self.min_gen_dist = 10
        self.home = -1
        self.king = -1

        self.nb = ()          # idx -> tuple of neighbor indices
        self.dir_to = ()      # idx -> dict {neighbor_idx: 'U'|'D'|'L'|'R'}
        self.ring = ()        # idx -> tuple of 3x3 neighborhood indices
        self.row_of = ()
        self.col_of = ()

        self.known_ter = []   # remembered terrain
        self.known_own = []   # last seen owner
        self.known_arm = []   # last seen army
        self.ever_seen = []   # bool: ever visible?
        self.seen_step = []   # step last visible
        self.enemy_touch = [] # step last seen owned by enemy

        self.first_enemy_contact = -1
        self.prev_enemy_army = 1
        self.prev_enemy_land = 1
        self.punish_until = -1
        self.est_enemy_cities = 0
        self.recent_moves = deque(maxlen=6)

    # ------------------------------------------------------------------
    # Geometry & Persistent Fog Memory
    # ------------------------------------------------------------------
    def _init_board(self, H, W, gr, gc):
        self.H, self.W, self.N = H, W, H * W
        self.home = gr * W + gc
        self.min_gen_dist = int((W + H) * 0.45)

        nb, dir_to, ring, rows, cols = [], [], [], [], []
        for idx in range(self.N):
            r, c = divmod(idx, W)
            rows.append(r)
            cols.append(c)
            ns = []
            dm = {}
            for d, dr, dc in DIRS:
                nr, nc = r + dr, c + dc
                if 0 <= nr < H and 0 <= nc < W:
                    j = nr * W + nc
                    ns.append(j)
                    dm[j] = d
            nb.append(tuple(ns))
            dir_to.append(dm)
            rg = []
            for rr in range(max(0, r - 1), min(H, r + 2)):
                for cc in range(max(0, c - 1), min(W, c + 2)):
                    rg.append(rr * W + cc)
            ring.append(tuple(rg))

        self.nb = tuple(nb)
        self.dir_to = tuple(dir_to)
        self.ring = tuple(ring)
        self.row_of = tuple(rows)
        self.col_of = tuple(cols)

        self.known_ter = [FOG] * self.N
        self.known_own = [NEUTRAL] * self.N
        self.known_arm = [0] * self.N
        self.ever_seen = [False] * self.N
        self.seen_step = [-1] * self.N
        self.enemy_touch = [-9999] * self.N
        self.inited = True

    def _passive_city_growth(self, s_from, s_to):
        """Exact passive troop growth of an unseen general/city from step s_from to s_to."""
        if s_to <= s_from:
            return 0
        # Even steps in (s_from, s_to]
        evens = (s_to // 2) - (s_from // 2)
        fifties = (s_to // 50) - (s_from // 50)
        return evens + fifties

    def _update_state(self, obs):
        H, W = obs["height"], obs["width"]
        gr, gc = obs["my_general"]
        if not self.inited or H != self.H or W != self.W:
            self._init_board(H, W, gr, gc)

        s = obs["step"]
        ter2d, own2d, arm2d, vis2d = obs["terrain"], obs["owner"], obs["army"], obs["visible"]
        own = [0] * self.N
        arm = [0] * self.N
        vis = [False] * self.N

        visible_combat_possible = False
        idx = 0
        for r in range(H):
            tr, orow, arow, vrow = ter2d[r], own2d[r], arm2d[r], vis2d[r]
            for c in range(W):
                v = vrow[c]
                t = tr[c]
                o = orow[c]
                a = arow[c]
                own[idx] = o
                arm[idx] = a
                vis[idx] = v
                if v:
                    self.ever_seen[idx] = True
                    self.seen_step[idx] = s
                    self.known_ter[idx] = t
                    self.known_own[idx] = o
                    self.known_arm[idx] = a
                    if o == self.enemy:
                        self.enemy_touch[idx] = s
                        if self.first_enemy_contact < 0:
                            self.first_enemy_contact = idx
                        for j in self.nb[idx]:
                            if own2d[self.row_of[j]][self.col_of[j]] == self.me:
                                visible_combat_possible = True
                else:
                    if not self.ever_seen[idx]:
                        self.known_ter[idx] = t  # FOG (-1) or FOG_OBSTACLE (-2)
                idx += 1

        eg = obs["enemy_general"]
        if eg is not None:
            self.king = eg[0] * W + eg[1]
            self.known_ter[self.king] = GENERAL
            self.known_own[self.king] = self.enemy

        # Telemetry from global scores
        scores = obs["scores"]
        e_land = scores[self.enemy]["land"]
        e_army = scores[self.enemy]["army"]
        if s > 0:
            da = e_army - self.prev_enemy_army
            dl = e_land - self.prev_enemy_land
            # Detect fog neutral-city capture: huge sudden army drop without combat with us
            if da <= -18 and not visible_combat_possible:
                self.punish_until = max(self.punish_until, s + 90)
                self.est_enemy_cities += 1
            elif s % 2 == 0 and s % 50 != 0 and not visible_combat_possible and dl >= 0 and 1 <= da <= 12:
                self.est_enemy_cities = max(self.est_enemy_cities, da - 1)
        self.prev_enemy_army = e_army
        self.prev_enemy_land = e_land

        return own, arm, vis

    # ------------------------------------------------------------------
    # Graph Primitives (1D flat arrays, < 0.2 ms per call)
    # ------------------------------------------------------------------
    def _bfs_dist(self, sources, blocked, max_d=INF):
        dist = [INF] * self.N
        q = deque()
        for src in sources:
            if 0 <= src < self.N and dist[src] == INF:
                dist[src] = 0
                q.append(src)
        nb = self.nb
        while q:
            u = q.popleft()
            nd = dist[u] + 1
            if nd > max_d:
                continue
            for v in nb[u]:
                if dist[v] == INF and not blocked[v]:
                    dist[v] = nd
                    q.append(v)
        return dist

    def _dijkstra_to_target(self, target, blocked, own, arm, vis, s):
        """Reverse Dijkstra from target: returns (cost_to_target, next_hop_toward_target)."""
        best = [1e18] * self.N
        nxt = [-1] * self.N
        best[target] = 0.0
        pq = [(0.0, target)]
        nb = self.nb
        me, enemy = self.me, self.enemy
        while pq:
            cost, u = heapq.heappop(pq)
            if cost != best[u]:
                continue
            # Cost of ENTERING u from a neighbor v (v -> u)
            if u == target:
                enter_u = 1.0
            elif own[u] == me:
                # Prefer paths that sweep through our own troop stacks
                enter_u = max(0.22, 1.0 - min(0.76, (arm[u] - 1) * 0.045))
            elif vis[u] and own[u] == enemy:
                enter_u = 1.22 + min(45, arm[u]) * 0.075
            elif not vis[u] and self.known_own[u] == enemy and s - self.seen_step[u] <= 24:
                enter_u = 1.25 + min(35, self.known_arm[u]) * 0.06
            elif self.known_ter[u] == CITY and own[u] != me:
                ca = arm[u] if vis[u] else max(40, self.known_arm[u])
                enter_u = 2.0 + ca * 0.18
            else:
                enter_u = 1.14

            nc = cost + enter_u
            for v in nb[u]:
                if blocked[v] and v != self.home:
                    continue
                if nc < best[v]:
                    best[v] = nc
                    nxt[v] = u
                    heapq.heappush(pq, (nc, v))
        return best, nxt

    def _emit(self, u, v, own, arm, half=False):
        if u < 0 or v < 0 or own[u] != self.me or arm[u] < 2:
            return None
        if self.known_ter[v] == MOUNTAIN:
            return None
        d = self.dir_to[u].get(v)
        if not d:
            return None
        if half and (arm[u] // 2) < 1:
            half = False
        self.recent_moves.append((u, v))
        r, c = self.row_of[u], self.col_of[u]
        return (r, c, d, True) if half else (r, c, d)

    # ------------------------------------------------------------------
    # 1. Exact Priority-Aware Decapitation & Multi-Step Kill Path
    # ------------------------------------------------------------------
    def _try_decapitate(self, s, own, arm, vis, hard_blocked):
        king = self.king
        if king < 0:
            return None
        me = self.me
        king_arm = arm[king] if vis[king] else (
            self.known_arm[king] + self._passive_city_growth(max(0, self.seen_step[king]), s) + 2
        )

        # 1A. Direct 1-step adjacent kill
        if vis[king]:
            best_adj = None
            for u in self.nb[king]:
                if own[u] == me and arm[u] >= 2:
                    half = (u == self.home and s >= 60 and (arm[u] // 2) > arm[king])
                    send = (arm[u] // 2) if half else (arm[u] - 1)
                    if send > arm[king]:
                        if best_adj is None or send > best_adj[0]:
                            best_adj = (send, u, half)
            if best_adj is not None:
                return self._emit(best_adj[1], king, own, arm, half=best_adj[2])

        # 1B. Priority-aware 2-step double-move checkmate:
        # We move SECOND on step s (s % 2 != me) and FIRST on step s + 1!
        if vis[king] and (s % 2 != me):
            even_tick = 1 if ((s + 1) % 2 == 0) else 0
            fifty_tick = 1 if ((s + 1) % 50 == 0) else 0
            king_next = arm[king] + even_tick + fifty_tick
            for v in self.nb[king]:
                if hard_blocked[v] or v == king:
                    continue
                for u in self.nb[v]:
                    if u == king or own[u] != me or arm[u] < 3:
                        continue
                    if u == self.home and s >= 50 and arm[u] < king_next + 8:
                        continue
                    send = arm[u] - 1
                    after_v = (arm[v] + send) if own[v] == me else (send - arm[v])
                    if after_v <= 1:
                        continue
                    v_inc = (even_tick if self.known_ter[v] in (CITY, GENERAL) else 0) + fifty_tick
                    if (after_v + v_inc - 1) > king_next:
                        return self._emit(u, v, own, arm, half=False)

        # 1C. Multi-step deterministic kill march simulation along Dijkstra path
        rush_blocked = bytearray(hard_blocked)
        for i in range(self.N):
            if i != king and self.known_ter[i] == CITY and own[i] == NEUTRAL:
                ca = arm[i] if vis[i] else max(40, self.known_arm[i])
                if ca >= 15:
                    rush_blocked[i] = 1
        _, nxt = self._dijkstra_to_target(king, rush_blocked, own, arm, vis, s)

        candidates = [i for i in range(self.N) if own[i] == me and arm[i] >= 6 and nxt[i] >= 0]
        candidates.sort(key=lambda i: arm[i], reverse=True)
        best_march = None
        for start in candidates[:6]:
            if start == self.home and s >= 50:
                # Don't empty general on a long march unless overwhelmingly lethal & close
                pass
            cur = arm[start]
            u = start
            steps = 0
            ok = False
            while u != king and steps < 24:
                v = nxt[u]
                if v < 0:
                    break
                if steps == 0 and start == self.home and s >= 60 and arm[start] >= 24:
                    # test full march only if short
                    pass
                cur -= 1
                steps += 1
                if cur <= 0:
                    break
                if v == king:
                    k_at_arrival = king_arm + self._passive_city_growth(s, s + steps)
                    if cur > k_at_arrival + (0 if vis[king] else 2):
                        ok = True
                    break
                if own[v] == me:
                    cur += arm[v]
                else:
                    ea = arm[v] if vis[v] else (self.known_arm[v] if self.known_own[v] == self.enemy else 0)
                    cur -= ea
                    if cur <= 1:
                        break
                u = v
            if ok:
                if start == self.home and steps > 5:
                    continue
                if best_march is None or steps < best_march[0]:
                    best_march = (steps, start, nxt[start])

        if best_march is not None:
            return self._emit(best_march[1], best_march[2], own, arm, half=False)
        return None

    # ------------------------------------------------------------------
    # 2. True BFS Home Defense & Interception
    # ------------------------------------------------------------------
    def _try_defend_home(self, s, own, arm, vis, hard_blocked, d_home):
        me, enemy = self.me, self.enemy
        home = self.home
        home_arm = arm[home]

        threats = []
        for i in range(self.N):
            d = d_home[i]
            if d <= 0 or d > 8:
                continue
            ea = 0
            if vis[i] and own[i] == enemy:
                ea = arm[i]
            elif not vis[i] and self.known_own[i] == enemy and (s - self.seen_step[i]) <= 10:
                ea = max(0, self.known_arm[i] - (s - self.seen_step[i]))
            if ea < 2:
                continue
            home_grow = self._passive_city_growth(s, s + d)
            arrive = ea - max(0, d - 2)
            margin = (home_arm + home_grow) - arrive
            if margin <= 2 or (d <= 2 and ea >= home_arm - 1):
                threats.append((d, margin, -ea, i, ea))

        if not threats:
            return None

        threats.sort()
        d, _, _, t_idx, t_arm = threats[0]

        # 2A. Flank-kill the threat with a non-home neighbor if possible
        for u in self.nb[t_idx]:
            if u != home and own[u] == me and (arm[u] - 1) > t_arm:
                return self._emit(u, t_idx, own, arm, half=False)

        # 2B. If adjacent to home (d == 1) and home can safely snap-kill it without dying to a 2nd neighbor
        if d == 1 and (home_arm - 1) > t_arm:
            rem = (home_arm - 1) - t_arm
            other_danger = sum(
                arm[w] for w in self.nb[home]
                if w != t_idx and vis[w] and own[w] == enemy
            )
            if other_danger == 0 and rem >= 1:
                return self._emit(home, t_idx, own, arm, half=False)

        # 2C. Pull strongest nearby defenders along BFS shortest path into home (Leaf-to-Root near home)
        # First check direct 1-step reinforcement into home
        best_adj = None
        for u in self.nb[home]:
            if own[u] == me and arm[u] >= 2:
                if best_adj is None or arm[u] > best_adj[0]:
                    best_adj = (arm[u], u)
        if best_adj is not None and (d <= 2 or best_adj[0] >= 5):
            return self._emit(best_adj[1], home, own, arm, half=False)

        # Otherwise pull largest stack within d_home <= d + 2 one step closer to home
        best_pull = None
        for u in range(self.N):
            if u == home or own[u] != me or arm[u] < 3:
                continue
            du = d_home[u]
            if 1 <= du <= min(10, d + 3):
                sc = arm[u] * 3.0 - du * 4.5
                if best_pull is None or sc > best_pull[0]:
                    best_pull = (sc, u)
        if best_pull is not None:
            u = best_pull[1]
            du = d_home[u]
            best_v = None
            for v in self.nb[u]:
                if not hard_blocked[v] and d_home[v] < du:
                    # strongly prefer stepping through our own tiles
                    v_sc = (100 + arm[v]) if own[v] == me else (20 - arm[v] if (arm[u] - 1 > arm[v]) else -999)
                    if v_sc > -100 and (best_v is None or v_sc > best_v[0]):
                        best_v = (v_sc, v)
            if best_v is not None:
                return self._emit(u, best_v[1], own, arm, half=False)

        return None

    # ------------------------------------------------------------------
    # 3. Multi-Branch Opening Max-Land Planner (step 0 .. 49)
    # ------------------------------------------------------------------
    def _opening_move(self, s, own, arm, vis, rush_blocked, primary_goal, d_goal):
        me = self.me
        my_tiles = [i for i in range(self.N) if own[i] == me]

        # Wait at start until step 22 (General reaches 12 troops -> 11-tile Wave 1 + waves 2..4 = 24-25 tiles at step 50!)
        if len(my_tiles) == 1 and s < 22 and arm[self.home] < 12:
            return None

        # Find best immediate expansion onto an EMPTY neutral tile (each adds +1 land before step 50!)
        best_exp = None
        for u in my_tiles:
            a = arm[u]
            if a < 2:
                continue
            # Between waves (s in 33..48), avoid dribbling 2 troops off General if General has no direct empty neighbor
            for v in self.nb[u]:
                if rush_blocked[v] or own[v] == me:
                    continue
                if vis[v] and self.known_ter[v] == EMPTY and own[v] == NEUTRAL and (a - 1) > arm[v]:
                    # Wave 1 (s <= 33) drives hard toward primary_goal; Waves 2-4 fill distinct branches!
                    w_goal = 2.8 if s <= 33 else 1.1
                    unseen_gain = sum(not self.ever_seen[x] for x in self.ring[v])
                    # Prefer continuing the longest active snake tip (higher army 'a') first!
                    sc = a * 4.0 - min(60, d_goal[v]) * w_goal + unseen_gain * 0.65
                    if u == self.home:
                        # Slight bonus when launching a fresh wave >= 5 troops directly onto an empty neighbor of General
                        sc += 3.0 if a >= 5 else -2.0
                    if best_exp is not None and sc <= best_exp[0]:
                        continue
                    best_exp = (sc, u, v)

        if best_exp is not None:
            return self._emit(best_exp[1], best_exp[2], own, arm, half=False)

        # No movable tile is directly adjacent to an EMPTY tile:
        # Walk General's accumulated wave across owned tiles toward the nearest reachable EMPTY frontier,
        # ONLY if General has enough troops + remaining steps before 50 to capture fresh land!
        rem_steps = 49 - s
        if rem_steps <= 1:
            return None

        empty_front = [
            i for i in range(self.N)
            if own[i] != me and not rush_blocked[i] and (not self.ever_seen[i] or (self.known_ter[i] == EMPTY and arm[i] == 0))
        ]
        if not empty_front:
            return None
        d_emp = self._bfs_dist(empty_front, rush_blocked)

        best_hop = None
        for u in my_tiles:
            a = arm[u]
            du = d_emp[u]
            if a < 3 or du >= INF or du > rem_steps:
                continue
            # If stepping out of General, wait until it accumulates a worthwhile wave (unless near s=47)
            if u == self.home and a < min(rem_steps + 1, du + 3):
                continue
            for v in self.nb[u]:
                if not rush_blocked[v] and d_emp[v] < du:
                    sc = a * 3.0 - d_emp[v] * 4.0 - min(50, d_goal[v]) * 0.5
                    if (v, u) in self.recent_moves:
                        sc -= 20.0
                    if best_hop is None or sc > best_hop[0]:
                        best_hop = (sc, u, v)

        if best_hop is not None:
            return self._emit(best_hop[1], best_hop[2], own, arm, half=False)
        return None

    # ------------------------------------------------------------------
    # 4. Posterior Candidate-General Target Selection
    # ------------------------------------------------------------------
    def _pick_strategic_goal(self, s, own, arm, vis, rush_blocked, d_home, my_total_army, enemy_total_army):
        if self.king >= 0:
            return self.king, True  # (goal_idx, is_all_in_target)

        me, enemy = self.me, self.enemy
        punishing = (s <= self.punish_until) or (self.est_enemy_cities > self._count_my_cities(own) and s < 320)

        # High-value visible/remembered ENEMY cities: seizing one is a massive 2-troop/turn swing!
        enemy_cities = [
            i for i in range(self.N)
            if self.known_ter[i] == CITY and (
                (vis[i] and own[i] == enemy) or (not vis[i] and self.known_own[i] == enemy)
            ) and d_home[i] < INF
        ]
        if enemy_cities and my_total_army >= enemy_total_army - 10:
            enemy_cities.sort(key=lambda i: (arm[i] if vis[i] else self.known_arm[i]) + d_home[i] * 1.8)
            return enemy_cities[0], True

        # Mid-game smart neutral CITY conversion (fixes v2's late-game economy starvation vs macro bots!)
        if not punishing and s >= 145:
            lead = my_total_army - enemy_total_army
            if lead >= 22 or (s >= 230 and lead >= -4):
                ncities = []
                for i in range(self.N):
                    if self.known_ter[i] == CITY and own[i] != me and self.known_own[i] == NEUTRAL:
                        ca = arm[i] if vis[i] else self.known_arm[i]
                        if 0 < ca <= 52 and d_home[i] < INF:
                            # Prefer neutral cities close to our territory
                            ncities.append((d_home[i] * 1.5 + ca * 0.6, i, ca))
                if ncities:
                    ncities.sort()
                    _, c_idx, ca = ncities[0]
                    if my_total_army >= ca + 28:
                        return c_idx, False

        # Candidate Enemy General Heatmap over unseen FOG (-1) tiles
        hr, hc = self.row_of[self.home], self.col_of[self.home]
        mirror_r, mirror_c = (self.H - 1 - hr), (self.W - 1 - hc)

        recent_enemies = [i for i in range(self.N) if (s - self.enemy_touch[i]) <= 140]
        d_enemy = self._bfs_dist(recent_enemies, rush_blocked) if recent_enemies else None

        best_cand = -1
        best_sc = -1e18
        for i in range(self.N):
            if self.ever_seen[i]:
                continue
            # Enemy general ALWAYS appears as FOG (-1) in fog, NEVER FOG_OBSTACLE (-2)!
            if self.known_ter[i] != FOG:
                continue
            if d_home[i] >= INF:
                continue
            r, c = self.row_of[i], self.col_of[i]
            md_home = abs(r - hr) + abs(c - hc)
            # Generator hard invariant: Manhattan distance >= int((W + H) * 0.45)
            valid_gen_zone = (md_home >= self.min_gen_dist)

            unseen_3x3 = sum(not self.ever_seen[x] and self.known_ter[x] == FOG for x in self.ring[i])
            sc = unseen_3x3 * 2.2
            if valid_gen_zone:
                sc += 60.0
            else:
                sc -= (self.min_gen_dist - md_home) * 8.0

            if d_enemy is not None and d_enemy[i] < INF:
                # Follow enemy territory deeper away from our home!
                sc += min(28, d_home[i]) * 1.4 - d_enemy[i] * 3.2
            else:
                d_mir = abs(r - mirror_r) + abs(c - mirror_c)
                sc += -d_mir * 2.1 + min(30, d_home[i]) * 0.6

            if sc > best_sc:
                best_sc = sc
                best_cand = i

        if best_cand >= 0:
            return best_cand, True

        # Fallback if entire map has been seen (e.g., hunting remaining enemy tiles)
        enemy_any = [i for i in range(self.N) if vis[i] and own[i] == enemy]
        if enemy_any:
            enemy_any.sort(key=lambda i: -arm[i])
            return enemy_any[0], True
        return (mirror_r * self.W + mirror_c), True

    def _count_my_cities(self, own):
        me = self.me
        cnt = 0
        for i in range(self.N):
            if own[i] == me and self.known_ter[i] == CITY:
                cnt += 1
        return cnt

    # ------------------------------------------------------------------
    # 5. Leaf-to-Root Feeder Tree Gathering + Spearhead Push
    # ------------------------------------------------------------------
    def _crown_floor(self, s, d_home, vis, own):
        if s < 52:
            return 1
        # Keep higher floor if fog or enemy is relatively close to home
        near_fog_or_foe = False
        for i in range(self.N):
            if 1 <= d_home[i] <= 6:
                if (vis[i] and own[i] == self.enemy) or (not self.ever_seen[i] and self.known_ter[i] == FOG):
                    near_fog_or_foe = True
                    break
        base = min(22, 4 + s // 70)
        return base + (5 if near_fog_or_foe else 0)

    def _tree_gather_move(self, root, own, arm, crown_floor, max_radius=9):
        """
        Build a BFS tree over OWNED tiles rooted at `root` up to `max_radius`,
        accumulate movable surplus bottom-up, and return (best_branch_gain, leaf_u, parent_v).
        """
        me = self.me
        dist = [-1] * self.N
        parent = [-1] * self.N
        branch = [-1] * self.N
        order = [root]
        dist[root] = 0
        head = 0
        nb = self.nb

        while head < len(order):
            u = order[head]
            head += 1
            du = dist[u]
            if du >= max_radius:
                continue
            # Sort neighbors slightly in favor of higher army so equal-distance parents lie on rich trunks
            nbs = [v for v in nb[u] if own[v] == me and dist[v] < 0]
            nbs.sort(key=lambda v: arm[v], reverse=True)
            for v in nbs:
                dist[v] = du + 1
                parent[v] = u
                branch[v] = v if u == root else branch[u]
                order.append(v)

        if len(order) <= 1:
            return 0, -1, -1

        avail = [0] * self.N
        for u in order[1:]:
            if u == self.home:
                avail[u] = max(0, arm[u] - max(crown_floor, arm[u] // 2))
            else:
                avail[u] = max(0, arm[u] - 1)

        sub_gain = [0] * self.N
        # Bottom-up accumulation
        for u in reversed(order[1:]):
            # Penalize very distant tiny 1-surplus tiles slightly so we prioritize dense branches
            g = avail[u] + sub_gain[u]
            sub_gain[u] = g
            p = parent[u]
            if p != root:
                sub_gain[p] += g

        # Pick top child branch of root
        root_children = [v for v in nb[root] if parent[v] == root and sub_gain[v] > 0]
        if not root_children:
            return 0, -1, -1
        root_children.sort(key=lambda v: (sub_gain[v], arm[v]), reverse=True)
        top_b = root_children[0]
        total_b_gain = sub_gain[top_b]

        # Within top_b's subtree, pick the deepest node with worthwhile surplus (leaf-to-root cascade!)
        best_leaf = -1
        best_key = (-1, -1)
        for u in order[1:]:
            if branch[u] != top_b:
                continue
            if avail[u] <= 0 or arm[u] < 2:
                continue
            # Skip isolated 2-army outer leaves if denser inner nodes exist at similar depth, unless close
            if avail[u] == 1 and dist[u] >= 6 and total_b_gain >= 10:
                continue
            key = (dist[u], avail[u])
            if key > best_key:
                best_key = key
                best_leaf = u

        if best_leaf < 0:
            # Fallback to any movable node in top_b
            for u in reversed(order[1:]):
                if branch[u] == top_b and avail[u] > 0 and arm[u] >= 2:
                    best_leaf = u
                    break

        if best_leaf < 0:
            return 0, -1, -1
        return total_b_gain, best_leaf, parent[best_leaf]

    # ------------------------------------------------------------------
    # Main Decision Loop
    # ------------------------------------------------------------------
    def move(self, obs):
        try:
            return self._move(obs)
        except Exception:
            return None

    def _move(self, obs):
        own, arm, vis = self._update_state(obs)
        s = obs["step"]
        me, enemy = self.me, self.enemy
        scores = obs["scores"]
        my_total_army = scores[me]["army"]
        enemy_total_army = scores[enemy]["army"]

        movable = [i for i in range(self.N) if own[i] == me and arm[i] >= 2]
        if not movable:
            return None

        # Hard obstacle mask: known mountains and unseen FOG_OBSTACLE (-2)
        hard_blocked = bytearray(self.N)
        rush_blocked = bytearray(self.N)
        for i in range(self.N):
            kt = self.known_ter[i]
            if kt == MOUNTAIN or kt == FOG_OBSTACLE:
                hard_blocked[i] = 1
                rush_blocked[i] = 1
            elif kt == CITY and own[i] != me and self.known_own[i] == NEUTRAL:
                ca = arm[i] if vis[i] else max(40, self.known_arm[i])
                if ca >= 12:
                    rush_blocked[i] = 1

        d_home = self._bfs_dist([self.home], hard_blocked)

        # 1. Immediate / Double-Move / Multi-Step Lethal Decapitation
        mv = self._try_decapitate(s, own, arm, vis, hard_blocked)
        if mv is not None:
            return mv

        # 2. Emergency Home Defense
        mv = self._try_defend_home(s, own, arm, vis, hard_blocked, d_home)
        if mv is not None:
            return mv

        # 3. Pick Strategic Goal
        goal_idx, is_attack_goal = self._pick_strategic_goal(
            s, own, arm, vis, rush_blocked, d_home, my_total_army, enemy_total_army
        )
        goal_blocked = bytearray(rush_blocked)
        if 0 <= goal_idx < self.N:
            goal_blocked[goal_idx] = 0
        d_goal_bfs = self._bfs_dist([goal_idx], goal_blocked)

        # 4. Opening Max-Land Planner (step 0 .. 49)
        if s < 50 and self.king < 0 and not any(vis[i] and own[i] == enemy and d_home[i] <= 8 for i in range(self.N)):
            mv = self._opening_move(s, own, arm, vis, rush_blocked, goal_idx, d_goal_bfs)
            if mv is not None:
                return mv
            if s < 22:
                return None

        crown_floor = self._crown_floor(s, d_home, vis, own)

        # 5. Opportunistic High-Value Adjacent Captures (Enemy City, Free Enemy Tile Bite)
        best_bite = None
        for u in movable:
            is_home = (u == self.home)
            half = is_home and (arm[u] - (arm[u] // 2) >= crown_floor) and (arm[u] >= crown_floor + 4)
            if is_home and not half and arm[u] <= crown_floor + 2:
                continue
            send = (arm[u] // 2) if half else (arm[u] - 1)
            if send < 1:
                continue
            for v in self.nb[u]:
                if hard_blocked[v] or own[v] == me:
                    continue
                kt = self.known_ter[v]
                if own[v] == enemy and send > arm[v]:
                    if kt == CITY:
                        val = 500.0 + send - arm[v]
                    else:
                        # Bite exposed enemy border tiles (2-land swing + vision peel!)
                        val = 90.0 + min(30, arm[v]) * 1.4 - min(40, d_goal_bfs[v]) * 0.8
                        # Don't sidetrack our main 25+ spearhead onto a 1-troop side tile away from goal!
                        if arm[u] >= 20 and d_goal_bfs[v] > d_goal_bfs[u]:
                            val -= 75.0
                    if best_bite is None or val > best_bite[0]:
                        best_bite = (val, u, v, half)
                elif v == goal_idx and kt == CITY and send > arm[v] + 1:
                    val = 420.0 + (send - arm[v])
                    if best_bite is None or val > best_bite[0]:
                        best_bite = (val, u, v, half)

        if best_bite is not None and best_bite[0] >= 105.0:
            return self._emit(best_bite[1], best_bite[2], own, arm, half=best_bite[3])

        # 6. Weighted Dijkstra Field Toward Strategic Goal
        cost_goal, nxt_goal = self._dijkstra_to_target(goal_idx, goal_blocked, own, arm, vis, s)

        # Select Primary Spearhead (highest effective mass near the attack corridor)
        spear = -1
        spear_sc = -1e18
        for u in movable:
            if nxt_goal[u] < 0 and u != goal_idx:
                continue
            eff = (arm[u] - crown_floor) if u == self.home else (arm[u] - 1)
            if eff < 1:
                continue
            sc = eff * 2.2 - min(60.0, cost_goal[u]) * 2.6
            if sc > spear_sc:
                spear_sc = sc
                spear = u

        if spear >= 0:
            cycle_pos = s % 50
            # Determine desired spearhead punch before charging
            if goal_idx == self.king:
                k_est = arm[self.king] if vis[self.king] else (
                    self.known_arm[self.king] + self._passive_city_growth(max(0, self.seen_step[self.king]), s) + 3
                )
                desired_mass = k_est + min(25, d_goal_bfs[spear]) + 4
            elif not is_attack_goal and self.known_ter[goal_idx] == CITY:
                ca = arm[goal_idx] if vis[goal_idx] else max(42, self.known_arm[goal_idx])
                desired_mass = ca + 6
            else:
                # Harvest window right after every 50-step global +1 bonus!
                harvest_window = (cycle_pos <= 15) or (s <= self.punish_until and arm[spear] < 22)
                desired_mass = (26 + s // 35) if harvest_window else (12 + s // 70)

            spear_eff = (arm[spear] - crown_floor) if spear == self.home else (arm[spear] - 1)

            # 6A. Leaf-to-Root Tree Sweep into Spearhead when building punch!
            if spear_eff < desired_mass:
                radius = 11 if (cycle_pos <= 16 or goal_idx == self.king or not is_attack_goal) else 6
                b_gain, leaf_u, par_v = self._tree_gather_move(spear, own, arm, crown_floor, max_radius=radius)
                min_branch = 3 if cycle_pos <= 16 else max(5, int(max(4, spear_eff) * 0.28))
                if b_gain >= min_branch and leaf_u >= 0 and par_v >= 0:
                    half = (leaf_u == self.home and s >= 52)
                    mv = self._emit(leaf_u, par_v, own, arm, half=half)
                    if mv is not None:
                        return mv

            # 6B. Charge Spearhead Forward Along Dijkstra Corridor!
            v = nxt_goal[spear]
            if v >= 0 and spear_eff >= 2:
                half = (spear == self.home and s >= 52 and (arm[spear] // 2) >= 2)
                send = (arm[spear] // 2) if half else (arm[spear] - 1)
                can_step = (own[v] == me) or (not vis[v] and self.known_ter[v] != CITY) or (send > arm[v])
                if can_step and not ((v, spear) in self.recent_moves and own[v] == me and arm[v] <= 2):
                    mv = self._emit(spear, v, own, arm, half=half)
                    if mv is not None:
                        return mv

        # 7. Take good enemy border bite if we skipped it earlier
        if best_bite is not None:
            return self._emit(best_bite[1], best_bite[2], own, arm, half=best_bite[3])

        # 8. Fast Frontier / Empty-Land Expansion (grow our 25-turn land dividend!)
        best_exp = None
        for u in movable:
            if u == self.home and arm[u] <= crown_floor + 1:
                continue
            half = (u == self.home and s >= 52 and (arm[u] // 2) >= 2)
            send = (arm[u] // 2) if half else (arm[u] - 1)
            for v in self.nb[u]:
                if rush_blocked[v] or own[v] == me:
                    continue
                if vis[v] and own[v] == NEUTRAL and self.known_ter[v] == EMPTY and send > arm[v]:
                    unseen_nb = sum(not self.ever_seen[x] for x in self.ring[v])
                    sc = 50.0 + unseen_nb * 2.5 - min(50, d_goal_bfs[v]) * 0.7 + min(15, send) * 0.4
                    if best_exp is None or sc > best_exp[0]:
                        best_exp = (sc, u, v, half)
        if best_exp is not None:
            return self._emit(best_exp[1], best_exp[2], own, arm, half=best_exp[3])

        # 9. Pull largest interior stack toward frontier / goal
        movable.sort(key=lambda i: arm[i], reverse=True)
        for u in movable[:6]:
            if u == self.home and arm[u] <= crown_floor + 2:
                continue
            v = nxt_goal[u]
            if v >= 0 and (own[v] == me or (arm[u] - 1) > arm[v]):
                half = (u == self.home and s >= 52)
                mv = self._emit(u, v, own, arm, half=half)
                if mv is not None:
                    return mv

        return None
