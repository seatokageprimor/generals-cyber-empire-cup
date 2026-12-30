"""
玄淵龍尊 v5 (Xuanyuan Longzun v5 - Single-Core Mid-Late Execution)
定位：單核斬首流，整體中期、略偏中後期（8BG 式重裝死球＋持續接力供血，無雙核切換損耗）
五大升級：
  1. s=2..17 分幀 Beam Search 開局求解器（int bitmask 精算 s=18..49 多臂開局與前線公路）
  2. 單核三階段架構（OPENING -> BUILD -> 永久 EXECUTION，配結算插針偷地與防卡兵 relay_steps 上限）
  3. 真正的多格 4-ply Alpha-Beta Minimax（追蹤雙方各前 2 單位＋支援 half=True 與換格協同）
  4. 風險感知 PCST 3桶 O(N) 聚兵＋依地圖分流的動態駐軍與輕量幽靈戒備（保留 v4 choke_fort 優勢）
  5. 真實地形連通光錐信念場＋負向消去＋2步鏈式 SPFA MCMF 擴張
適用環境：generals_arena.py（純 Python 標準庫，嚴控 Tmax < 12ms）
"""

from collections import deque
import heapq
import math
import random
import time

# 地形與陣營常數
EMPTY = 0
MOUNTAIN = 1
CITY = 2
GENERAL = 3
FOG = -1
FOG_OBSTACLE = -2
NEUTRAL = -1

DIR_DELTAS = (
    ("U", -1, 0),
    ("D", 1, 0),
    ("L", 0, -1),
    ("R", 0, 1),
)

# 單核三階段（無 MACRO 退縮重置循環）
PHASE_OPENING = "OPENING"
PHASE_BUILD = "BUILD"
PHASE_EXECUTION = "EXECUTION"


