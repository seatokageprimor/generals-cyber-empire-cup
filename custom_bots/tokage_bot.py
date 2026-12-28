#!/usr/bin/env python3
"""tokage_bot.py — 海蜥蜴的 Generals.io bot（賽博帝國第一屆 Generals 盃）

純 Python 標準庫、不讀外部檔、不連網；每步運算量 O(H*W)，遠低於 50ms。
策略：能一擊打下敵王城就打；王城被貼臉先守；先吃拿得到的城；
帶著部隊往敵王城（或最近中立城）的短梯度集兵；沒事就吃空地、推迷霧。
"""
from collections import deque
import random

DIRS = [(-1, 0, "U"), (1, 0, "D"), (0, -1, "L"), (0, 1, "R")]


class Bot:
    def __init__(self, player_id, seed=0):
        self.me = int(player_id)
        self.enemy = 1 - self.me
        self.rng = random.Random(int(seed or 0) * 1009 + self.me * 31 + 7)
        self.my_general = None
        self.enemy_general = None

    def move(self, obs):
        try:
            return self._move(obs)
        except Exception:
            return None

    # ------------------------------------------------------------------ 工具
    def _bfs(self, target, terrain, h, w):
        tr, tc = target
        dist = {(tr, tc): 0}
        dq = deque([(tr, tc)])
        while dq:
            r, c = dq.popleft()
            nd = dist[(r, c)] + 1
            for dr, dc, _ in DIRS:
                nr, nc = r + dr, c + dc
                if 0 <= nr < h and 0 <= nc < w and (nr, nc) not in dist:
                    if terrain[nr][nc] == 1:
                        continue
                    dist[(nr, nc)] = nd
                    dq.append((nr, nc))
        return dist

    def _find_my_general(self, terrain, owner, h, w):
        for r in range(h):
            for c in range(w):
                if terrain[r][c] == 3 and owner[r][c] == self.me:
                    return (r, c)
        return None

    def _find_enemy_general(self, terrain, owner, h, w):
        for r in range(h):
            for c in range(w):
                if terrain[r][c] == 3 and owner[r][c] == self.enemy:
                    return (r, c)
        return None

    def _nearest_city(self, terrain, owner, h, w):
        """回傳離我方領地最近的中立城座標；沒有就 None（多源 BFS，O(H*W)）。"""
        dist = {}
        dq = deque()
        for r in range(h):
            for c in range(w):
                if owner[r][c] == self.me:
                    dist[(r, c)] = 0
                    dq.append((r, c))
        while dq:
            r, c = dq.popleft()
            nd = dist[(r, c)] + 1
            for dr, dc, _ in DIRS:
                nr, nc = r + dr, c + dc
                if 0 <= nr < h and 0 <= nc < w and (nr, nc) not in dist:
                    if terrain[nr][nc] == 1:
                        continue
                    dist[(nr, nc)] = nd
                    dq.append((nr, nc))
        best = None
        for r in range(h):
            for c in range(w):
                if terrain[r][c] == 2 and owner[r][c] == -1:
                    d = dist.get((r, c))
                    if d is not None and (best is None or d < best[0]):
                        best = (d, (r, c))
        return best[1] if best else None

    # ------------------------------------------------------------------ 主決策
    def _move(self, obs):
        h = int(obs["height"])
        w = int(obs["width"])
        terrain = obs["terrain"]
        owner = obs["owner"]
        army = obs["army"]

        mg = obs.get("my_general")
        if mg is not None and mg[0] is not None and int(mg[0]) >= 0:
            self.my_general = (int(mg[0]), int(mg[1]))
        elif self.my_general is None:
            self.my_general = self._find_my_general(terrain, owner, h, w)

        eg = obs.get("enemy_general")
        if eg is not None and eg[0] is not None and int(eg[0]) >= 0:
            self.enemy_general = (int(eg[0]), int(eg[1]))
        else:
            found = self._find_enemy_general(terrain, owner, h, w)
            if found:
                self.enemy_general = found

        eg = self.enemy_general

        def inb(r, c):
            return 0 <= r < h and 0 <= c < w

        # 1) 能一擊打下敵王城（王城必須目前看得見）
        if eg is not None and inb(eg[0], eg[1]) and owner[eg[0]][eg[1]] == self.enemy:
            er, ec = eg
            eb = army[er][ec]
            for dr, dc, ch in DIRS:
                sr, sc = er - dr, ec - dc
                if inb(sr, sc) and owner[sr][sc] == self.me:
                    a = army[sr][sc]
                    if a >= 2 and a - 1 > eb:
                        return (sr, sc, ch)

        # 2) 王城被貼臉：能吃先吃，不够就從旁邊堆兵
        if self.my_general is not None:
            gr, gc = self.my_general
            threat = []
            for dr, dc, ch in DIRS:
                nr, nc = gr + dr, gc + dc
                if inb(nr, nc) and owner[nr][nc] == self.enemy:
                    threat.append((nr, nc, ch, army[nr][nc]))
            if threat:
                ga = army[gr][gc]
                for nr, nc, ch, tb in threat:
                    if ga >= 2 and ga - 1 > tb:
                        return (gr, gc, ch)
                for nr, nc, ch, tb in threat:
                    for dr, dc, ch2 in DIRS:
                        sr, sc = nr - dr, nc - dc
                        if (sr, sc) == (gr, gc):
                            continue
                        if inb(sr, sc) and owner[sr][sc] == self.me:
                            a = army[sr][sc]
                            if a >= 2 and a - 1 > tb:
                                return (sr, sc, ch2)
                # 從旁邊拉兵回王城
                best = None
                for dr, dc, ch in DIRS:
                    sr, sc = gr - dr, gc - dc
                    if inb(sr, sc) and owner[sr][sc] == self.me:
                        a = army[sr][sc]
                        if a >= 2 and (best is None or a > best[0]):
                            best = (a, sr, sc, ch)
                if best is not None:
                    return (best[1], best[2], best[3])
                # 旁邊沒兵可回：把較遠的兵往王城方向送
                dist = self._bfs((gr, gc), terrain, h, w)
                dst_best = None
                for r in range(h):
                    for c in range(w):
                        if owner[r][c] != self.me or (r, c) == (gr, gc):
                            continue
                        a = army[r][c]
                        if a < 2:
                            continue
                        d0 = dist.get((r, c))
                        if d0 is None:
                            continue
                        for dr, dc, ch in DIRS:
                            nr, nc = r + dr, c + dc
                            if not inb(nr, nc) or (nr, nc) == (gr, gc):
                                continue
                            d1 = dist.get((nr, nc))
                            if d1 is None or d1 >= d0:
                                continue
                            ow = owner[nr][nc]
                            t = terrain[nr][nc]
                            if t == 1:
                                continue
                            if ow == self.enemy and a - 1 <= army[nr][nc]:
                                continue
                            if ow == -1 and t in (2, 3) and a - 1 <= army[nr][nc]:
                                continue
                            score = 150 * (d0 - d1) + min(a, 20) * 2 + self.rng.random()
                            if dst_best is None or score > dst_best[0]:
                                dst_best = (score, r, c, ch)
                if dst_best is not None:
                    return (dst_best[1], dst_best[2], dst_best[3])

        near_threat = False
        if self.my_general is not None:
            gr, gc = self.my_general
            for r in range(max(0, gr - 3), min(h, gr + 4)):
                for c in range(max(0, gc - 3), min(w, gc + 4)):
                    if owner[r][c] == self.enemy:
                        near_threat = True
                        break
                if near_threat:
                    break

        # 3) 吃得到的城（中立優先，其次敵城；敵方一般領地也在這裡順手吃）
        cap_best = None
        for r in range(h):
            for c in range(w):
                if owner[r][c] != self.me:
                    continue
                a = army[r][c]
                if a < 2:
                    continue
                for dr, dc, ch in DIRS:
                    nr, nc = r + dr, c + dc
                    if not inb(nr, nc):
                        continue
                    t = terrain[nr][nc]
                    if t == 1:
                        continue
                    ow = owner[nr][nc]
                    if ow == self.me:
                        continue
                    if eg is not None and (nr, nc) == eg:
                        # 敵王城只在步驟 1 處理；這裡不碰
                        continue
                    b = army[nr][nc]
                    if ow == self.enemy:
                        if a - 1 <= b:
                            continue
                        score = 330 + min(40, a - 1 - b)
                        if t == 2:
                            score += 40
                    else:  # 中立
                        if t in (2, 3):
                            if a - 1 <= b:
                                continue
                            score = 300 + min(40, a - 1 - b)
                        else:
                            continue  # 中立空地留給後面
                    score += self.rng.random()
                    if cap_best is None or score > cap_best[0]:
                        cap_best = (score, r, c, ch)
        if cap_best is not None:
            return (cap_best[1], cap_best[2], cap_best[3])

        # 4) 往目標集兵：敵王城優先，其次最近中立城
        target = eg
        if target is None or not inb(target[0], target[1]):
            target = self._nearest_city(terrain, owner, h, w)
        if target is not None:
            dist = self._bfs(target, terrain, h, w)
            flow_best = None
            for r in range(h):
                for c in range(w):
                    if owner[r][c] != self.me:
                        continue
                    a = army[r][c]
                    if a < 2:
                        continue
                    if self.my_general is not None and (r, c) == self.my_general and near_threat:
                        continue
                    d0 = dist.get((r, c))
                    if d0 is None:
                        continue
                    for dr, dc, ch in DIRS:
                        nr, nc = r + dr, c + dc
                        if not inb(nr, nc):
                            continue
                        d1 = dist.get((nr, nc))
                        if d1 is None or d1 >= d0:
                            continue
                        t = terrain[nr][nc]
                        if t == 1:
                            continue
                        if self.my_general is not None and (nr, nc) == self.my_general:
                            continue
                        ow = owner[nr][nc]
                        if eg is not None and (nr, nc) == eg and ow != self.enemy:
                            continue
                        if ow == self.me:
                            pass
                        elif ow == self.enemy:
                            if eg is not None and (nr, nc) == eg:
                                continue
                            if a - 1 <= army[nr][nc]:
                                continue
                        else:
                            if t in (2, 3) and a - 1 <= army[nr][nc]:
                                continue
                        score = 200 * (d0 - d1) + min(a, 20) * 2 + self.rng.random()
                        if flow_best is None or score > flow_best[0]:
                            flow_best = (score, r, c, ch)
            if flow_best is not None:
                return (flow_best[1], flow_best[2], flow_best[3])

        # 5) 吃空地擴張
        empty_best = None
        for r in range(h):
            for c in range(w):
                if owner[r][c] != self.me:
                    continue
                a = army[r][c]
                if a < 2:
                    continue
                if self.my_general is not None and (r, c) == self.my_general and near_threat:
                    continue
                for dr, dc, ch in DIRS:
                    nr, nc = r + dr, c + dc
                    if not inb(nr, nc):
                        continue
                    if owner[nr][nc] != -1:
                        continue
                    t = terrain[nr][nc]
                    if t != 0:
                        continue
                    if eg is not None and (nr, nc) == eg:
                        continue
                    score = 100 - min(a, 10) * 3 + self.rng.random()
                    if empty_best is None or score > empty_best[0]:
                        empty_best = (score, r, c, ch)
        if empty_best is not None:
            return (empty_best[1], empty_best[2], empty_best[3])

        # 6) 推迷霧找敵王城（用少量兵，不把主力賠進霧裡）
        fog_best = None
        for r in range(h):
            for c in range(w):
                if owner[r][c] != self.me:
                    continue
                a = army[r][c]
                if a < 2:
                    continue
                if self.my_general is not None and (r, c) == self.my_general and near_threat:
                    continue
                for dr, dc, ch in DIRS:
                    nr, nc = r + dr, c + dc
                    if not inb(nr, nc):
                        continue
                    if owner[nr][nc] != -1 or terrain[nr][nc] != -1:
                        continue
                    if eg is not None and (nr, nc) == eg:
                        continue
                    score = 60 - min(a, 10) * 4 + self.rng.random()
                    if fog_best is None or score > fog_best[0]:
                        fog_best = (score, r, c, ch)
        if fog_best is not None:
            return (fog_best[1], fog_best[2], fog_best[3])

        return None
