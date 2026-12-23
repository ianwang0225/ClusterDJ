"""Mixxx「偏好設定 → Add-ons」頁的進階設定。

設定存在 Mixxx 的設定檔（mixxx.cfg 的 [KmeansDJ]），Mixxx 每 5 秒的 status 和
hello 都會附上目前的值；後端收到有變的就套用。所以設定不用另外存檔，
也不會和 Mixxx 那邊不同步。
"""
from __future__ import annotations

# 鍵名 → (預設值, 最小值, 最大值)；布林值沒有範圍
SPEC: dict[str, tuple] = {
    "auto_k_min": (3, 2, 20),
    "auto_k_max": (10, 2, 30),
    "tracks_per_cluster": (20, 1, 200),
    "rec_same": (12, 1, 50),
    "rec_per_cluster": (6, 1, 30),
    "sync_playlist": (True,),
    "playlist_same": (10, 1, 100),
    "playlist_bridges": (5, 0, 100),
    "arm_sync": (True,),
    "min_lead_beats": (4, 1, 64),
    "max_options": (8, 1, 30),
    "genre_musicbrainz": (True,),
    "genre_model": (True,),
    "genre_min_score": (0.10, 0.0, 1.0),
}
DEFAULTS = {k: v[0] for k, v in SPEC.items()}


def clean(raw: dict | None) -> dict:
    """把 Mixxx 送來的值轉成正確的型別並限制範圍；不認得或不合法的用預設值。"""
    out = dict(DEFAULTS)
    for key, spec in SPEC.items():
        if not raw or key not in raw:
            continue
        value = raw[key]
        default = spec[0]
        try:
            if isinstance(default, bool):
                value = value if isinstance(value, bool) else str(value).strip().lower() in ("1", "true", "yes", "on")
            elif isinstance(default, int):
                value = min(spec[2], max(spec[1], int(float(value))))
            else:
                value = min(spec[2], max(spec[1], float(value)))
        except (TypeError, ValueError):
            continue
        out[key] = value
    if out["auto_k_max"] < out["auto_k_min"]:
        out["auto_k_max"] = out["auto_k_min"]
    return out


def apply(s: dict, *, assistant=None, jobs=None) -> None:
    """把設定套用到各個模組（模組層級的常數在每次呼叫時才讀，改了馬上生效）。"""
    from . import engine as eng
    from . import genre as gn
    from . import mixxx_ui as mui
    from . import server as srv

    eng.AUTO_K_MIN = s["auto_k_min"]
    eng.AUTO_K_MAX = s["auto_k_max"]
    eng.AUTO_TRACKS_PER_CLUSTER = s["tracks_per_cluster"]
    mui.TREE_SAME = s["rec_same"]
    mui.TREE_PER_CLUSTER = s["rec_per_cluster"]
    srv.PLAYLIST_SAME = s["playlist_same"] if s["sync_playlist"] else 0
    srv.PLAYLIST_BRIDGES = s["playlist_bridges"] if s["sync_playlist"] else 0
    gn.MIN_ACTIVATION = s["genre_min_score"]
    if assistant is not None:
        assistant.arm_sync = s["arm_sync"]
        assistant.min_lead_beats = s["min_lead_beats"]
        assistant.max_options = s["max_options"]
    if jobs is not None:
        jobs.genre_use_network = s["genre_musicbrainz"]
        jobs.genre_use_model = s["genre_model"]