class Bot:
    def __init__(self, player_id: int, seed: int):
        self.me = player_id
        self.enemy = 1 - player_id
        self.rng = random.Random(seed)

        # 地圖拓樸
        self.initialized = False
        self.W = 0
        self.H = 0
        self.N = 0
        self.adj = []
        self.vis3x3 = []
        self.coords = []
        self.map_type = "standard"

        # 單核中期略偏後時機參數（依五型地圖微調）
        self.cfg_launch_step = 96
        self.cfg_build_land = 42
        self.cfg_build_min_step = 76
        self.cfg_wave1_frac = 0.46
        self.cfg_wave1_min = 36
        self.cfg_wave1_max = 72
        self.cfg_relay_frac = 0.44
        self.cfg_relay_min = 38
        self.cfg_relay_max = 92
        self.cfg_max_safe_cities = 2

        # 持久全圖記憶 (1D)
        self.seen_terrain = []
        self.ever_seen = []
        self.last_seen_step = []
        self.last_seen_owner = []
        self.last_seen_army = []
        self.known_cities = set()
        self.my_gen = -1
        self.enemy_gen = None

        # 距離場快取
        self.dist_my_gen = []
        self.max_dist_my_gen = 1
        self.dist_enemy_front = []
        self.last_front_bfs_step = -99

        # PCST 預分配工作陣列
        self._pcst_dist = []
        self._pcst_hops = []
        self._pcst_par = []
        self._pcst_val = []
        self._pcst_half = []
        self._pcst_mov = []
        self._pcst_net = []
        self._pcst_army = []
        self._pcst_turns = []
        self._pcst_cnt = []
        self._pcst_inc = []

        # 分幀 Beam Search 開局求解器狀態
        self.beam_initialized = False
        self.beam_done = False
        self.beam_sim_step = 18
        self.beam_sim_end = 49
        self.beam_gpar = 1
        self.beam_states = []
        self.beam_aim_r = 0.0
        self.beam_aim_c = 0.0
        self.beam_dist_aim = []
        self.beam_passable = []
        self.beam_pass_adj = []
        self.opening_plan = {}       # step -> (src, dst)
        self.opening_plan_ok = True
        self.opening_tip = -1

        # scores[] 讀牌與滑動視窗
        self.prev_scores = None
        self.score_hist = deque(maxlen=64)
        self.growth_parity = None
        self.tick_parity = None
        self.enemy_est_cities = 0
        self.city_samples = deque(maxlen=4)
        self.enemy_city_pop_step = -999
        self.last_pop_counted = -999
        self.enemy_pop_count = 0
        self.my_cities_count = 0
        self.enemy_is_macro = False

        # 真實地形光錐信念場 + 幽靈追蹤 + 目標鎖定
        self.prob = []
        self.prob_dirty = True
        self.last_prob_update = -99
        self.enemy_contacts = {}
        self.prev_vis_enemy = {}
        self.last_cone_bfs_step = -99
        self.cone_bfs_count = 0
        self.locked_hunt_target = -1
        self.ghosts = []  # [{"pos": set[int], "army": int, "age": int}]

        # 單核狀態機與執行錨點
        self.phase = PHASE_OPENING
        self.exec_start_step = -999
        self.wave_count = 0
        self.spearhead_idx = -1
        self.spear_reloading = True
        self.relay_steps = 0
        self.city_target = -1
        self.city_pad = -1
        self.expand_head = -1
        self.expand_anchor = -1
        self.expand_anchor_until = -1
        self.last_move = None
        self.last_gather_dst = -1
        self.recent_moves = deque(maxlen=6)

        # 當步快取
        self.step = 0
        self.terrain = []
        self.owner = []
        self.army = []
        self.visible = []
        self.my_tiles = []
        self.enemy_vis_tiles = []
        self.my_army_total = 1
        self.my_land_total = 1
        self.enemy_army_total = 1
        self.enemy_land_total = 1
        self.move_deadline = 0.0

    # =========================================================================
    # 初始化與五型地圖自適應（定位：整體中期、略偏中後期）
    # =========================================================================
    def _init_map(self, obs: dict):
        self.W = obs["width"]
        self.H = obs["height"]
        self.N = self.W * self.H
        W, H, N = self.W, self.H, self.N

        self.coords = [(i // W, i % W) for i in range(N)]
        self.adj = [[] for _ in range(N)]
        self.vis3x3 = [[] for _ in range(N)]

        for r in range(H):
            off = r * W
            for c in range(W):
                u = off + c
                nb = self.adj[u]
                for d_char, dr, dc in DIR_DELTAS:
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < H and 0 <= nc < W:
                        nb.append((nr * W + nc, d_char))
                v3 = self.vis3x3[u]
                for dr in (-1, 0, 1):
                    nr = r + dr
                    if 0 <= nr < H:
                        noff = nr * W
                        for dc in (-1, 0, 1):
                            nc = c + dc
                            if 0 <= nc < W:
                                v3.append(noff + nc)

        gr, gc = obs["my_general"]
        self.my_gen = gr * W + gc

        self.seen_terrain = [FOG] * N
        self.ever_seen = [False] * N
        self.last_seen_step = [-1] * N
        self.last_seen_owner = [NEUTRAL] * N
        self.last_seen_army = [0] * N

        # 預分配 PCST 工作緩衝
        self._pcst_dist = [999] * N
        self._pcst_hops = [-1] * N
        self._pcst_par = [-1] * N
        self._pcst_val = [0.0] * N
        self._pcst_half = [False] * N
        self._pcst_mov = [False] * N
        self._pcst_net = [0.0] * N
        self._pcst_army = [0.0] * N
        self._pcst_turns = [0] * N
        self._pcst_cnt = [0] * N
        self._pcst_inc = [False] * N

        raw_t = obs["terrain"]
        obs_cnt = 0
        passable = [True] * N
        for r in range(H):
            row = raw_t[r]
            off = r * W
            for c in range(W):
                idx = off + c
                t = row[c]
                self.seen_terrain[idx] = t
                if t in (MOUNTAIN, CITY, FOG_OBSTACLE):
                    obs_cnt += 1
                    passable[idx] = False

        self.beam_passable = passable
        self.beam_pass_adj = [
            [v for v, _ in self.adj[u] if passable[v]]
            for u in range(N)
        ]

        obs_rate = obs_cnt / max(1, N)

        # 五型地圖：整體中期、略偏中後期重裝節奏
        if N <= 315 and obs_rate < 0.185:
            self.map_type = "rush_open"
            self.cfg_launch_step = 78
            self.cfg_build_min_step = 62
            self.cfg_build_land = 36
            self.cfg_wave1_frac = 0.42
            self.cfg_wave1_min = 30
            self.cfg_wave1_max = 58
            self.cfg_relay_frac = 0.42
            self.cfg_relay_min = 34
            self.cfg_relay_max = 78
            self.cfg_max_safe_cities = 1
        elif obs_rate >= 0.275:
            self.map_type = "choke_fort"
            self.cfg_launch_step = 100
            self.cfg_build_min_step = 80
            self.cfg_build_land = 42
            self.cfg_wave1_frac = 0.46
            self.cfg_wave1_min = 36
            self.cfg_wave1_max = 72
            self.cfg_relay_frac = 0.44
            self.cfg_relay_min = 38
            self.cfg_relay_max = 92
            self.cfg_max_safe_cities = 2
        elif N >= 400:
            if obs_rate < 0.208:
                self.map_type = "macro_rich"
                self.cfg_launch_step = 108
                self.cfg_build_min_step = 86
                self.cfg_build_land = 46
                self.cfg_wave1_frac = 0.46
                self.cfg_wave1_min = 40
                self.cfg_wave1_max = 80
                self.cfg_relay_frac = 0.45
                self.cfg_relay_min = 42
                self.cfg_relay_max = 98
                self.cfg_max_safe_cities = 3
            else:
                self.map_type = "macro_wide"
                self.cfg_launch_step = 112
                self.cfg_build_min_step = 88
                self.cfg_build_land = 48
                self.cfg_wave1_frac = 0.46
                self.cfg_wave1_min = 40
                self.cfg_wave1_max = 80
                self.cfg_relay_frac = 0.45
                self.cfg_relay_min = 42
                self.cfg_relay_max = 98
                self.cfg_max_safe_cities = 3
        else:
            self.map_type = "standard"
            self.cfg_launch_step = 96
            self.cfg_build_min_step = 76
            self.cfg_build_land = 42
            self.cfg_wave1_frac = 0.46
            self.cfg_wave1_min = 36
            self.cfg_wave1_max = 72
            self.cfg_relay_frac = 0.44
            self.cfg_relay_min = 38
            self.cfg_relay_max = 92
            self.cfg_max_safe_cities = 2

        # 開局主軸瞄準點（地圖中心與對稱敵王區加權）
        self.beam_aim_r = (H - 1) * 0.48 + (H - 1 - gr) * 0.52
        self.beam_aim_c = (W - 1) * 0.48 + (W - 1 - gc) * 0.52
        self.beam_dist_aim = [
            abs(r - self.beam_aim_r) + abs(c - self.beam_aim_c)
            for r, c in self.coords
        ]

        self._recompute_gen_dist()
        self._init_belief_prior()
        self.dist_enemy_front = [999] * N
        self.initialized = True

    def _recompute_gen_dist(self):
        dist = [-1] * self.N
        dist[self.my_gen] = 0
        q = deque([self.my_gen])
        seen_t = self.seen_terrain
        adj = self.adj
        max_d = 1
        while q:
            u = q.popleft()
            du = dist[u] + 1
            for v, _ in adj[u]:
                if dist[v] == -1 and seen_t[v] not in (MOUNTAIN, FOG_OBSTACLE):
                    dist[v] = du
                    if du > max_d:
                        max_d = du
                    q.append(v)
        self.dist_my_gen = dist
        self.max_dist_my_gen = max_d

    def _init_belief_prior(self):
        N = self.N
        gr, gc = self.coords[self.my_gen]
        mir_r = self.H - 1 - gr
        mir_c = self.W - 1 - gc
        max_d = max(1, self.max_dist_my_gen)
        max_m = max(1, self.H + self.W - 2)
        prob = [0.0] * N
        total = 0.0
        for i in range(N):
            if self.seen_terrain[i] in (MOUNTAIN, CITY, FOG_OBSTACLE):
                continue
            d = self.dist_my_gen[i]
            if d < 0:
                continue
            ratio = d / max_d
            if ratio < 0.30:
                w = 0.015
            elif ratio < 0.52:
                w = 0.28 + (ratio - 0.30) * 2.4
            else:
                w = 0.78 + (ratio - 0.52) * 1.15
            r, c = self.coords[i]
            w += 0.40 * (1.0 - (abs(r - mir_r) + abs(c - mir_c)) / max_m)
            prob[i] = w
            total += w
        if total > 0.0:
            inv = 1.0 / total
            for i in range(N):
                prob[i] *= inv
        self.prob = prob

    # =========================================================================
    # 分幀 Beam Search 開局求解器（s=2..17 預計算 s=18..49 多臂開局）
    # =========================================================================
    def _init_beam_solver(self):
        gpar = self.growth_parity if self.growth_parity is not None else 1
        self.beam_gpar = gpar
        sim_start = 18
        # 計算 step = 18 時王城預期兵力
        cur_a = self.army[self.my_gen]
        if self.step < sim_start:
            proj_a = cur_a + sum(1 for k in range(self.step + 1, sim_start + 1) if k % 2 == gpar)
        else:
            proj_a = cur_a
            sim_start = self.step

        self.beam_sim_step = sim_start
        owned0 = 1 << self.my_gen
        # State: (score, land, gen_a, active_tuple, owned_mask, last_dst, max_prog, actions_tuple)
        # active_tuple: ((pos, arm), ...) 只保留 >=2 的非王城格
        self.beam_states = [(0.0, 1, proj_a, (), owned0, -1, self.beam_dist_aim[self.my_gen], ())]
        self.beam_initialized = True
        if sim_start > self.beam_sim_end:
            self.beam_done = True

    def _step_beam_solver(self, budget_sec: float = 0.0032):
        if self.beam_done or not self.beam_initialized:
            return
        t_end = time.perf_counter() + budget_sec
        my_gen = self.my_gen
        p_adj = self.beam_pass_adj
        d_aim = self.beam_dist_aim
        gen_d_aim = d_aim[my_gen]
        gpar = self.beam_gpar
        BEAM_W = 20

        # 每次最多推進 2 層（s=2..17 共 16 步 -> 32 層完整算到 s=49）
        plies_this_call = 0
        while self.beam_sim_step <= self.beam_sim_end and plies_this_call < 2:
            if time.perf_counter() > t_end:
                break
            t = self.beam_sim_step
            next_grow = 1 if ((t + 1) % 2 == gpar) else 0
            is_late = (t >= 42)
            gen_min = 2 if t >= 45 else 3

            next_map = {}

            for _, land, gen_a, act_t, owned, last_d, best_d_aim, acts in self.beam_states:
                # 1. WAIT（前段允許蓄兵）
                if t <= 47 and (gen_a < 18 or not act_t):
                    ng = gen_a + next_grow
                    key = (owned, ng, act_t)
                    sc = land * 14.0 + (gen_d_aim - best_d_aim) * 1.45 + ng * 0.28 + (len(act_t) * 0.5)
                    prev = next_map.get(key)
                    if prev is None or sc > prev[0]:
                        next_map[key] = (sc, land, ng, act_t, owned, last_d, best_d_aim, acts + (None,))

                # 2. 延續 active tip（優先 last_d，其次其餘 >=2 兵格）
                if act_t:
                    act_list = list(act_t)
                    # 只對最多 2 個最優 tip 展開（last_d 優先），控制 branching
                    cand_indices = []
                    for i, (p, a) in enumerate(act_list):
                        if p == last_d:
                            cand_indices.insert(0, i)
                        elif is_late or a >= 3:
                            cand_indices.append(i)
                    for idx_a in cand_indices[:2]:
                        pos, arm = act_list[idx_a]
                        # 找尚未佔領的可通行鄰格
                        unowned_nbs = []
                        for v in p_adj[pos]:
                            if not ((owned >> v) & 1):
                                own_nb = 0
                                free_nb = 0
                                for w in p_adj[v]:
                                    if (owned >> w) & 1:
                                        own_nb += 1
                                    else:
                                        free_nb += 1
                                vsc = -d_aim[v] * 1.15 - own_nb * 2.7 + free_nb * 0.95
                                if free_nb == 0:
                                    vsc -= 6.5
                                unowned_nbs.append((vsc, v))
                        if not unowned_nbs:
                            continue
                        unowned_nbs.sort(reverse=True)
                        for _, v in unowned_nbs[:2]:
                            new_arm = arm - 1
                            new_owned = owned | (1 << v)
                            new_land = land + 1
                            new_act = act_list[:idx_a] + act_list[idx_a + 1:]
                            if new_arm >= 2:
                                new_act.append((v, new_arm))
                            new_act_t = tuple(sorted(new_act))
                            ng = gen_a + next_grow
                            nb_best = d_aim[v] if d_aim[v] < best_d_aim else best_d_aim
                            key = (new_owned, ng, new_act_t)
                            sc = new_land * 14.0 + (gen_d_aim - nb_best) * 1.45 + ng * 0.28 + (new_arm * 0.15)
                            prev = next_map.get(key)
                            if prev is None or sc > prev[0]:
                                next_map[key] = (sc, new_land, ng, new_act_t, new_owned, v, nb_best, acts + ((pos, v),))

                # 3. 從 my_gen 派出新臂（0 回頭浪費！）
                if gen_a >= gen_min:
                    g_unowned = []
                    for v in p_adj[my_gen]:
                        if not ((owned >> v) & 1):
                            own_nb = 0
                            free_nb = 0
                            for w in p_adj[v]:
                                if (owned >> w) & 1:
                                    own_nb += 1
                                else:
                                    free_nb += 1
                            vsc = -d_aim[v] * 1.20 - own_nb * 2.5 + free_nb * 1.0
                            if free_nb == 0:
                                vsc -= 6.5
                            g_unowned.append((vsc, v))
                    if g_unowned:
                        g_unowned.sort(reverse=True)
                        for _, v in g_unowned[:2]:
                            new_arm = gen_a - 1
                            new_owned = owned | (1 << v)
                            new_land = land + 1
                            new_act = list(act_t)
                            if new_arm >= 2:
                                new_act.append((v, new_arm))
                            new_act_t = tuple(sorted(new_act))
                            ng = 1 + next_grow
                            nb_best = d_aim[v] if d_aim[v] < best_d_aim else best_d_aim
                            key = (new_owned, ng, new_act_t)
                            sc = new_land * 14.0 + (gen_d_aim - nb_best) * 1.45 + ng * 0.28 + (new_arm * 0.15)
                            prev = next_map.get(key)
                            if prev is None or sc > prev[0]:
                                next_map[key] = (sc, new_land, ng, new_act_t, new_owned, v, nb_best, acts + ((my_gen, v),))
                    elif gen_a >= 4 and t <= 47:
                        # my_gen 四鄰皆已佔領 -> 短路 BFS 沿己方格出城
                        hop = self._beam_exit_hop(my_gen, owned, max_d=min(gen_a - 1, 49 - t))
                        if hop != -1:
                            # hop 肯定在 owned 內
                            new_act_d = dict(act_t)
                            new_act_d[hop] = new_act_d.get(hop, 1) + (gen_a - 1)
                            new_act_t = tuple(sorted((p, a) for p, a in new_act_d.items() if a >= 2))
                            ng = 1 + next_grow
                            key = (owned, ng, new_act_t)
                            sc = land * 14.0 + (gen_d_aim - best_d_aim) * 1.45 + ng * 0.25 + 0.6
                            prev = next_map.get(key)
                            if prev is None or sc > prev[0]:
                                next_map[key] = (sc, land, ng, new_act_t, owned, hop, best_d_aim, acts + ((my_gen, hop),))

            if not next_map:
                self._finalize_beam_plan()
                return

            sorted_next = sorted(next_map.values(), key=lambda x: x[0], reverse=True)
            self.beam_states = sorted_next[:BEAM_W]
            self.beam_sim_step += 1
            plies_this_call += 1

        if self.beam_sim_step > self.beam_sim_end or self.step >= 18:
            self._finalize_beam_plan()

    def _beam_exit_hop(self, src: int, owned: int, max_d: int) -> int:
        p_adj = self.beam_pass_adj
        q = deque([(src, 0)])
        parent = {src: -1}
        while q:
            u, d = q.popleft()
            if u != src and not ((owned >> u) & 1):
                cur = u
                while parent[cur] != src and parent[cur] != -1:
                    cur = parent[cur]
                return cur if parent[cur] == src else -1
            if d >= max_d:
                continue
            for v in p_adj[u]:
                if v not in parent:
                    parent[v] = u
                    q.append((v, d + 1))
        return -1

    def _finalize_beam_plan(self):
        self.beam_done = True
        if not self.beam_states:
            self.opening_plan_ok = False
            return
        best = max(self.beam_states, key=lambda x: x[1] * 18.0 + (self.beam_dist_aim[self.my_gen] - x[6]) * 2.2 + x[2] * 0.2)
        acts = best[7]
        plan = {}
        start_s = self.beam_sim_end - len(acts) + 1
        # 以初始模擬步對齊
        start_s = self.beam_sim_step - len(acts)
        for i, mv in enumerate(acts):
            if mv is not None:
                plan[start_s + i] = mv
        self.opening_plan = plan
        self.opening_plan_ok = bool(plan)

    # =========================================================================
    # 狀態同步、經濟滑動視窗、幽靈追蹤、真實連通光錐信念場
    # =========================================================================
    def _update_state(self, obs: dict):
        self.step = obs["step"]
        self.move_deadline = time.perf_counter() + 0.011  # 嚴控 Tmax < 12ms

        if not obs.get("last_move_ok", True):
            self.last_move = None
            self.last_gather_dst = -1
            self.expand_head = -1
            self.opening_tip = -1
            self.opening_plan_ok = False

        eg = obs["enemy_general"]
        if eg is not None:
            self.enemy_gen = eg[0] * self.W + eg[1]

        raw_t = obs["terrain"]
        raw_o = obs["owner"]
        raw_a = obs["army"]
        raw_v = obs["visible"]

        N, W, H = self.N, self.W, self.H
        me, enemy = self.me, self.enemy
        step = self.step

        t_flat = [0] * N
        o_flat = [NEUTRAL] * N
        a_flat = [0] * N
        v_flat = [False] * N

        seen_t = self.seen_terrain
        ever_s = self.ever_seen
        last_s = self.last_seen_step
        last_o = self.last_seen_owner
        last_a = self.last_seen_army
        known_cities = self.known_cities
        prob = self.prob

        my_tiles = []
        enemy_vis = []
        my_cities_cnt = 0
        vis_enemy_cities = 0
        pass_changed = False
        new_contacts = []
        curr_vis_enemy = {}

        for r in range(H):
            off = r * W
            rt, ro, ra, rv = raw_t[r], raw_o[r], raw_a[r], raw_v[r]
            for c in range(W):
                idx = off + c
                tv, ov, av, vv = rt[c], ro[c], ra[c], rv[c]
                t_flat[idx] = tv
                o_flat[idx] = ov
                a_flat[idx] = av
                v_flat[idx] = vv

                if vv:
                    prev_t = seen_t[idx]
                    if (prev_t == FOG_OBSTACLE and tv == CITY) or (prev_t == FOG and tv == MOUNTAIN):
                        pass_changed = True
                    seen_t[idx] = tv
                    if not ever_s[idx]:
                        ever_s[idx] = True
                        if idx != self.enemy_gen:
                            prob[idx] = 0.0
                            self.prob_dirty = True
                    last_s[idx] = step
                    last_o[idx] = ov
                    last_a[idx] = av
                    if tv == CITY:
                        known_cities.add(idx)
                        prob[idx] = 0.0

                    if ov == me:
                        my_tiles.append(idx)
                        if tv == CITY:
                            my_cities_cnt += 1
                    elif ov == enemy:
                        enemy_vis.append(idx)
                        curr_vis_enemy[idx] = av
                        if tv == CITY:
                            vis_enemy_cities += 1
                        if idx not in self.enemy_contacts:
                            self.enemy_contacts[idx] = step
                            new_contacts.append(idx)

        self.terrain = t_flat
        self.owner = o_flat
        self.army = a_flat
        self.visible = v_flat
        self.my_tiles = my_tiles
        self.enemy_vis_tiles = enemy_vis
        self.my_cities_count = my_cities_cnt

        if pass_changed:
            self._recompute_gen_dist()

        # 觀測敵軍移動流向（反推補給源與敵王方向）
        flow_events = []
        if self.prev_vis_enemy and curr_vis_enemy:
            for e_idx, e_arm in curr_vis_enemy.items():
                prev_a = self.prev_vis_enemy.get(e_idx, 0)
                if e_arm >= prev_a + 4:
                    for nb, _ in self.adj[e_idx]:
                        p_nb = self.prev_vis_enemy.get(nb, 0)
                        c_nb = curr_vis_enemy.get(nb, 0)
                        if p_nb >= 5 and p_nb - c_nb >= 4:
                            flow_events.append((nb, e_idx))
                            break

        self._update_ghosts(curr_vis_enemy)
        self.prev_vis_enemy = curr_vis_enemy

        scores = obs["scores"]
        my_sc, en_sc = scores[me], scores[enemy]
        self.my_land_total = my_sc["land"]
        self.my_army_total = my_sc["army"]
        self.enemy_land_total = en_sc["land"]
        self.enemy_army_total = en_sc["army"]
        self.score_hist.append((step, my_sc["land"], my_sc["army"], en_sc["land"], en_sc["army"]))

        self._infer_economy_window(my_sc, en_sc, vis_enemy_cities)
        self.prev_scores = (my_sc["land"], my_sc["army"], en_sc["land"], en_sc["army"])

        if enemy_vis and (new_contacts or step - self.last_front_bfs_step >= 4):
            self._update_enemy_front_dist(enemy_vis)

        if self.enemy_gen is None:
            should_neg = (not self.enemy_contacts and step >= 34 and step - self.last_prob_update >= 6)
            if new_contacts or flow_events or should_neg or (self.prob_dirty and step - self.last_prob_update >= 4):
                self._update_belief_field(new_contacts, flow_events)

    def _update_ghosts(self, curr_vis_enemy: dict):
        visible = self.visible
        seen_t = self.seen_terrain
        adj = self.adj
        owner = self.owner
        enemy = self.enemy

        next_ghosts = []
        for g in self.ghosts:
            age = g["age"] + 1
            if age > 3:
                continue
            new_pos = set()
            reappeared = False
            for u in g["pos"]:
                if visible[u] and owner[u] == enemy and self.army[u] >= max(4, g["army"] - 3):
                    reappeared = True
                    break
                if not visible[u] and seen_t[u] not in (MOUNTAIN, FOG_OBSTACLE):
                    new_pos.add(u)
                for nb, _ in adj[u]:
                    if not visible[nb] and seen_t[nb] not in (MOUNTAIN, FOG_OBSTACLE):
                        new_pos.add(nb)
                        if len(new_pos) >= 16:
                            break
                if len(new_pos) >= 16:
                    break
            if not reappeared and new_pos:
                next_ghosts.append({"pos": new_pos, "army": g["army"], "age": age})

        if self.prev_vis_enemy:
            dist_g = self.dist_my_gen
            for e_idx, prev_a in self.prev_vis_enemy.items():
                if prev_a < 7 or dist_g[e_idx] <= 0 or dist_g[e_idx] > 7:
                    continue
                if e_idx in curr_vis_enemy:
                    drop = prev_a - curr_vis_enemy[e_idx]
                    if drop < 7:
                        continue
                    fog_nbs = [
                        nb for nb, _ in adj[e_idx]
                        if not visible[nb] and seen_t[nb] not in (MOUNTAIN, FOG_OBSTACLE) and 0 < dist_g[nb] <= dist_g[e_idx]
                    ]
                    if fog_nbs:
                        next_ghosts.append({"pos": set(fog_nbs), "army": drop, "age": 1})
                elif not visible[e_idx]:
                    fog_nbs = {e_idx}
                    for nb, _ in adj[e_idx]:
                        if not visible[nb] and seen_t[nb] not in (MOUNTAIN, FOG_OBSTACLE) and 0 < dist_g[nb] <= dist_g[e_idx]:
                            fog_nbs.add(nb)
                    next_ghosts.append({"pos": fog_nbs, "army": prev_a, "age": 1})

        if len(next_ghosts) > 3:
            next_ghosts.sort(key=lambda g: g["army"] - g["age"] * 2, reverse=True)
            next_ghosts = next_ghosts[:3]
        self.ghosts = next_ghosts

    def _infer_economy_window(self, my_sc: dict, en_sc: dict, vis_enemy_cities: int):
        if self.prev_scores is None:
            return
        pm_l, pm_a, pe_l, pe_a = self.prev_scores
        dm_a = my_sc["army"] - pm_a
        de_l = en_sc["land"] - pe_l
        de_a = en_sc["army"] - pe_a
        step = self.step

        if self.growth_parity is None and step <= 4:
            if dm_a == 1:
                self.growth_parity = step % 2
            elif dm_a >= 2 and pm_l == 1 and my_sc["land"] == 1:
                self.growth_parity = step % 2
                self.tick_parity = step % 50

        if self.tick_parity is None and 49 <= step <= 52:
            if dm_a >= max(8, pm_l - 3):
                self.tick_parity = step % 50

        is_growth = (self.growth_parity is not None) and (step % 2 == self.growth_parity)
        is_tick = (
            (self.tick_parity is not None and (step % 50 == self.tick_parity))
            or (self.tick_parity is None and step > 10 and (step % 50 in (0, 1)) and dm_a >= max(8, pm_l - 4))
        )

        exp_my_growth = (1 + self.my_cities_count) if is_growth else 0
        if is_tick:
            exp_my_growth += pm_l
        exp_en_growth = (1 + self.enemy_est_cities) if is_growth else 0
        if is_tick:
            exp_en_growth += pe_l

        # 嚴格要求連續 2 個非交戰生兵步樣本一致才更新敵城數
        if is_growth and not is_tick:
            if abs(dm_a - exp_my_growth) <= 1 and de_l >= 0 and 1 <= de_a <= 16:
                inferred = de_a - 1
                self.city_samples.append(inferred)
                if len(self.city_samples) >= 2 and self.city_samples[-1] == self.city_samples[-2]:
                    self.enemy_est_cities = max(vis_enemy_cities, inferred)

        # 偵測對手開中立城（單步暴跌 26~56 兵且地皮變化 0~1，10 步去重）
        if not is_tick:
            if 26 <= (exp_en_growth - de_a) <= 56 and (exp_my_growth - dm_a) <= 6 and 0 <= de_l <= 1:
                self.enemy_city_pop_step = step
                if step - self.last_pop_counted >= 10:
                    self.last_pop_counted = step
                    self.enemy_pop_count += 1
                    self.enemy_est_cities = max(self.enemy_est_cities + 1, vis_enemy_cities)

        if vis_enemy_cities > self.enemy_est_cities:
            self.enemy_est_cities = vis_enemy_cities

        # 滑動視窗判斷對手是否為高農地 / 開城流（用來抓真空窗與調整插針積極度）
        land_slope_30 = 0.0
        if len(self.score_hist) >= 20:
            old_s, _, _, old_el, _ = self.score_hist[max(0, len(self.score_hist) - 31)]
            land_slope_30 = (en_sc["land"] - old_el) / max(1, step - old_s)
        self.enemy_is_macro = (
            (step >= 72 and en_sc["land"] >= 48)
            or (step >= 65 and en_sc["land"] >= my_sc["land"] + 12)
            or (self.enemy_pop_count >= 1 and step <= 260)
            or (step >= 100 and land_slope_30 >= 0.42)
        )

    def _update_enemy_front_dist(self, enemy_vis: list):
        dist = [999] * self.N
        q = deque()
        for e in enemy_vis:
            dist[e] = 0
            q.append(e)
        seen_t = self.seen_terrain
        adj = self.adj
        while q:
            u = q.popleft()
            du = dist[u] + 1
            for v, _ in adj[u]:
                if dist[v] == 999 and seen_t[v] not in (MOUNTAIN, FOG_OBSTACLE):
                    dist[v] = du
                    q.append(v)
        self.dist_enemy_front = dist
        self.last_front_bfs_step = self.step

    def _light_cone_bfs(self, origin: int, max_dist: int):
        """真實地形連通光錐 BFS（阻擋山與未開城障）"""
        dist = [-1] * self.N
        dist[origin] = 0
        q = deque([origin])
        seen_t = self.seen_terrain
        adj = self.adj
        block_fog_obs = (self.step < 100 and self.enemy_pop_count == 0)
        while q:
            u = q.popleft()
            du = dist[u]
            if du >= max_dist:
                continue
            nd = du + 1
            for v, _ in adj[u]:
                if dist[v] != -1:
                    continue
                tv = seen_t[v]
                if tv == MOUNTAIN or (block_fog_obs and tv == FOG_OBSTACLE):
                    continue
                dist[v] = nd
                q.append(v)
        return dist

    def _update_belief_field(self, new_contacts: list, flow_events: list):
        N = self.N
        prob = self.prob
        ever_s = self.ever_seen
        seen_t = self.seen_terrain
        coords = self.coords
        dist_g = self.dist_my_gen
        gr, gc = coords[self.my_gen]
        step = self.step

        # 1. 負向消去（久未接敵 -> 敵王不太可能藏在近圈）
        if not self.enemy_contacts and step >= 34:
            elim_r = min(14, step // 5)
            for i in range(N):
                if prob[i] > 0.0 and 0 <= dist_g[i] <= elim_r:
                    prob[i] *= 0.85

        # 2. 真實連通光錐 + 接觸後方向量（單局最多跑 3 次 BFS，零效能負擔）
        if new_contacts:
            e0 = new_contacts[0]
            if self.cone_bfs_count < 3 and step - self.last_cone_bfs_step >= 16:
                hard_max = max(6, step - 4)
                cone = self._light_cone_bfs(e0, min(hard_max, 28))
                self.cone_bfs_count += 1
                self.last_cone_bfs_step = step
                er, ec = coords[e0]
                vx, vy = er - gr, ec - gc
                vnorm = math.hypot(vx, vy) + 1e-6
                pref_d = min(15.0, max(5.0, step * 0.17))
                for i in range(N):
                    if prob[i] <= 0.0:
                        continue
                    cd = cone[i]
                    if cd < 0 or cd > hard_max:
                        prob[i] *= 0.04
                        continue
                    ir, ic = coords[i]
                    dx, dy = ir - er, ic - ec
                    cos_sim = (dx * vx + dy * vy) / ((math.hypot(dx, dy) + 1e-6) * vnorm)
                    dist_f = math.exp(-abs(cd - pref_d) * 0.13)
                    dir_f = 1.0 + 0.60 * max(-0.4, cos_sim)
                    prob[i] *= (0.40 + 1.45 * dist_f) * dir_f
            else:
                for e_idx in new_contacts[:2]:
                    er, ec = coords[e_idx]
                    hard_max = max(6, step - 4)
                    vx, vy = er - gr, ec - gc
                    vnorm = math.hypot(vx, vy) + 1e-6
                    pref_d = min(15.0, max(5.0, step * 0.17))
                    for i in range(N):
                        if prob[i] <= 0.0:
                            continue
                        ir, ic = coords[i]
                        md = abs(ir - er) + abs(ic - ec)
                        if md > hard_max:
                            prob[i] *= 0.04
                            continue
                        dx, dy = ir - er, ic - ec
                        cos_sim = (dx * vx + dy * vy) / ((math.hypot(dx, dy) + 1e-6) * vnorm)
                        dist_f = math.exp(-abs(md - pref_d) * 0.14)
                        dir_f = 1.0 + 0.55 * max(-0.4, cos_sim)
                        prob[i] *= (0.45 + 1.38 * dist_f) * dir_f

        # 3. 兵流起源反推
        W = self.W
        for src, dst in flow_events[:2]:
            sr, sc = coords[src]
            dr = src // W - dst // W
            dc = src % W - dst % W
            for i in range(N):
                if prob[i] <= 0.0:
                    continue
                ir, ic = coords[i]
                if abs(ir - sr) + abs(ic - sc) <= 18:
                    if (ir - sr) * dr + (ic - sc) * dc > 0:
                        prob[i] *= 1.35

        # 4. 歸一化
        total = 0.0
        for i in range(N):
            if ever_s[i] or seen_t[i] in (MOUNTAIN, CITY, FOG_OBSTACLE):
                prob[i] = 0.0
            else:
                total += prob[i]
        if total > 1e-12:
            inv = 1.0 / total
            for i in range(N):
                prob[i] *= inv
        else:
            cnt = 0
            for i in range(N):
                if not ever_s[i] and seen_t[i] not in (MOUNTAIN, CITY, FOG_OBSTACLE):
                    prob[i] = 1.0
                    cnt += 1
            if cnt > 0:
                inv = 1.0 / cnt
                for i in range(N):
                    prob[i] *= inv

        self.prob_dirty = False
        self.last_prob_update = step

    # =========================================================================
    # 主決策入口（單核瀑布流＋多格 Minimax 精修）
    # =========================================================================
    def move(self, obs: dict):
        if not self.initialized:
            self._init_map(obs)

        self._update_state(obs)
        if not self.my_tiles:
            return None

        # 開局空轉期間 (s=2..17) 分幀預計算多臂開局 Beam Search
        if self.phase == PHASE_OPENING and not self.beam_done and self.step >= 2:
            if not self.beam_initialized:
                self._init_beam_solver()
            self._step_beam_solver(budget_sec=0.0032)

        # 優先級 0 & 1：精確算殺 vs 王城危機（含換家判定）
        lethal_steps, kill_move = self._check_instant_kill()
        threat = self._scan_defense_threat()

        if kill_move is not None:
            if threat is None:
                return self._commit_move(kill_move)
            en_eta = threat[0]
            if lethal_steps < en_eta or (lethal_steps == en_eta and (self.step % 2 == self.me)):
                return self._commit_move(kill_move)

        if threat is not None:
            def_move = self._execute_defense(threat)
            if def_move is not None:
                self.opening_plan_ok = False  # 受襲立刻中止開局腳本
                self.last_gather_dst = -1
                return self._commit_move(def_move)

        # 優先級 2：更新單核三階段狀態
        self._update_phase()

        # 優先級 3：執行當前階段
        chosen = None
        if self.phase == PHASE_OPENING:
            chosen = self._move_opening()
        elif self.phase == PHASE_BUILD:
            chosen = self._move_build()
        else:
            chosen = self._move_execution()

        if chosen is None and self.phase != PHASE_OPENING:
            chosen = self._fallback_expand()

        # 優先級 4：真正的多格 4-ply Alpha-Beta Minimax 交戰微操（含支援兵與 half=True）
        if (
            chosen is not None
            and self.enemy_vis_tiles
            and self.phase != PHASE_OPENING
            and time.perf_counter() < self.move_deadline - 0.0022
        ):
            target_goal = self.enemy_gen if self.enemy_gen is not None else self.locked_hunt_target
            refined = self._multi_unit_minimax(chosen, target_goal)
            if refined == "HOLD":
                hold_src = chosen[0]
                g_alt = self._pcst_gather(
                    hold_src,
                    mode="budget",
                    budget=8,
                    needed_army=0,
                    min_army=2,
                    reserve_gen=self._dynamic_gen_reserve(),
                    max_hops=14,
                )
                if g_alt is not None:
                    chosen = g_alt
            elif refined is not None:
                chosen = refined
                if chosen[0] == self.spearhead_idx:
                    self.spearhead_idx = chosen[1]

        return self._commit_move(chosen)

    def _commit_move(self, move):
        if move is None or len(move) != 3:
            return None
        src, dst, half = move
        if not (0 <= src < self.N and 0 <= dst < self.N):
            return None
        if self.owner[src] != self.me or self.army[src] < 2:
            return None
        if self.terrain[dst] in (MOUNTAIN, FOG_OBSTACLE):
            return None

        d_char = None
        for nb, dc in self.adj[src]:
            if nb == dst:
                d_char = dc
                break
        if d_char is None:
            return None

        self.last_move = (src, dst)
        self.recent_moves.append((src, dst))
        sr, sc = self.coords[src]
        return (sr, sc, d_char, True) if half else (sr, sc, d_char)

    # =========================================================================
    # 精確算殺與依地圖分流的動態護王層
    # =========================================================================
    def _check_instant_kill(self):
        eg = self.enemy_gen
        if eg is None:
            return (999, None)

        me = self.me
        owner = self.owner
        army = self.army
        eg_army = (
            army[eg]
            if self.visible[eg]
            else self.last_seen_army[eg] + max(0, (self.step - self.last_seen_step[eg]) // 2)
        )
        extra = 1 if (self.step % 2 != me) else 0

        best_src = -1
        best_arm = -1
        for nb, _ in self.adj[eg]:
            if owner[nb] == me and army[nb] >= eg_army + 2 + extra:
                if army[nb] > best_arm:
                    best_arm = army[nb]
                    best_src = nb
        if best_src != -1:
            return (1, (best_src, eg, False))

        er, ec = self.coords[eg]
        best_u = -1
        best_key = 1e9
        for u in self.my_tiles:
            au = army[u]
            if au >= max(10, eg_army + 4):
                ur, uc = self.coords[u]
                md = abs(ur - er) + abs(uc - ec)
                if md <= 15:
                    k = md - au * 0.14
                    if k < best_key:
                        best_key = k
                        best_u = u
        if best_u == -1:
            return (999, None)

        path = self._dijkstra_path(best_u, eg, army[best_u], allow_fog_obs=False)
        if path and 2 <= len(path) <= 16 and self._simulate_lethal(path):
            self.spearhead_idx = path[1]
            return (len(path) - 1, (path[0], path[1], False))
        return (999, None)

    def _simulate_lethal(self, path: list) -> bool:
        me = self.me
        enemy = self.enemy
        owner = self.owner
        army = self.army
        seen_t = self.seen_terrain
        rem = army[path[0]]
        eg = path[-1]

        for step_i in range(1, len(path)):
            v = path[step_i]
            rem -= 1
            if rem <= 0:
                return False
            if owner[v] == me:
                rem += army[v]
            elif v == eg:
                base_a = (
                    army[v]
                    if self.visible[v]
                    else self.last_seen_army[v] + max(0, (self.step - self.last_seen_step[v]) // 2)
                )
                growth = (step_i + 1) // 2 + (2 if self.step % 2 != me else 1)
                return rem > base_a + growth
            elif owner[v] == enemy:
                cost = army[v] + ((step_i // 2) + 1 if seen_t[v] == CITY else 0)
                rem -= cost
                if rem <= 0:
                    return False
            else:
                if seen_t[v] == CITY:
                    cost = army[v] if self.visible[v] else max(45, self.last_seen_army[v])
                    rem -= cost
                    if rem <= 0:
                        return False
                elif seen_t[v] in (FOG_OBSTACLE, MOUNTAIN):
                    return False
        return False

    def _scan_defense_threat(self):
        if not self.enemy_vis_tiles:
            return None

        my_gen = self.my_gen
        dist_g = self.dist_my_gen
        army = self.army
        gen_army = army[my_gen]
        alert_rad = 10 if self.map_type == "choke_fort" else 9

        worst = None
        worst_score = -1e9
        for e in self.enemy_vis_tiles:
            ea = army[e]
            if ea < 3:
                continue
            d = dist_g[e]
            if d <= 0 or d > alert_rad:
                continue
            arrive_e = ea - max(0, d - 1)
            proj_gen = gen_army + (d // 2)
            deficit = arrive_e - proj_gen
            if (d <= 2 and ea >= 4) or deficit >= -1 or (d <= 4 and ea >= max(8, gen_army)):
                urg = deficit * 4.2 + (alert_rad + 1 - d) * 3.8 + ea * 0.25
                if urg > worst_score:
                    worst_score = urg
                    worst = (d, e, ea, deficit)
        return worst

    def _execute_defense(self, threat):
        e_dist, e_idx, e_army, deficit = threat
        my_gen = self.my_gen
        dist_g = self.dist_my_gen
        army = self.army
        owner = self.owner
        me = self.me

        # 1. 相鄰迎頭痛擊／貼臉反殺
        best_intercept = None
        best_iscore = -1e9
        for nb, _ in self.adj[e_idx]:
            if owner[nb] == me and army[nb] >= 3:
                if nb == my_gen and e_dist == 1:
                    if army[nb] - 1 > e_army:
                        return (nb, e_idx, False)
                    continue
                if army[nb] - 1 >= e_army * 0.75:
                    sc = (army[nb] - e_army) * 2.0 + (12.0 if army[nb] - 1 > e_army else 0.0)
                    if sc > best_iscore:
                        best_iscore = sc
                        best_intercept = (nb, e_idx, False)
        if best_intercept is not None:
            return best_intercept

        # 2. 準點回防：大幅優先拉「趕得上進王城」的兵力
        if deficit >= -2 or e_dist <= 5:
            best_pull = None
            best_pscore = -1e9
            for u in self.my_tiles:
                if u == my_gen:
                    continue
                au = army[u]
                if au < 3:
                    continue
                du = dist_g[u]
                if du <= 0 or du > e_dist + 2:
                    continue
                next_hop = -1
                best_nh_a = -1
                for nb, _ in self.adj[u]:
                    if dist_g[nb] == du - 1:
                        if owner[nb] == me:
                            sc_nh = 110 + army[nb]
                        elif owner[nb] == self.enemy and au - 1 > army[nb]:
                            sc_nh = 85
                        elif self.seen_terrain[nb] != CITY:
                            sc_nh = 40
                        else:
                            continue
                        if sc_nh > best_nh_a:
                            best_nh_a = sc_nh
                            next_hop = nb
                if next_hop != -1:
                    on_time = 36.0 if du <= e_dist else 0.0
                    pscore = on_time + (au - 1) / (du + 0.5)
                    if pscore > best_pscore:
                        best_pscore = pscore
                        best_pull = (u, next_hop, False)
            if best_pull is not None:
                return best_pull

        # 3. 卡住必經狹口
        if e_dist >= 2:
            for nb, _ in self.adj[e_idx]:
                if dist_g[nb] == e_dist - 1 and owner[nb] != me and self.seen_terrain[nb] != CITY:
                    for u, _ in self.adj[nb]:
                        if owner[u] == me and u != my_gen and army[u] >= max(5, e_army // 2):
                            return (u, nb, False)
        return None

    def _dynamic_gen_reserve(self) -> int:
        """
        依地圖與實際威脅分流的動態駐軍：
          - rush_open / 安全遠戰：精簡 1~5 兵，確保中期死球火力飽滿（吃下 chimera_b/rush_open 優勢）
          - choke_fort / 近敵威脅 / 新幽靈：保留 6~16 兵防偷家（守住 v4 的 choke_fort 56.7% 護城河）
        """
        d = self.dist_enemy_front[self.my_gen]
        ghost_close = any(
            g["age"] <= 2 and g["army"] >= 7 and any(0 < self.dist_my_gen[gp] <= 6 for gp in g["pos"])
            for g in self.ghosts
        )
        if self.map_type == "rush_open":
            if d <= 7 or ghost_close:
                return 6
            return 1

        if self.map_type == "choke_fort":
            if d <= 9 or ghost_close:
                return max(6, min(16, int(self.enemy_army_total * 0.20)))
            return 6 if self.step >= 75 else 2

        # standard / macro_rich / macro_wide
        if d <= 8 or ghost_close:
            return max(6, min(14, int(self.enemy_army_total * 0.18)))
        if self.enemy_is_macro:
            return 2 if self.step >= 85 else 1
        return 4 if self.step >= 85 else 1

    # =========================================================================
    # 單核三階段狀態轉移（只有向前推進，絕無 MACRO 退縮循環）
    # =========================================================================
    def _update_phase(self):
        step = self.step
        my_a = self.my_army_total
        en_a = max(1, self.enemy_army_total)
        enemy_popped = (step - self.enemy_city_pop_step) <= 18

        if self.phase == PHASE_OPENING:
            if step >= 50:
                if self.enemy_gen is not None:
                    self._enter_execution()
                else:
                    self.phase = PHASE_BUILD
            return

        if self.phase == PHASE_BUILD:
            # 提前點火條件：見到敵王、抓對手剛開中立城真空窗、或強勢接觸
            early_trigger = (
                (self.enemy_gen is not None and step >= 64)
                or (enemy_popped and step >= 64 and my_a >= en_a * 0.88)
                or (step >= 70 and bool(self.enemy_vis_tiles) and my_a >= en_a * 1.12)
            )
            # 正常中期略偏後出兵條件（兼顧 s=100 結算體質）
            ready_land = (step >= self.cfg_build_min_step and self.my_land_total >= self.cfg_build_land)
            ready_time = (step >= self.cfg_launch_step)

            if early_trigger or ready_land or ready_time:
                self._enter_execution()

    def _enter_execution(self):
        self.phase = PHASE_EXECUTION
        self.exec_start_step = self.step
        self.wave_count = 1
        self.spear_reloading = True
        self.relay_steps = 0
        self.city_target = -1
        self.city_pad = -1
        self.expand_head = -1
        self.spearhead_idx = self._select_best_spearhead()

    # =========================================================================
    # 階段 1：OPENING（優先執行分幀 Beam Search 腳本，失效退回啟發式蛇行）
    # =========================================================================
    def _move_opening(self):
        step = self.step
        my_gen = self.my_gen
        army = self.army
        owner = self.owner

        # 執行 Beam Search 預計算腳本
        if self.opening_plan_ok and self.beam_done and self.opening_plan:
            if step < 18:
                return None
            if step in self.opening_plan:
                src, dst = self.opening_plan[step]
                if owner[src] == self.me and army[src] >= 2 and self.terrain[dst] not in (MOUNTAIN, FOG_OBSTACLE):
                    self.opening_tip = dst
                    return (src, dst, False)
                # 計劃失配（例如遭遇意外阻擋），無縫轉入啟發式
                self.opening_plan_ok = False
            elif step < 45:
                # 腳本明確要求本步蓄兵等待
                return None

        # 啟發式多臂保底開局
        if step < 23:
            return None

        aim_r, aim_c = self.beam_aim_r, self.beam_aim_c
        tip = self.opening_tip
        if tip != -1 and owner[tip] == self.me and army[tip] >= 2:
            nxt = self._best_opening_neighbor(tip, aim_r, aim_c)
            if nxt != -1:
                self.opening_tip = nxt
                return (tip, nxt, False)
            if army[tip] >= 3 and step <= 47:
                step_out = self._step_toward_nearest_neutral(tip, max_dist=min(army[tip] - 1, 49 - step))
                if step_out != -1:
                    self.opening_tip = step_out
                    return (tip, step_out, False)

        gen_a = army[my_gen]
        min_launch = 2 if step >= 45 else 3
        if gen_a >= min_launch:
            nxt = self._best_opening_neighbor(my_gen, aim_r, aim_c)
            if nxt != -1:
                self.opening_tip = nxt
                return (my_gen, nxt, False)
            if gen_a >= 4 and step <= 47:
                step_out = self._step_toward_nearest_neutral(my_gen, max_dist=min(gen_a - 1, 49 - step))
                if step_out != -1:
                    self.opening_tip = step_out
                    return (my_gen, step_out, False)

        if step >= 42:
            best_m = None
            best_sc = -1e9
            for u in self.my_tiles:
                if u == my_gen or army[u] < 2:
                    continue
                nxt = self._best_opening_neighbor(u, aim_r, aim_c)
                if nxt != -1:
                    nr, nc = self.coords[nxt]
                    sc = army[u] * 2.0 - (abs(nr - aim_r) + abs(nc - aim_c)) * 0.3
                    if sc > best_sc:
                        best_sc = sc
                        best_m = (u, nxt, False)
            if best_m is not None:
                self.opening_tip = best_m[1]
                return best_m
        return None

    def _best_opening_neighbor(self, u: int, aim_r: float, aim_c: float) -> int:
        best_v = -1
        best_sc = -1e9
        owner = self.owner
        seen_t = self.seen_terrain
        me = self.me
        for v, _ in self.adj[u]:
            tv = seen_t[v]
            if tv in (MOUNTAIN, CITY, FOG_OBSTACLE) or owner[v] != NEUTRAL:
                continue
            own_adj = 0
            free_adj = 0
            for w, _ in self.adj[v]:
                if owner[w] == me:
                    own_adj += 1
                elif seen_t[w] not in (MOUNTAIN, CITY, FOG_OBSTACLE):
                    free_adj += 1
            vr, vc = self.coords[v]
            sc = -(abs(vr - aim_r) + abs(vc - aim_c)) * 1.15 - own_adj * 2.8 + free_adj * 0.9
            if free_adj == 0:
                sc -= 6.0
            if sc > best_sc:
                best_sc = sc
                best_v = v
        return best_v

    def _step_toward_nearest_neutral(self, src: int, max_dist: int = 8) -> int:
        q = deque([(src, 0)])
        parent = {src: -1}
        owner = self.owner
        seen_t = self.seen_terrain
        while q:
            u, d = q.popleft()
            if u != src and owner[u] == NEUTRAL and seen_t[u] == EMPTY:
                cur = u
                while parent[cur] != src and parent[cur] != -1:
                    cur = parent[cur]
                return cur if parent[cur] == src else -1
            if d >= max_dist:
                continue
            for v, _ in self.adj[u]:
                if v not in parent and seen_t[v] not in (MOUNTAIN, CITY, FOG_OBSTACLE):
                    parent[v] = u
                    q.append((v, d + 1))
        return -1

    # =========================================================================
    # 階段 2：BUILD（中期高速公路鋪設＋至多 1 座超安全便宜城＋PCST 預集結）
    # =========================================================================
    def _move_build(self):
        hunt_target = self._pick_hunt_target()
        anchor = self._closest_owned_to(hunt_target)

        # 1. 若已經貼到一座超安全便宜中立城，兵夠直接吞下（替中後期死球裝引擎）
        if self.my_cities_count < 1 and self.step >= 56:
            c_m = self._opportunistic_safe_city(max_cost=45, max_gen_dist=7, min_enemy_dist=8, safety_ratio=0.72)
            if c_m is not None:
                return c_m

        # 2. 沿光錐方向執行 2 步鏈式 MCMF 擴張（確保吃滿 s=100 結算體質，但不亂吃角落）
        tick_rem = 50 - (self.step % 50)
        want_land = self.cfg_build_land + (4 if tick_rem <= 10 else 0)
        gather_mod = 4 if self.map_type in ("macro_rich", "macro_wide") else 3

        if self.my_land_total < want_land and (tick_rem <= 12 or self.step % gather_mod != 0):
            fm = self._flow_expand(
                protect_set={self.city_pad} if self.city_pad != -1 else set(),
                aim_target=hunt_target,
                allow_supply=(tick_rem <= 12 and self.my_land_total < self.enemy_land_total - 4),
            )
            if fm is not None:
                return fm

        # 3. 預先用 PCST 把開局蛇與後方產出捲向前線起跳點，點火即爆發
        if anchor != -1:
            g_move = self._pcst_gather(
                anchor,
                mode="budget",
                budget=12,
                needed_army=0,
                min_army=2,
                reserve_gen=self._dynamic_gen_reserve(),
                max_hops=18,
            )
            if g_move is not None:
                return g_move

        return self._fallback_expand()

    # =========================================================================
    # 階段 3：EXECUTION（永久單核重裝壓境：8BG 式龍首＋PCST 接力＋結算插針）
    # =========================================================================
    def _move_execution(self):
        step = self.step
        my_a = self.my_army_total
        en_a = max(1, self.enemy_army_total)
        tick_rem = 50 - (step % 50)

        target = self.enemy_gen if self.enemy_gen is not None else self._pick_hunt_target()
        if target == -1:
            return self._fallback_expand()

        # 更新龍首主力
        spear = self.spearhead_idx
        if spear == -1 or self.owner[spear] != self.me or self.army[spear] < 5:
            spear = self._select_best_spearhead(target)
            self.spearhead_idx = spear
        if spear == -1:
            return self._fallback_expand()

        spear_a = self.army[spear]

        # 1. 優先白嫖可視低防敵城（直接翻轉 +2 城差，同時不離主戰線）
        snipe = self._try_snipe_enemy_city(max_dist=6 if self.enemy_gen is None else 4)
        if snipe is not None:
            return snipe

        # 2. 計算當波接力目標兵力（中期略偏後厚度，配 pop 折扣與殘局衝刺）
        if self.wave_count == 1 and step - self.exec_start_step <= 45:
            launch_mass = max(self.cfg_wave1_min, min(self.cfg_wave1_max, int(my_a * self.cfg_wave1_frac)))
        else:
            launch_mass = max(self.cfg_relay_min, min(self.cfg_relay_max, int(my_a * self.cfg_relay_frac)))

        if (step - self.enemy_city_pop_step) <= 24 or self.enemy_is_macro:
            launch_mass = int(launch_mass * 0.80)
        if step >= 900 and my_a >= en_a * 1.03:
            launch_mass = max(24, int(my_a * 0.34))

        low_water = max(16, int(launch_mass * 0.40))
        near_spare = self._count_gatherable_army(spear, max_dist=13)

        # 判斷是否進入／結束接力補血（加入 relay_steps >= 12 防卡兵硬上限！）
        if self.spear_reloading:
            self.relay_steps += 1
            if (
                spear_a >= launch_mass
                or self.relay_steps >= 12
                or near_spare < 10
                or (spear_a >= en_a * 0.62 and spear_a >= 28)
            ):
                self.spear_reloading = False
                self.relay_steps = 0
        else:
            eg_close = (
                self.enemy_gen is not None
                and self._manhattan(spear, self.enemy_gen) <= 6
                and spear_a >= 24
            )
            if not eg_close and spear_a < low_water and near_spare >= 18:
                self.spear_reloading = True
                self.relay_steps = 0
                self.wave_count += 1

        # 3. 結算插針疊加層（intermezzo）：每 50 步結算前 11 步借邊境閒兵搶地，防被農夫滾爆
        eg_near_spear = (self.enemy_gen is not None and self._manhattan(spear, self.enemy_gen) <= 6)
        if 1 <= tick_rem <= 11 and not eg_near_spear:
            # 僅在大圖或地皮落後／持平時積極插針，絕不拆散龍首與正在開城的起跳格
            if self.enemy_land_total >= self.my_land_total - 4 or self.map_type in ("macro_rich", "macro_wide"):
                protect = {spear}
                if self.city_pad != -1:
                    protect.add(self.city_pad)
                if self.spear_reloading or (step % 2 == 0):
                    fm = self._flow_expand(protect_set=protect, aim_target=target, allow_supply=False)
                    if fm is not None:
                        return fm

        # 4. 機會性安全城（只在單核內部充電空檔／經濟落後且安全時偷拿，絕無 MACRO 鎖死！）
        allow_city_now = (
            self.my_cities_count < self.cfg_max_safe_cities
            and not (step >= 820 and my_a >= en_a * 1.04)
            and (
                (self.city_target != -1 and self.city_pad != -1)
                or (
                    self.spear_reloading
                    and (self.enemy_gen is None or self.enemy_est_cities > self.my_cities_count)
                )
            )
        )
        if allow_city_now:
            c_m = self._opportunistic_safe_city(
                max_cost=50,
                max_gen_dist=14,
                min_enemy_dist=6,
                safety_ratio=0.66 if self.enemy_est_cities > self.my_cities_count else 0.72,
            )
            if c_m is not None:
                return c_m

        # 5. 龍首前進狀態（貼身合兵 -> 順手吃敵城 -> Dijkstra 破陣含探霧增益）
        if not self.spear_reloading:
            best_merge = -1
            best_ma = 6
            safe_g = self._dynamic_gen_reserve()
            for nb, _ in self.adj[spear]:
                if self.owner[nb] == self.me and self.army[nb] > best_ma:
                    if nb == self.my_gen and self.army[nb] <= safe_g + 3:
                        continue
                    best_ma = self.army[nb]
                    best_merge = nb
            if best_merge != -1:
                half = (best_merge == self.my_gen and safe_g >= 4 and self.army[best_merge] >= safe_g * 2)
                return (best_merge, spear, half)

            for nb, _ in self.adj[spear]:
                if (
                    self.owner[nb] == self.enemy
                    and self.seen_terrain[nb] == CITY
                    and spear_a - 1 >= self.army[nb] + 4
                    and spear_a >= self.army[nb] * 2 + 6
                ):
                    self.spearhead_idx = nb
                    return (spear, nb, False)

            path = self._dijkstra_path(spear, target, spear_a, allow_fog_obs=False)
            if not path or len(path) < 2:
                path = self._dijkstra_path(spear, target, spear_a, allow_fog_obs=True)

            if path and len(path) >= 2:
                nxt = path[1]
                tv = self.terrain[nxt]
                if tv not in (MOUNTAIN, FOG_OBSTACLE):
                    if self.owner[nxt] == self.enemy and spear_a - 1 <= self.army[nxt]:
                        dodge = self._flank_around_enemy(spear, nxt, target)
                        if dodge is not None:
                            self.spearhead_idx = dodge[1]
                            return dodge
                        self.spear_reloading = True
                        self.relay_steps = 0
                    elif self.owner[nxt] == NEUTRAL and tv == CITY and spear_a - 1 <= self.army[nxt] + 6:
                        self.spear_reloading = True
                        self.relay_steps = 0
                    else:
                        self.spearhead_idx = nxt
                        return (spear, nxt, False)

        # 6. 接力供血：使用風險感知 PCST 最小回合數補兵進龍首
        need_more = max(6, launch_mass - spear_a)
        g_move = self._pcst_gather(
            spear,
            mode="army",
            budget=12,
            needed_army=need_more,
            min_army=2,
            reserve_gen=self._dynamic_gen_reserve(),
            max_hops=18,
        )
        if g_move is not None:
            return g_move

        # 若無可聚兵力 -> 強制往前推進，絕不發呆
        path = self._dijkstra_path(spear, target, spear_a, allow_fog_obs=False)
        if path and len(path) >= 2:
            nxt = path[1]
            if self.terrain[nxt] not in (MOUNTAIN, FOG_OBSTACLE):
                if not (self.owner[nxt] == NEUTRAL and self.terrain[nxt] == CITY and spear_a - 1 <= self.army[nxt] + 2):
                    self.spearhead_idx = nxt
                    return (spear, nxt, False)

        return self._fallback_expand()

    def _opportunistic_safe_city(self, max_cost: int, max_gen_dist: int, min_enemy_dist: int, safety_ratio: float):
        tc = self.city_target
        if tc != -1:
            if self.owner[tc] == self.me or (self.visible[tc] and self.owner[tc] == self.enemy):
                self.city_target = -1
                self.city_pad = -1
                tc = -1

        my_a = self.my_army_total
        en_a = max(1, self.enemy_army_total)
        en_close = self.dist_enemy_front[self.my_gen] <= 8

        if tc == -1:
            best_c = -1
            best_sc = -1e9
            for c in self.known_cities:
                if self.visible[c] and self.owner[c] != NEUTRAL:
                    continue
                if not self.visible[c] and self.last_seen_owner[c] != NEUTRAL:
                    continue
                cost = self.army[c] if self.visible[c] else max(43, self.last_seen_army[c])
                if cost > max_cost:
                    continue
                dg = self.dist_my_gen[c]
                if dg < 0 or dg > max_gen_dist:
                    continue
                de = self.dist_enemy_front[c]
                if de < min_enemy_dist:
                    continue
                if (my_a - cost) < en_a * safety_ratio:
                    continue
                sc = -cost * 1.65 - dg * 1.8 + min(de, 14) * 1.2
                if sc > best_sc:
                    best_sc = sc
                    best_c = c
            if best_c == -1:
                return None
            self.city_target = best_c
            tc = best_c

        cost = self.army[tc] if self.visible[tc] else max(44, self.last_seen_army[tc])
        if en_close and (my_a - cost) < en_a * 0.58:
            self.city_target = -1
            self.city_pad = -1
            return None

        best_pad = -1
        best_ps = -1e9
        for nb, _ in self.adj[tc]:
            if self.seen_terrain[nb] in (MOUNTAIN, FOG_OBSTACLE):
                continue
            if self.owner[nb] == self.me:
                sc = self.army[nb] * 2.2 - self.dist_my_gen[nb] * 0.5
                if sc > best_ps:
                    best_ps = sc
                    best_pad = nb

        if best_pad != -1:
            self.city_pad = best_pad
            need_more = (cost + 4) - self.army[best_pad]
            if need_more <= 0:
                self.city_target = -1
                self.city_pad = -1
                return (best_pad, tc, False)
            return self._pcst_gather(
                best_pad,
                mode="army",
                budget=10,
                needed_army=need_more,
                min_army=2,
                reserve_gen=self._dynamic_gen_reserve(),
                max_hops=14,
            )

        # 未緊鄰城池時，只順便往城旁靠 1 步
        anchor = self._closest_owned_to(tc)
        if anchor != -1 and self.army[anchor] >= 2 and self._manhattan(anchor, tc) <= 4:
            path = self._dijkstra_path(anchor, tc, max(10, self.army[anchor]), allow_fog_obs=False)
            if path and len(path) >= 3 and self.terrain[path[1]] not in (MOUNTAIN, FOG_OBSTACLE):
                return (anchor, path[1], False)
        return None

    def _try_snipe_enemy_city(self, max_dist: int = 6):
        enemy_cities = [
            c for c in self.known_cities
            if self.visible[c] and self.owner[c] == self.enemy
        ]
        if not enemy_cities:
            return None
        army = self.army
        owner = self.owner
        me = self.me
        for c in enemy_cities:
            ca = army[c]
            for nb, _ in self.adj[c]:
                if owner[nb] == me and army[nb] - 1 >= ca + 2:
                    return (nb, c, False)
            cr, cc = self.coords[c]
            best_u = -1
            best_sc = -1e9
            for u in self.my_tiles:
                au = army[u]
                if au < ca + 10:
                    continue
                ur, uc = self.coords[u]
                d = abs(ur - cr) + abs(uc - cc)
                if d <= max_dist:
                    sc = au - d * 3.0
                    if sc > best_sc:
                        best_sc = sc
                        best_u = u
            if best_u != -1:
                path = self._dijkstra_path(best_u, c, army[best_u], allow_fog_obs=False)
                if path and 2 <= len(path) <= max_dist + 1 and self.terrain[path[1]] not in (MOUNTAIN, FOG_OBSTACLE):
                    return (best_u, path[1], False)
        return None

    def _flank_around_enemy(self, spear: int, blocked: int, target: int):
        spear_a = self.army[spear]
        tr, tc = self.coords[target]
        best_v = -1
        best_sc = -1e9
        for v, _ in self.adj[spear]:
            if v == blocked or self._is_reverse_move(spear, v):
                continue
            tv = self.terrain[v]
            if tv in (MOUNTAIN, FOG_OBSTACLE):
                continue
            ov = self.owner[v]
            if ov == self.enemy and tv != CITY and spear_a - 1 > self.army[v]:
                vr, vc = self.coords[v]
                sc = 25.0 - (abs(vr - tr) + abs(vc - tc)) * 1.1 - self.army[v] * 0.5
            elif ov == NEUTRAL and tv == EMPTY:
                vr, vc = self.coords[v]
                sc = 15.0 - (abs(vr - tr) + abs(vc - tc)) * 1.1
            elif ov == self.me:
                sc = 8.0 + self.army[v] * 0.5 - self.dist_my_gen[v] * 0.25
                if v == self.my_gen:
                    sc -= 10.0
            else:
                continue
            if sc > best_sc:
                best_sc = sc
                best_v = v
        return (spear, best_v, False) if best_v != -1 else None

    def _select_best_spearhead(self, target: int = -1) -> int:
        if target == -1:
            target = self.enemy_gen if self.enemy_gen is not None else self._pick_hunt_target()
        tr, tc = self.coords[target] if target != -1 else (self.H // 2, self.W // 2)
        best_u = -1
        best_sc = -1e9
        army = self.army
        my_gen = self.my_gen
        for u in self.my_tiles:
            au = army[u]
            if au < 2:
                continue
            ur, uc = self.coords[u]
            sc = au * 1.6 - (abs(ur - tr) + abs(uc - tc)) * 2.1
            if u == my_gen:
                sc -= 6.0
            if sc > best_sc:
                best_sc = sc
                best_u = u
        return best_u

    def _count_gatherable_army(self, target: int, max_dist: int = 13) -> int:
        tr, tc = self.coords[target]
        total = 0
        army = self.army
        my_gen = self.my_gen
        res = self._dynamic_gen_reserve()
        for u in self.my_tiles:
            if u == target:
                continue
            au = army[u]
            if au < 3:
                continue
            ur, uc = self.coords[u]
            if abs(ur - tr) + abs(uc - tc) <= max_dist:
                total += max(0, au - 1 - (res if u == my_gen else 0))
        return total

    # =========================================================================
    # 風險感知 PCST 賞金收集史坦納樹聚兵 (3桶 O(N) BFS + 樹狀DP二分搜)
    # =========================================================================
    def _pcst_gather(
        self,
        target_idx: int,
        mode: str = "budget",
        budget: int = 12,
        needed_army: int = 0,
        min_army: int = 2,
        reserve_gen: int = 1,
        max_hops: int = 18,
    ):
        if target_idx < 0 or target_idx >= self.N:
            return None

        dist = self._pcst_dist
        hops = self._pcst_hops
        par = self._pcst_par
        seen_t = self.seen_terrain
        owner = self.owner
        army = self.army
        me = self.me
        enemy = self.enemy
        adj = self.adj
        my_gen = self.my_gen

        # 預標記敵大軍 (>=10) 相鄰危險格，避免小兵順路送給敵人
        danger = set()
        for e in self.enemy_vis_tiles:
            if army[e] >= 10:
                for nb, _ in adj[e]:
                    if nb != target_idx:
                        danger.add(nb)

        max_cost = max_hops * 2
        touched = [target_idx]
        dist[target_idx] = 0
        hops[target_idx] = 0
        par[target_idx] = -1

        buckets = (deque([target_idx]), deque(), deque())
        in_q = 1
        cur_c = 0
        order = []

        while in_q > 0 and cur_c <= max_cost:
            bq = buckets[cur_c % 3]
            while bq:
                u = bq.popleft()
                in_q -= 1
                if cur_c != dist[u]:
                    continue
                order.append(u)
                hu = hops[u]
                if hu >= max_hops:
                    continue
                nh = hu + 1
                for v, _ in adj[u]:
                    tv = seen_t[v]
                    if tv == MOUNTAIN or tv == FOG_OBSTACLE:
                        continue
                    ov = owner[v]
                    if tv == CITY and ov != me:
                        continue
                    if ov == me:
                        w = 2 if (v in danger and army[v] <= 6) else 1
                    elif ov == NEUTRAL:
                        w = 2
                    elif army[v] <= 2:
                        w = 2
                    else:
                        continue
                    nc = cur_c + w
                    if nc < dist[v] and nc <= max_cost:
                        if dist[v] == 999:
                            touched.append(v)
                        dist[v] = nc
                        hops[v] = nh
                        par[v] = u
                        buckets[nc % 3].append(v)
                        in_q += 1
            cur_c += 1

        if len(order) <= 1:
            for u in touched:
                dist[u] = 999
                hops[u] = -1
                par[u] = -1
            return None

        val = self._pcst_val
        half_f = self._pcst_half
        mov = self._pcst_mov
        c_net = self._pcst_net
        c_army = self._pcst_army
        c_turns = self._pcst_turns
        c_cnt = self._pcst_cnt
        inc = self._pcst_inc

        max_val = 1.0
        for i in range(1, len(order)):
            v = order[i]
            ov = owner[v]
            half_f[v] = False
            mov[v] = False
            if ov == me:
                av = army[v]
                if v == my_gen:
                    if reserve_gen <= 1:
                        if av >= max(2, min_army):
                            val[v] = float(av - 1)
                            mov[v] = True
                        else:
                            val[v] = 0.0
                    else:
                        # 允許 av >= reserve_gen * 2 時吐出半兵，絕不死鎖 30+ 兵在王城
                        if av >= reserve_gen * 2 and (av // 2) >= max(1, min_army - 1):
                            val[v] = float(av // 2)
                            half_f[v] = True
                            mov[v] = True
                        else:
                            val[v] = 0.0
                else:
                    if av >= max(2, min_army):
                        val[v] = float(av - 1)
                        mov[v] = True
                    else:
                        val[v] = 0.0
            elif ov == NEUTRAL:
                val[v] = -1.0
            else:
                val[v] = -float(army[v] + 1)
            if val[v] > max_val:
                max_val = val[v]

        n_ord = len(order)

        def eval_pcst(lam: float):
            for u in order:
                c_net[u] = 0.0
                c_army[u] = 0.0
                c_turns[u] = 0
                c_cnt[u] = 0
                inc[u] = False
            for idx in range(n_ord - 1, 0, -1):
                v = order[idx]
                nv = val[v] - lam + c_net[v]
                if nv > 0.0:
                    inc[v] = True
                    p = par[v]
                    c_net[p] += nv
                    c_army[p] += val[v] + c_army[v]
                    c_turns[p] += 1 + c_turns[v]
                    c_cnt[p] += 1
            return c_army[target_idx], c_turns[target_idx]

        lo = 0.35
        hi = max(1.0, max_val + 0.5)
        best_lam = 0.45

        if mode == "army" and needed_army > 0:
            tot_a, _ = eval_pcst(lo)
            if tot_a < needed_army:
                best_lam = 0.42
            else:
                best_lam = lo
                for _ in range(7):
                    mid = (lo + hi) * 0.5
                    ta, _ = eval_pcst(mid)
                    if ta >= needed_army:
                        best_lam = mid
                        lo = mid
                    else:
                        hi = mid
        else:
            _, tot_t = eval_pcst(lo)
            if tot_t <= budget:
                best_lam = lo
            else:
                best_lam = hi
                for _ in range(7):
                    mid = (lo + hi) * 0.5
                    _, tt = eval_pcst(mid)
                    if tt <= budget:
                        best_lam = mid
                        hi = mid
                    else:
                        lo = mid

        eval_pcst(best_lam)
        if c_cnt[target_idx] == 0:
            eval_pcst(0.25)

        best_move = None
        best_sc = -1e9
        last_gd = self.last_gather_dst

        for idx in range(1, n_ord):
            v = order[idx]
            if not (inc[v] and c_cnt[v] == 0 and mov[v]):
                continue
            p = par[v]
            if p == -1 or self.terrain[p] in (MOUNTAIN, FOG_OBSTACLE):
                continue
            if self._is_reverse_move(v, p):
                continue
            half = half_f[v]
            send = (army[v] // 2) if half else (army[v] - 1)
            if send < 1:
                continue
            if owner[p] == enemy and send <= army[p]:
                continue

            hv = hops[v]
            if p == target_idx:
                sc = send * 1.45 + 1.5
            else:
                sc = send / (hv ** 0.55)
                if owner[p] == me and army[p] >= 2:
                    sc += 1.2
            if v == last_gd:
                sc *= 1.35
            if sc > best_sc:
                best_sc = sc
                best_move = (v, p, half)

        for u in touched:
            dist[u] = 999
            hops[u] = -1
            par[u] = -1

        if best_move is not None:
            self.last_gather_dst = best_move[1]
        return best_move

    # =========================================================================
    # 2步鏈式 SPFA MCMF 擴張（保留 au <= 22 彈性避免大圖／標準圖腰斬）
    # =========================================================================
    def _mcmf_assign(self, num_s: int, num_t: int, edges: list):
        src = 0
        s_off = 1
        t_off = 1 + num_s
        snk = t_off + num_t
        V = snk + 1
        g = [[] for _ in range(V)]

        def add_e(u: int, v: int, cap: int, cost: float):
            g[u].append([v, cap, cost, len(g[v])])
            g[v].append([u, 0, -cost, len(g[u]) - 1])

        for si in range(num_s):
            add_e(src, s_off + si, 1, 0.0)
        for ti in range(num_t):
            add_e(t_off + ti, snk, 1, 0.0)
        for si, ti, val in edges:
            if val > 0.0:
                add_e(s_off + si, t_off + ti, 1, -val)

        max_f = min(num_s, num_t)
        INF = 1e18
        for _ in range(max_f):
            dist = [INF] * V
            in_q = [False] * V
            pv = [-1] * V
            pe = [-1] * V
            dist[src] = 0.0
            q = deque([src])
            in_q[src] = True
            pops = 0
            while q and pops < 300:
                u = q.popleft()
                in_q[u] = False
                pops += 1
                du = dist[u]
                for ei, e in enumerate(g[u]):
                    if e[1] > 0:
                        v = e[0]
                        nd = du + e[2]
                        if nd < dist[v] - 1e-6:
                            dist[v] = nd
                            pv[v] = u
                            pe[v] = ei
                            if not in_q[v]:
                                q.append(v)
                                in_q[v] = True
            if dist[snk] >= -1e-6:
                break
            cur = snk
            while cur != src:
                u = pv[cur]
                ei = pe[cur]
                e = g[u][ei]
                e[1] -= 1
                g[cur][e[3]][1] += 1
                cur = u

        matches = []
        for si in range(num_s):
            u = s_off + si
            for e in g[u]:
                v = e[0]
                if t_off <= v < snk and e[1] == 0:
                    matches.append((si, v - t_off, -e[2]))
                    break
        return matches

    def _tile_chain2_score(self, v: int) -> float:
        """快速 2 步連通未佔領格評估（避免擴進單格死巷）"""
        owner = self.owner
        seen_t = self.seen_terrain
        me = self.me
        adj = self.adj
        enemy = self.enemy
        s1 = 0.0
        n2_seen = {v}
        for w, _ in adj[v]:
            tw = seen_t[w]
            if tw in (MOUNTAIN, CITY, FOG_OBSTACLE):
                continue
            ow = owner[w]
            if ow == me:
                continue
            if ow == NEUTRAL and tw == EMPTY:
                s1 += 1.4
            elif ow == enemy and self.army[w] <= 2:
                s1 += 2.2
            n2_seen.add(w)
            for z, _ in adj[w]:
                if z in n2_seen:
                    continue
                tz = seen_t[z]
                if tz == EMPTY and owner[z] == NEUTRAL:
                    s1 += 0.45
                    n2_seen.add(z)
        return min(s1, 9.0)

    def _flow_expand(self, protect_set: set, aim_target: int = -1, allow_supply: bool = True):
        owner = self.owner
        army = self.army
        seen_t = self.seen_terrain
        enemy = self.enemy
        my_gen = self.my_gen
        tick_rem = 50 - (self.step % 50)
        tick_boost = 4.0 if tick_rem <= 12 else 0.0
        tr, tc = self.coords[aim_target] if aim_target >= 0 else (-1, -1)

        cand_sources = []
        t_scores = {}
        raw_pairs = []
        chain_cache = {}

        for u in self.my_tiles:
            if u == my_gen or u in protect_set:
                continue
            au = army[u]
            if au < 2 or au > 26:
                continue
            has_tgt = False
            local_best = -1e9
            for v, _ in self.adj[u]:
                tv = seen_t[v]
                if tv in (MOUNTAIN, CITY, FOG_OBSTACLE):
                    continue
                ov = owner[v]
                if ov == enemy:
                    av = army[v]
                    if au - 1 > av and av <= max(4, au // 3):
                        sc = 34.0 - av * 3.2 + tick_boost
                    else:
                        continue
                elif ov == NEUTRAL and tv == EMPTY:
                    if au > 22:
                        continue
                    c2 = chain_cache.get(v)
                    if c2 is None:
                        c2 = self._tile_chain2_score(v)
                        chain_cache[v] = c2
                    sc = 14.0 + c2 + tick_boost
                    if self.dist_enemy_front[v] < 999:
                        sc += max(0.0, 5.0 - self.dist_enemy_front[v] * 0.35)
                    if aim_target >= 0:
                        vr, vc = self.coords[v]
                        sc += max(0.0, 8.5 - (abs(vr - tr) + abs(vc - tc)) * 0.5)
                else:
                    continue
                has_tgt = True
                if sc > local_best:
                    local_best = sc
            if has_tgt:
                head_b = 6.0 if u == self.expand_head else 0.0
                mass_b = min(au, 16) * 0.42 if au <= 22 else 3.5
                cand_sources.append((local_best + head_b + mass_b, u))

        if cand_sources:
            cand_sources.sort(reverse=True)
            s_nodes = [u for _, u in cand_sources[:10]]
            for si, u in enumerate(s_nodes):
                au = army[u]
                head_b = 6.0 if u == self.expand_head else 0.0
                mass_b = min(au, 16) * 0.42 if au <= 22 else 3.5
                for v, _ in self.adj[u]:
                    tv = seen_t[v]
                    if tv in (MOUNTAIN, CITY, FOG_OBSTACLE):
                        continue
                    ov = owner[v]
                    if ov == enemy:
                        av = army[v]
                        if au - 1 > av and av <= max(4, au // 3):
                            base_sc = 34.0 - av * 3.2 + tick_boost
                        else:
                            continue
                    elif ov == NEUTRAL and tv == EMPTY:
                        if au > 22:
                            continue
                        base_sc = 14.0 + chain_cache.get(v, 0.0) + tick_boost
                        if self.dist_enemy_front[v] < 999:
                            base_sc += max(0.0, 5.0 - self.dist_enemy_front[v] * 0.35)
                        if aim_target >= 0:
                            vr, vc = self.coords[v]
                            base_sc += max(0.0, 8.5 - (abs(vr - tr) + abs(vc - tc)) * 0.5)
                    else:
                        continue
                    if self._is_reverse_move(u, v):
                        base_sc -= 28.0
                    val = base_sc + head_b + mass_b
                    if val > 0.0:
                        raw_pairs.append((si, v, val))
                        if base_sc > t_scores.get(v, -1e9):
                            t_scores[v] = base_sc

            if t_scores:
                top_t = sorted(t_scores.items(), key=lambda x: x[1], reverse=True)[:14]
                t_map = {t_id: ti for ti, (t_id, _) in enumerate(top_t)}
                t_nodes = [t_id for t_id, _ in top_t]
                edges = [(si, t_map[v], val) for si, v, val in raw_pairs if v in t_map]
                matches = self._mcmf_assign(len(s_nodes), len(t_nodes), edges)
                if matches:
                    best_m = max(matches, key=lambda m: m[2])
                    src_u = s_nodes[best_m[0]]
                    dst_v = t_nodes[best_m[1]]
                    self.expand_head = dst_v
                    return (src_u, dst_v, False)

        if not allow_supply:
            return None

        anchor = self.expand_anchor
        if anchor != -1 and self.step <= self.expand_anchor_until and owner[anchor] == self.me and army[anchor] <= 3:
            has_open = any(
                seen_t[nb] == EMPTY and (owner[nb] == NEUTRAL or (owner[nb] == enemy and army[nb] <= 2))
                for nb, _ in self.adj[anchor]
            )
            if not has_open:
                anchor = -1
        else:
            anchor = -1

        if anchor == -1:
            starved = []
            for u in self.my_tiles:
                if u == my_gen or u in protect_set or army[u] >= 4:
                    continue
                open_c = 0
                en_thin = 0
                for nb, _ in self.adj[u]:
                    tv = seen_t[nb]
                    if tv == EMPTY:
                        if owner[nb] == NEUTRAL:
                            open_c += 1
                        elif owner[nb] == enemy and army[nb] <= 2:
                            en_thin += 1
                if open_c == 0 and en_thin == 0:
                    continue
                sc = en_thin * 9.0 + open_c * 3.8 - self.dist_my_gen[u] * 0.25
                starved.append((sc, u))
            if not starved:
                return None
            starved.sort(reverse=True)
            anchor = starved[0][1]
            self.expand_anchor = anchor
            self.expand_anchor_until = self.step + 8

        return self._pcst_gather(
            anchor,
            mode="budget",
            budget=8,
            needed_army=0,
            min_army=4,
            reserve_gen=max(self._dynamic_gen_reserve(), 4),
            max_hops=12,
        )

    # =========================================================================
    # 真正的多格 4-ply Alpha-Beta Minimax（含雙方各前 2 單位＋half=True）
    # =========================================================================
    def _multi_unit_minimax(self, default_move, target_idx: int):
        src, dst, def_half = default_move
        sa = self.army[src]
        if sa < 4 or dst == self.enemy_gen:
            return None

        sr, sc = self.coords[src]
        me = self.me
        enemy = self.enemy
        owner = self.owner
        army = self.army
        seen_t = self.seen_terrain

        # 尋找最近威脅敵軍（Manhattan <= 4）
        en_u = -1
        en_best = -1
        for e in self.enemy_vis_tiles:
            ea = army[e]
            if ea < max(3, int(sa * 0.32)):
                continue
            er, ec = self.coords[e]
            md = abs(er - sr) + abs(ec - sc)
            if md <= 4:
                score_e = ea * 2 - md * 5
                if score_e > en_best:
                    en_best = score_e
                    en_u = e
        if en_u == -1:
            return None

        er, ec = self.coords[en_u]

        # 抽取局部迷你子圖（最多 24 格，嚴禁 deepcopy）
        patch_globals = []
        seen_p = set()
        candidates = [src, dst, en_u]
        for r in range(max(0, min(sr, er) - 1), min(self.H, max(sr, er) + 2)):
            off = r * self.W
            for c in range(max(0, min(sc, ec) - 1), min(self.W, max(sc, ec) + 2)):
                candidates.append(off + c)

        for g_id in candidates:
            if g_id in seen_p:
                continue
            tv = seen_t[g_id]
            if tv in (MOUNTAIN, FOG_OBSTACLE):
                continue
            if tv == CITY and owner[g_id] == NEUTRAL:
                continue
            seen_p.add(g_id)
            patch_globals.append(g_id)
            if len(patch_globals) >= 24:
                break

        if src not in seen_p or en_u not in seen_p or dst not in seen_p:
            return None

        g2l = {g_id: i for i, g_id in enumerate(patch_globals)}
        K = len(patch_globals)
        l_owner = [owner[g_id] for g_id in patch_globals]
        l_army = [army[g_id] for g_id in patch_globals]
        l_prod = [seen_t[g_id] in (CITY, GENERAL) for g_id in patch_globals]
        l_adj = [[] for _ in range(K)]
        for i, g_id in enumerate(patch_globals):
            for nb, _ in self.adj[g_id]:
                li = g2l.get(nb, -1)
                if li != -1:
                    l_adj[i].append(li)

        l_src = g2l[src]
        l_dst = g2l[dst]
        l_my_gen = g2l.get(self.my_gen, -1)
        l_en_gen = g2l.get(self.enemy_gen, -1) if self.enemy_gen is not None else -1

        is_me_first = (self.step % 2 == me)
        land_w = 2.4 if (50 - (self.step % 50)) <= 12 else 1.35
        tr, tc = self.coords[target_idx] if (0 <= target_idx < self.N) else (er, ec)
        l_goal_d = [abs(self.coords[g_id][0] - tr) + abs(self.coords[g_id][1] - tc) for g_id in patch_globals]
        growth_par = self.growth_parity if self.growth_parity is not None else 1
        base_step = self.step
        deadline = self.move_deadline
        nodes = [0]

        def apply_mv(lo, la, u, v, half, is_me_turn):
            if u == -1 or v == -1 or la[u] < 2:
                return lo, la
            n_lo = lo[:]
            n_la = la[:]
            send = (n_la[u] // 2) if half else (n_la[u] - 1)
            if send < 1:
                return lo, la
            n_la[u] -= send
            side = me if is_me_turn else enemy
            if n_lo[v] == side:
                n_la[v] += send
            else:
                if send > n_la[v]:
                    n_lo[v] = side
                    n_la[v] = send - n_la[v]
                else:
                    n_la[v] -= send
            return n_lo, n_la

        def maybe_grow(lo, la, ply: int):
            ends_step = (ply % 2 == 1) if is_me_first else (ply % 2 == 0)
            if not ends_step:
                return la
            next_step = base_step + (ply // 2) + 1
            if next_step % 2 == growth_par:
                n_la = la[:]
                for i in range(K):
                    if l_prod[i] and lo[i] != NEUTRAL:
                        n_la[i] += 1
                return n_la
            return la

        def gen_moves(lo, la, side: int, cap: int):
            # 挑選出局部前 2 個兵力最高的單位（支援多格合擊／協防／換邊！）
            units = [(la[i], i) for i in range(K) if lo[i] == side and la[i] >= 2]
            if not units:
                return [(-1, -1, False)]
            units.sort(reverse=True)
            cand = []
            for arm_u, u in units[:2]:
                is_prod = l_prod[u]
                for v in l_adj[u]:
                    ov = lo[v]
                    if ov != side and ov != NEUTRAL:
                        if arm_u - 1 > la[v]:
                            pri = 0 if (v == l_en_gen or v == l_my_gen or l_prod[v]) else 1
                        else:
                            pri = 5
                    elif ov == NEUTRAL:
                        pri = 2
                    else:
                        pri = 3 if la[v] >= 2 else 4
                    cand.append((pri, -arm_u, u, v, False))
                    # 在王城／城池或大兵分兵時額外考慮 half=True
                    if (is_prod or arm_u >= 10) and arm_u >= 4 and ov != side:
                        if (arm_u // 2) > la[v]:
                            cand.append((pri + 1, -(arm_u // 2), u, v, True))
            cand.sort()
            out = [(u, v, h) for _, _, u, v, h in cand[:cap - 1]]
            out.append((-1, -1, False))
            return out

        def eval_state(lo, la) -> float:
            if l_my_gen != -1 and lo[l_my_gen] == enemy:
                return -100000.0
            if l_en_gen != -1 and lo[l_en_gen] == me:
                return 100000.0
            m_a = e_a = m_l = e_l = m_c = e_c = 0
            best_m_pos = -1
            best_m_a = 0
            for i in range(K):
                oi = lo[i]
                if oi == me:
                    ai = la[i]
                    m_a += ai
                    m_l += 1
                    if l_prod[i]:
                        m_c += 1
                    if ai > best_m_a:
                        best_m_a = ai
                        best_m_pos = i
                elif oi == enemy:
                    e_a += la[i]
                    e_l += 1
                    if l_prod[i]:
                        e_c += 1
            sc = (m_a - e_a) * 1.45 + (m_l - e_l) * land_w + (m_c - e_c) * 40.0
            if best_m_pos != -1:
                sc -= l_goal_d[best_m_pos] * 0.24
            return sc

        def alphabeta(lo, la, ply: int, alpha: float, beta: float, is_max: bool) -> float:
            nodes[0] += 1
            if l_my_gen != -1 and lo[l_my_gen] == enemy:
                return -100000.0
            if l_en_gen != -1 and lo[l_en_gen] == me:
                return 100000.0
            if ply >= 4 or nodes[0] >= 220 or time.perf_counter() > deadline:
                return eval_state(lo, la)

            side = me if is_max else enemy
            mvs = gen_moves(lo, la, side, cap=6)
            if is_max:
                best = -1e18
                for u, v, h in mvs:
                    n_lo, n_la = apply_mv(lo, la, u, v, h, True)
                    n_la = maybe_grow(n_lo, n_la, ply)
                    val = alphabeta(n_lo, n_la, ply + 1, alpha, beta, False)
                    if val > best:
                        best = val
                    if val > alpha:
                        alpha = val
                    if beta <= alpha:
                        break
                return best
            else:
                best = 1e18
                for u, v, h in mvs:
                    n_lo, n_la = apply_mv(lo, la, u, v, h, False)
                    n_la = maybe_grow(n_lo, n_la, ply)
                    val = alphabeta(n_lo, n_la, ply + 1, alpha, beta, True)
                    if val < best:
                        best = val
                    if val < beta:
                        beta = val
                    if beta <= alpha:
                        break
                return best

        def_key = (l_src, l_dst, def_half)
        root_mvs = [def_key] + [m for m in gen_moves(l_owner, l_army, me, cap=10) if m != def_key]
        scores = {}
        best_mv = def_key
        best_sc = -1e18

        for mv in root_mvs:
            if nodes[0] >= 220 or time.perf_counter() > deadline:
                break
            u, v, h = mv
            n_lo, n_la = apply_mv(l_owner, l_army, u, v, h, True)
            n_la = maybe_grow(n_lo, n_la, 0)
            sc = alphabeta(n_lo, n_la, 1, -1e18, 1e18, False)
            if u == -1:
                sc -= 0.35
            scores[mv] = sc
            if sc > best_sc:
                best_sc = sc
                best_mv = mv

        if def_key not in scores or best_mv == def_key:
            return None
        def_sc = scores[def_key]
        if best_mv[0] == -1:
            if best_sc > def_sc + 3.2 and def_sc < -2.0 and abs(er - sr) + abs(ec - sc) <= 3:
                return "HOLD"
            return None
        if best_sc > def_sc + 2.4:
            gu = patch_globals[best_mv[0]]
            gv = patch_globals[best_mv[1]]
            return (gu, gv, best_mv[2])
        return None

    # =========================================================================
    # 信念場目標挑選（遲滯鎖定防 U-turn）+ 加權 Dijkstra（含探霧增益）
    # =========================================================================
    def _pick_hunt_target(self) -> int:
        if self.enemy_gen is not None:
            return self.enemy_gen

        prob = self.prob
        seen_t = self.seen_terrain
        vis3 = self.vis3x3
        ever_s = self.ever_seen

        best_i = -1
        best_sc = -1e9
        for i in range(self.N):
            if prob[i] <= 0.0 or seen_t[i] in (MOUNTAIN, CITY, FOG_OBSTACLE):
                continue
            mass = 0.0
            for nb in vis3[i]:
                mass += prob[nb]
            sc = prob[i] * 2.2 + mass
            if sc > best_sc:
                best_sc = sc
                best_i = i

        cur = self.locked_hunt_target
        if cur != -1 and not ever_s[cur] and prob[cur] > 0.0 and seen_t[cur] not in (MOUNTAIN, CITY, FOG_OBSTACLE):
            cur_mass = sum(prob[nb] for nb in vis3[cur])
            cur_sc = prob[cur] * 2.2 + cur_mass
            if best_sc <= cur_sc * 1.55:
                return cur

        if best_i != -1:
            self.locked_hunt_target = best_i
            return best_i

        gr, gc = self.coords[self.my_gen]
        far_i = -1
        far_d = -1
        for i in range(self.N):
            if not ever_s[i] and seen_t[i] != MOUNTAIN:
                r, c = self.coords[i]
                d = abs(r - gr) + abs(c - gc)
                if d > far_d:
                    far_d = d
                    far_i = i
        self.locked_hunt_target = far_i
        return far_i

    def _dijkstra_path(self, src: int, dst: int, stack_army: int, allow_fog_obs: bool = False):
        if src == dst or src < 0 or dst < 0:
            return None

        N = self.N
        INF = 1e18
        cost = [INF] * N
        parent = [-1] * N
        cost[src] = 0.0
        pq = [(0.0, src)]

        owner = self.owner
        army = self.army
        seen_t = self.seen_terrain
        me = self.me
        enemy = self.enemy
        adj = self.adj
        eg = self.enemy_gen
        prob = self.prob
        vis3 = self.vis3x3
        use_fog_bonus = (eg is None)

        pops = 0
        while pq:
            cu, u = heapq.heappop(pq)
            if cu > cost[u]:
                continue
            if u == dst:
                break
            pops += 1
            if pops > 320 and time.perf_counter() > self.move_deadline:
                break

            for v, _ in adj[u]:
                tv = seen_t[v]
                if tv == MOUNTAIN:
                    continue
                if tv == FOG_OBSTACLE and not allow_fog_obs:
                    continue

                ov = owner[v]
                if v == eg:
                    w = 0.65
                elif ov == me:
                    w = max(0.18, 1.0 - min(0.82, (army[v] - 1) * 0.035))
                elif ov == enemy:
                    if tv == CITY:
                        w = (1.1 + army[v] * 0.45) if army[v] <= stack_army * 0.42 else (5.5 + army[v] * 1.18)
                    elif army[v] <= 2:
                        w = 1.15 + army[v] * 0.55
                    else:
                        w = 1.35 + army[v] * 0.88
                else:
                    if tv == CITY:
                        ca = army[v] if self.visible[v] else max(45, self.last_seen_army[v])
                        w = 22.0 + ca * 1.85
                    elif tv == FOG_OBSTACLE:
                        w = 85.0
                    else:
                        w = 2.0

                if use_fog_bonus and ov != me and tv not in (CITY, FOG_OBSTACLE):
                    ig = 0.0
                    for nb in vis3[v]:
                        ig += prob[nb]
                    if ig > 0.0:
                        w = max(0.55, w - min(1.05, ig * 6.8))

                nc = cu + w
                if nc < cost[v]:
                    cost[v] = nc
                    parent[v] = u
                    heapq.heappush(pq, (nc, v))

        if parent[dst] == -1:
            return None

        path = []
        cur = dst
        while cur != -1:
            path.append(cur)
            if cur == src:
                break
            cur = parent[cur]
        path.reverse()
        return path if path and path[0] == src else None

    def _manhattan(self, a: int, b: int) -> int:
        ar, ac = self.coords[a]
        br, bc = self.coords[b]
        return abs(ar - br) + abs(ac - bc)

    def _closest_owned_to(self, target: int) -> int:
        if target < 0:
            return -1
        tr, tc = self.coords[target]
        best_u = -1
        best_d = 1e9
        for u in self.my_tiles:
            ur, uc = self.coords[u]
            d = abs(ur - tr) + abs(uc - tc) - min(self.army[u], 20) * 0.05
            if d < best_d:
                best_d = d
                best_u = u
        return best_u

    def _is_reverse_move(self, u: int, v: int) -> bool:
        if self.last_move is not None and self.last_move == (v, u):
            return True
        if len(self.recent_moves) >= 2 and (v, u) in self.recent_moves:
            return True
        return False

    def _fallback_expand(self):
        best_m = None
        best_sc = -1e9
        owner = self.owner
        army = self.army
        seen_t = self.seen_terrain
        for u in self.my_tiles:
            au = army[u]
            if au < 2:
                continue
            for v, _ in self.adj[u]:
                tv = seen_t[v]
                if tv in (MOUNTAIN, FOG_OBSTACLE):
                    continue
                if tv == CITY and owner[v] == NEUTRAL and au - 1 <= army[v] + 3:
                    continue
                ov = owner[v]
                if ov == self.enemy and au - 1 > army[v]:
                    sc = 22.0 - army[v]
                elif ov == NEUTRAL and tv == EMPTY:
                    sc = 12.0 + (1.5 if u != self.my_gen else -2.0)
                elif ov == self.me:
                    sc = 1.0 + army[v] * 0.1
                else:
                    continue
                if self._is_reverse_move(u, v):
                    sc -= 30.0
                if sc > best_sc:
                    best_sc = sc
                    best_m = (u, v, False)
        return best_m


# =============================================================================
# 內嵌「開圖」讀牌器與雙向防將死盾（無外部 modules/ 依賴）
# =============================================================================
_KT_STYLE_UNKNOWN = "UNKNOWN"
_KT_STYLE_12D_RUSH = "12D_RUSH"
_KT_STYLE_FARMER = "FARMER"
_KT_STYLE_APEX = "APEX"
_KT_STYLE_CITY_OPEN = "CITY_OPEN"


class _KaituReader:
    def __init__(self):
        self.en_depart_step = None
        self.en_l49 = None
        self.en_l75 = None
        self.detected_style = _KT_STYLE_UNKNOWN

    def update(self, bot):
        s = bot.step
        en_l = bot.enemy_land_total
        changed = None
        if self.en_depart_step is None and en_l > 1:
            self.en_depart_step = s
            if s <= 16:
                self.detected_style = _KT_STYLE_12D_RUSH
                changed = self.detected_style
        if s == 49:
            self.en_l49 = en_l
        if s == 75:
            self.en_l75 = en_l
            if self.detected_style == _KT_STYLE_UNKNOWN:
                if en_l >= 34:
                    self.detected_style = _KT_STYLE_FARMER
                elif (
                    self.en_depart_step is not None
                    and self.en_depart_step >= 23
                    and (self.en_l49 or 0) >= 22
                    and en_l <= 31
                ):
                    self.detected_style = _KT_STYLE_APEX
                changed = self.detected_style
        if (
            s == 100
            and self.detected_style in (_KT_STYLE_UNKNOWN, _KT_STYLE_APEX)
            and en_l >= 49
            and not bot.enemy_vis_tiles
        ):
            self.detected_style = _KT_STYLE_FARMER
            changed = self.detected_style
        if bot.enemy_pop_count >= 1 and (s - bot.enemy_city_pop_step) <= 20:
            if self.detected_style != _KT_STYLE_12D_RUSH and self.detected_style != _KT_STYLE_CITY_OPEN:
                self.detected_style = _KT_STYLE_CITY_OPEN
                changed = self.detected_style
        return changed


def _shield_secure_move(bot, move_tuple):
    if not bot.initialized:
        return move_tuple
    _EMPTY, _MOUNTAIN, _CITY, _GENERAL = 0, 1, 2, 3
    _FOG_OBSTACLE = -2
    _INF = 1000000
    _DIRS = {"U": (-1, 0), "D": (1, 0), "L": (0, -1), "R": (0, 1)}
    s = bot.step
    m, e = bot.me, bot.enemy
    g = bot.my_gen
    W, H = bot.W, bot.H
    adj = [[nb[0] if isinstance(nb, tuple) else nb for nb in row] for row in bot.adj]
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

    act = None
    if move_tuple is not None:
        r, c, d = move_tuple[0], move_tuple[1], move_tuple[2]
        half = bool(move_tuple[3]) if len(move_tuple) >= 4 else False
        dr, dc = _DIRS[d]
        nr, nc = r + dr, c + dc
        if 0 <= nr < H and 0 <= nc < W:
            act = (rc_to_idx(r, c), rc_to_idx(nr, nc), half)

    g_nbs = adj[g]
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

    ring2 = set(g_nbs)
    for x in g_nbs:
        ring2.update(adj[x])
    ring2.discard(g)
    if not any(o[x] == e and a[x] >= 2 for x in ring2):
        return move_tuple

    t_gen = 1 if ((s + 1) % 2 == gp) else 0
    t_land = 1 if ((s + 1) % 50 == tp) else 0

    def growth(x):
        return (t_gen if k[x] in (_CITY, _GENERAL) else 0) + t_land

    kg = growth(g)

    def worst_risk():
        cap = a[g]
        worst = -_INF
        for x in g_nbs:
            if k[x] in (_MOUNTAIN, _FOG_OBSTACLE):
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
        if k[j] in (_MOUNTAIN, _FOG_OBSTACLE):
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


class _kaitu_mod:
    STYLE_UNKNOWN = _KT_STYLE_UNKNOWN
    STYLE_12D_RUSH = _KT_STYLE_12D_RUSH
    STYLE_FARMER = _KT_STYLE_FARMER
    STYLE_APEX = _KT_STYLE_APEX
    STYLE_CITY_OPEN = _KT_STYLE_CITY_OPEN
    KaituReader = _KaituReader


class _shield_mod:
    secure_move = staticmethod(_shield_secure_move)

_V5RawBot = Bot


class Bot(_V5RawBot):
    """玄淵龍尊 v5（五圖分流混合版：大圖 4/3 城營運 ＋ 小圖/狹口 R2 快節奏＋防偷家留守）"""
    APPLY_V5_PATCH = True  # proxy_cannon 設 False 以免改動光砲參數

    def __init__(self, player_id: int, seed: int):
        super().__init__(player_id, seed)
        self._kaitu = _kaitu_mod.KaituReader()
        self.detected_style = _kaitu_mod.STYLE_UNKNOWN

    def _init_map(self, obs: dict):
        super()._init_map(obs)
        if not self.APPLY_V5_PATCH:
            return
        if self.map_type == "macro_rich":
            # 保留大圖補丁紅利：解開 4 城 + 吃滿 s=100 結算體質
            self.cfg_max_safe_cities = 4
            self.cfg_build_land = 50
        elif self.map_type == "macro_wide":
            self.cfg_max_safe_cities = 3
            self.cfg_build_land = 50
        else:
            # rush_open / choke_fort / standard：恢復 R2 黃金快節奏，鎖 1 城不貪第二城！
            self.cfg_max_safe_cities = 1
            self.cfg_launch_step = max(56, self.cfg_launch_step - 10)
            self.cfg_build_min_step = max(50, self.cfg_build_min_step - 8)
            self.cfg_build_land = max(28, self.cfg_build_land - 4)
            self.cfg_wave1_frac = min(0.56, self.cfg_wave1_frac + 0.08)
            self.cfg_relay_frac = min(0.54, self.cfg_relay_frac + 0.06)

    def _update_state(self, obs: dict):
        super()._update_state(obs)
        changed = self._kaitu.update(self)
        self.detected_style = self._kaitu.detected_style
        if changed is not None:
            self._apply_kaitu_profile(changed)

    def _apply_kaitu_profile(self, st: str):
        if st == _kaitu_mod.STYLE_12D_RUSH:
            self.cfg_max_safe_cities = 1
            self.cfg_wave1_frac = 0.42
        elif st == _kaitu_mod.STYLE_FARMER:
            self.cfg_max_safe_cities = 1 if self.map_type in ("rush_open", "choke_fort") else 2
            self.cfg_build_min_step = min(self.cfg_build_min_step, 70)
            self.cfg_launch_step = min(self.cfg_launch_step, 82)
            self.cfg_wave1_frac = 0.50
            self.cfg_relay_frac = 0.48
        elif st == _kaitu_mod.STYLE_CITY_OPEN:
            self.cfg_launch_step = min(self.cfg_launch_step, self.step + 2)

    def _dynamic_gen_reserve(self) -> int:
        d = self.dist_enemy_front[self.my_gen]
        ghost_close = any(
            g["age"] <= 2 and g["army"] >= 7 and any(0 < self.dist_my_gen[gp] <= 6 for gp in g["pos"])
            for g in self.ghosts
        )
        if self.detected_style == _kaitu_mod.STYLE_12D_RUSH:
            if d <= 12 or ghost_close or (40 <= self.step <= 130):
                return max(6, min(14, int(self.enemy_army_total * 0.20)))
        elif self.detected_style == _kaitu_mod.STYLE_FARMER:
            if d > 8 and not ghost_close:
                return 1
        base_res = super()._dynamic_gen_reserve()
        if self.map_type == "rush_open" and d <= 10:
            return max(base_res, 6)
        return base_res

    def move(self, obs: dict):
        mv = super().move(obs)
        return _shield_mod.secure_move(self, mv)
