#!/usr/bin/env python3
"""
hakimi_bot_v2.py — Rush-doctrine (快攻) generals.io bot written from scratch by Hakimi.

Key upgrades over v1:
1. Optimal opening timing (hold briefly, launch continuous neutral snake aimed at center/enemy).
2. Predicted enemy general zone (far-corner heuristic) for aggressive scouting & fast rush.
3. True BFS distance-field army gathering: funnels scattered tiles into ONE cohesive spearhead.
4. Skips expensive neutral cities during the rush window (avoids throwing away tempo).
5. Hard defense override when an enemy stack approaches our crown.
6. Lethal decapitation strike the instant enemy_general is spotted and killable.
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
        self.last_enemy_seen = None
        self.last_src = None
        self.last_dst = None

    def _update_memory(self, obs):
        H, W = obs["height"], obs["width"]
        ter, own, vis = obs["terrain"], obs["owner"], obs["visible"]
        best_e = None
        for r in range(H):
            rv, rt, ro = vis[r], ter[r], own[r]
            for c in range(W):
                if rv[c]:
                    self.known_terrain[(r, c)] = rt[c]
                    if ro[c] == self.enemy:
                        if best_e is None or obs["army"][r][c] > best_e[0]:
                            best_e = (obs["army"][r][c], (r, c))
                elif rt[c] == FOG_OBSTACLE and (r, c) not in self.known_terrain:
                    self.known_terrain[(r, c)] = FOG_OBSTACLE
        if best_e is not None:
            self.last_enemy_seen = best_e[1]

    def _is_legal(self, obs, r, c, d):
        H, W = obs["height"], obs["width"]
        dr, dc = DIRS_MAP[d]
        nr, nc = r + dr, c + dc
        if not (0 <= r < H and 0 <= c < W and 0 <= nr < H and 0 <= nc < W):
            return False
        if obs["owner"][r][c] != self.me or obs["army"][r][c] < 2:
            return False
        if obs["terrain"][nr][nc] == MOUNTAIN:
            return False
        return True

    def _passable(self, r, c, H, W, allow_city=False):
        if not (0 <= r < H and 0 <= c < W):
            return False
        t = self.known_terrain.get((r, c), FOG)
        if t == MOUNTAIN or t == FOG_OBSTACLE:
            return False
        if not allow_city and t == CITY:
            return False
        return True

    def _dist_map(self, sources, H, W, allow_city=False, block=None):
        """Multi-source BFS returning dict {(r,c): dist}."""
        dist = {}
        q = deque()
        for s in sources:
            if s != block and (0 <= s[0] < H and 0 <= s[1] < W):
                dist[s] = 0
                q.append(s)
        while q:
            r, c = q.popleft()
            nd = dist[(r, c)] + 1
            for _, dr, dc in DIRS:
                nr, nc = r + dr, c + dc
                np = (nr, nc)
                if np in dist or np == block:
                    continue
                if not self._passable(nr, nc, H, W, allow_city=allow_city):
                    continue
                dist[np] = nd
                q.append(np)
        return dist

    def _step_along_dist(self, obs, start, dist_map, own, arm, allow_city=False, avoid_back=True):
        H, W = obs["height"], obs["width"]
        r, c = start
        cur_d = dist_map.get(start, 9999)
        best = None
        for d, dr, dc in DIRS:
            if not self._is_legal(obs, r, c, d):
                continue
            nr, nc = r + dr, c + dc
            np = (nr, nc)
            t = obs["terrain"][nr][nc]
            if not allow_city and t == CITY and own[nr][nc] == NEUTRAL:
                continue
            nd = dist_map.get(np)
            if nd is None or nd >= cur_d:
                continue
            score = -nd * 10
            if own[nr][nc] == self.enemy:
                score += 6
            elif own[nr][nc] == NEUTRAL and t == EMPTY:
                score += 4
            if own[nr][nc] == self.me:
                score += min(12, arm[nr][nc] * 0.25)
            if avoid_back and (r, c) == self.last_dst and np == self.last_src:
                score -= 25
            if best is None or score > best[0]:
                best = (score, d, np)
        return best[1] if best else None

    def _pick_and_record(self, r, c, d, half=False):
        dr, dc = DIRS_MAP[d]
        self.last_src = (r, c)
        self.last_dst = (r + dr, c + dc)
        return (r, c, d, True) if half else (r, c, d)

    def _rush_target(self, obs):
        H, W = obs["height"], obs["width"]
        if obs["enemy_general"] is not None:
            return obs["enemy_general"]
        if self.last_enemy_seen is not None:
            return self.last_enemy_seen
        gr, gc = obs["my_general"]
        # Mirror across center (classic far-spawn heuristic)
        tr = max(0, min(H - 1, H - 1 - gr))
        tc = max(0, min(W - 1, W - 1 - gc))
        if self.known_terrain.get((tr, tc)) in (MOUNTAIN, FOG_OBSTACLE):
            return (H // 2, W // 2)
        return (tr, tc)

    def _defense(self, obs, my_tiles):
        H, W = obs["height"], obs["width"]
        own, arm = obs["owner"], obs["army"]
        gr, gc = obs["my_general"]
        my_gen = (gr, gc)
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
        d0, _, tr, tc, t_arm = threats[0]
        gen_arm = arm[gr][gc]
        if t_arm + 1 < gen_arm and d0 >= 3:
            return None
        # Direct kill/counter on threat if adjacent
        for r, c, a in my_tiles:
            if a >= 2 and abs(r - tr) + abs(c - tc) == 1:
                if a > t_arm or (r, c) == my_gen:
                    d = DIR_BY_DELTA.get((tr - r, tc - c))
                    if d and self._is_legal(obs, r, c, d):
                        return self._pick_and_record(r, c, d)
        # Pull nearest strong stack to intercept threat or reinforce general
        dmap = self._dist_map([(tr, tc), my_gen], H, W, allow_city=False)
        best = None
        for r, c, a in my_tiles:
            if a < 2 or (r, c) == my_gen:
                continue
            dd = dmap.get((r, c))
            if dd is not None and dd <= 6:
                sc = a * 2 - dd * 4
                if best is None or sc > best[0]:
                    best = (sc, r, c)
        if best:
            _, r, c = best
            fdir = self._step_along_dist(obs, (r, c), dmap, own, arm, allow_city=False, avoid_back=False)
            if fdir:
                return self._pick_and_record(r, c, fdir)
        return None

    def move(self, obs):
        self._update_memory(obs)
        H, W = obs["height"], obs["width"]
        ter, own, arm, vis = obs["terrain"], obs["owner"], obs["army"], obs["visible"]
        gr, gc = obs["my_general"]
        my_gen = (gr, gc)
        egen = obs["enemy_general"]
        turn = obs["turn"]
        step = obs["step"]

        my_tiles = []
        enemy_tiles = []
        neutral_empty = []
        neutral_cities = []
        for r in range(H):
            for c in range(W):
                o = own[r][c]
                a = arm[r][c]
                t = ter[r][c]
                if o == self.me:
                    my_tiles.append((r, c, a))
                elif o == self.enemy:
                    enemy_tiles.append((r, c, a))
                elif vis[r][c]:
                    if t == EMPTY:
                        neutral_empty.append((r, c))
                    elif t == CITY:
                        neutral_cities.append((r, c, a))

        movable = [(r, c, a) for r, c, a in my_tiles if a >= 2]
        if not movable:
            return None

        # 1. Defense emergency override
        mv = self._defense(obs, my_tiles)
        if mv:
            return mv

        movable.sort(key=lambda x: -x[2])

        # 2. Immediate lethal capture of enemy general / city / enemy army
        for r, c, a in movable:
            is_gen = (r, c) == my_gen
            leave_half = is_gen and turn >= 35 and a >= 18
            send = a // 2 if leave_half else (a - 1)
            for d, dr, dc in DIRS:
                if not self._is_legal(obs, r, c, d):
                    continue
                nr, nc = r + dr, c + dc
                if own[nr][nc] == self.enemy and ter[nr][nc] == GENERAL and send > arm[nr][nc]:
                    return self._pick_and_record(r, c, d, half=leave_half)

        # 3. Opening fast-expand timing: hold briefly until gen has 12+ troops around turn 12, then snake toward enemy
        if turn < 12 and arm[gr][gc] < 12 and len(my_tiles) == 1:
            return None

        # 4. If enemy_general is spotted, push our biggest spearhead straight for the kill!
        if egen is not None:
            dmap_gen = self._dist_map([egen], H, W, allow_city=True)
            for r, c, a in movable[:3]:
                if a < 6:
                    continue
                dist = dmap_gen.get((r, c))
                if dist is not None and dist <= 22:
                    is_gen = (r, c) == my_gen
                    half = is_gen and turn >= 35 and a >= 20
                    send = a // 2 if half else (a - 1)
                    if send >= arm[egen[0]][egen[1]] + dist * 0.6 + 2:
                        fdir = self._step_along_dist(obs, (r, c), dmap_gen, own, arm, allow_city=True)
                        if fdir:
                            return self._pick_and_record(r, c, fdir, half=half)

        rush_goal = self._rush_target(obs)
        dmap_rush = self._dist_map([rush_goal], H, W, allow_city=False)

        # 5. Aggressive neutral expansion + opportunistic cheap enemy bites
        # During rush window (turn < 40), snake straight toward enemy side grabbing EMPTY tiles
        best_imm = None
        for r, c, a in movable:
            is_gen = (r, c) == my_gen
            leave_half = is_gen and turn >= 40 and a >= 18
            send = a // 2 if leave_half else (a - 1)
            if send < 1:
                continue
            for d, dr, dc in DIRS:
                if not self._is_legal(obs, r, c, d):
                    continue
                nr, nc = r + dr, c + dc
                o = own[nr][nc]
                t = ter[nr][nc]
                na = arm[nr][nc]
                if o == self.enemy and send > na:
                    if t == CITY:
                        val = 140
                    else:
                        val = 75 + min(40, na)
                    if best_imm is None or val > best_imm[0]:
                        best_imm = (val, r, c, d, leave_half)
                elif o == NEUTRAL and t == CITY and turn >= 45 and send > na + 8:
                    # Only grab neutral cities once we have a decisive army lead
                    val = 105 - na * 0.4
                    if best_imm is None or val > best_imm[0]:
                        best_imm = (val, r, c, d, leave_half)
                elif o == NEUTRAL and t == EMPTY and send > na:
                    gd = dmap_rush.get((nr, nc), 40)
                    # Strong pull toward the enemy/center in early rush!
                    val = 55 - gd * 0.6
                    if is_gen and turn >= 42 and a < 10:
                        val -= 18
                    if (r, c) == self.last_dst and (nr, nc) == self.last_src:
                        val -= 20
                    if best_imm is None or val > best_imm[0]:
                        best_imm = (val, r, c, d, leave_half)

        # In early opening (< 28) prefer grabbing neutral tiles every step
        if best_imm is not None and (turn < 28 or best_imm[0] >= 50):
            _, r, c, d, half = best_imm
            return self._pick_and_record(r, c, d, half=half)

        # 6. Consolidate interior armies onto our lead spearhead (fast rush ball!)
        pool = [x for x in movable if not (x[0] == gr and x[1] == gc and turn >= 35 and x[2] < 16)]
        if not pool:
            pool = movable
        lead_r, lead_c, lead_a = pool[0]

        # If we have a large spearhead, drive it into enemy territory or rush target!
        if lead_a >= 10 and (enemy_tiles or egen is not None or turn >= 24):
            targets = [egen] if egen is not None else ([(r, c) for r, c, _ in enemy_tiles] if enemy_tiles else [rush_goal])
            dmap_push = self._dist_map(targets, H, W, allow_city=False)
            is_gen = (lead_r, lead_c) == my_gen
            half = is_gen and turn >= 38 and lead_a >= 20
            fdir = self._step_along_dist(obs, (lead_r, lead_c), dmap_push, own, arm, allow_city=False)
            if fdir:
                return self._pick_and_record(lead_r, lead_c, fdir, half=half)

        # Otherwise funnel the biggest non-lead stack directly INTO the lead spearhead!
        if len(pool) >= 2:
            dmap_lead = self._dist_map([(lead_r, lead_c)], H, W, allow_city=False)
            for r, c, a in pool[1:5]:
                if a < 3:
                    continue
                is_gen = (r, c) == my_gen
                half = is_gen and turn >= 38 and a >= 18
                fdir = self._step_along_dist(obs, (r, c), dmap_lead, own, arm, allow_city=False)
                if fdir:
                    return self._pick_and_record(r, c, fdir, half=half)

        # Fallback: take best legal immediate move
        if best_imm is not None:
            _, r, c, d, half = best_imm
            return self._pick_and_record(r, c, d, half=half)

        # Final fallback: move lead toward rush_goal
        fdir = self._step_along_dist(obs, (lead_r, lead_c), dmap_rush, own, arm, allow_city=False, avoid_back=False)
        if fdir:
            return self._pick_and_record(lead_r, lead_c, fdir)
        return None


DIRS_MAP = {d: (dr, dc) for d, dr, dc in DIRS}
DIR_BY_DELTA = {(dr, dc): d for d, dr, dc in DIRS}
