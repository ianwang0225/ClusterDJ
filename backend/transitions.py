"""接歌選項：正在播的歌「接下來的段落邊界」×「下一首每個段落的起點」。

每個組合的分數：
    基本分 = 1 − |切出段落的能量 − 切入段落的能量|        （能量銜接得平不平順）
    再依段落類型加減分，例如：
        這首接下來要進間奏或尾奏           +0.15  正好換歌
        鋪陳完接對方的高潮                 +0.20
        對方這段有鼓（好疊拍）             +0.10
        對方這段沒有鼓                     −0.25  較難對拍
        這首接下來就是高潮，卻不切到高潮   −0.15  會錯過高潮
    越晚的邊界分數稍微扣一點（−0.03／個），同分時優先近的。
能量都是「曲內相對值」（0 = 這首最小聲的段落，1 = 最大聲），所以不同母帶音量的歌也能比。
"""
from __future__ import annotations

import random

from .structure import LABELS_ZH, PHRASE_BARS


def _entry_ok(e: dict, remaining_bars: int) -> bool:
    return e["label"] != "silence" and e["bars"] >= 4 and remaining_bars >= 16


def transition_options(cur: dict, pos: float, nxt: dict, *, rate: float = 1.0,
                       max_boundaries: int = 6, per_boundary: int = 2, limit: int = 8,
                       min_lead_beats: float = 4.0) -> list[dict]:
    T = cur["period"]
    phrases = cur["phrases"]
    bounds = [i for i, ph in enumerate(phrases)
              if i > 0 and ph["startSec"] > pos + min_lead_beats * T][:max_boundaries]
    nxt_ph = nxt["phrases"]
    remaining = [sum(p["bars"] for p in nxt_ph[j:]) for j in range(len(nxt_ph))]
    dur = nxt.get("duration") or (nxt_ph[-1]["endSec"] if nxt_ph else 1.0)

    options = []
    for rank, i in enumerate(bounds):
        out, after = phrases[i - 1], phrases[i]
        cands = []
        for j, e in enumerate(nxt_ph):
            if not _entry_ok(e, remaining[j]):
                continue
            score = 1.0 - abs(out["energy"] - e["energy"])
            reasons = []
            if score >= 0.85:
                reasons.append("能量銜接平順")
            if after["label"] in ("breakdown", "outro") and e["kick"]:
                score += 0.15
                reasons.append(f"這首接下來要進{LABELS_ZH[after['label']]}，正好換歌")
            if out["label"] == "build" and e["label"] == "drop":
                score += 0.20
                reasons.append("鋪陳完直接接對方的高潮")
            if out["label"] == "drop" and e["label"] == "drop":
                score += 0.05
                reasons.append("高潮接高潮")
            if e["label"] in ("intro", "groove") and e["kick"]:
                score += 0.10
                reasons.append("對方這段有鼓，好疊拍")
            if not e["kick"]:
                score -= 0.25
                reasons.append("對方這段沒有鼓，較難對拍")
            if after["label"] == "drop" and e["label"] != "drop":
                score -= 0.15
                reasons.append("會錯過這首的高潮")
            if e["startSec"] > 0.5 * dur:
                score -= 0.10
                reasons.append("從對方後半段切入，會少播很多")
            score -= 0.03 * rank
            wait = after["startSec"] - pos
            cands.append({
                "boundaryIndex": i,
                "boundarySec": after["startSec"],
                "waitBeats": round(wait / T, 2),
                "waitBars": int(round(wait / T)) // 4,
                "waitRemainderBeats": int(round(wait / T)) % 4,
                "waitSeconds": round(wait / max(rate, 0.01), 1),
                "exitLabel": out["label"], "exitLabelZh": LABELS_ZH[out["label"]],
                "nextLabel": after["label"], "nextLabelZh": LABELS_ZH[after["label"]],
                "entryIndex": j,
                "entrySec": e["startSec"],
                "entryBar": e["startBar"] + 1,
                "entryLabel": e["label"], "entryLabelZh": LABELS_ZH[e["label"]],
                "entryEnergy": e["energy"],
                "score": round(score, 3),
                "reasons": reasons,
            })
        cands.sort(key=lambda c: -c["score"])
        options.extend(cands[:per_boundary])
    options.sort(key=lambda c: -c["score"])
    return options[:limit]


# ------------------------------------------------------------ 示範資料用

DEMO_TEMPLATES = {
    "default": [("intro", 16), ("build", 8), ("drop", 16), ("breakdown", 16), ("build", 8), ("drop", 16), ("outro", 16)],
    "Hip hop": [("intro", 8), ("groove", 16), ("drop", 8), ("groove", 16), ("drop", 8), ("outro", 8)],
    "Downtempo": [("intro", 16), ("groove", 16), ("breakdown", 8), ("groove", 16), ("outro", 16)],
}
DEMO_ENERGY = {"intro": 0.45, "build": 0.3, "drop": 1.0, "breakdown": 0.35, "groove": 0.65, "outro": 0.45}


def demo_structure(track) -> dict:
    """示範曲目沒有音檔，依風格產生一份看起來合理的段落結構。"""
    rng = random.Random(track.id)
    bpm = track.bpm or 124.0
    T = 60.0 / bpm
    first = rng.uniform(0, 4 * T)
    template = DEMO_TEMPLATES.get(track.genre, DEMO_TEMPLATES["default"])
    phrases, bar = [], 0
    for label, n in template:
        for k in range(0, n, PHRASE_BARS):
            bars = min(PHRASE_BARS, n - k)
            start = first + bar * 4 * T
            energy = min(1.0, max(0.0, DEMO_ENERGY[label] + rng.uniform(-0.08, 0.08)))
            phrases.append({
                "startBar": bar, "bars": bars,
                "startSec": round(start, 4), "endSec": round(start + bars * 4 * T, 4),
                "energy": round(energy, 3), "kick": label not in ("build", "breakdown"),
                "label": label, "labelZh": LABELS_ZH[label], "silent": False,
            })
            bar += bars
    return {
        "version": 1, "bpm": bpm, "period": T, "firstBeat": first, "downbeatPhase": 0,
        "firstDownbeat": first, "phraseBars": PHRASE_BARS, "phraseOffsetBars": 0,
        "confidence": {"downbeat": 1.0, "phrase": 1.0}, "duration": first + bar * 4 * T + 2,
        "phrases": phrases, "beatSource": "demo",
    }
