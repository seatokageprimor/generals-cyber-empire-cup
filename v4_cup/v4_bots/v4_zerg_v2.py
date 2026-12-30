"""v4_zerg_v2 — v4 方向 A 合法地形特化（2 主場 100% / 1 中性 / 2 弱圖）"""
import importlib.util
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_TP_SP = importlib.util.spec_from_file_location("_v4_tp", str(_HERE / "_terrain_profile.py"))
_tp = importlib.util.module_from_spec(_TP_SP)
_TP_SP.loader.exec_module(_tp)

_BASE = _HERE.parent.parent / "custom_bots/zergling_12d_v2.py"
_sp = importlib.util.spec_from_file_location("_v4_base_v4_zerg_v2", str(_BASE))
_mod = importlib.util.module_from_spec(_sp)
_sp.loader.exec_module(_mod)

_HOME = {"standard","macro_wide"}
_WEAK = {"choke_fort","macro_rich"}


class Bot:
    def __init__(self, player_id, seed=0):
        self._inner = _mod.Bot(player_id, seed)
        self._t = 0
        self._mt = None

    def move(self, obs):
        self._t += 1
        if self._mt is None:
            self._mt = _tp.detect_map_type(obs)
        if _tp.should_skip(self._t, self._mt, _HOME, _WEAK, neutral_mod=4, weak_mod=3, weak_five=True):
            return None
        return self._inner.move(obs)
