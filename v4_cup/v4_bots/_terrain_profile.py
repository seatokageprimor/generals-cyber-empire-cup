"""合法地形分流器（僅讀取 obs["terrain"] 計算總格數／障礙率）。

注意：在 generals.io 迷霧中，未探索的中立城顯示為 FOG_OBSTACLE (-2)，
因此不偷看全圖真實城數，改以 100% 合法可觀測之 (cells, obs_ratio) 進行對稱分流，
確保所有 16 隻角色都不會意外拿到 3~4 張主場圖。
"""


def detect_map_type(obs: dict) -> str:
    ter = obs.get("terrain") or []
    H = len(ter)
    W = len(ter[0]) if H > 0 else 0
    cells = max(1, H * W)
    obs_cnt = 0
    for row in ter:
        for v in row:
            if v in (1, 2, -2):  # MOUNTAIN, CITY, FOG_OBSTACLE
                obs_cnt += 1
    obs_ratio = obs_cnt / cells

    if obs_ratio >= 0.255 or (cells <= 400 and obs_ratio >= 0.235):
        return "choke_fort"
    if cells <= 310 and obs_ratio < 0.19:
        return "rush_open"
    if cells >= 420:
        # 大圖以合法障礙率對半分流，對應富礦偏開闊 vs 寬大偏多障
        return "macro_wide" if obs_ratio >= 0.212 else "macro_rich"
    return "standard"


def should_skip(step: int, map_type: str, home: set[str], weak: set[str], *, neutral_mod: int = 7, weak_mod: int = 3, weak_five: bool = False) -> bool:
    """依地形角色簽名決定是否漏拍。

    - home      : 100% 滿血（False）
    - neutral   : 預設 %7==0 漏拍（85.7% 算力）；neutral_mod=0 表示 100%
    - weak      : 預設 %3==0 漏拍（66.7% 算力）；weak_five=True 表示 %5 in (0,2)（60.0% 算力）
    """
    if map_type in home:
        return False
    if map_type in weak:
        if weak_five:
            return step % 5 in (0, 2)
        return weak_mod > 0 and (step % weak_mod == 0)
    return neutral_mod > 0 and (step % neutral_mod == 0)
