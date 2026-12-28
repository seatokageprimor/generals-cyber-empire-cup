from collections import deque
import heapq
import random


DIRS = (
    (-1, 0, 'U'),
    (1, 0, 'D'),
    (0, -1, 'L'),
    (0, 1, 'R'),
)
DIR_DELTA = {
    'U': (-1, 0),
    'D': (1, 0),
    'L': (0, -1),
    'R': (0, 1),
}


class Bot:
    """光頭僧侶 v2（金剛怒目外掛版）：迷霧記憶、25回合定式、樹狀集結、精算斬首。"""

    def __init__(self, player_id, seed):
        self.pid = player_id
        self.enemy_pid = 1 - player_id
        self.rng = random.Random(seed)

        self.initialized = False
        self.h = 0
        self.w = 0
        self.mem_terrain = []
        self.mem_owner = []
        self.mem_army = []
        self.seen = []
        self.last_enemy_step = []

        self.my_gen = None
        self.known_enemy_gen = None
        self.known_cities = set()
        self.recent_moves = deque(maxlen=6)
        self.active_city_target = None

    def _init_maps(self, h, w):
        self.h = h
        self.w = w
        self.mem_terrain = [[-1] * w for _ in range(h)]
        self.mem_owner = [[-1] * w for _ in range(h)]
        self.mem_army = [[0] * w for _ in range(h)]
        self.seen = [[False] * w for _ in range(h)]
        self.last_enemy_step = [[-9999] * w for _ in range(h)]
        self.initialized = True

    def _in_bounds(self, r, c):
        return 0 <= r < self.h and 0 <= c < self.w

    def _is_mountain(self, r, c, terrain):
        t = terrain[r][c]
        mt = self.mem_terrain[r][c]
        return t == 1 or mt == 1

    def _is_passable_known(self, r, c, terrain):
        t = terrain[r][c]
        mt = self.mem_terrain[r][c]
        if t == 1 or mt == 1:
            return False
        if t == -2 and mt not in (0, 2, 3):
            return False
        return True

    def _update_memory(self, obs):
        h = obs['height']
        w = obs['width']
        if not self.initialized:
            self._init_maps(h, w)

        terrain = obs['terrain']
        owner = obs['owner']
        army = obs['army']
        visible = obs.get('visible')
        step = obs.get('step', 0)

        my_gen = obs.get('my_general')
        if my_gen is not None:
            self.my_gen = (my_gen[0], my_gen[1])

        enemy_gen = obs.get('enemy_general')
        if enemy_gen is not None:
            self.known_enemy_gen = (enemy_gen[0], enemy_gen[1])

        for r in range(h):
            t_row = terrain[r]
            o_row = owner[r]
            a_row = army[r]
            v_row = visible[r] if visible is not None else None
            mt_row = self.mem_terrain[r]
            mo_row = self.mem_owner[r]
            ma_row = self.mem_army[r]
            s_row = self.seen[r]
            le_row = self.last_enemy_step[r]

            for c in range(w):
                t = t_row[c]
                o = o_row[c]
                a = a_row[c]
                is_vis = bool(v_row[c]) if v_row is not None else (t >= 0)

                if is_vis or t >= 0:
                    s_row[c] = True
                    if t >= 0:
                        mt_row[c] = t
                    mo_row[c] = o
                    ma_row[c] = a

                    if t == 2:
                        self.known_cities.add((r, c))
                    elif t == 3:
                        if o == self.pid:
                            self.my_gen = (r, c)
                        elif o != -1:
                            self.known_enemy_gen = (r, c)

                    if o != -1 and o != self.pid:
                        le_row[c] = step
                else:
                    if t == -2 and mt_row[c] == -1:
                        mt_row[c] = -2

    def _bfs_dist(self, sources, terrain, owner, avoid_neutral_cities=True, owned_only=False):
        inf = 9999
        dist = [[inf] * self.w for _ in range(self.h)]
        q = deque()
        for r, c in sources:
            if self._in_bounds(r, c):
                dist[r][c] = 0
                q.append((r, c))

        while q:
            r, c = q.popleft()
            nd = dist[r][c] + 1
            for dr, dc, _ in DIRS:
                nr, nc = r + dr, c + dc
                if not self._in_bounds(nr, nc) or dist[nr][nc] <= nd:
                    continue
                if owned_only:
                    if owner[nr][nc] != self.pid:
                        continue
                else:
                    if not self._is_passable_known(nr, nc, terrain):
                        continue
                    if avoid_neutral_cities and self.mem_terrain[nr][nc] == 2 and self.mem_owner[nr][nc] == -1:
                        continue
                dist[nr][nc] = nd
                q.append((nr, nc))
        return dist

    def _dijkstra_path(self, start, target, terrain, owner, army, allow_city_transit=False):
        """找出最會沿路吸兵、同時繞開高兵中立城的最佳路徑。"""
        sr, sc = start
        tr, tc = target
        inf = 1e18
        best = [[inf] * self.w for _ in range(self.h)]
        parent = [[None] * self.w for _ in range(self.h)]
        best[sr][sc] = 0.0
        pq = [(0.0, sr, sc)]

        while pq:
            cost, r, c = heapq.heappop(pq)
            if cost > best[r][c]:
                continue
            if (r, c) == (tr, tc):
                break

            for dr, dc, _ in DIRS:
                nr, nc = r + dr, c + dc
                if not self._in_bounds(nr, nc):
                    continue
                if (nr, nc) != (tr, tc):
                    if not self._is_passable_known(nr, nc, terrain):
                        continue

                o = owner[nr][nc]
                mt = self.mem_terrain[nr][nc]
                a = army[nr][nc] if terrain[nr][nc] >= 0 else self.mem_army[nr][nc]

                if (nr, nc) == (tr, tc):
                    step_cost = 1.0
                elif o == self.pid:
                    # 經過自家高兵格有加成，自然吸兵成大團
                    step_cost = max(0.2, 1.0 - min(0.8, (a - 1) * 0.04))
                elif mt == 2 and self.mem_owner[nr][nc] == -1:
                    if not allow_city_transit:
                        continue
                    step_cost = 35.0 + max(40, a) * 0.8
                elif o != -1 and o != self.pid:
                    step_cost = 1.8 + a * 0.18
                else:
                    step_cost = 1.9

                ncost = cost + step_cost
                if ncost < best[nr][nc]:
                    best[nr][nc] = ncost
                    parent[nr][nc] = (r, c)
                    heapq.heappush(pq, (ncost, nr, nc))

        if parent[tr][tc] is None:
            return None

        path = []
        cur = (tr, tc)
        while cur is not None:
            path.append(cur)
            cur = parent[cur[0]][cur[1]]
        path.reverse()
        return path

    def _simulate_path_net(self, path, terrain, owner, army, target_growth=0):
        """精確模擬沿 path 推進後，打到終點還剩多少兵（>=1 代表成功拿下）。"""
        if not path or len(path) < 2:
            return -999
        cur = army[path[0][0]][path[0][1]]
        last_idx = len(path) - 1
        for i in range(1, len(path)):
            r, c = path[i]
            cur -= 1
            if cur <= 0:
                return -999
            if owner[r][c] == self.pid:
                cur += army[r][c]
            else:
                if terrain[r][c] >= 0:
                    ea = army[r][c]
                else:
                    ea = self.mem_army[r][c]
                    if self.mem_terrain[r][c] == 2 and ea == 0:
                        ea = 45
                if i == last_idx:
                    ea += target_growth
                cur -= ea
                if cur <= 0:
                    return cur
        return cur

    def _dir_between(self, p1, p2):
        dr = p2[0] - p1[0]
        dc = p2[1] - p1[1]
        for r_d, c_d, d in DIRS:
            if dr == r_d and dc == c_d:
                return d
        return None

    def _is_recent_reverse(self, r, c, nr, nc):
        if not self.recent_moves:
            return False
        # 避免連續 2 步來回原地踏步
        for lr, lc, lnr, lnc in list(self.recent_moves)[-2:]:
            if lr == nr and lc == nc and lnr == r and lnc == c:
                return True
        return False

    def _finalize_move(self, action, terrain, owner, army):
        if action is None:
            return None
        if len(action) == 3:
            r, c, d = action
            half = False
        else:
            r, c, d, half = action

        if not self._in_bounds(r, c) or d not in DIR_DELTA:
            return None
        if owner[r][c] != self.pid or army[r][c] < 2:
            return None
        dr, dc = DIR_DELTA[d]
        nr, nc = r + dr, c + dc
        if not self._in_bounds(nr, nc):
            return None
        if terrain[nr][nc] in (1, -2) or self.mem_terrain[nr][nc] == 1:
            return None

        self.recent_moves.append((r, c, nr, nc))
        return (r, c, d, True) if half else (r, c, d)

    def _gather_toward(self, target_cells, terrain, owner, army, max_dist=10,
                       keep_garrison=3, allow_general_half=True, urgent=False):
        """從我方領土外圍往 target_cells 滾雪球集結兵力。"""
        dist = self._bfs_dist(target_cells, terrain, owner, avoid_neutral_cities=True, owned_only=True)
        best_action = None
        best_score = -1e18

        for r in range(self.h):
            for c in range(self.w):
                if owner[r][c] != self.pid:
                    continue
                d_cur = dist[r][c]
                if d_cur <= 0 or d_cur > max_dist:
                    continue
                a = army[r][c]
                if a < 2:
                    continue

                is_gen = (self.my_gen == (r, c))
                use_half = False
                eff_move_army = a - 1

                if is_gen and not urgent:
                    if a <= keep_garrison:
                        continue
                    if allow_general_half and a >= keep_garrison * 2 + 2:
                        use_half = True
                        eff_move_army = a // 2
                    elif a - 1 < keep_garrison:
                        continue

                # 檢查是否還有外層顯著兵力還沒匯入（優先從葉節點往內掃）
                has_outer = False
                for dr, dc, _ in DIRS:
                    ur, uc = r + dr, c + dc
                    if self._in_bounds(ur, uc) and owner[ur][uc] == self.pid:
                        if dist[ur][uc] == d_cur + 1 and army[ur][uc] >= 3:
                            has_outer = True
                            break

                # 找往內一步的最佳自家格
                best_in = None
                best_in_army = -1
                for dr, dc, d in DIRS:
                    nr, nc = r + dr, c + dc
                    if self._in_bounds(nr, nc) and owner[nr][nc] == self.pid and dist[nr][nc] == d_cur - 1:
                        if not urgent and self._is_recent_reverse(r, c, nr, nc):
                            continue
                        if army[nr][nc] > best_in_army:
                            best_in_army = army[nr][nc]
                            best_in = (nr, nc, d)

                if best_in is None:
                    continue

                nr, nc, d = best_in
                score = eff_move_army * 2.6 - d_cur * 1.15
                if not has_outer and eff_move_army >= 2:
                    score += 7.0
                if d_cur == 1:
                    score += 3.0
                if best_in_army >= 2:
                    score += 1.5
                if is_gen and not urgent:
                    score -= 4.0

                if score > best_score:
                    best_score = score
                    best_action = (r, c, d, True) if use_half else (r, c, d)

        return best_action

    def _opening_move(self, step, terrain, owner, army, movable):
        """前 50 步（Turn 25 前）極致擴張定式：分波拉蛇搶地、死路折返。"""
        if self.my_gen is None:
            return None
        gr, gc = self.my_gen
        center_r = (self.h - 1) * 0.5
        center_c = (self.w - 1) * 0.5

        # 1. 優先推進已經在外面跑的蛇頭（非王城且緊鄰中立空地）
        best_snake = None
        best_score = -1e18
        for r, c in movable:
            if (r, c) == (gr, gc):
                continue
            a = army[r][c]
            for dr, dc, d in DIRS:
                nr, nc = r + dr, c + dc
                if not self._in_bounds(nr, nc):
                    continue
                if owner[nr][nc] == -1 and terrain[nr][nc] == 0:
                    # 偏好往地圖中心、開更多迷霧、且出口較多的格子
                    unseen_nb = 0
                    open_nb = 0
                    for r2, c2, _ in DIRS:
                        rr, cc = nr + r2, nc + c2
                        if self._in_bounds(rr, cc):
                            if not self.seen[rr][cc]:
                                unseen_nb += 1
                            if owner[rr][cc] == -1 and terrain[rr][cc] == 0:
                                open_nb += 1
                    dist_center = abs(nr - center_r) + abs(nc - center_c)
                    score = a * 4.0 + unseen_nb * 2.5 + (2.0 if open_nb > 0 else -4.0) - dist_center * 0.6
                    if score > best_score:
                        best_score = score
                        best_snake = (r, c, d)

        if best_snake is not None:
            return best_snake

        # 2. 若有外圍蛇頭撞進死胡同且身上還有兵（>=3），先把它拉回最近的空地
        neutral_empty = [
            (r, c) for r in range(self.h) for c in range(self.w)
            if owner[r][c] == -1 and terrain[r][c] == 0
        ]
        stranded = [p for p in movable if p != (gr, gc) and army[p[0]][p[1]] >= 3]
        if stranded and neutral_empty:
            dist_empty = self._bfs_dist(neutral_empty, terrain, owner, avoid_neutral_cities=True)
            stranded.sort(key=lambda p: (dist_empty[p[0]][p[1]], -army[p[0]][p[1]]))
            sr, sc = stranded[0]
            if dist_empty[sr][sc] <= 4:
                for dr, dc, d in DIRS:
                    nr, nc = sr + dr, sc + dc
                    if self._in_bounds(nr, nc) and dist_empty[nr][nc] < dist_empty[sr][sc]:
                        if terrain[nr][nc] not in (1, -2):
                            return (sr, sc, d)

        # 3. 決定王城是否該放出下一波擴張蛇
        gen_army = army[gr][gc]
        steps_left = 50 - step
        should_launch = (
            gen_army >= 12
            or (step >= 32 and gen_army >= 6)
            or (step >= 40 and gen_army >= 3)
            or (gen_army >= 2 and steps_left <= gen_army + 1)
        )
        if not should_launch or gen_army < 2:
            return None

        # 王城旁有空地就選最開闊的方向出發
        best_launch = None
        best_lscore = -1e18
        for dr, dc, d in DIRS:
            nr, nc = gr + dr, gc + dc
            if self._in_bounds(nr, nc) and owner[nr][nc] == -1 and terrain[nr][nc] == 0:
                dist_center = abs(nr - center_r) + abs(nc - center_c)
                open_nb = sum(
                    1 for r2, c2, _ in DIRS
                    if self._in_bounds(nr + r2, nc + c2)
                    and terrain[nr + r2][nc + c2] not in (1, 2, -2)
                    and owner[nr + r2][nc + c2] == -1
                )
                score = open_nb * 3.0 - dist_center * 0.8
                if score > best_lscore:
                    best_lscore = score
                    best_launch = (gr, gc, d)
        if best_launch is not None:
            return best_launch

        # 王城四周都已佔領（窄口），沿最短路往最近中立空地出兵
        if neutral_empty:
            dist_empty = self._bfs_dist(neutral_empty, terrain, owner, avoid_neutral_cities=True)
            best_d = None
            best_val = 9999
            for dr, dc, d in DIRS:
                nr, nc = gr + dr, gc + dc
                if self._in_bounds(nr, nc) and terrain[nr][nc] not in (1, -2):
                    if dist_empty[nr][nc] < best_val:
                        best_val = dist_empty[nr][nc]
                        best_d = d
            if best_d is not None and best_val < 9999:
                return (gr, gc, best_d)

        return None

    def _estimate_enemy_general_target(self, step, terrain, owner, dist_my_gen):
        """根據未探索區域距離與敵軍出沒點，推算敵方王城最可能的座標。"""
        if self.known_enemy_gen is not None:
            return self.known_enemy_gen

        recent_enemies = []
        for r in range(self.h):
            for c in range(self.w):
                if self.last_enemy_step[r][c] >= step - 120:
                    recent_enemies.append((r, c, self.last_enemy_step[r][c]))

        best_cell = None
        best_score = -1e18

        for r in range(self.h):
            for c in range(self.w):
                if not self._is_passable_known(r, c, terrain):
                    continue
                # 已經確認看過且非敵王城，略過
                if self.seen[r][c] and self.mem_owner[r][c] != self.enemy_pid:
                    continue
                d_my = dist_my_gen[r][c]
                if d_my >= 9000:
                    continue

                score = d_my * 1.4
                # 偏遠角落稍微加分
                edge_bonus = min(r, self.h - 1 - r) + min(c, self.w - 1 - c)
                score -= edge_bonus * 0.25

                if recent_enemies:
                    min_e_dist = 999
                    for er, ec, es in recent_enemies:
                        ed = abs(r - er) + abs(c - ec)
                        if ed < min_e_dist:
                            min_e_dist = ed
                    # 靠近最近敵軍、但比敵軍更遠離我方王城的位置權重極高
                    score += max(0.0, 22.0 - min_e_dist * 1.8)

                if not self.seen[r][c]:
                    score += 6.0

                if score > best_score:
                    best_score = score
                    best_cell = (r, c)

        return best_cell

    def move(self, obs):
        self._update_memory(obs)

        step = obs.get('step', 0)
        turn = obs.get('turn', step // 2)
        terrain = obs['terrain']
        owner = obs['owner']
        army = obs['army']

        my_cells = []
        movable = []
        enemy_cells = []
        total_my_army = 0

        for r in range(self.h):
            for c in range(self.w):
                o = owner[r][c]
                if o == self.pid:
                    a = army[r][c]
                    my_cells.append((r, c))
                    total_my_army += a
                    if a >= 2:
                        movable.append((r, c))
                elif o != -1 and terrain[r][c] >= 0 and terrain[r][c] != 1:
                    enemy_cells.append((r, c))

        if not movable:
            return None

        # 開局完美定式（前 50 步且尚未接敵）
        if step < 50 and not enemy_cells and self.known_enemy_gen is None:
            act = self._opening_move(step, terrain, owner, army, movable)
            return self._finalize_move(act, terrain, owner, army)

        keep_garrison = min(18, max(3, turn // 7))
        if self.my_gen is not None:
            dist_my_gen = self._bfs_dist([self.my_gen], terrain, owner, avoid_neutral_cities=True)
        else:
            dist_my_gen = [[0] * self.w for _ in range(self.h)]

        # =====================================================================
        # 1. 【一擊必殺／精算斬首】已知敵方王城時，能直接殺就絕不手軟
        # =====================================================================
        if self.known_enemy_gen is not None:
            egr, egc = self.known_enemy_gen
            if owner[egr][egc] != self.pid:
                # 1a. 緊鄰直接斬首
                eg_army = army[egr][egc] if terrain[egr][egc] >= 0 else max(1, self.mem_army[egr][egc])
                for dr, dc, d in DIRS:
                    nr, nc = egr - dr, egc - dc
                    if self._in_bounds(nr, nc) and owner[nr][nc] == self.pid and army[nr][nc] - 1 > eg_army:
                        return self._finalize_move((nr, nc, d), terrain, owner, army)

                # 1b. 多步沿路吸兵精算斬首
                top_stacks = sorted(movable, key=lambda p: army[p[0]][p[1]], reverse=True)[:4]
                best_kill = None
                best_margin = 0
                for sp in top_stacks:
                    path = self._dijkstra_path(sp, (egr, egc), terrain, owner, army, allow_city_transit=False)
                    if path and len(path) <= 18:
                        growth = (len(path) // 2) + 1
                        margin = self._simulate_path_net(path, terrain, owner, army, target_growth=growth)
                        if margin >= 1 and margin > best_margin:
                            d = self._dir_between(path[0], path[1])
                            if d:
                                best_margin = margin
                                best_kill = (path[0][0], path[0][1], d)
                if best_kill is not None:
                    return self._finalize_move(best_kill, terrain, owner, army)

        # =====================================================================
        # 2. 【緊急護山門】偵測王城 8 格內高威脅敵軍，提前攔截或回防
        # =====================================================================
        if self.my_gen is not None and enemy_cells:
            gr, gc = self.my_gen
            gen_army = army[gr][gc]
            threats = []
            for er, ec in enemy_cells:
                ea = army[er][ec]
                if ea < 2:
                    continue
                d_gen = dist_my_gen[er][ec]
                if d_gen <= 8:
                    # 威脅值：敵兵力 vs 王城預估防守力
                    proj_gen = gen_army + (d_gen // 2)
                    danger = ea - proj_gen + (6 - d_gen) * 1.5
                    if d_gen <= 2 or ea >= proj_gen - 2:
                        threats.append((danger, d_gen, ea, er, ec))

            if threats:
                threats.sort(reverse=True)
                _, d_gen, ea, tr, tc = threats[0]

                # 2a. 若我方緊鄰格（含王城）能直接吃掉這個威脅，立刻反殺
                best_counter = None
                best_ca = -1
                for dr, dc, d in DIRS:
                    nr, nc = tr - dr, tc - dc
                    if self._in_bounds(nr, nc) and owner[nr][nc] == self.pid:
                        if army[nr][nc] - 1 > ea and army[nr][nc] > best_ca:
                            best_ca = army[nr][nc]
                            best_counter = (nr, nc, d)
                if best_counter is not None:
                    return self._finalize_move(best_counter, terrain, owner, army)

                # 2b. 若威脅逼近且王城兵力吃緊，緊急把鄰近主力拉回王城
                if d_gen <= 6 and ea >= gen_army - 1:
                    def_act = self._gather_toward(
                        [(gr, gc)], terrain, owner, army,
                        max_dist=min(8, d_gen + 3),
                        keep_garrison=0,
                        allow_general_half=False,
                        urgent=True,
                    )
                    if def_act is not None:
                        return self._finalize_move(def_act, terrain, owner, army)

        # =====================================================================
        # 3. 【終盤／25回合前搶地衝刺】吃廉價空地與 1 兵敵格最大化領地分
        # =====================================================================
        is_bonus_rush = (step >= 50 and (step % 50) >= 43)
        is_endgame_rush = (step >= 1480)

        if is_endgame_rush or is_bonus_rush:
            best_rush = None
            best_rscore = -1e18
            for r, c in movable:
                is_gen = (self.my_gen == (r, c))
                a = army[r][c]
                if is_gen and a <= keep_garrison:
                    continue
                avail = (a // 2) if (is_gen and a >= keep_garrison * 2 + 2) else (a - 1)
                use_half = (is_gen and a >= keep_garrison * 2 + 2)
                for dr, dc, d in DIRS:
                    nr, nc = r + dr, c + dc
                    if not self._in_bounds(nr, nc):
                        continue
                    o = owner[nr][nc]
                    t = terrain[nr][nc]
                    if o == self.pid or t in (1, -2):
                        continue
                    ea = army[nr][nc]
                    if t == 0 and o == -1 and avail >= 1:
                        sc = 100.0 + min(a, 15) * 0.5
                    elif o != -1 and avail > ea and (t != 2 or avail > ea + 2):
                        # 搶敵方一格是 +2 領地差，終盤極度賺
                        sc = 180.0 + (40.0 if t == 2 else 0.0) - ea * 0.5
                    else:
                        continue
                    if is_gen:
                        sc -= 25.0
                    if sc > best_rscore:
                        best_rscore = sc
                        best_rush = (r, c, d, True) if use_half else (r, c, d)
            if best_rush is not None:
                return self._finalize_move(best_rush, terrain, owner, army)

        # =====================================================================
        # 4. 【戰場收割】吃掉相鄰必勝敵城、敵方高價值格、或已經吃得下的中立城
        # =====================================================================
        best_strike = None
        best_sscore = -1e18
        for r, c in movable:
            is_gen = (self.my_gen == (r, c))
            a = army[r][c]
            if is_gen and a <= keep_garrison + 2:
                continue
            avail = a - 1
            for dr, dc, d in DIRS:
                nr, nc = r + dr, c + dc
                if not self._in_bounds(nr, nc):
                    continue
                o = owner[nr][nc]
                t = terrain[nr][nc]
                if o == self.pid or t in (1, -2):
                    continue
                ea = army[nr][nc]
                if avail <= ea:
                    continue

                sc = -1e18
                if o != -1:
                    # 打敵方格子：敵城 > 高兵格 > 普通敵格
                    sc = 220.0 + ea * 2.2 + (160.0 if t == 2 else 0.0)
                    if self.known_enemy_gen is not None:
                        egr, egc = self.known_enemy_gen
                        sc += max(0.0, 25.0 - (abs(nr - egr) + abs(nc - egc)))
                elif t == 2 and step < 1420:
                    # 順手白撿中立城（只要吃下來不至於變空殼）
                    if avail >= ea + 2 and (total_my_army - ea >= 22 or ea <= 42):
                        sc = 260.0 - ea * 0.5

                if is_gen:
                    sc -= 40.0
                if sc > best_sscore:
                    best_sscore = sc
                    best_strike = (r, c, d)

        if best_strike is not None:
            return self._finalize_move(best_strike, terrain, owner, army)

        # =====================================================================
        # 5. 【已知敵方王城】集結主力成拳頭後發起總攻
        # =====================================================================
        if self.known_enemy_gen is not None:
            egr, egc = self.known_enemy_gen
            if owner[egr][egc] != self.pid:
                # 找離敵王城最近、且兵力夠看的自家主力
                dist_eg = self._bfs_dist([(egr, egc)], terrain, owner, avoid_neutral_cities=True)
                non_gen = [p for p in movable if p != self.my_gen]
                spear = None
                if non_gen:
                    spear = max(non_gen, key=lambda p: army[p[0]][p[1]] - dist_eg[p[0]][p[1]] * 1.2)
                if spear is not None:
                    sr, sc = spear
                    est_eg = army[egr][egc] if terrain[egr][egc] >= 0 else max(15, self.mem_army[egr][egc])
                    if army[sr][sc] >= max(16, est_eg + 4):
                        path = self._dijkstra_path(spear, (egr, egc), terrain, owner, army, allow_city_transit=False)
                        if path and len(path) >= 2:
                            d = self._dir_between(path[0], path[1])
                            if d and not self._is_recent_reverse(sr, sc, path[1][0], path[1][1]):
                                return self._finalize_move((sr, sc, d), terrain, owner, army)
                    # 主力還不夠大，先往 spear 集結兵力
                    g_act = self._gather_toward(
                        [spear], terrain, owner, army,
                        max_dist=9, keep_garrison=keep_garrison, allow_general_half=True
                    )
                    if g_act is not None:
                        return self._finalize_move(g_act, terrain, owner, army)

        # =====================================================================
        # 6. 【經濟雪球】鎖定最划算的中立城，集結兵力一波吃下
        # =====================================================================
        if 55 <= step < 1400 and self.known_cities:
            # 確認舊目標是否還有效
            if self.active_city_target is not None:
                cr, cc = self.active_city_target
                if self.mem_owner[cr][cc] != -1 or owner[cr][cc] != -1:
                    self.active_city_target = None

            if self.active_city_target is None:
                best_city = None
                best_cval = 1e18
                for cr, cc in self.known_cities:
                    if owner[cr][cc] != -1 or self.mem_owner[cr][cc] != -1:
                        continue
                    ca = army[cr][cc] if terrain[cr][cc] >= 0 else max(40, self.mem_army[cr][cc])
                    if ca > 52 and total_my_army < 110:
                        continue
                    d_gen = dist_my_gen[cr][cc]
                    if d_gen >= 9000:
                        continue
                    # 偏好便宜且靠近我方腹地的城
                    val = ca + d_gen * 2.4
                    if val < best_cval:
                        best_cval = val
                        best_city = (cr, cc)
                self.active_city_target = best_city

            if self.active_city_target is not None:
                cr, cc = self.active_city_target
                ca = army[cr][cc] if terrain[cr][cc] >= 0 else max(40, self.mem_army[cr][cc])
                # 找與該城緊鄰的自家格作為集結點
                adj_owned = [
                    (cr + dr, cc + dc) for dr, dc, _ in DIRS
                    if self._in_bounds(cr + dr, cc + dc) and owner[cr + dr][cc + dc] == self.pid
                ]
                if adj_owned and total_my_army >= ca + keep_garrison + 10:
                    # 確認周圍 7 格內可動兵力加起來真的吃得下，才開集結
                    dist_c = self._bfs_dist(adj_owned, terrain, owner, avoid_neutral_cities=True, owned_only=True)
                    nearby_avail = 0
                    for r, c in movable:
                        if dist_c[r][c] <= 7:
                            if (r, c) == self.my_gen:
                                nearby_avail += max(0, army[r][c] - keep_garrison)
                            else:
                                nearby_avail += army[r][c] - 1
                    if nearby_avail >= ca + 4:
                        g_act = self._gather_toward(
                            adj_owned, terrain, owner, army,
                            max_dist=7, keep_garrison=keep_garrison, allow_general_half=True
                        )
                        if g_act is not None:
                            return self._finalize_move(g_act, terrain, owner, army)

        # =====================================================================
        # 7. 【擴張與偵察】沒緊急戰事時，一邊吃空地一邊往敵王城預測區推進
        # =====================================================================
        suspect_target = self._estimate_enemy_general_target(step, terrain, owner, dist_my_gen)

        # 7a. 有鄰近中立空地先穩定吃地，優先往敵王城預測區與迷霧邊界推進
        best_exp = None
        best_escore = -1e18
        for r, c in movable:
            is_gen = (self.my_gen == (r, c))
            a = army[r][c]
            if is_gen and a <= keep_garrison + 2:
                continue
            use_half = (is_gen and a >= keep_garrison * 2 + 2)
            for dr, dc, d in DIRS:
                nr, nc = r + dr, c + dc
                if not self._in_bounds(nr, nc):
                    continue
                if owner[nr][nc] == -1 and terrain[nr][nc] == 0:
                    sc = 100.0 + min(a, 25) * 0.8
                    if suspect_target is not None:
                        tr, tc = suspect_target
                        sc += max(0.0, 35.0 - (abs(nr - tr) + abs(nc - tc)) * 1.4)
                    unseen_nb = sum(
                        1 for r2, c2, _ in DIRS
                        if self._in_bounds(nr + r2, nc + c2) and not self.seen[nr + r2][nc + c2]
                    )
                    sc += unseen_nb * 4.0
                    if is_gen:
                        sc -= 15.0
                    if sc > best_escore:
                        best_escore = sc
                        best_exp = (r, c, d, True) if use_half else (r, c, d)

        if best_exp is not None:
            return self._finalize_move(best_exp, terrain, owner, army)

        # 7b. 把後方主力推往敵軍或敵王城預測區
        push_target = None
        if enemy_cells:
            # 挑最弱或最靠近前線的敵格
            push_target = min(enemy_cells, key=lambda p: army[p[0]][p[1]] + dist_my_gen[p[0]][p[1]] * 0.5)
        elif suspect_target is not None:
            push_target = suspect_target

        if push_target is not None:
            # 找最靠近目標的自家前線，先把兵集結過去，或直接把最大團推過去
            non_gen_mov = [p for p in movable if p != self.my_gen]
            candidates = non_gen_mov if non_gen_mov else movable
            biggest = max(candidates, key=lambda p: army[p[0]][p[1]])
            br, bc = biggest

            if army[br][bc] >= 8 or (biggest == self.my_gen and army[br][bc] >= keep_garrison + 6):
                path = self._dijkstra_path(biggest, push_target, terrain, owner, army, allow_city_transit=False)
                if path and len(path) >= 2:
                    d = self._dir_between(path[0], path[1])
                    if d and not self._is_recent_reverse(br, bc, path[1][0], path[1][1]):
                        if biggest == self.my_gen and army[br][bc] >= keep_garrison * 2 + 2:
                            return self._finalize_move((br, bc, d, True), terrain, owner, army)
                        return self._finalize_move((br, bc, d), terrain, owner, army)

            # 兵力太散，先往最靠近 push_target 的自家格集結
            dist_pt = self._bfs_dist([push_target], terrain, owner, avoid_neutral_cities=True)
            front_anchor = min(my_cells, key=lambda p: dist_pt[p[0]][p[1]])
            g_act = self._gather_toward(
                [front_anchor], terrain, owner, army,
                max_dist=10, keep_garrison=keep_garrison, allow_general_half=True
            )
            if g_act is not None:
                return self._finalize_move(g_act, terrain, owner, army)

        # 8. 保底：隨機找一個合法非山脈格移動（避開王城空城）
        fallback_list = [p for p in movable if p != self.my_gen] or movable
        fallback_list.sort(key=lambda p: army[p[0]][p[1]], reverse=True)
        for sr, sc in fallback_list[:3]:
            if (sr, sc) == self.my_gen and army[sr][sc] <= keep_garrison:
                continue
            dirs_rand = list(DIRS)
            self.rng.shuffle(dirs_rand)
            for dr, dc, d in dirs_rand:
                nr, nc = sr + dr, sc + dc
                if self._in_bounds(nr, nc) and terrain[nr][nc] not in (1, -2) and self.mem_terrain[nr][nc] != 1:
                    if not self._is_recent_reverse(sr, sc, nr, nc):
                        return self._finalize_move((sr, sc, d), terrain, owner, army)

        return None