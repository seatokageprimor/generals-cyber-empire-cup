"""monk_v7_lite — 輝達刀法版龜王（狹口堡壘專家・開闊軟腳）
- 僅依合法視野 obs["terrain"] 計算障礙物比例（MOUNTAIN=1, CITY=2, FOG_OBSTACLE=-2）
- 狹口多山圖（obstacle_ratio >= 0.255）：每 20 步漏 1 步（95% 算力，幾乎滿血龜王）
- 一般／開闊圖（obstacle_ratio <  0.255）：每 7 步漏 2 步（71.4% 算力）
不修改原版 monk_bot_v7.py。
"""
import importlib.util
from pathlib import Path

_BASE_PATH = Path(__file__).with_name("monk_bot_v7.py")
_spec = importlib.util.spec_from_file_location("_monk_bot_v7_base", _BASE_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)

_OBSTACLES = (1, 2, -2)  # MOUNTAIN, CITY, FOG_OBSTACLE
_CHOKE_THRESHOLD = 0.255


class Bot:
    def __init__(self, player_id, seed):
        self._inner = _mod.Bot(player_id, seed)
        self._t = 0
        self._is_choke = None

    def _detect_choke(self, obs):
        ter = obs.get("terrain") or []
        total = 0
        obs_cnt = 0
        for row in ter:
            for v in row:
                total += 1
                if v in _OBSTACLES:
                    obs_cnt += 1
        return total > 0 and (obs_cnt / total) >= _CHOKE_THRESHOLD

    def move(self, obs):
        self._t += 1
        if self._is_choke is None:
            self._is_choke = self._detect_choke(obs)
        if self._is_choke:
            if self._t % 20 == 0:
                return None
        else:
            if self._t % 7 in (0, 3):
                return None
        return self._inner.move(obs)
