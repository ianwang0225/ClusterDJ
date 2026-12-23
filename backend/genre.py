"""幫沒有曲風標籤的歌補上曲風。

兩個來源，依序嘗試：
1. MusicBrainz（網路）：用「歌手 + 專輯」查專輯的曲風，查不到再查歌手的曲風。
   曲風是人工標的，比較可靠；但同人、獨立發行的作品常常沒有資料。
   MusicBrainz 規定每秒最多 1 個請求，結果會快取，同一張專輯只查一次。
2. 聲音模型（離線）：MTG 的 Discogs-EffNet（ONNX），聽音訊從 Discogs 的 400 種風格裡挑。
   前處理和 Essentia 的 TensorflowPredictEffnetDiscogs 完全一樣（16 kHz、512/256 的
   frame、96 個 mel band、log10(1 + 10000x)、128 frame 一個 patch、每 62 frame 一個）。
   模型授權：CC BY-NC-SA 4.0（非商業用途）。

    python -m backend.genre --download        # 下載模型到 models/
    python -m backend.genre --file 歌.flac    # 試試看一首歌
"""
from __future__ import annotations

import argparse
import json
import math
import os
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
CACHE_FILE = ROOT / "genre_cache.json"   # 啟動時可由 --data-dir 改到 Mixxx 的設定資料夾

MODEL_BASE = "https://essentia.upf.edu/models/feature-extractors/discogs-effnet/"
MODEL_FILE = "discogs-effnet-bsdynamic-1.onnx"
LABELS_FILE = "discogs-effnet-bs64-1.json"     # 400 種風格的名稱（和 ONNX 版相同）
MIN_ACTIVATION = 0.1                           # 最像的風格分數太低就不填

MB_API = "https://musicbrainz.org/ws/2/"
MB_AGENT = "ClusterDJ/1.0 ( https://github.com/ianwang0225/ClusterDJ )"
MB_INTERVAL = 1.1                              # 秒；MusicBrainz 的規定是每秒 1 次
UPPER_WORDS = {"edm", "idm", "uk", "dnb", "r&b", "j-pop", "k-pop", "dj", "ebm", "lo-fi"}

SR = 16000
FRAME, HOP = 512, 256
N_MELS = 96
PATCH, PATCH_HOP = 128, 62
ANALYZE_SECONDS = 180                          # 只分析中間 3 分鐘，夠判斷風格


def model_dir() -> Path:
    env = os.environ.get("KMEANSDJ_MODELS")
    return Path(env) if env else ROOT / "models"


def model_available() -> bool:
    d = model_dir()
    return (d / MODEL_FILE).exists() and (d / LABELS_FILE).exists()


def download_model(dest: Path | None = None, progress=print) -> Path:
    """從 Essentia 官網下載模型和風格名稱（約 18 MB）。"""
    dest = dest or model_dir()
    dest.mkdir(parents=True, exist_ok=True)
    for name in (LABELS_FILE, MODEL_FILE):
        target = dest / name
        if target.exists() and target.stat().st_size > 0:
            continue
        progress(f"下載 {name} …")
        tmp = target.with_suffix(target.suffix + ".part")
        req = urllib.request.Request(MODEL_BASE + name, headers={"User-Agent": MB_AGENT})
        with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
            while chunk := r.read(1 << 16):
                f.write(chunk)
        tmp.replace(target)
    return dest


def nice_genre(name: str) -> str:
    """"future bass" → "Future Bass"，"Electronic---Future Jazz" → "Future Jazz"。"""
    name = name.split("---")[-1].strip()
    if name != name.lower():
        return name          # Discogs 的名稱本來就大小寫正確
    words = []
    for w in name.split():
        if w in UPPER_WORDS:
            words.append(w.upper())
        elif w in {"n", "and", "&", "of"}:
            words.append(w)
        else:
            words.append(w[:1].upper() + w[1:])
    return " ".join(words)


# ---------------------------------------------------------------- 快取

_cache_lock = threading.Lock()


def load_cache() -> dict:
    try:
        return json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_cache(cache: dict) -> None:
    with _cache_lock:
        tmp = CACHE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        tmp.replace(CACHE_FILE)


# ---------------------------------------------------------------- MusicBrainz

