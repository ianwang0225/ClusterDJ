"""幫每一群自動取名字。

用規則從群內曲目的統計量組出名字，每個字都有明確的依據：

    名字   = 能量等級 + （多數曲目共同的風格標籤，沒有的話用 BPM）
             例如「高能量 Techno」、「低能量 Downtempo」、「中能量 126 BPM 帶」
    副標   = 中位數 BPM · 調性區域 · 大小調比例 · 曲目數

- 能量等級：群內平均能量 Ē，Ē < 1/3 → 低能量，< 2/3 → 中能量，否則高能量。
  （能量本身是曲庫內的百分位數，所以三等分剛好對應曲庫的下、中、上三分之一。）
- 調性區域：Camelot 是環狀的，不能直接平均編號，要用角度的向量平均（圓形平均）：
      θ̄ = atan2(Σ sin θ_i, Σ cos θ_i)，  R = |Σ e^{iθ_i}| / N
  R 接近 1 代表調性集中，就標「8A 附近」；R < 0.5 代表分散，標「調性分散」。
- 風格標籤：群內超過一半的歌有同一個 genre（來自 Mixxx 曲庫的標籤），就拿來當名字。
- 名字重複時，依序加上調性區域、BPM 來區分。
"""
from __future__ import annotations

import math
from collections import Counter

import numpy as np

ENERGY_WORDS = ((1 / 3, "低能量"), (2 / 3, "中能量"), (math.inf, "高能量"))
GENRE_MAJORITY = 0.5
KEY_CONCENTRATION = 0.5
MODE_MAJORITY = 0.7


def energy_word(mean_energy: float | None) -> str | None:
    if mean_energy is None:
        return None
    for limit, word in ENERGY_WORDS:
        if mean_energy < limit:
            return word
    return None


def circular_key(numbers: list[int]) -> tuple[int, float]:
    """Camelot 編號的圓形平均 → (最接近的編號 1–12, 集中度 R ∈ [0, 1])。"""
    ang = np.array(numbers, float) * 2 * math.pi / 12
    c, s = np.cos(ang).mean(), np.sin(ang).mean()
    r = float(math.hypot(c, s))
    mean = math.atan2(s, c) % (2 * math.pi)
    n = round(mean / (2 * math.pi) * 12) % 12
    return (n or 12), r


def majority_genre(genres: list[str]) -> str | None:
    cleaned = [g.strip() for g in genres if g and g.strip()]
    if not cleaned:
        return None
    counts = Counter(g.lower() for g in cleaned)
    top, count = counts.most_common(1)[0]
    if count / len(genres) < GENRE_MAJORITY:
        return None
    # 顯示最常見的原始寫法（保留大小寫）
    return Counter(g for g in cleaned if g.lower() == top).most_common(1)[0][0]


def describe_cluster(members) -> dict:
    n = len(members)
    if n == 0:
        return {"base": "空的群", "subtitle": "", "tags": [], "keyArea": None, "bpm": None}
    bpm = float(np.median([t.bpm for t in members]))
    energies = [t.energy for t in members if t.energy is not None]
    e_mean = float(np.mean(energies)) if energies else None
    number, r = circular_key([t.key.number for t in members])
    minor_ratio = sum(t.key.minor for t in members) / n
    letter = "A" if minor_ratio >= 0.5 else "B"
    key_area = f"{number}{letter} 附近" if r >= KEY_CONCENTRATION else "調性分散"
    if minor_ratio >= MODE_MAJORITY:
        mode = "小調為主"
    elif minor_ratio <= 1 - MODE_MAJORITY:
        mode = "大調為主"
    else:
        mode = "大小調混合"
    genre = majority_genre([t.genre for t in members])
    ew = energy_word(e_mean)
    main = genre or f"{round(bpm)} BPM 帶"
    base = f"{ew} {main}" if ew else main
    return {
        "base": base,
        "subtitle": f"≈{round(bpm)} BPM · {key_area} · {mode} · {n} 首",
        "tags": [x for x in (ew, genre, key_area, mode) if x],
        "keyArea": key_area if r >= KEY_CONCENTRATION else None,
        "bpm": round(bpm),
    }


def name_clusters(tracks, labels, k: int) -> list[dict]:
    """tracks 和 labels 對齊（engine.active 與 result.labels）。回傳每一群的 name / subtitle / tags。"""
    labels = np.asarray(labels)
    infos = [describe_cluster([tracks[i] for i in np.where(labels == j)[0]]) for j in range(k)]
    names = [info["base"] for info in infos]

    # 名字重複：先加調性區域，還重複就加 BPM，最後才加編號
    def dedupe(extra):
        counts = Counter(names)
        for j, info in enumerate(infos):
            if counts[names[j]] > 1:
                add = extra(info)
                if add:
                    names[j] = f"{names[j]}（{add}）"

    dedupe(lambda info: info["keyArea"].replace(" 附近", "") if info["keyArea"] else None)
    dedupe(lambda info: f"{info['bpm']} BPM" if info["bpm"] is not None else None)
    counts = Counter(names)
    seen: Counter = Counter()
    for j in range(k):
        if counts[names[j]] > 1:
            seen[names[j]] += 1
            names[j] = f"{names[j]} {seen[names[j]]}"
    return [{"name": names[j], "subtitle": infos[j]["subtitle"], "tags": infos[j]["tags"]} for j in range(k)]
