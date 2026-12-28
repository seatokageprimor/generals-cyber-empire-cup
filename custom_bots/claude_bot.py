#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claude_bot.py — 小克（Claude 大小姐）的 Generals.io 策略 Bot。

只用 Python 標準庫，不讀外部檔、不連網；一切都從 engine 傳入的 obs 現算。
打法：小兵擴張、搶城、主堆沿路收兵、留後手守將，找到對方王城就重兵斬首。
"""

import random

DIRS = (('U', -1, 0), ('D', 1, 0), ('L', 0, -1), ('R', 0, 1))
EMPTY, MOUNTAIN, CITY, GENERAL = 0, 1, 2, 3
FOG, FOG_OBSTACLE = -1, -2
NEUTRAL = -1
START_RELEASE = 24


class Bot:
    def __init__(self, player_id, seed):
        self.me = player_id
        self.enemy = 1 - player_id
        self.rng = random.Random((seed + 1) * 1000003 + player_id * 9176 + 42)
        self.H = self.W = self.N = 0
        self.nb = []
        self.owner = []
        self.army = []
        self.ter = []
        self.vis = []
        self.cities = {}          # 已看過的中立城市：idx -> 守軍
        self.enemy_mem = {}       # 最後看到的敵人位置：idx -> (army, step)
        self.enemy_general = -1
        self.eg_army = 1
        self.eg_turn = 0
        self.contact = False
        self.step = -1
        self.turn = 0
        self.main = -1

    # ---------------------------------------------------------------- setup
    def _boot(self, obs):
        H, W = obs['height'], obs['width']
        if (H, W) != (self.H, self.W):
            self.H, self.W, self.N = H, W, H * W
            self.nb = []
            for r in range(H):
                for c in range(W):
                    ns = []
                    for d, dr, dc in DIRS:
                        nr, nc = r + dr, c + dc
                        if 0 <= nr < H and 0 <= nc < W:
                            ns.append((nr * W + nc, d))
                    self.nb.append(ns)

    def _reset(self):
        self.cities = {}
        self.enemy_mem = {}
        self.enemy_general = -1
        self.eg_army = 1
        self.eg_turn = 0
        self.contact = False
        self.main = -1

    def _read(self, obs):
        self._boot(obs)
        step = obs['step']
        if step == 0 or step < self.step:
            self._reset()
        self.step = step
        self.turn = obs['turn']
        self.ter = [x for row in obs['terrain'] for x in row]
        self.owner = [x for row in obs['owner'] for x in row]
        self.army = [x for row in obs['army'] for x in row]
        self.vis = [x for row in obs['visible'] for x in row]
        ter, own, arm, vis = self.ter, self.owner, self.army, self.vis
        me, en = self.me, self.enemy
        for i in range(self.N):
            if vis[i]:
                if own[i] == en:
                    self.enemy_mem[i] = (arm[i], step)
                    self.contact = True
                else:
                    self.enemy_mem.pop(i, None)
                if ter[i] == CITY:
                    if own[i] == NEUTRAL:
                        self.cities[i] = arm[i]
                    elif i in self.cities:
                        del self.cities[i]
        eg = obs.get('enemy_general')
        if eg is not None:
            self.enemy_general = eg[0] * self.W + eg[1]
            if vis[self.enemy_general]:
                self.eg_army = arm[self.enemy_general]
                self.eg_turn = self.turn

    # ---------------------------------------------------------------- helpers
    def _est(self, i):
        """Best guess of the troops on tile i (visible exact, memory approximate)."""
        if self.vis[i]:
            return self.army[i]
        if i == self.enemy_general and self.enemy_general >= 0:
            return self.eg_army + int(max(0, self.turn - self.eg_turn) * 0.5)
        if i in self.cities:
            return self.cities[i]
        if i in self.enemy_mem:
            return self.enemy_mem[i][0]
        return 0

    def _field(self, targets, power=None, allow_city=False):
        """BFS distance field from targets. power limits entering hostile tiles."""
        N = self.N
        dist = [-1] * N
        q = []
        for t in targets:
            if 0 <= t < N and dist[t] < 0:
                dist[t] = 0
                q.append(t)
        if not q:
            return dist
        tset = set(targets)
        own, ter = self.owner, self.ter
        k = 0
        while k < len(q):
            i = q[k]
            k += 1
            nd = dist[i] + 1
            for j, _ in self.nb[i]:
                if dist[j] >= 0:
                    continue
                tj = ter[j]
                if tj == MOUNTAIN or tj == FOG_OBSTACLE:
                    continue
                if j not in tset:
                    if not allow_city and tj == CITY and own[j] != self.me:
                        continue
                    if power is not None and own[j] != self.me:
                        if power - 1 <= self._est(j):
                            continue
                dist[j] = nd
                q.append(j)
        return dist

    def _step_toward(self, src, field, power):
        """One step along a distance field; gathers friendly troops on ties."""
        here = field[src]
        if here is None or here <= 0:
            return None
        own, arm = self.owner, self.army
        me = self.me
        best = None
        for j, d in self.nb[src]:
            nd = field[j]
            if nd < 0 or nd >= here:
                continue
            if own[j] == me:
                gain = arm[j]
            else:
                ea = self._est(j)
                if power - 1 <= ea:
                    continue
                gain = -ea
            key = (gain >= 0, gain, -nd)
            if best is None or key > best[0]:
                best = (key, d, j)
        return (src, best[2], best[1]) if best else None

    def _result(self, src, dst, half=False):
        W = self.W
        d = dst - src
        if d == -W:
            ch = 'U'
        elif d == W:
            ch = 'D'
        elif d == -1:
            ch = 'L'
        else:
            ch = 'R'
        if half:
            return (src // W, src % W, ch, True)
        return (src // W, src % W, ch)

    def _my_tiles(self):
        return [(self.army[i], i) for i in range(self.N)
                if self.owner[i] == self.me and self.army[i] >= 2]

    def _growth_tiles(self):
        return [i for i in range(self.N)
                if self.owner[i] == self.me
                and self.ter[i] in (CITY, GENERAL)]

    # ---------------------------------------------------------------- threats
    def _threats(self, g):
        field = self._field([g], allow_city=True)
        threats = []
        gen_army = self.army[g]
        for i, (a, st) in self.enemy_mem.items():
            d = field[i]
            if d < 0 or d > 9:
                continue
            if self.vis[i]:
                cur = self.army[i]
                if cur < 3:
                    continue
                # A moving stack loses one troop per step; our general grows one per turn.
                arrive = cur - max(0, d - 1)
                if d <= 1 and cur >= gen_army:
                    threats.append((cur, d, i, True))
                elif arrive > gen_army + d // 2 + 1:
                    threats.append((arrive, d, i, False))
            else:
                age = self.step - st
                if age > 10:
                    continue
                arrive = a - max(0, d - 1)
                if a >= 7 and arrive > gen_army + d // 2 + 2:
                    threats.append((arrive, d, i, False))
        threats.sort(reverse=True)
        return threats, field, gen_army

    def _defend(self, g, threats, field_g, gen_army):
        if not threats:
            return None
        me = self.me
        # 1) kill the threatening stack with any stronger neighbour
        for _, _, ti, _imm in threats[:4]:
            ta = self.army[ti] if self.vis[ti] else self._est(ti)
            best = None
            for j, d in self.nb[ti]:
                if self.owner[j] == me and self.army[j] - 1 > ta:
                    if best is None or self.army[j] > self.army[best[0]]:
                        best = (j, d)
            if best:
                return self._result(best[0], ti)
        # 2) if the general itself can take the neighbour, do it
        for _, _, ti, imm in threats:
            if not imm:
                continue
            ta = self.army[ti] if self.vis[ti] else self._est(ti)
            for j, d in self.nb[g]:
                if j == ti and self.owner[g] == me and self.army[g] - 1 > ta:
                    return self._result(g, ti)
        # 3) reinforce the general with the best nearby stack
        dangerous = False
        limit = 9
        for a, d, _ti, imm in threats:
            if imm or a > gen_army + d // 2 + 1:
                dangerous = True
                limit = min(limit, max(2, d))
        near = []
        for a, i in self._my_tiles():
            if i == g:
                continue
            dg = field_g[i]
            if dg is None or dg <= 0 or dg > limit:
                continue
            if a < 2:
                continue
            near.append((a - dg * 1.5, a, i, dg))
        near.sort(reverse=True)
        if near and (dangerous or gen_army < 3):
            for _, a, i, dg in near:
                mv = self._step_toward(i, field_g, a)
                if mv:
                    return self._result(mv[0], mv[1])
        # 4) if the main can intercept a nearby threat, do it
        if self.main >= 0:
            ma = self.army[self.main]
            for a, d, ti, _imm in threats[:3]:
                if d > 6 or not self.vis[ti]:
                    continue
                if ma - 1 <= self.army[ti]:
                    continue
                f = self._field([ti], power=ma, allow_city=True)
                if 0 <= f[self.main] <= 5:
                    mv = self._step_toward(self.main, f, ma)
                    if mv:
                        return self._result(mv[0], mv[1])
        return None

    # ---------------------------------------------------------------- capture scoring
    def _frontier(self, i):
        n = 0
        for j, _ in self.nb[i]:
            tj = self.ter[j]
            if tj != MOUNTAIN and tj != FOG_OBSTACLE and self.owner[j] != self.me:
                n += 1
        return n

    def _best_capture(self, g, reserve, hold, goal_field, main_i, main_a):
        me, en = self.me, self.enemy
        best = None
        for a, i in self._my_tiles():
            if i == g and hold:
                continue
            for j, dname in self.nb[i]:
                tj = self.ter[j]
                if tj == MOUNTAIN or tj == FOG_OBSTACLE:
                    continue
                if self.owner[j] == me:
                    continue
                de = self._est(j)
                force = a - 1
                if force <= de:
                    continue
                is_main = (i == main_i)
                is_empty = (self.owner[j] != en and tj not in (CITY, GENERAL)
                            and (self.vis[j] and self.ter[j] == EMPTY or not self.vis[j]))
                if is_main and is_empty and a >= 12 and self.turn >= 15:
                    continue
                if tj == GENERAL and self.owner[j] == en:
                    score = 1e9
                elif self.owner[j] == en:
                    score = 380 + (180 if tj == CITY else 0) - de * 0.7
                elif tj == CITY:
                    score = 520 + min(80, (force - de) * 0.5) - de * 0.2
                else:
                    score = 70 + self._frontier(j) * 12
                    if not self.vis[j]:
                        score += 18
                    if not is_main:
                        score += 15
                    else:
                        score += min(a, 12) * 0.4
                if goal_field is not None:
                    si, sj = goal_field[i], goal_field[j]
                    if si >= 0 and sj >= 0 and sj < si:
                        score += 35 if is_main else 8
                # Prefer taking the general / city with enough margin over a risky one.
                half = False
                if i == g:
                    keep = reserve if not (tj == GENERAL or (tj == CITY and self.turn >= 30)) else 0
                    if a - 1 < keep:
                        # try half move if it still captures and keeps enough at home
                        if a // 2 > de and a // 2 >= keep:
                            half = True
                            force = a // 2
                        else:
                            continue
                key = (score, self.rng.random() * 0.01, -de, -a)
                if best is None or key > best[0]:
                    best = (key, score, i, j, half)
        return best

    # ---------------------------------------------------------------- goals
    def _affordable_city(self, main_i, main_a):
        best = None
        for ci, ca in self.cities.items():
            if self.owner[ci] == self.me:
                continue
            if main_a - 1 <= ca + 1:
                continue
            f = self._field([ci], power=main_a, allow_city=True)
            d = f[main_i]
            if d < 0 or d > 16:
                continue
            if main_a - d <= ca + 2:
                continue
            key = (ca - d * 2, -d)
            if best is None or key > best[0]:
                best = (key, ci, d)
        if best:
            return best[1]
        return -1

    def _goal(self, g, main_i, main_a, eg):
        """Return (targets, power, allow_city, kind, field)."""
        # 1) enemy general
        if eg >= 0:
            f = self._field([eg], power=main_a, allow_city=True)
            d = f[main_i]
            if d >= 0:
                est = self._est(eg)
                # The marching stack leaves one troop behind on every step.
                if main_a - d > est + d // 2 + 2 or (self.vis[eg] and main_a - 1 > self.army[eg]):
                    return ([eg], main_a, True, 'eg', f)
            city = self._affordable_city(main_i, main_a)
            if city >= 0:
                return ([city], main_a, True, 'city', self._field([city], power=main_a, allow_city=True))
            # grow: if the main is not on a producing tile, walk it home
            growth = self._growth_tiles()
            if growth and main_i not in growth:
                f2 = self._field(growth, power=main_a, allow_city=True)
                if f2[main_i] > 0:
                    return (growth, main_a, True, 'grow', f2)
            return (None, main_a, True, 'wait', None)
        # 2) no enemy general located yet: cities, then visible enemies, then fog
        city = self._affordable_city(main_i, main_a)
        if city >= 0:
            return ([city], main_a, True, 'city', self._field([city], power=main_a, allow_city=True))
        enemy_tiles = [i for i in range(self.N)
                       if self.vis[i] and self.owner[i] == self.enemy]
        if enemy_tiles:
            return (enemy_tiles, main_a, True, 'enemy', self._field(enemy_tiles, power=main_a, allow_city=True))
        fog = [i for i in range(self.N)
               if not self.vis[i] and self.ter[i] == FOG and self.owner[i] != self.me]
        if fog:
            return (fog, None, False, 'fog', self._field(fog))
        front = [i for i in range(self.N)
                 if self.owner[i] != self.me and self.ter[i] not in (MOUNTAIN, FOG_OBSTACLE)
                 and not (self.ter[i] == CITY and self.owner[i] != self.me)]
        if front:
            return (front, main_a, True, 'enemy', self._field(front, power=main_a, allow_city=True))
        return (None, main_a, True, 'wait', None)

    # ---------------------------------------------------------------- gather
    def _gather(self, g, main_i, main_a):
        targets = [main_i]
        f = self._field(targets, power=None, allow_city=True)
        best = None
        for a, i in self._my_tiles():
            if i == main_i or i == g:
                continue
            d = f[i]
            if d <= 0 or d > 9 or a < 3:
                continue
            mv = self._step_toward(i, f, a)
            if not mv:
                continue
            key = (a - d * 1.5, a)
            if best is None or key > best[0]:
                best = (key, mv)
        if best:
            return self._result(best[1][0], best[1][1])
        return None

    # ---------------------------------------------------------------- main
    def _move(self, obs):
        self._read(obs)
        W = self.W
        gr, gc = obs['my_general']
        g = gr * W + gc
        me, en = self.me, self.enemy
        eg = self.enemy_general

        # 1) immediate win
        if eg >= 0:
            if self.vis[eg] and self.owner[eg] == en:
                best = None
                for j, _ in self.nb[eg]:
                    if self.owner[j] == me and self.army[j] - 1 > self.army[eg]:
                        if best is None or self.army[j] > self.army[best]:
                            best = j
                if best is not None:
                    return self._result(best, eg)
            else:
                need = self._est(eg)
                for j, _ in self.nb[eg]:
                    if self.owner[j] == me and self.army[j] - 1 > need + 2:
                        return self._result(j, eg)

        # 2) threats / defense
        tiles = self._my_tiles()
        if not tiles:
            return None
        tiles.sort(reverse=True)
        main_a, main_i = tiles[0]
        self.main = main_i
        threats, field_g, gen_army = self._threats(g)
        hold = bool(threats)
        dmv = self._defend(g, threats, field_g, gen_army)
        if dmv is not None:
            return dmv

        # Opening: bank the general's growth for a few turns before spending it.
        owned_n = sum(1 for i in range(self.N) if self.owner[i] == me)
        if not self.contact and owned_n <= 1 and self.step < START_RELEASE:
            return None

        scores = obs['scores']
        en_army = scores[en]['army']
        en_land = scores[en]['land']
        pool = max(0, en_army - en_land)
        # A single sentry at home is the default; real threats trigger a recall.
        reserve = 1 if (self.contact or self.turn >= 30) else 0

        # 3) immediate city / enemy captures, and expansion
        goal = self._goal(g, main_i, main_a, eg)
        targets, gp, allow_city, kind, gfield = goal
        if hold:
            targets, kind, gfield = None, 'wait', None
        captured = self._best_capture(g, reserve, hold, gfield, main_i, main_a)
        # Big captures (city/enemy) are always worth taking. While pushing a city
        # or the enemy general, let the main stack advance instead of nibbling empties.
        if captured is not None:
            _, sc, si, sj, half = captured
            if sc >= 260:
                return self._result(si, sj, half)
            if kind not in ('eg', 'city', 'grow'):
                return self._result(si, sj, half)

        # 4) push the main stack toward the goal
        if targets:
            mv = self._step_toward(main_i, gfield, main_a)
            if mv is not None:
                src, dst, _ = mv
                half = False
                if src == g and reserve > 0 and kind != 'eg':
                    if self.army[g] - 1 < reserve:
                        if self.army[g] // 2 >= reserve and self.army[g] // 2 > self._est(dst):
                            half = True
                        else:
                            mv = None
                if mv is not None:
                    return self._result(src, dst, half)

        # 5) expand/gather fallback
        if captured is not None:
            _, sc, si, sj, half = captured
            if self.army[si] - 1 < reserve and si == g:
                pass
            else:
                return self._result(si, sj, half)
        if self.step % 4 == 0:
            gv = self._gather(g, main_i, main_a)
            if gv is not None:
                return gv
        # last resort: any legal expanding move
        best = None
        for a, i in tiles:
            if i == g and hold:
                continue
            for j, dname in self.nb[i]:
                if self.ter[j] in (MOUNTAIN, FOG_OBSTACLE) or self.owner[j] == me:
                    continue
                if a - 1 > self._est(j):
                    key = (a - self._est(j), self._frontier(j), a)
                    if best is None or key > best[0]:
                        best = (key, i, j)
        if best and not (best[1] == g and self.army[g] - 1 < reserve):
            return self._result(best[1], best[2])
        return None

    def move(self, obs):
        try:
            return self._move(obs)
        except Exception:
            return None
