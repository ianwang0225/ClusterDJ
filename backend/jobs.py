"""從 Mixxx 介面（或網頁 API）啟動的整個曲庫分析：能量、段落。

能量：在背景執行緒逐首算 RMS／頻譜質心／onset 密度，每 10 首存一次快取；
      全部算完後重新換算百分位數、用熱啟動重新分群。
段落：把還沒分析的歌排進 StructureStore 的佇列（優先順序比表演中需要的歌低）。
兩個都可以中途停止，已經算好的會保留。
"""
from __future__ import annotations

import asyncio
import os
import threading

from . import energy as en
from . import genre as gn


def has_librosa() -> bool:
    try:
        import librosa  # noqa: F401
        return True
    except ImportError:
        return False


class EnergyJob:
    def __init__(self):
        self.running = False
        self.total = 0
        self.done = 0
        self.failed = 0
        self.current: str | None = None
        self.last_result: str | None = None
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self, tracks, progress) -> int:
        """在執行緒裡跑：只算快取裡沒有的歌。回傳新算的數量。"""
        self._stop.clear()
        cache = en.load_cache()
        todo = []
        for t in tracks:
            if t.location and os.path.isfile(t.location) and en._cache_key(t.location) not in cache:
                todo.append(t)
        self.total, self.done, self.failed = len(todo), 0, 0
        new = 0
        for i, t in enumerate(todo):
            if self._stop.is_set():
                break
            self.current = t.title
            progress()
            try:
                cache[en._cache_key(t.location)] = en.raw_features(t.location)
                new += 1
            except Exception as e:  # noqa: BLE001 - 單首失敗不影響其他
                self.failed += 1
                print(f"[energy] {t.title}: {e}")
            self.done = i + 1
            if new and new % 10 == 0:
                en.save_cache(cache)
        if new:
            en.save_cache(cache)
        self.current = None
        return new


class Jobs:
    def __init__(self, engine, store, demo: bool):
        self.engine = engine
        self.store = store
        self.demo = demo
        self.energy = EnergyJob()
        self.genre = gn.GenreJob()
        self.genre_use_network = True   # 偏好設定：用 MusicBrainz
        self.genre_use_model = True     # 偏好設定：用聲音模型
        self.librosa = has_librosa()

    # ------------------------------------------------------------ 狀態

    def payload(self) -> dict:
        tracks = self.engine.tracks
        files = [t for t in tracks if t.location and os.path.isfile(t.location)]
        e_ready = sum(1 for t in files if t.energy is not None)
        s_ready, s_total = self.store.coverage(tracks)
        b = self.store.batch
        return {
            "cmd": "ui_jobs",
            "librosa": self.librosa,
            "demo": self.demo,
            "energy": {"running": self.energy.running, "ready": e_ready, "total": len(files),
                       "done": self.energy.done, "todo": self.energy.total,
                       "failed": self.energy.failed, "current": self.energy.current,
                       "result": self.energy.last_result},
            "genre": {"running": self.genre.running,
                      "ready": sum(1 for t in tracks if (t.genre or "").strip()), "total": len(tracks),
                      "done": self.genre.done, "todo": self.genre.total, "failed": self.genre.failed,
                      "current": self.genre.current, "result": self.genre.last_result,
                      "model": gn.model_available()},
            "structure": {"running": b["running"], "ready": s_ready, "total": s_total,
                          "done": b["done"], "todo": b["total"], "failed": b["failed"],
                          "current": b["current"], "result": b.get("result")},
        }

    def check(self) -> str | None:
        """不能分析的原因（給介面顯示），可以就回傳 None。"""
        if self.demo:
            return "示範模式沒有音檔可以分析"
        if not self.librosa:
            return "要先安裝 librosa：在 kmeans-dj 資料夾執行 .venv\\Scripts\\pip install librosa"
        return None

    # ------------------------------------------------------------ 能量

    async def run_energy(self, *, lock, notify, on_finished, tracks=None) -> None:
        """notify()：進度有變（節流後推給介面）；on_finished(new)：算完後重新分群。"""
        if self.energy.running:
            return
        self.energy.running = True
        self.energy.last_result = None
        loop = asyncio.get_running_loop()
        tracks = list(self.engine.tracks if tracks is None else tracks)

        def progress():
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(notify()))

        try:
            new = await asyncio.to_thread(self.energy.run, tracks, progress)
            # 百分位數是整個曲庫一起算的，所以全部重新套用一次
            async with lock:
                n = await asyncio.to_thread(en.attach_energy, self.engine.tracks)
            stopped = self.energy._stop.is_set()
            if self.energy.total == 0:
                self.energy.last_result = "選取的歌都已經算過能量了"
            else:
                self.energy.last_result = (f"已停止：新算了 {new} 首" if stopped
                                           else f"完成：新算了 {new} 首，共 {n} 首有能量值")
            if self.energy.failed:
                self.energy.last_result += f"，{self.energy.failed} 首失敗"
            if new:
                await on_finished()
        finally:
            self.energy.running = False
            await notify()

    def stop_energy(self) -> None:
        self.energy.stop()

    # ------------------------------------------------------------ 曲風

    async def run_genre(self, *, notify, send_genres, on_finished, tracks=None) -> None:
        """send_genres(items)：把 [{"trackId", "genre"}] 寫進 Mixxx 曲庫（只填空白的）。"""
        if self.genre.running:
            return
        self.genre.running = True
        self.genre.last_result = None
        loop = asyncio.get_running_loop()
        tracks = list(self.engine.tracks if tracks is None else tracks)
        pending: list[dict] = []

        def flush():
            if pending:
                items = list(pending)
                pending.clear()
                loop.call_soon_threadsafe(send_genres, items)

        def on_result(track, genre, source):
            track.genre = genre                     # 後端這邊馬上用新的曲風命名
            num = track.extra.get("mixxx_id")
            if num is not None:
                pending.append({"trackId": int(num), "genre": genre})
            if len(pending) >= 20:
                flush()

        def progress():
            loop.call_soon_threadsafe(lambda: asyncio.ensure_future(notify()))

        try:
            counts = await asyncio.to_thread(self.genre.run, tracks, progress, on_result,
                                             use_network=self.genre_use_network,
                                             use_model=self.genre_use_model)
            flush()
            job = self.genre
            if job.total == 0:
                job.last_result = "選取的歌都已經有曲風了"
            else:
                found = counts["musicbrainz"] + counts["model"]
                stopped = "已停止：" if job._stop.is_set() else "完成："
                job.last_result = (f"{stopped}補了 {found} 首（網路 {counts['musicbrainz']}、"
                                   f"模型 {counts['model']}），{counts['none']} 首判斷不出來")
                if counts.get("model_error"):
                    job.last_result += "；聲音模型無法使用（重新執行安裝器下載模型）"
            await on_finished()
        finally:
            self.genre.running = False
            await notify()

    def stop_genre(self) -> None:
        self.genre.stop()

    # ------------------------------------------------------------ 段落

    def start_structure(self, tracks=None) -> int:
        return self.store.start_batch(self.engine.tracks if tracks is None else tracks)

    def stop_structure(self) -> None:
        self.store.stop_batch()
