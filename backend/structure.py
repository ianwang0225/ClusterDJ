"""段落結構分析：拍子 → 重拍 → 8 小節段落 → 每段的能量與類型。

為什麼要用 Mixxx 的 beatgrid：
    自動起播是在「Mixxx 的拍子」上對齊的，所以段落邊界必須落在同一組拍子上。
    Mixxx 把 beatgrid 存在 library 表的 beats 欄位（protobuf），這裡直接解碼。
    沒有 beatgrid 時才用 librosa 自己抓拍子。

步驟：
    1. 拍子：t_k = t_0 + k·T，T = 60 / BPM。
    2. 重拍（每小節第 1 拍）：和弦、低音、crash 通常在第 1 拍換。
       對 4 種可能的相位 φ，計算「第 φ, φ+4, φ+8… 拍的變化量」的平均，取最大的 φ。
    3. 段落：舞曲以 8 小節為單位。對 8 種可能的位移 o，計算第 o, o+8, o+16…
       小節前後 4 小節的特徵差異（新奇度），取最大的 o。
    4. 每個段落算能量（曲內相對值 0–1）、有沒有大鼓，再用規則標出
       前奏、鋪陳、高潮（drop）、間奏（breakdown）、律動段、尾奏。

用法：
    python -m backend.structure                     # 分析 Mixxx 曲庫裡所有分析過的歌
    python -m backend.structure --file song.mp3 --bpm 124
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
from pathlib import Path

import numpy as np

CACHE_FILE = Path(__file__).resolve().parent.parent / "structure_cache.json"
ANALYSIS_VERSION = 1
SR = 11025
HOP = 256
N_FFT = 2048
PHRASE_BARS = 8

LABELS_ZH = {
    "intro": "前奏", "build": "鋪陳", "drop": "高潮", "breakdown": "間奏",
    "groove": "律動段", "outro": "尾奏", "silence": "靜音",
}


# ------------------------------------------------------------ Mixxx beatgrid

def _varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _fields(buf: bytes):
    """極簡 protobuf 解碼：逐一產生 (欄位編號, 型態, 值)。"""
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        num, wt = key >> 3, key & 7
        if wt == 0:
            val, i = _varint(buf, i)
        elif wt == 1:
            val = struct.unpack_from("<d", buf, i)[0]
            i += 8
        elif wt == 2:
            n, i = _varint(buf, i)
            val = buf[i:i + n]
            i += n
        elif wt == 5:
            val = struct.unpack_from("<f", buf, i)[0]
            i += 4
        else:
            raise ValueError(f"unsupported wire type {wt}")
        yield num, wt, val


def _int32(v: int) -> int:
    v &= 0xFFFFFFFFFFFFFFFF
    return v - (1 << 64) if v >= 1 << 63 else v


def decode_mixxx_beats(version: str | None, blob: bytes | None, samplerate: float | None):
    """Mixxx 的 beats 欄位 → (bpm, 第一拍的秒數) 或 None。

    BeatGrid-2.0：protobuf BeatGrid { Bpm bpm = 1 {double bpm = 1}; Beat first_beat = 2 {int32 frame_position = 1} }
    BeatGrid-1.0：兩個 double（bpm, 第一拍的 frame）
    BeatMap-1.0：一串 Beat；取前後拍的平均間距當 BPM（舞曲通常是固定速度）
    """
    if not blob or not version or not samplerate:
        return None
    blob = bytes(blob)
    try:
        if version.startswith("BeatGrid"):
            bpm = first = None
            try:
                for num, wt, val in _fields(blob):
                    if num == 1 and wt == 2:
                        for n2, w2, v2 in _fields(val):
                            if n2 == 1 and w2 == 1:
                                bpm = v2
                    elif num == 2 and wt == 2:
                        first = 0
                        for n2, w2, v2 in _fields(val):
                            if n2 == 1 and w2 == 0:
                                first = _int32(v2)
            except (IndexError, ValueError, struct.error):
                bpm = first = None
            if (bpm is None or first is None) and len(blob) == 16:
                bpm, first = struct.unpack("<dd", blob)  # 舊版 BeatGrid-1.0
            if bpm and bpm > 0 and first is not None:
                return float(bpm), float(first) / samplerate
        elif version.startswith("BeatMap"):
            frames = []
            for num, wt, val in _fields(blob):
                if num == 1 and wt == 2:
                    pos = 0
                    for n2, w2, v2 in _fields(val):
                        if n2 == 1 and w2 == 0:
                            pos = _int32(v2)
                    frames.append(pos)
            if len(frames) >= 2:
                t = np.array(frames, float) / samplerate
                period = float(np.median(np.diff(t)))
                return 60.0 / period, float(t[0])
    except (IndexError, ValueError, struct.error):
        return None
    return None


# ------------------------------------------------------------ 特徵

def _beat_grid(bpm: float, first_beat: float, duration: float) -> tuple[float, np.ndarray]:
    period = 60.0 / bpm
    t0 = first_beat - math.floor(first_beat / period) * period  # 第一個 >= 0 的拍
    n = int((duration - t0) / period)
    return period, t0 + period * np.arange(max(n, 0))


def _features(y: np.ndarray, sr: int):
    import librosa

    S = np.abs(librosa.stft(y, n_fft=N_FFT, hop_length=HOP)) ** 2
    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    times = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr, hop_length=HOP)
    band = lambda lo, hi: S[(freqs >= lo) & (freqs < hi)].sum(axis=0) + 1e-10  # noqa: E731
    feats = {
        "power": S.sum(axis=0) + 1e-10,
        "low": band(30, 150),        # 大鼓、低音
        "mid": band(150, 2000),
        "high": band(4000, sr / 2),  # hi-hat、crash、噪音
        "onset": librosa.onset.onset_strength(S=librosa.power_to_db(S), sr=sr),
        "chroma": librosa.feature.chroma_stft(S=S, sr=sr),
    }
    return times, feats


def _per_beat(times: np.ndarray, beats: np.ndarray, period: float, x: np.ndarray) -> np.ndarray:
    """把逐音框的特徵平均到每一拍。

    STFT 的音框是置中的、長度 N_FFT：中心在下一拍之前半個視窗內的音框，已經「聽到」
    下一拍的大鼓，平均起來會讓能量跳升提早一拍出現。所以每一拍只取
    [t_k, t_k + T − 半個視窗) 的音框。
    """
    guard = min(N_FFT / 2 / SR, period * 0.4)
    starts = np.searchsorted(times, beats)
    ends = np.maximum(np.searchsorted(times, beats + period - guard), starts + 1)
    if x.ndim == 1:
        c = np.concatenate([[0.0], np.cumsum(x)])
        return (c[ends] - c[starts]) / np.maximum(ends - starts, 1)
    c = np.concatenate([np.zeros((x.shape[0], 1)), np.cumsum(x, axis=1)], axis=1)
    return (c[:, ends] - c[:, starts]) / np.maximum(ends - starts, 1)


def _zscore(x: np.ndarray) -> np.ndarray:
    return (x - x.mean(axis=0)) / (x.std(axis=0) + 1e-9)


# ------------------------------------------------------------ 分析

def analyze_audio(y: np.ndarray, sr: int, bpm: float, first_beat: float) -> dict:
    duration = len(y) / sr
    period, beats = _beat_grid(bpm, first_beat, duration)
    if len(beats) < 64:
        raise ValueError("歌太短，無法分析段落")
    times, f = _features(y, sr)
    pb = {k: _per_beat(times, beats, period, v) for k, v in f.items()}
    for k in ("power", "low", "mid", "high"):
        pb[k] = np.maximum(pb[k], 1e-10)  # 靜音的拍：避免 log(0)
    db = {k: 10 * np.log10(pb[k]) for k in ("power", "low", "mid", "high")}
    loud = db["power"] > db["power"].max() - 40  # 不是靜音的拍

    # --- 重拍：和弦變化（chroma 的餘弦距離）+ 各頻段的突然增加
    chroma = pb["chroma"] / (np.linalg.norm(pb["chroma"], axis=0, keepdims=True) + 1e-9)
    nov = np.zeros(len(beats))
    nov[1:] = 1 - np.sum(chroma[:, 1:] * chroma[:, :-1], axis=0)
    for k in ("low", "mid", "high"):
        jump = np.zeros(len(beats))
        jump[1:] = np.maximum(0, db[k][1:] - db[k][:-1]) / 10
        nov += 0.5 * jump
    nov[~loud] = 0
    phase_scores = np.array([nov[p::4][loud[p::4]].mean() if loud[p::4].any() else 0 for p in range(4)])
    phase = int(phase_scores.argmax())
    srt = np.sort(phase_scores)
    downbeat_conf = float((srt[-1] - srt[-2]) / (srt[-1] + 1e-9))

    # --- 小節
    bar_beats = np.arange(phase, len(beats) - 3, 4)
    n_bars = len(bar_beats)
    bar_feat = np.stack([
        np.array([db[k][b:b + 4].mean() for b in bar_beats]) for k in ("power", "low", "mid", "high")
    ] + [np.array([pb["onset"][b:b + 4].mean() for b in bar_beats])], axis=1)
    bar_loud = np.array([loud[b:b + 4].all() for b in bar_beats])

    # --- 8 小節段落：前後 4 小節的特徵差異
    z = _zscore(bar_feat)
    bar_nov = np.zeros(n_bars)
    for i in range(4, n_bars - 3):
        bar_nov[i] = np.linalg.norm(z[i:i + 4].mean(axis=0) - z[i - 4:i].mean(axis=0))
    offset_scores = np.array([bar_nov[o::PHRASE_BARS].mean() for o in range(PHRASE_BARS)])
    offset = int(offset_scores.argmax())
    srt = np.sort(offset_scores)
    phrase_conf = float((srt[-1] - srt[-2]) / (srt[-1] + 1e-9))

    # --- 段落列表（開頭不足 8 小節的部分也算一段）
    starts = ([0] if offset > 0 else []) + list(range(offset, n_bars, PHRASE_BARS))
    phrases = []
    for si, s in enumerate(starts):
        e = starts[si + 1] if si + 1 < len(starts) else n_bars
        if e - s < 2:
            continue
        sl = slice(s, e)
        phrases.append({
            "startBar": s,
            "bars": e - s,
            "startSec": float(beats[bar_beats[s]]),
            "endSec": float(beats[bar_beats[e - 1]] + 4 * period),
            "powerDb": float(bar_feat[sl, 0].mean()),
            "lowDb": float(bar_feat[sl, 1].mean()),
            "highDb": float(bar_feat[sl, 3].mean()),
            "silent": bool(not bar_loud[sl].any()),
        })
    _label(phrases)

    return {
        "version": ANALYSIS_VERSION,
        "bpm": float(bpm),
        "period": period,
        "firstBeat": float(beats[0]),     # 第一個 >= 0 的拍（和 Mixxx 的拍子同一組）
        "downbeatPhase": phase,           # 第幾拍是小節的第 1 拍（0–3）
        "firstDownbeat": float(beats[phase]),
        "phraseBars": PHRASE_BARS,
        "phraseOffsetBars": offset,       # 第幾小節開始是第一個完整段落
        "confidence": {"downbeat": round(downbeat_conf, 3), "phrase": round(phrase_conf, 3)},
        "duration": float(duration),
        "phrases": phrases,
    }


def _label(phrases: list[dict]) -> None:
    """依能量與有沒有大鼓，替每個段落標上類型。"""
    if not phrases:
        return
    p = np.array([ph["powerDb"] for ph in phrases])
    low = np.array([ph["lowDb"] for ph in phrases])
    audible = np.array([not ph["silent"] for ph in phrases])
    ref = p[audible] if audible.any() else p
    lo, hi = np.percentile(ref, 10), np.percentile(ref, 95)
    low_ref = np.percentile(low[audible] if audible.any() else low, 90)
    for ph, pw, lw in zip(phrases, p, low):
        ph["energy"] = round(float(np.clip((pw - lo) / ((hi - lo) or 1.0), 0, 1)), 3)
        ph["kick"] = bool(lw > low_ref - 9.0)  # 低頻比最強的段落弱不到 9 dB：有鼓或低音

    # 高潮：接近整首最大聲（≥ 0.85），而且低頻完整（離最強的段落不到 4 dB：鼓和低音都在）
    drops = [i for i, (ph, lw) in enumerate(zip(phrases, low))
             if ph["kick"] and ph["energy"] >= 0.85 and lw > low_ref - 4.0 and not ph["silent"]]
    first_drop = drops[0] if drops else len(phrases)
    last_drop = drops[-1] if drops else -1
    for i, ph in enumerate(phrases):
        if ph["silent"]:
            ph["label"] = "silence"
        elif not ph["kick"]:
            nxt = phrases[i + 1] if i + 1 < len(phrases) else None
            rising = nxt is not None and (i + 1) in drops
            ph["label"] = "build" if rising else "breakdown"
        elif i in drops:
            ph["label"] = "drop"
        elif i < first_drop:
            ph["label"] = "intro"
        elif i > last_drop:
            ph["label"] = "outro"
        else:
            ph["label"] = "groove"
        ph["labelZh"] = LABELS_ZH[ph["label"]]
        for k in ("powerDb", "lowDb", "highDb"):
            ph[k] = round(ph[k], 2)
        ph["startSec"] = round(ph["startSec"], 4)
        ph["endSec"] = round(ph["endSec"], 4)


def analyze_file(path: str, bpm: float | None = None, first_beat: float | None = None) -> dict:
    import librosa

    y, sr = librosa.load(path, sr=SR, mono=True)
    source = "mixxx"
    if bpm is None or first_beat is None:
        source = "librosa"
        tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr, hop_length=HOP, units="frames")
        bt = librosa.frames_to_time(beat_frames, sr=sr, hop_length=HOP)
        if len(bt) < 8:
            raise ValueError("抓不到拍子")
        k = np.arange(len(bt))
        period, t0 = np.polyfit(k, bt, 1)  # 用直線擬合成固定速度的 grid
        bpm, first_beat = 60.0 / period, t0
    out = analyze_audio(y, sr, bpm, first_beat)
    out["beatSource"] = source
    return out


# ------------------------------------------------------------ 即時位置

def position_info(s: dict, pos: float) -> dict:
    """播放位置（秒）→ 第幾小節、第幾拍、下一個段落邊界還有多久。"""
    T = s["period"]
    k = math.floor((pos - s["firstDownbeat"]) / T + 1e-6)  # 從第一個重拍算起的拍數
    bar = k // 4
    beat_in_bar = k % 4
    nxt = None
    for i, ph in enumerate(s["phrases"]):
        if ph["startSec"] > pos + 1e-3:
            nxt = i
            break
    cur = (nxt - 1) if nxt is not None else len(s["phrases"]) - 1
    info = {"bar": int(bar) + 1, "beat": int(beat_in_bar) + 1, "phrase": cur}
    if nxt is not None:
        dt = s["phrases"][nxt]["startSec"] - pos
        info.update({
            "nextPhrase": nxt,
            "nextSec": s["phrases"][nxt]["startSec"],
            "beatsToNext": round(dt / T, 2),
            "barsToNext": int(round(dt / T)) // 4,
            "beatsRemainder": int(round(dt / T)) % 4,
        })
    return info


# ------------------------------------------------------------ 快取

def load_cache() -> dict:
    if CACHE_FILE.is_file():
        try:
            return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_cache(cache: dict) -> None:
    tmp = CACHE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, CACHE_FILE)


def cache_key(track) -> str:
    try:
        mtime = int(os.path.getmtime(track.location))
    except OSError:
        mtime = 0
    bpm = track.extra.get("grid_bpm")
    first = track.extra.get("grid_first")
    grid = f"{bpm:.4f}@{first:.4f}" if bpm and first is not None else "nogrid"
    return f"v{ANALYSIS_VERSION}|{track.location}|{mtime}|{grid}"


def analyze_track(track) -> dict:
    return analyze_file(track.location, track.extra.get("grid_bpm"), track.extra.get("grid_first"))


def main() -> None:
    ap = argparse.ArgumentParser(description="分析曲目的段落結構（給接歌助手用）")
    ap.add_argument("--db", help="mixxxdb.sqlite 的路徑（省略則自動尋找）")
    ap.add_argument("--file", help="只分析一個音檔")
    ap.add_argument("--bpm", type=float)
    ap.add_argument("--first-beat", type=float, default=None)
    args = ap.parse_args()

    if args.file:
        res = analyze_file(args.file, args.bpm, args.first_beat if args.bpm else None)
        for ph in res["phrases"]:
            print(f"小節 {ph['startBar'] + 1:4d}  {ph['startSec']:7.2f}s  {ph['labelZh']:4s}  能量 {ph['energy']:.2f}  {'有鼓' if ph['kick'] else '無鼓'}")
        print(json.dumps(res["confidence"]))
        return

    from .library import find_mixxx_db, load_mixxx

    db = Path(args.db) if args.db else find_mixxx_db()
    if not db:
        raise SystemExit("找不到 Mixxx 資料庫，請用 --db 指定路徑")
    tracks = [t for t in load_mixxx(db) if t.analyzable and t.location and os.path.isfile(t.location)]
    cache = load_cache()
    todo = [t for t in tracks if cache_key(t) not in cache]
    print(f"{len(tracks)} 首可分析，其中 {len(todo)} 首還沒算過")
    for i, t in enumerate(todo, 1):
        try:
            cache[cache_key(t)] = analyze_track(t)
            ph = cache[cache_key(t)]["phrases"]
            print(f"  [{i}/{len(todo)}] ✓ {t.title}：{len(ph)} 段")
        except Exception as e:  # noqa: BLE001
            print(f"  [{i}/{len(todo)}] ✗ {t.title}：{e}")
        if i % 10 == 0:
            save_cache(cache)
    save_cache(cache)
    print(f"完成，結果存在 {CACHE_FILE}")


if __name__ == "__main__":
    main()
