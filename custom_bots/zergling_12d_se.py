"""zergling_12d_se — 輝達刀法版速狗（前期滿血・後期緩降）
- Step <= 165: 100% zergling_12d_v3 滿血快攻爆發
- Step >  165: 每 9 步漏拍 3 步（66.7% 算力，C 池偏科速攻）
不修改原版 zergling_12d_v3.py。
"""
import importlib.util
from pathlib import Path

_BASE_PATH = Path(__file__).with_name("zergling_12d_v3.py")
_spec = importlib.util.spec_from_file_location("_zergling_12d_v3_base", _BASE_PATH)
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


class Bot:
    def __init__(self, player_id, seed):
        self._inner = _mod.Bot(player_id, seed)
        self._t = 0

    def move(self, obs):
        self._t += 1
        if self._t > 165 and (self._t % 9 in (0, 3, 6)):
            return None
        return self._inner.move(obs)
