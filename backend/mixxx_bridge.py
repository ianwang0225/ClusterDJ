"""和改過的 Mixxx 溝通的 UDP 橋（對應 mixxx-patch/ 裡的 KmeansDjBridge）。

Mixxx → 後端（預設 127.0.0.1:9100）：hello / status / now_playing / loaded / ack / error
後端 → Mixxx（預設 127.0.0.1:9101）：ping / load / set_recommendations / prepare / arm / cancel_arm
Mixxx 播放中每秒送 10 次 positions（各 deck 的播放位置），接歌助手用它倒數。

每個 UDP 封包就是一個 JSON 物件。只在本機 (127.0.0.1) 通訊。
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Awaitable, Callable

CONNECTION_TIMEOUT_S = 12.0  # Mixxx 每 5 秒送一次 status，超過這個時間沒收到就當作斷線


def track_number(track_id: str) -> int | None:
    """'mixxx:123' → 123；示範模式的 'demo:5' → 5（給模擬器用）。"""
    try:
        return int(str(track_id).split(":", 1)[1])
    except (IndexError, ValueError):
        return None


class MixxxBridge(asyncio.DatagramProtocol):
    def __init__(self, on_event: Callable[[dict], Awaitable[None]],
                 listen_port: int = 9100, mixxx_port: int = 9101, id_prefix: str = "mixxx"):
        self.on_event = on_event
        self.listen_port = listen_port
        self.mixxx_port = mixxx_port
        self.id_prefix = id_prefix
        self.transport: asyncio.DatagramTransport | None = None
        self.last_seen = 0.0
        self.decks: list[dict] = []
        self.current_deck: str | None = None
        self.error: str | None = None
        self._request = 0
        self.last_recs: list[int] | None = None  # 上次送給 Mixxx 播放清單的曲目
        self.positions: dict = {}                # 最新的 positions 封包
        self.armed: dict | None = None           # 目前排程中的自動起播
        self._waiters: list[tuple] = []          # (條件, Future)：等特定回應用

    # ------------------------------------------------------------ 生命週期

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        try:
            await loop.create_datagram_endpoint(lambda: self, local_addr=("127.0.0.1", self.listen_port))
        except OSError as e:
            self.error = f"無法監聽 127.0.0.1:{self.listen_port}：{e}"
            print(f"[bridge] {self.error}")
            return
        print(f"[bridge] 監聽 127.0.0.1:{self.listen_port}，指令送往 127.0.0.1:{self.mixxx_port}")
        self.send({"cmd": "ping"})  # Mixxx 已經開著的話，馬上回 status

    def close(self) -> None:
        if self.transport:
            self.transport.close()

    def connection_made(self, transport) -> None:  # asyncio 回呼
        self.transport = transport

    # ------------------------------------------------------------ 收

    def datagram_received(self, data: bytes, addr) -> None:  # asyncio 回呼
        if addr[0] not in ("127.0.0.1", "::1"):
            return
        try:
            msg = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return
        if not isinstance(msg, dict):
            return
        self.last_seen = time.time()
        kind = msg.get("type")
        if kind == "positions":
            self.positions = msg
            self.current_deck = msg.get("currentDeck") or self.current_deck
            self.armed = msg.get("armed")
        elif kind in ("armed",):
            self.armed = {"deck": msg.get("deck"), "leader": msg.get("leader"), "atSec": msg.get("atSec")}
        elif kind in ("launched", "cancelled"):
            self.armed = None
        for cond, fut in list(self._waiters):
            if not fut.done() and cond(msg):
                fut.set_result(msg)
                self._waiters.remove((cond, fut))
        if kind == "hello":
            self.last_recs = None
            self.armed = None  # Mixxx 剛（重新）啟動，下次要重送推薦清單
        if kind in ("hello", "status"):
            self.decks = [self._deck(d) for d in msg.get("decks") or []]
            self.current_deck = msg.get("currentDeck")
        elif kind == "now_playing":
            self.current_deck = msg.get("deck")
        elif kind == "loaded":
            deck = msg.get("deck")
            for d in self.decks:
                if d["deck"] == deck:
                    d.update(self._deck({"deck": deck, "playing": d["playing"], "track": msg.get("track")}))
        elif kind == "bye":
            self.last_seen = 0.0
        asyncio.ensure_future(self.on_event(msg))

    def _deck(self, d: dict) -> dict:
        t = d.get("track") or None
        tid = t.get("id") if isinstance(t, dict) else None
        return {
            "deck": d.get("deck"),
            "playing": bool(d.get("playing")),
            "trackId": f"{self.id_prefix}:{tid}" if tid is not None else None,
            "title": (t or {}).get("title") if t else None,
        }

    # ------------------------------------------------------------ 送

    def send(self, payload: dict) -> bool:
        if not self.transport:
            return False
        self.transport.sendto(json.dumps(payload).encode("utf-8"), ("127.0.0.1", self.mixxx_port))
        return True

    def expect(self, cond) -> asyncio.Future:
        """回傳一個 Future，收到符合 cond(msg) 的封包時完成。"""
        fut = asyncio.get_running_loop().create_future()
        self._waiters.append((cond, fut))
        return fut

    async def request(self, payload: dict, ok_types: tuple[str, ...], timeout: float = 5.0) -> dict:
        """送出指令並等它的回應（ack／prepared／armed 或 error）。"""
        self._request += 1
        rid = self._request
        fut = self.expect(lambda m: m.get("requestId") == rid and m.get("type") in ok_types + ("error",))
        self.send({**payload, "requestId": rid})
        try:
            msg = await asyncio.wait_for(fut, timeout)
        finally:
            self._waiters = [(c, f) for c, f in self._waiters if f is not fut]
        if msg.get("type") == "error":
            raise RuntimeError(msg.get("message") or "error")
        return msg

    def deck_of(self, track_id: str) -> dict | None:
        for d in self.decks:
            if d.get("trackId") == track_id:
                return d
        return None

    def position_of(self, deck: str) -> dict | None:
        for d in (self.positions or {}).get("decks") or []:
            if d.get("deck") == deck:
                return d
        return None

    def load(self, track_id: str, deck: str = "auto", play: bool = False) -> int:
        n = track_number(track_id)
        if n is None:
            raise ValueError(f"無法從 {track_id} 取得 Mixxx 的曲目編號")
        self._request += 1
        self.send({"cmd": "load", "trackId": n, "deck": deck, "play": play, "requestId": self._request})
        return self._request

    def set_recommendations(self, track_ids: list[str], force: bool = False) -> bool:
        """把推薦寫進 Mixxx 的「k-means 推薦」播放清單。內容沒變就不送。"""
        nums = [n for n in (track_number(t) for t in track_ids) if n is not None]
        if not force and nums == self.last_recs:
            return False
        if not self.send({"cmd": "set_recommendations", "trackIds": nums}):
            return False
        self.last_recs = nums
        return True

    # ------------------------------------------------------------ 狀態

    @property
    def connected(self) -> bool:
        return self.last_seen > 0 and time.time() - self.last_seen < CONNECTION_TIMEOUT_S

    def snapshot(self) -> dict:
        return {
            "enabled": True,
            "listening": self.transport is not None,
            "error": self.error,
            "connected": self.connected,
            "decks": self.decks if self.connected else [],
            "currentDeck": self.current_deck if self.connected else None,
            "playlistCount": len(self.last_recs) if (self.connected and self.last_recs is not None) else None,
            "armed": self.armed if self.connected else None,
        }
