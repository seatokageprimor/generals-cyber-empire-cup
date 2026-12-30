"""protoss_8bg_se — 輝達刀法版神族（高爆發玻璃大砲）
- Step <= 220: 每 9 步漏拍 1 步（88.9% 算力，前期爆發強）
- Step >  220: 每 4 步漏拍 1 步（75.0% 算力，後期穩住 B 池均衡）
不修改原版 protoss_8bg_v2.py。
"""
import importlib.util
from pathlib import Path

_BASE_PATH = Path(__file__).with_name("protoss_8bg_v2.py")
_spec = importlib.util.spec_from_file_location("_protoss_8bg_v2_base", _BASE_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


class Bot:
    def __init__(self, player_id, seed):
        self._inner = getattr(_mod, "_BaseBot", _mod.Bot)(player_id, seed)
        self._t = 0

    def move(self, obs):
        self._t += 1
        if self._t <= 220:
            if self._t % 9 == 0:
                return None
        else:
            if self._t % 4 == 0:
                return None
        return self._inner.move(obs)
