"""產生段落結構已知的合成舞曲，給段落分析的測試用。

四拍一顆大鼓（所以光看鼓分不出哪一拍是重拍），和弦與低音每小節第 1 拍換，
每 8 小節開頭有一下 crash。各段落：
    intro 16 小節（鼓 + hi-hat）
    build 8 小節（沒有鼓，噪音漸強）
    drop 16 小節（鼓 + 低音 + 和弦 + hi-hat，最大聲）
    breakdown 16 小節（只有和弦，沒有鼓）
    build 8、drop 16、outro 16（鼓 + hi-hat）
"""
from __future__ import annotations

import numpy as np

SECTIONS = [("intro", 16), ("build", 8), ("drop", 16), ("breakdown", 16),
            ("build", 8), ("drop", 16), ("outro", 16)]
PROGRESSION = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)]  # Am F C G（MIDI）


def midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def render(bpm: float = 124.0, sr: int = 22050, lead_in: float = 0.75, seed: int = 0, sections=None):
    """回傳 (y, sr, truth)。truth 包含第一個重拍時間、每段的起點（秒）與標籤。"""
    rng = np.random.default_rng(seed)
    sections = sections or SECTIONS
    T = 60.0 / bpm
    bars = sum(n for _, n in sections)
    total = lead_in + bars * 4 * T + 2.0
    y = np.zeros(int(total * sr))

    def add(sig, t):
        i = int(t * sr)
        j = min(len(y), i + len(sig))
        if i < len(y):
            y[i:j] += sig[: j - i]

    tk = np.arange(int(0.25 * sr)) / sr
    kick = np.sin(2 * np.pi * (50 * tk + 70 * (1 - np.exp(-tk * 30)) / 30)) * np.exp(-tk * 18)
    th = np.arange(int(0.05 * sr)) / sr
    hat = np.diff(rng.standard_normal(len(th) + 1)) * np.exp(-th * 90) * 0.15
    tc = np.arange(int(1.5 * sr)) / sr
    crash = np.diff(rng.standard_normal(len(tc) + 1)) * np.exp(-tc * 3) * 0.25

    truth = {"bpm": bpm, "first_downbeat": lead_in, "sections": []}
    bar = 0
    for name, n in sections:
        truth["sections"].append({"label": name, "start": lead_in + bar * 4 * T, "bars": n})
        for b in range(bar, bar + n):
            t_bar = lead_in + b * 4 * T
            chord = PROGRESSION[b % 4]
            if (b % 8) == 0:
                add(crash, t_bar)
            if name in ("intro", "drop", "outro"):
                for q in range(4):
                    add(kick * (1.0 if name == "drop" else 0.8), t_bar + q * T)
                    add(hat, t_bar + q * T + T / 2)
            if name in ("drop", "breakdown"):
                tl = np.arange(int(4 * T * sr)) / sr
                env = np.minimum(1, tl * 20) * np.exp(-tl * (0.3 if name == "breakdown" else 0.6))
                pad = sum(np.sin(2 * np.pi * midi_hz(m) * tl) for m in chord) / 3
                add(pad * env * (0.35 if name == "drop" else 0.3), t_bar)
            if name == "drop":
                tl = np.arange(int(T / 2 * sr)) / sr
                bass = np.sign(np.sin(2 * np.pi * midi_hz(chord[0] - 24) * tl)) * np.exp(-tl * 6) * 0.25
                for e in range(8):
                    add(bass, t_bar + e * T / 2)
            if name == "build":
                k = (b - bar + 1) / n
                tl = np.arange(int(4 * T * sr)) / sr
                add(rng.standard_normal(len(tl)) * 0.05 * k, t_bar)
                for q in range(4):
                    add(hat * 1.5, t_bar + q * T)
        bar += n
    y /= np.max(np.abs(y)) * 1.1
    truth["duration"] = len(y) / sr
    return y.astype(np.float32), sr, truth


def write_wav(path, bpm=124.0, seed=0, sections=None):
    import soundfile as sf
    y, sr, truth = render(bpm=bpm, seed=seed, sections=sections)
    sf.write(path, y, sr)
    return truth
