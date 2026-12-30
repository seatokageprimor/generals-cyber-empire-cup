#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
折躍光砲 (proxy_cannon.py) — SC2 代理光砲 / 暗影水晶流 (Generals.io 版)
繼承 xuanyuan_longzun_v5 的 Beam + PCST + 4-ply 多格 Minimax + 連通光錐底盤，
改裝四大「Proxy 隱身死角偷襲」獨門戰術：
  1. 貼邊隱身開局 (Edge Stealth Aim)：改寫 Beam Search 瞄準點到敵王側翼邊牆，
     讓 s=18..49 自動算出零浪費、繞開中線的貼牆偷渡公路（s=49 仍滿效率拿地）。
  2. 代理水晶塔 (proxy_node)：在高機率敵王區 5~10 格外的貼牆/死角建立隱身屯兵點。
  3. 靜默聚兵 (Silent Staging)：未達核彈門檻前不主動撞中線薄敵打草驚蛇，
     安靜用 PCST 沿邊牆灌滿 proxy_node。
  4. 突然殺出來 (Blindside Reveal)：核彈裝填完成 (或對手開城/壓中線/已見敵王) 瞬間
     從側邊死角最短 Dijkstra 橫切敵王！
"""
import importlib.util
from pathlib import Path

_BASE_PATH = Path(__file__).with_name("xuanyuan_longzun_v5_base.py")
_spec = importlib.util.spec_from_file_location("_xy_v5_base_proxy", str(_BASE_PATH))
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

EMPTY = _mod.EMPTY
MOUNTAIN = _mod.MOUNTAIN
CITY = _mod.CITY
FOG_OBSTACLE = _mod.FOG_OBSTACLE
NEUTRAL = _mod.NEUTRAL
PHASE_OPENING = _mod.PHASE_OPENING
PHASE_BUILD = _mod.PHASE_BUILD
PHASE_EXECUTION = _mod.PHASE_EXECUTION


class Bot(_mod.Bot):
    APPLY_V5_PATCH = False

    def __init__(self, player_id: int, seed: int):
        super().__init__(player_id, seed)
        self.proxy_node = -1
        self.proxy_side = 0       # 0 = 垂直牆先行, 1 = 水平牆先行
        self.proxy_revealed = False
        self.proxy_reveal_step = -1
        self.proxy_staging_deadline = 128

    def _init_map(self, obs: dict):
        super()._init_map(obs)
        H, W = self.H, self.W
        gr, gc = self.coords[self.my_gen]
        mir_r, mir_c = H - 1 - gr, W - 1 - gc

        # 決定走哪一條「貼邊牆」繞開中線（依 seed 穩定二選一，增加 BP 不可預測性）
        self.proxy_side = self.rng.randrange(2)
        if self.proxy_side == 0:
            # 沿著離自己最近的側邊牆 (c=0 or c=W-1) 直插到敵方半場底角
            edge_c = 0.5 if gc < W / 2.0 else (W - 1.5)
            aim_r = mir_r * 0.85 + (H * 0.5) * 0.15
            aim_c = edge_c
        else:
            # 沿著離自己最近的上下牆 (r=0 or r=H-1) 直插到敵方半場底角
            edge_r = 0.5 if gr < H / 2.0 else (H - 1.5)
            aim_r = edge_r
            aim_c = mir_c * 0.85 + (W * 0.5) * 0.15

        self.beam_aim_r = aim_r
        self.beam_aim_c = aim_c
        self.beam_dist_aim = [
            abs(r - aim_r) + abs(c - aim_c)
            for r, c in self.coords
        ]

        # 光砲流不急著早撞中線，把突襲窗口放在 s=92..135
        self.cfg_max_safe_cities = 1
        if self.map_type == "rush_open":
            self.proxy_staging_deadline = 104
            self.cfg_launch_step = 82
            self.cfg_build_land = 36
        elif self.map_type == "choke_fort":
            self.proxy_staging_deadline = 132
            self.cfg_launch_step = 108
            self.cfg_build_land = 42
        elif self.map_type in ("macro_rich", "macro_wide"):
            self.proxy_staging_deadline = 140
            self.cfg_launch_step = 114
            self.cfg_build_land = 46
        else:
            self.proxy_staging_deadline = 122
            self.cfg_launch_step = 100
            self.cfg_build_land = 40

        self.cfg_wave1_frac = 0.54
        self.cfg_wave1_min = 34
        self.cfg_wave1_max = 84
        self.cfg_relay_frac = 0.48

    def _edge_distance(self, idx: int) -> int:
        r, c = self.coords[idx]
        return min(r, self.H - 1 - r, c, self.W - 1 - c)

    def _center_distance(self, idx: int) -> float:
        r, c = self.coords[idx]
        return abs(r - (self.H - 1) * 0.5) + abs(c - (self.W - 1) * 0.5)

    def _pick_proxy_node(self, target: int) -> int:
        """
        挑選最適合隱身屯兵的「代理水晶塔」：
          1. 越靠邊牆越好（避開 S 池中線視野）
          2. 越接近高機率敵王區 (5~11 格最佳)
          3. 目前越遠離敵方已可視前線越好（確保靜默）
        """
        if target < 0:
            return self.spearhead_idx
        tr, tc = self.coords[target]
        best_u = -1
        best_sc = -1e9
        for u in self.my_tiles:
            if u == self.my_gen:
                continue
            ur, uc = self.coords[u]
            d_tgt = abs(ur - tr) + abs(uc - tc)
            d_edge = self._edge_distance(u)
            d_ctr = self._center_distance(u)
            d_en = self.dist_enemy_front[u]
            # 理想突襲距離 5~11 格
            dist_score = -abs(d_tgt - 7.5) * 1.6
            edge_score = max(0, 4 - d_edge) * 3.0 + d_ctr * 0.25
            stealth_score = min(d_en, 12) * 1.3 if d_en < 999 else 16.0
            mass_score = min(self.army[u], 40) * 0.28
            sc = dist_score + edge_score + stealth_score + mass_score
            if sc > best_sc:
                best_sc = sc
                best_u = u
        return best_u

    def _should_reveal(self, proxy: int) -> bool:
        if self.proxy_revealed:
            return True
        if proxy == -1 or self.owner[proxy] != self.me:
            return False
        s = self.step
        pa = self.army[proxy]
        my_a = self.my_army_total
        en_a = max(1, self.enemy_army_total)
        # 四大引爆條件：
        # 1. 核彈裝填完成 (>=34 且 >= 敵軍總量 48%，或絕對兵力 >= 48)
        nuke_ready = (pa >= max(34, int(en_a * 0.48))) or (pa >= 48) or (pa >= max(26, int(my_a * 0.56)))
        # 2. 對手剛開中立城掉兵（抓真空窗從死角殺出！）
        enemy_popped = (s - self.enemy_city_pop_step) <= 22 and pa >= 22
        # 3. 已經看見敵王（無須再藏！）
        seen_gen = (self.enemy_gen is not None and pa >= 18)
        # 4. 超時或我家即將接敵
        forced = (s >= self.proxy_staging_deadline) or (self.dist_enemy_front[self.my_gen] <= 8 and pa >= 22)
        return nuke_ready or enemy_popped or seen_gen or forced

    def _move_build(self):
        # 在 BUILD 期就沿貼邊方向擴張並偷偷灌滿 proxy_node
        hunt_target = self._pick_hunt_target()
        self.proxy_node = self._pick_proxy_node(hunt_target)

        # 檢查是否提早裝填完畢（或開圖偵測到農夫／開城真空窗）要直接殺出去
        kaitu_burst = (
            getattr(self, "detected_style", "UNKNOWN") in ("FARMER", "CITY_OPEN")
            and self.step >= 62
        )
        if self.proxy_node != -1 and (self._should_reveal(self.proxy_node) or kaitu_burst) and self.step >= 62:
            self.proxy_revealed = True
            self.proxy_reveal_step = self.step
            self._enter_execution()
            self.spearhead_idx = self.proxy_node
            self.spear_reloading = False
            return self._move_execution()

        # 貼邊擴張：盡量瞄準邊牆死角與代理點附近，減少提早亮中線視野
        tick_rem = 50 - (self.step % 50)
        want_land = self.cfg_build_land + (4 if tick_rem <= 10 else 0)
        if self.my_land_total < want_land and (tick_rem <= 12 or self.step % 3 != 0):
            aim = self.proxy_node if (self.proxy_node != -1 and self.step >= 62) else hunt_target
            fm = self._flow_expand(
                protect_set={self.proxy_node} if self.proxy_node != -1 else set(),
                aim_target=aim,
                allow_supply=False,
            )
            if fm is not None:
                return fm

        # 靜默 PCST 灌滿 proxy_node！
        if self.proxy_node != -1:
            g_mv = self._pcst_gather(
                self.proxy_node,
                mode="army",
                budget=14,
                needed_army=max(24, int(self.enemy_army_total * 0.48) - self.army[self.proxy_node]),
                min_army=2,
                reserve_gen=self._dynamic_gen_reserve(),
                max_hops=20,
            )
            if g_mv is not None:
                return g_mv

        return super()._move_build()

    def _move_execution(self):
        # 若剛進入 EXECUTION 且還沒引爆，先靜默完成最後聚兵
        if not self.proxy_revealed:
            hunt_target = self._pick_hunt_target()
            if self.proxy_node == -1 or self.owner[self.proxy_node] != self.me:
                self.proxy_node = self._pick_proxy_node(hunt_target)
            if self.proxy_node != -1 and self._should_reveal(self.proxy_node):
                self.proxy_revealed = True
                self.proxy_reveal_step = self.step
                self.spearhead_idx = self.proxy_node
                self.spear_reloading = False
            elif self.proxy_node != -1:
                g_mv = self._pcst_gather(
                    self.proxy_node,
                    mode="army",
                    budget=12,
                    needed_army=max(16, int(self.enemy_army_total * 0.48) - self.army[self.proxy_node]),
                    min_army=2,
                    reserve_gen=self._dynamic_gen_reserve(),
                    max_hops=20,
                )
                if g_mv is not None:
                    return g_mv

        return super()._move_execution()