class MusicBrainz:
    """查詢專輯或歌手的曲風。網路不通時 `available` 變 False，之後的歌直接跳過。"""

    def __init__(self, cache: dict, fetch=None):
        self.cache = cache
        self.available = True
        self._last = 0.0
        self._fetch = fetch or self._http_get

    def _http_get(self, path: str, params: dict) -> dict:
        wait = MB_INTERVAL - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        url = MB_API + path + "?" + urllib.parse.urlencode({**params, "fmt": "json"})
        req = urllib.request.Request(url, headers={"User-Agent": MB_AGENT, "Accept": "application/json"})
        for attempt in range(3):
            self._last = time.monotonic()
            try:
                with urllib.request.urlopen(req, timeout=15) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 503 and attempt < 2:   # 太快了，等一下再試
                    time.sleep(2.0)
                    continue
                if e.code == 404:
                    return {}
                raise
        return {}

    def _get(self, path: str, params: dict) -> dict | None:
        if not self.available:
            return None
        try:
            return self._fetch(path, params)
        except Exception as e:  # noqa: BLE001 - 網路問題就整批改用模型
            print(f"[genre] MusicBrainz 連不上，改用聲音模型：{e}")
            self.available = False
            return None

    @staticmethod
    def _quote(text: str) -> str:
        return '"' + text.replace("\\", " ").replace('"', " ") + '"'

    @staticmethod
    def _top_genre(entity: dict) -> str | None:
        genres = sorted(entity.get("genres") or [], key=lambda g: -int(g.get("count") or 0))
        return nice_genre(genres[0]["name"]) if genres else None

    def _cached(self, key: str, compute):
        if key in self.cache:
            return self.cache[key]
        value = compute()
        if self.available:            # 網路斷掉時不要把「查不到」記下來
            self.cache[key] = value
        return value

    def album_genre(self, artist: str, album: str) -> str | None:
        def compute():
            q = f"releasegroup:{self._quote(album)} AND artist:{self._quote(artist)}"
            res = self._get("release-group/", {"query": q, "limit": 3})
            groups = [g for g in (res or {}).get("release-groups", []) if int(g.get("score") or 0) >= 90]
            if not groups:
                return None
            info = self._get(f"release-group/{groups[0]['id']}", {"inc": "genres"})
            return self._top_genre(info or {})
        return self._cached(f"mb:album:{artist.lower()}|{album.lower()}", compute)

    def artist_genre(self, artist: str) -> str | None:
        def compute():
            res = self._get("artist/", {"query": f"artist:{self._quote(artist)}", "limit": 3})
            artists = [a for a in (res or {}).get("artists", []) if int(a.get("score") or 0) >= 90]
            if not artists:
                return None
            info = self._get(f"artist/{artists[0]['id']}", {"inc": "genres"})
            return self._top_genre(info or {})
        return self._cached(f"mb:artist:{artist.lower()}", compute)

    def genre_for(self, track) -> str | None:
        artist = (track.artist or "").strip().rstrip(",")
        if not artist:
            return None
        album = (getattr(track, "album", "") or "").strip()
        genre = self.album_genre(artist, album) if album else None
        return genre or self.artist_genre(artist)


# ---------------------------------------------------------------- 聲音模型

_mel_basis = None


