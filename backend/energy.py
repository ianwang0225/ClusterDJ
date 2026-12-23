"""能量計算（需要 librosa）。

每首歌取中間一段（通常是主段落），算三個特徵：
    RMS 響度         E_RMS = sqrt(mean(x²))
    頻譜質心         f_c = Σ f|X(f)| / Σ |X(f)|
    onset 密度       每秒的瞬態數量
再在整個曲庫內轉成百分位數（0–1），加權合成能量分數。
結果快取在 energy_cache.json，下次不用重算。

用法：
    python -m backend.energy --db /path/to/mixxxdb.sqlite
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np

CACHE_FILE = Path(__file__).resolve().parent.parent / "energy_cache.json"
WEIGHTS = {"rms": 0.5, "onset_rate": 0.25, "centroid": 0.25}


def raw_features(path: str, segment_s: float = 60.0, sr: int = 22050) -> dict:
    import librosa  # 延遲匯入：沒裝 librosa 時其他功能照常運作

    duration = librosa.get_duration(path=path)
    offset = max(0.0, duration / 2 - segment_s / 2)
    y, sr = librosa.load(path, sr=sr, mono=True, offset=offset, duration=segment_s)
    if y.size == 0:
        raise ValueError("empty audio")
    rms = float(np.sqrt(np.mean(y ** 2)))
    centroid = float(np.mean(librosa.feature.spectral_centroid(y=y, sr=sr)))
    onsets = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    onset_rate = float(len(onsets) / (len(y) / sr))
    return {"rms": rms, "centroid": centroid, "onset_rate": onset_rate}


def load_cache() -> dict:
    if CACHE_FILE.is_file():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_cache(cache: dict) -> None:
    CACHE_FILE.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")


def _cache_key(path: str) -> str:
    try:
        return f"{path}|{int(os.path.getmtime(path))}"
    except OSError:
        return path


def percentile_rank(values: np.ndarray) -> np.ndarray:
    """每個值在整體中的百分位數，0–1。"""
    if len(values) <= 1:
        return np.full(len(values), 0.5)
    order = values.argsort().argsort()
    return order / (len(values) - 1)


def combine(features: list[dict]) -> list[float]:
    """把一組原始特徵轉成曲庫內相對的能量分數。"""
    if not features:
        return []
    score = np.zeros(len(features))
    for name, w in WEIGHTS.items():
        score += w * percentile_rank(np.array([f[name] for f in features], dtype=float))
    return [round(float(s), 3) for s in score]


def _norm(path: str) -> str:
    """比對用的路徑：統一斜線和大小寫（Windows 不分大小寫）。"""
    return os.path.normcase(os.path.normpath(path))


def attach_energy(tracks, compute_missing: bool = False, progress=print) -> int:
    """從快取（必要時重新計算）幫曲目填入能量，回傳成功的數量。

    快取的 key 是「路徑|修改時間」。檔案被改過（例如 Mixxx 把 BPM、調性寫回
    檔案標籤）時修改時間會變，這時退一步只比對路徑，沿用舊的特徵；音訊內容
    沒變，特徵也不會變。
    """
    cache = load_cache()
    by_path = {}
    for k, f in cache.items():
        by_path[_norm(k.rsplit("|", 1)[0])] = f
    feats, owners = [], []
    dirty = False
    no_file = not_cached = stale = 0
    for t in tracks:
        if not t.location or not os.path.isfile(t.location):
            no_file += 1
            continue
        ck = _cache_key(t.location)
        f = cache.get(ck)
        if f is None and not compute_missing:
            f = by_path.get(_norm(t.location))
            if f is not None:
                stale += 1
        if f is None and compute_missing:
            try:
                f = raw_features(t.location)
                cache[ck] = f
                dirty = True
                progress(f"  ✓ {t.title}")
            except Exception as e:  # noqa: BLE001 - 單首失敗不影響其他
                progress(f"  ✗ {t.title}: {e}")
                continue
        if f is None:
            not_cached += 1
            continue
        feats.append(f)
        owners.append(t)
    if dirty:
        save_cache(cache)
    for t, e in zip(owners, combine(feats)):
        t.energy = e
    print(f"[energy] 快取：{CACHE_FILE}（{len(cache)} 筆）")
    if stale:
        print(f"[energy] {stale} 首的檔案在算完能量後被修改過，沿用舊的特徵")
    if not_cached:
        print(f"[energy] {not_cached} 首還沒算能量：在 Mixxx 曲庫的「分析」頁選「k-means：能量」"
              "（或執行 python -m backend.energy）")
    if no_file:
        print(f"[energy] {no_file} 首找不到音檔")
    return len(owners)


def main() -> None:
    from .library import find_mixxx_db, load_mixxx

    ap = argparse.ArgumentParser(description="預先計算曲庫的能量值")
    ap.add_argument("--db", help="mixxxdb.sqlite 的路徑（省略則自動尋找）")
    args = ap.parse_args()
    db = Path(args.db) if args.db else find_mixxx_db()
    if not db:
        raise SystemExit("找不到 Mixxx 資料庫，請用 --db 指定路徑")
    tracks = [t for t in load_mixxx(db) if t.analyzable]
    print(f"讀到 {len(tracks)} 首已分析的曲目，開始計算能量…")
    n = attach_energy(tracks, compute_missing=True)
    print(f"完成：{n} 首有能量值，快取在 {CACHE_FILE}")


if __name__ == "__main__":
    main()
