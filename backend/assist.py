"""接歌助手：段落結構的快取、背景分析、即時倒數、自動起播的流程。"""
from __future__ import annotations

import asyncio
import os
import time

from . import structure as st
from .mixxx_bridge import MixxxBridge, track_number
from .transitions import demo_structure, transition_options


class StructureStore:
    """每首歌的段落結構。Mixxx 模式從 structure_cache.json 讀，沒有的話在背景分析；
    示範模式用 demo_structure 產生假的結構。"""

    def __init__(self, demo: bool):
        self.demo = demo
        self.cache = {} if demo else st.load_cache()
        self.memo: dict[str, dict] = {}
        self.failed: dict[str, str] = {}
        self.queue: asyncio.PriorityQueue | None = None
        self.pending: set[str] = set()
        self._seq = 0
        self.urgent: set[str] = set()
        # 「分析整個曲庫」：優先順序比表演中需要的歌低，可以中途停止
        self.batch = {"running": False, "total": 0, "done": 0, "failed": 0, "current": None,
                      "result": None}
        self.on_progress = None
        try:
            import librosa  # noqa: F401
            self.librosa = True
        except ImportError:
            self.librosa = False

    def get(self, track) -> dict | None:
        if track is None:
            return None
        if track.id in self.memo:
            return self.memo[track.id]
        if self.demo:
            s = demo_structure(track)
        else:
            s = self.cache.get(st.cache_key(track))
        if s is not None:
            self.memo[track.id] = s
        return s

    def status(self, track) -> str:
        if self.get(track) is not None:
            return "ready"
        if track.id in self.pending:
            return "pending"
        if track.id in self.failed:
            return "failed"
        if not self.librosa:
            return "no-librosa"
        if not track.location or not os.path.isfile(track.location):
            return "no-file"
        return "missing"

    def request(self, track, priority: int = 0) -> None:
        """排進背景分析（需要 librosa 和音檔）。priority 0 = 表演中需要的歌，先做。"""
        if self.demo or self.queue is None or track is None:
            return
        status = self.status(track)
        if status == "pending" and priority == 0 and track.id not in self.urgent:
            # 已經排在整批分析裡，但現在表演要用：插隊
            self.urgent.add(track.id)
            self._seq += 1
            self.queue.put_nowait((0, self._seq, track))
            return
        if status != "missing":
            return
        if priority == 0:
            self.urgent.add(track.id)
        self.pending.add(track.id)
        self._seq += 1
        self.queue.put_nowait((priority, self._seq, track))

    def coverage(self, tracks) -> tuple[int, int]:
        """(已有段落的歌數, 可以分析的歌數)。"""
        ready = total = 0
        for t in tracks:
            if t.location and os.path.isfile(t.location):
                total += 1
                if self.get(t) is not None:
                    ready += 1
        return ready, total

    def start_batch(self, tracks) -> int:
        """把還沒分析的歌全部排進去（優先順序低），回傳排了幾首。"""
        todo = [t for t in tracks if self.status(t) in ("missing", "failed")]
        for t in todo:
            self.failed.pop(t.id, None)
        self.batch = {"running": bool(todo), "total": len(todo), "done": 0, "failed": 0, "current": None,
                      "result": None if todo else "選取的歌都已經分析過段落了"}
        for t in todo:
            self.request(t, priority=1)
        return len(todo)

    def stop_batch(self) -> None:
        if self.batch["running"]:
            self.batch["result"] = f"已停止：分析了 {self.batch['done']} 首"
        self.batch["running"] = False
        self.batch["current"] = None

    async def worker(self, on_done) -> None:
        self.queue = asyncio.PriorityQueue()
        while True:
            priority, _, track = await self.queue.get()
            batch = priority == 1
            if batch and not self.batch["running"]:
                self.pending.discard(track.id)  # 整批分析已經停止
                continue
            if self.get(track) is not None:
                self.pending.discard(track.id)
                if batch:
                    self._batch_step(None, ok=True)
                continue
            if batch:
                self.batch["current"] = track.title
                if self.on_progress:
                    await self.on_progress()
            ok = True
            try:
                res = await asyncio.to_thread(st.analyze_track, track)
                self.cache[st.cache_key(track)] = res
                self.memo[track.id] = res
                await asyncio.to_thread(st.save_cache, self.cache)
            except Exception as e:  # noqa: BLE001
                ok = False
                self.failed[track.id] = str(e)
                print(f"[structure] {track.title}: {e}")
            finally:
                self.pending.discard(track.id)
                self.urgent.discard(track.id)
            if batch:
                self._batch_step(track, ok)
            await on_done()

    def _batch_step(self, track, ok: bool) -> None:
        b = self.batch
        b["done"] += 1
        if not ok:
            b["failed"] += 1
        if b["done"] >= b["total"]:
            b["running"] = False
            b["current"] = None
            b["result"] = f"完成：分析了 {b['done']} 首" + (f"，{b['failed']} 首失敗" if b["failed"] else "")


