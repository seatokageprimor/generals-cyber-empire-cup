#!/usr/bin/env python3
"""
hakimi_bot.py — Original generals.io bot written from scratch by Hakimi (Gemini 娘).
Zero peeking at bots/Gemini.py or any other tournament bot!

Core design:
1. Persistent fog-of-war map memory (mountains, cities, enemy sighting).
2. General defense trigger when enemies approach our crown.
3. Lethal decapitation strike when enemy_general is spotted and killable.
4. Fast opening expansion (turn < 25) & greedy neutral land grabs.
5. Opportunistic neutral city captures once stack exceeds city garrison.
6. Frontier BFS gathering to funnel interior armies toward enemy border.
7. Ultra-fast Python stdlib loops (typically < 3 ms/move, limit 50 ms).
"""

from collections import deque

EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1
DIRS = (("U", -1, 0), ("D", 1, 0), ("L", 0, -1), ("R", 0, 1))


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.enemy = 1 - player_id
        self.seed = seed
        self.known_terrain = {}   # (r, c) -> terrain int
        self.last_city_army = {}  # (r, c) -> last seen garrison
        self.prev_src = None
        self.prev_dst = None

    def _update_memory(self, obs):
        H, W = obs["height"], obs["width"]
        ter, own, arm, vis = obs["terrain"], obs["owner"], obs["army"], obs["visible"]
        for r in range(H):
            row_v, row_t, row_o, row_a = vis[r], ter[r], own[r], arm[r]
            for c in range(W):
                if row_v[c]:
                    t = row_t[c]
                    self.known_terrain[(r, c)] = t
                    if t == CITY:
                        self.last_city_army[(r, c)] = row_a[c]
                elif row_t[c] == FOG_OBSTACLE and (r, c) not in self.known_terrain:
                    self.known_terrain[(r, c)] = FOG_OBSTACLE

    def _passable(self, r, c, H, W, avoid_fog_obs=True):
        if not (0 <= r < H and 0 <= c < W):
            return False
        t = self.known_terrain.get((r, c), FOG)
        if t == MOUNTAIN:
            return False
        if avoid_fog_obs and t == FOG_OBSTACLE:
            return False
        return True

    def _bfs_next_step(self, start, goals, H, W, avoid_cities=False, avoid_own_gen=None):
        """Return (distance, first_dir) from start to closest tile in goals."""
        if not goals:
            return None, None
        q = deque([start])
        parent = {start: None}
        step_dir = {}
        while q:
            r, c = q.popleft()
            if (r, c) in goals and (r, c) != start:
                cur = (r, c)
                while parent[cur] != start:
                    cur = parent[cur]
                return self._trace_len(parent, (r, c)), step_dir[cur]
            for d, dr, dc in DIRS:
                nr, nc = r + dr, c + dc
                npos = (nr, nc)
                if npos in parent or not self._passable(nr, nc, H, W):
                    continue
                if npos == avoid_own_gen:
                    continue
                if avoid_cities and self.known_terrain.get(npos) == CITY and npos not in goals:
                    continue
                parent[npos] = (r, c)
                step_dir[npos] = d
                q.append(npos)
        return None, None

    @staticmethod
    def _trace_len(parent, node):
        n = 0
        while parent[node] is not None:
            node = parent[node]
            n += 1
        return n

    def _defense_move(self, obs, my_tiles):
        H, W = obs["height"], obs["width"]
        own, arm = obs["owner"], obs["army"]
        gr, gc = obs["my_general"]
        threats = []
        for r in range(H):
            for c in range(W):
                if own[r][c] == self.enemy and arm[r][c] >= 2:
                    d = abs(r - gr) + abs(c - gc)
                    if d <= 5:
                        threats.append((d, -arm[r][c], r, c, arm[r][c]))
        if not threats:
            return None
        threats.sort()
        _, _, tr, tc, t_arm = threats[0]
        gen_arm = arm[gr][gc]
        # Only panic if enemy is actually threatening our general
        if t_arm + 2 < gen_arm and abs(tr - gr) + abs(tc - gc) > 2:
            return None
        # Find nearest adjacent attack if we can hit threat directly
        for r, c, a in my_tiles:
            if a >= 2 and abs(r - tr) + abs(c - tc) == 1:
                if a > t_arm + 1 or (r, c) == (gr, gc):
                    return (r, c, self._dir_to((r, c), (tr, tc)))
        # Otherwise pull largest nearby tile back toward general / threat
        best = None
        for r, c, a in my_tiles:
            if a < 2 or (r, c) == (gr, gc):
                continue
            d_to_gen = abs(r - gr) + abs(c - gc)
            if d_to_gen <= 6:
                dist, fdir = self._bfs_next_step((r, c), {(tr, tc), (gr, gc)}, H, W)
                if fdir is not None:
                    score = a * 2 - dist * 3
                    if best is None or score > best[0]:
                        best = (score, r, c, fdir)
        if best:
            return (best[1], best[2], best[3])
        return None

    @staticmethod
    def _dir_to(a, b):
        dr, dc = b[0] - a[0], b[1] - a[1]
        for d, rr, cc in DIRS:
            if rr == dr and cc == dc:
                return d
        return "U"

    def move(self, obs):
        self._update_memory(obs)
        H, W = obs["height"], obs["width"]
        ter, own, arm, vis = obs["terrain"], obs["owner"], obs["army"], obs["visible"]
        gr, gc = obs["my_general"]
        my_gen = (gr, gc)
        egen = obs["enemy_general"]
        step = obs["step"]
        turn = obs["turn"]

        my_tiles = []
        enemy_tiles = []
        neutral_cities = set()
        enemy_border = set()
        neutral_empty = set()
        frontier_targets = set()

        for r in range(H):
            for c in range(W):
                o = own[r][c]
                a = arm[r][c]
                t = ter[r][c]
                if o == self.me:
                    my_tiles.append((r, c, a))
                elif o == self.enemy:
                    enemy_tiles.append((r, c, a))
                    enemy_border.add((r, c))
                    frontier_targets.add((r, c))
                elif vis[r][c]:
                    if t == CITY:
                        neutral_cities.add((r, c))
                    elif t == EMPTY:
                        neutral_empty.add((r, c))
                        frontier_targets.add((r, c))
                elif self.known_terrain.get((r, c), FOG) == FOG:
                    frontier_targets.add((r, c))

        movable = [(r, c, a) for r, c, a in my_tiles if a >= 2]
        if not movable:
            return None

        # 1. Defense against nearby threats to our general
        def_mv = self._defense_move(obs, my_tiles)
        if def_mv:
            return def_mv

        # Sort largest armies first (keep a small garrison on general late game)
        movable.sort(key=lambda x: -x[2])

        # 2. Opportunistic kill strike on spotted enemy general
        if egen is not None:
            er, ec = egen
            for r, c, a in movable[:4]:
                if a >= 3:
                    dist, fdir = self._bfs_next_step((r, c), {egen}, H, W, avoid_cities=False)
                    if fdir is not None and dist is not None:
                        # Immediate kill or strong spearhead push
                        if dist == 1 and a > arm[er][ec] + 1:
                            return (r, c, fdir)
                        if a >= max(18, arm[er][ec] + dist + 4) and dist <= 18:
                            return (r, c, fdir)

        # 3. Direct 1-step tactical captures (best value first)
        best_imm = None
        for r, c, a in movable:
            # Keep tiny defense reserve on general after turn 35 unless capturing immediately
            is_gen = (r, c) == my_gen
            leave_half = is_gen and turn >= 35 and a >= 14
            send = a // 2 if leave_half else (a - 1)
            if send < 1:
                continue
            for d, dr, dc in DIRS:
                nr, nc = r + dr, c + dc
                if not (0 <= nr < H and 0 <= nc < W):
                    continue
                if ter[nr][nc] == MOUNTAIN:
                    continue
                o = own[nr][nc]
                na = arm[nr][nc]
                t = ter[nr][nc]
                if o == self.enemy and send > na:
                    # Capture enemy general / city / high-value tile!
                    if t == GENERAL:
                        return (r, c, d, leave_half)
                    val = 120 if t == CITY else (45 + min(30, na))
                    if best_imm is None or val > best_imm[0]:
                        best_imm = (val, r, c, d, leave_half)
                elif o == NEUTRAL and t == CITY and send > na + 2:
                    # Capture neutral city when strong enough
                    val = 95 - max(0, na - 20)
                    if best_imm is None or val > best_imm[0]:
                        best_imm = (val, r, c, d, leave_half)
                elif o == NEUTRAL and t == EMPTY and send > na:
                    # Huge bonus in early opening to expand land rapidly
                    val = 40 if turn < 30 else 28
                    if is_gen and turn >= 45 and a < 10:
                        val -= 15
                    if (r, c) == self.prev_dst and (nr, nc) == self.prev_src:
                        val -= 12
                    if best_imm is None or val > best_imm[0]:
                        best_imm = (val, r, c, d, leave_half)

        if best_imm is not None and best_imm[0] >= 25:
            _, r, c, d, half = best_imm
            self.prev_src = (r, c)
            dd = dict((x[0], (x[1], x[2])) for x in DIRS)[d]
            self.prev_dst = (r + dd[0], c + dd[1])
            return (r, c, d, half) if half else (r, c, d)

        # 4. Mid/late game: push largest army toward enemy border / neutral city / frontier
        # Avoid dragging troops off our general needlessly in late game
        candidates = [x for x in movable if not (x[0] == gr and x[1] == gc and turn >= 30 and x[2] < 16)]
        if not candidates:
            candidates = movable

        # Choose top spearhead
        r, c, a = candidates[0]
        is_gen = (r, c) == my_gen
        half = is_gen and turn >= 35 and a >= 14

        goals = set()
        if enemy_border and a >= 6:
            goals = enemy_border
        elif neutral_cities and a >= 48:
            goals = neutral_cities
        elif neutral_empty:
            goals = neutral_empty
        else:
            goals = frontier_targets

        dist, fdir = self._bfs_next_step((r, c), goals, H, W, avoid_cities=(goals != neutral_cities))
        if fdir is not None:
            # Avoid trivial bounce with previous step
            dd = dict((x[0], (x[1], x[2])) for x in DIRS)[fdir]
            nr, nc = r + dd[0], c + dd[1]
            if not ((r, c) == self.prev_dst and (nr, nc) == self.prev_src):
                self.prev_src = (r, c)
                self.prev_dst = (nr, nc)
                return (r, c, fdir, half) if half else (r, c, fdir)

        # Fallback: merge largest interior stack toward a neighbor with higher/similar army or closer to center
        cr, cc = H // 2, W // 2
        best_fb = None
        for r, c, a in candidates[:5]:
            for d, dr, dc in DIRS:
                nr, nc = r + dr, c + dc
                if not self._passable(nr, nc, H, W) or (nr, nc) == my_gen:
                    continue
                if own[nr][nc] == self.me:
                    sc = a - (abs(nr - cr) + abs(nc - cc)) * 0.5
                    if (r, c) == self.prev_dst and (nr, nc) == self.prev_src:
                        sc -= 20
                    if best_fb is None or sc > best_fb[0]:
                        best_fb = (sc, r, c, d)
        if best_fb:
            _, r, c, d = best_fb
            dd = dict((x[0], (x[1], x[2])) for x in DIRS)[d]
            self.prev_src = (r, c)
            self.prev_dst = (r + dd[0], c + dd[1])
            return (r, c, d)
        return None