def melspectrogram(y16: np.ndarray) -> np.ndarray:
    """和 Essentia 的 FrameCutter(512, 256) + TensorflowInputMusiCNN 一樣的 mel 頻譜。"""
    global _mel_basis
    if _mel_basis is None:
        import librosa
        _mel_basis = librosa.filters.mel(sr=SR, n_fft=FRAME, n_mels=N_MELS, fmin=0.0,
                                         fmax=SR / 2, htk=False, norm="slaney").astype(np.float32)
    y16 = np.asarray(y16, dtype=np.float32)
    n = math.ceil((len(y16) + FRAME // 2) / HOP)          # 第一個 frame 以 0 為中心
    padded = np.concatenate([np.zeros(FRAME // 2, np.float32), y16, np.zeros(FRAME, np.float32)])
    window = np.hanning(FRAME).astype(np.float32)
    out = np.empty((n, N_MELS), np.float32)
    for start in range(0, n, 2048):                        # 分批，避免長歌一次吃太多記憶體
        idx = np.arange(FRAME)[None, :] + HOP * np.arange(start, min(n, start + 2048))[:, None]
        power = np.abs(np.fft.rfft(padded[idx] * window, axis=1)) ** 2
        out[start:start + len(idx)] = np.log10(10000.0 * (power @ _mel_basis.T) + 1.0)
    return out


def patches(mel: np.ndarray) -> np.ndarray:
    """切成 128 frame 的 patch，每 62 frame 一個，最後不足的丟掉（和 Essentia 一樣）。"""
    starts = range(0, len(mel) - PATCH + 1, PATCH_HOP)
    return np.stack([mel[s:s + PATCH] for s in starts]) if len(mel) >= PATCH else np.zeros((0, PATCH, N_MELS), np.float32)


class StyleModel:
    def __init__(self, directory: Path | None = None):
        import onnxruntime as ort
        d = directory or model_dir()
        self.session = ort.InferenceSession(str(d / MODEL_FILE), providers=["CPUExecutionProvider"])
        meta = json.loads((d / LABELS_FILE).read_text(encoding="utf-8"))
        self.labels: list[str] = meta["classes"]
        inp = self.session.get_inputs()[0]
        self.input_name = inp.name
        self.input_rank = len(inp.shape)
        # 輸出有 400 種風格的分數和 embedding；用維度找出風格分數那個
        self.output_name = None
        for out in self.session.get_outputs():
            if out.shape and out.shape[-1] == len(self.labels):
                self.output_name = out.name
        if self.output_name is None:
            raise RuntimeError("模型的輸出裡找不到 400 種風格的分數")

    def predict(self, path: str) -> tuple[str, float] | None:
        import librosa
        duration = librosa.get_duration(path=path)
        offset = max(0.0, (duration - ANALYZE_SECONDS) / 2)
        y, _ = librosa.load(path, sr=SR, mono=True, offset=offset, duration=ANALYZE_SECONDS)
        x = patches(melspectrogram(y))
        if len(x) == 0:
            return None
        if self.input_rank == 4:
            x = x[:, None, :, :]
        scores = []
        for i in range(0, len(x), 64):
            scores.append(self.session.run([self.output_name], {self.input_name: x[i:i + 64]})[0])
        act = np.concatenate(scores).reshape(len(x), -1).mean(axis=0)
        best = int(np.argmax(act))
        return self.labels[best], float(act[best])


# ---------------------------------------------------------------- 整批

class GenreJob:
    """只處理沒有曲風的歌。結果透過 on_result(track, genre, source) 回報。"""

    def __init__(self):
        self.running = False
        self.total = self.done = self.failed = 0
        self.current: str | None = None
        self.last_result: str | None = None
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self, tracks, progress, on_result, use_network: bool = True, fetch=None, model=None,
            use_model: bool = True) -> dict:
        self._stop.clear()
        todo = [t for t in tracks if not (t.genre or "").strip()]
        self.total, self.done, self.failed = len(todo), 0, 0
        cache = load_cache()
        mb = MusicBrainz(cache, fetch=fetch)
        mb.available = use_network
        loaded_model = model
        model_error = None if use_model else "disabled"
        counts = {"musicbrainz": 0, "model": 0, "none": 0}
        for i, t in enumerate(todo):
            if self._stop.is_set():
                break
            self.current = t.title
            progress()
            genre, source = mb.genre_for(t) if mb.available else None, "musicbrainz"
            if not genre and t.location and os.path.isfile(t.location):
                key = f"model:{t.location}|{int(os.path.getmtime(t.location))}"
                hit = cache.get(key)
                if hit is None and model_error is None:
                    try:
                        if loaded_model is None:
                            loaded_model = StyleModel()
                        pred = loaded_model.predict(t.location)
                        hit = list(pred) if pred else ["", 0.0]
                        cache[key] = hit
                    except Exception as e:  # noqa: BLE001
                        if loaded_model is None:
                            model_error = str(e)   # 模型載入失敗：之後的歌不用再試
                        print(f"[genre] {t.title}: {e}")
                        hit = None
                if hit and hit[0] and hit[1] >= MIN_ACTIVATION:
                    genre, source = nice_genre(hit[0]), "model"
            if genre:
                counts[source] += 1
                on_result(t, genre, source)
            else:
                counts["none"] += 1
            self.done = i + 1
            if (i + 1) % 10 == 0:
                save_cache(cache)
        save_cache(cache)
        self.current = None
        counts["model_error"] = model_error if model_error != "disabled" else None
        return counts


def main() -> None:
    ap = argparse.ArgumentParser(description="自動判斷曲風（MusicBrainz + Discogs-EffNet）")
    ap.add_argument("--download", action="store_true", help="下載聲音模型")
    ap.add_argument("--file", help="用聲音模型判斷一個音檔")
    args = ap.parse_args()
    if args.download:
        print(f"模型放在 {download_model()}")
    if args.file:
        m = StyleModel()
        print(m.predict(args.file))


if __name__ == "__main__":
    main()