def compact(s: dict | None) -> dict | None:
    """給前端的精簡版結構。"""
    if s is None:
        return None
    return {
        "bpm": s["bpm"], "period": s["period"], "firstDownbeat": s["firstDownbeat"],
        "duration": s["duration"], "confidence": s.get("confidence"),
        "phrases": [{k: p[k] for k in ("startSec", "endSec", "startBar", "bars", "label", "labelZh", "energy", "kick")}
                    for p in s["phrases"]],
    }


class Assistant:
    def __init__(self, engine, bridge: MixxxBridge | None, store: StructureStore, demo: bool):
        self.engine = engine
        self.bridge = bridge
        self.store = store
        self.demo = demo
        self.target: str | None = None
        self.prefix = "demo" if demo else "mixxx"
        self._last_full = 0.0
        self._last_key = None
        # 偏好設定（Mixxx → Add-ons）
        self.arm_sync = True
        self.min_lead_beats = 4
        self.max_options = 8

    # ------------------------------------------------------------ 目前狀態

    def leader(self) -> dict | None:
        """正在播的 deck（Mixxx 判斷的主播）以及它的位置。"""
        b = self.bridge
        if b is None or not b.connected or not b.current_deck:
            return None
        pos = b.position_of(b.current_deck)
        if not pos or pos.get("trackId") is None:
            return None
        return {**pos, "id": f"{self.prefix}:{pos['trackId']}"}

    def default_target(self) -> str | None:
        rec = self.engine.recommend()
        if rec and rec["sameCluster"]:
            return rec["sameCluster"][0]["id"]
        if rec and rec["bridges"]:
            return rec["bridges"][0]["id"]
        return None

    def target_id(self) -> str | None:
        if self.target and self.target in self.engine.by_id and self.target != self.engine.now_playing:
            return self.target
        return self.default_target()

    def request_analysis(self) -> None:
        """正在播的、選定的、推薦清單上的歌，都先排進背景分析。"""
        ids = [self.engine.now_playing, self.target_id()]
        rec = self.engine.recommend()
        if rec:
            ids += [r["id"] for r in rec["sameCluster"] + rec["bridges"]]
        for tid in ids:
            if tid and tid in self.engine.by_id:
                self.store.request(self.engine.by_id[tid])

    # ------------------------------------------------------------ 推給前端的資料

    def light(self) -> dict:
        """每 0.1 秒：正在播的位置、第幾小節、離下個段落還有多久、排程狀態。"""
        out = {"type": "assist_pos", "leader": None, "armed": None}
        lead = self.leader()
        if lead:
            s = self.store.get(self.engine.by_id.get(lead["id"]))
            info = st.position_info(s, lead["pos"]) if s else None
            if info and s:
                cur = s["phrases"][info["phrase"]] if 0 <= info["phrase"] < len(s["phrases"]) else None
                nxt = s["phrases"][info["nextPhrase"]] if info.get("nextPhrase") is not None else None
                info["phraseLabelZh"] = cur["labelZh"] if cur else None
                info["nextLabelZh"] = nxt["labelZh"] if nxt else None
            out["leader"] = {"deck": lead["deck"], "id": lead["id"], "pos": lead["pos"],
                             "bpm": lead.get("bpm"), "playing": lead.get("playing"), "info": info}
            if self.bridge and self.bridge.armed and s:
                at = self.bridge.armed.get("atSec") or 0
                out["armed"] = {**self.bridge.armed,
                                "beatsToGo": round((at - lead["pos"]) / s["period"], 2)}
        return out

    def full(self) -> dict:
        """每 0.5 秒（或目標改變時）：兩首歌的段落結構與接歌選項。"""
        lead = self.leader()
        lead_id = lead["id"] if lead else self.engine.now_playing
        tid = self.target_id()
        lt = self.engine.by_id.get(lead_id) if lead_id else None
        tt = self.engine.by_id.get(tid) if tid else None
        ls, ts = self.store.get(lt), self.store.get(tt)
        options = []
        if ls and ts and lead:
            rate = (lead.get("bpm") or ls["bpm"]) / ls["bpm"]
            options = transition_options(ls, lead["pos"], ts, rate=rate,
                                         limit=self.max_options, min_lead_beats=self.min_lead_beats)
        tdeck = self.bridge.deck_of(tid) if (self.bridge and tid) else None
        return {
            "type": "assist",
            "connected": bool(self.bridge and self.bridge.connected),
            "librosa": self.store.librosa or self.demo,
            "leader": {"id": lead_id, "title": lt.title if lt else None,
                       "status": self.store.status(lt) if lt else None,
                       "structure": compact(ls)},
            "target": {"id": tid, "title": tt.title if tt else None,
                       "status": self.store.status(tt) if tt else None,
                       "deck": tdeck["deck"] if tdeck else None,
                       "structure": compact(ts)},
            "options": options,
            "armed": self.bridge.armed if self.bridge else None,
        }

    def due_full(self) -> bool:
        key = (self.engine.now_playing, self.target_id(), self.bridge.armed and self.bridge.armed.get("atSec") if self.bridge else None)
        now = time.time()
        if key != self._last_key or now - self._last_full > 0.5:
            self._last_key, self._last_full = key, now
            return True
        return False

    # ------------------------------------------------------------ 自動起播

    async def launch(self, target_id: str, entry_sec: float, boundary_sec: float) -> dict:
        b = self.bridge
        if b is None or not b.connected:
            raise RuntimeError("Mixxx 沒有連線")
        leader = b.current_deck
        if not leader:
            raise RuntimeError("Mixxx 現在沒有在播放")
        num = track_number(target_id)

        # 1. 這首歌已經在某個沒在播的 deck 上就直接用，否則先載入
        d = b.deck_of(target_id)
        if d and d["deck"] != leader and not d.get("playing"):
            deck = d["deck"]
        else:
            loaded = b.expect(lambda m: m.get("type") == "loaded" and (m.get("track") or {}).get("id") == num)
            ack = await b.request({"cmd": "load", "trackId": num, "deck": "auto"}, ("ack",))
            deck = ack.get("deck")
            await asyncio.wait_for(loaded, 10)
            for _ in range(50):  # 等 Mixxx 讀完檔、設好長度
                pos = b.position_of(deck)
                if pos and pos.get("duration", 0) > 0 and pos.get("trackId") == num:
                    break
                await asyncio.sleep(0.1)

        # 2. 對準切入點、開 Sync 與 Quantize
        await b.request({"cmd": "prepare", "deck": deck, "positionSec": float(entry_sec), "sync": bool(self.arm_sync)},
                        ("prepared",))
        # 3. 排程：正在播的 deck 走到段落邊界的那一刻起播
        await b.request({"cmd": "arm", "deck": deck, "leader": leader, "atSec": float(boundary_sec)},
                        ("armed",))
        return {"deck": deck, "leader": leader}

    async def cancel(self) -> None:
        if self.bridge and self.bridge.connected:
            self.bridge.send({"cmd": "cancel_arm"})
