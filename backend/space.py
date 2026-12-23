"""把曲目特徵映射到圓柱座標，再轉成直角座標。

k-means 就在這個直角座標空間裡算距離，所以畫面上看到的遠近 = 演算法用的遠近。

    θ = 2π·(n-1)/12           Camelot 編號 n 決定角度（12 點鐘方向是 12）
    r = r0 + s_E · E          能量 E ∈ [0, 1] 決定半徑
    z = s_B · (log2 BPM - log2 BPM_min) / (log2 BPM_max - log2 BPM_min)
    (x, y, z) = (r cos θ, r sin θ, z)

大小調 (A/B) 不放進座標：同編號的 A/B 是關係大小調，和聲上相容，所以放在同一個角度，
只在畫面上用不同形狀區分。
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np


@dataclass
class SpaceParams:
    r0: float = 1.0           # 半徑偏移，避免低能量的歌擠在中心軸
    energy_scale: float = 1.5  # 能量權重 s_E
    bpm_scale: float = 6.0     # BPM 權重 s_B（整個 BPM 範圍對應的高度）
    bpm_min: float = 80.0
    bpm_max: float = 180.0
    fold_bpm: bool = False     # 是否把半速/倍速折疊到同一個八度
    fold_low: float = 85.0     # 折疊時的下限，範圍是 [fold_low, 2·fold_low)

    def to_dict(self) -> dict:
        return asdict(self)

    def update(self, data: dict) -> None:
        for k, v in data.items():
            if hasattr(self, k):
                cur = getattr(self, k)
                setattr(self, k, type(cur)(v) if not isinstance(cur, bool) else bool(v))
        if self.bpm_max <= self.bpm_min:
            self.bpm_max = self.bpm_min + 1.0


def fold_tempo(bpm: float, low: float) -> float:
    if bpm <= 0:
        return bpm
    while bpm < low:
        bpm *= 2
    while bpm >= 2 * low:
        bpm /= 2
    return bpm


def angle_of(camelot_number: int) -> float:
    return 2 * math.pi * (camelot_number % 12) / 12  # 12 → 0 rad（正上方由前端旋轉處理）


def to_cylinder(number: int, bpm: float, energy: float, p: SpaceParams) -> tuple[float, float, float]:
    """回傳 (θ, r, z)。"""
    if p.fold_bpm:
        bpm = fold_tempo(bpm, p.fold_low)
    lo, hi = math.log2(p.bpm_min), math.log2(p.bpm_max)
    t = (math.log2(max(bpm, 1.0)) - lo) / (hi - lo)
    z = p.bpm_scale * t
    r = p.r0 + p.energy_scale * float(np.clip(energy, 0.0, 1.0))
    return angle_of(number), r, z


def to_cartesian(theta: float, r: float, z: float) -> tuple[float, float, float]:
    return r * math.cos(theta), r * math.sin(theta), z


def embed(tracks, p: SpaceParams) -> np.ndarray:
    """tracks: 具有 .key.number / .bpm / .energy 的物件序列 → (N, 3) 陣列。"""
    out = np.zeros((len(tracks), 3), dtype=float)
    for i, t in enumerate(tracks):
        th, r, z = to_cylinder(t.key.number, t.bpm, t.energy_or_default, p)
        out[i] = to_cartesian(th, r, z)
    return out
