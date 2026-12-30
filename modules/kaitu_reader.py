#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
modules/kaitu_reader.py — 「開圖」獨立可插拔外掛模組
完全合法（僅讀取 obs["scores"] 與公開地皮／兵力變化），在開局 s=9..100 識別對手流派：
  - 12D_RUSH  : s<=16 對手地皮 > 1 -> 切反速狗護王與早期攔截
  - FARMER    : s=75 地皮>=34 或 s=100 地皮>=49 -> 卸防提早重砲直插
  - APEX      : Dep>=23 & L49>=22 & L75<=31 -> 維持滿血重裝模式
  - CITY_OPEN : 偵測到對手單步暴跌開城 -> 搶開城真空窗
"""

STYLE_UNKNOWN = "UNKNOWN"
STYLE_12D_RUSH = "12D_RUSH"
STYLE_FARMER = "FARMER"
STYLE_APEX = "APEX"
STYLE_CITY_OPEN = "CITY_OPEN"


class KaituReader:
    def __init__(self):
        self.en_depart_step = None
        self.en_l49 = None
        self.en_l75 = None
        self.detected_style = STYLE_UNKNOWN

    def update(self, bot) -> str:
        """更新讀牌狀態；若流派有切換則回傳新流派，否則回傳 None。"""
        s = bot.step
        en_l = bot.enemy_land_total
        changed = None

        if self.en_depart_step is None and en_l > 1:
            self.en_depart_step = s
            if s <= 16:
                self.detected_style = STYLE_12D_RUSH
                changed = self.detected_style

        if s == 49:
            self.en_l49 = en_l
        if s == 75:
            self.en_l75 = en_l
            if self.detected_style == STYLE_UNKNOWN:
                if en_l >= 34:
                    self.detected_style = STYLE_FARMER
                elif (
                    self.en_depart_step is not None
                    and self.en_depart_step >= 23
                    and (self.en_l49 or 0) >= 22
                    and en_l <= 31
                ):
                    self.detected_style = STYLE_APEX
                changed = self.detected_style
        if (
            s == 100
            and self.detected_style in (STYLE_UNKNOWN, STYLE_APEX)
            and en_l >= 49
            and not bot.enemy_vis_tiles
        ):
            self.detected_style = STYLE_FARMER
            changed = self.detected_style

        if bot.enemy_pop_count >= 1 and (s - bot.enemy_city_pop_step) <= 20:
            if self.detected_style != STYLE_12D_RUSH and self.detected_style != STYLE_CITY_OPEN:
                self.detected_style = STYLE_CITY_OPEN
                changed = self.detected_style

        return changed
