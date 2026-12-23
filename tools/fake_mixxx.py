"""假的 Mixxx：模擬 KmeansDjBridge 的 UDP 協定，不用編譯 Mixxx 也能測試整個流程。

    python -m backend.server --demo --bridge     # 終端機 1
    python tools/fake_mixxx.py --auto-mix 20      # 終端機 2

模擬兩個 deck 和播放位置（每 0.1 秒送一次 positions）。支援：
    load                把歌載入沒在播的 deck
    set_recommendations 記下推薦清單
    prepare / arm       接歌助手：對準切入點，等正在播的歌走到段落邊界時自動起播
    cancel_arm
加上 --auto-mix N：自動起播之後過 N 秒（或沒有排程時，另一個 deck 有新歌就每 N 秒）
把「正在播」換到另一個 deck，後端的推薦和倒數就會跟著換。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import time

DECKS = ("[Channel1]", "[Channel2]")
DURATION = 420.0


class FakeMixxx(asyncio.DatagramProtocol):
    def __init__(self, backend_port: int, start_track: int | None):
        self.backend_port = backend_port
        self.decks = {g: {"track": None, "playing": False, "pos": 0.0, "fresh": False} for g in DECKS}
        self.current: str | None = None
        self.transport = None
        self.ui: dict = {}
        self.recommendations: list[int] = []
        self.armed: dict | None = None
        self.launched_at: float | None = None
        if start_track is not None:
            self.decks["[Channel1]"].update(track=self._track(start_track), playing=True)
            self.current = "[Channel1]"

    @staticmethod
    def _track(n: int) -> dict:
        return {"id": n, "title": f"track {n}", "artist": "", "location": "", "bpm": 0, "keyId": 0, "keyText": ""}

    def log(self, text: str) -> None:
        print(time.strftime("%H:%M:%S"), text, flush=True)

    def send(self, payload: dict) -> None:
        if self.transport:
            self.transport.sendto(json.dumps(payload).encode(), ("127.0.0.1", self.backend_port))

    def reply(self, kind: str, cmd: dict, message: str, **extra) -> None:
        out = {"type": kind, "cmd": cmd.get("cmd"), "message": message, **extra}
        for k in ("requestId", "trackId", "deck"):
            if k in cmd and k not in out:
                out[k] = cmd[k]
        self.send(out)

    def armed_json(self):
        return {k: self.armed[k] for k in ("deck", "leader", "atSec")} if self.armed else None

    def status(self, kind: str = "status") -> dict:
        return {"type": kind, "version": 1, "currentDeck": self.current, "armed": self.armed_json(),
                "decks": [{"deck": g, "playing": d["playing"], "track": d["track"]} for g, d in self.decks.items()]}

    def positions(self) -> dict:
        return {"type": "positions", "currentDeck": self.current, "armed": self.armed_json(),
                "decks": [{"deck": g, "pos": d["pos"], "duration": DURATION, "playing": d["playing"],
                           "bpm": 0, "trackId": d["track"]["id"]}
                          for g, d in self.decks.items() if d["track"]]}

    def connection_made(self, transport) -> None:
        self.transport = transport
        self.send(self.status("hello"))
        if self.current:
            self.send({"type": "now_playing", "deck": self.current, "track": self.decks[self.current]["track"]})
        self.log("假的 Mixxx 啟動，Deck 1 " + (f"正在播 track {self.decks['[Channel1]']['track']['id']}" if self.current else "是空的"))

    def datagram_received(self, data: bytes, addr) -> None:
        try:
            cmd = json.loads(data)
        except json.JSONDecodeError:
            return
        name = cmd.get("cmd")
        if name == "ping":
            self.send(self.status())
        elif name == "set_recommendations":
            self.recommendations = list(cmd.get("trackIds") or [])
            self.log(f"「k-means 推薦」播放清單更新：{self.recommendations}")
            self.reply("ack", cmd, f"updated {len(self.recommendations)} tracks")
        elif name == "load":
            deck = cmd.get("deck", "auto")
            if deck == "auto":
                free = [g for g, d in self.decks.items() if g != self.current and not d["playing"]]
                deck = free[0] if free else None
            if deck is None or deck not in self.decks:
                self.reply("error", cmd, "no free deck")
                return
            if self.decks[deck]["playing"] and not cmd.get("force"):
                self.reply("error", cmd, "deck is playing", deck=deck)
                return
            self.decks[deck].update(track=self._track(int(cmd["trackId"])), fresh=True, pos=0.0)
            self.log(f"載入 track {cmd['trackId']} 到 {deck}")
            self.reply("ack", cmd, "loading", deck=deck)
            self.send({"type": "loaded", "deck": deck, "track": self.decks[deck]["track"]})
        elif name == "prepare":
            d = self.decks.get(cmd.get("deck"))
            if not d or not d["track"]:
                self.reply("error", cmd, "track not loaded")
            elif d["playing"]:
                self.reply("error", cmd, "deck is playing")
            else:
                d["pos"] = float(cmd.get("positionSec", 0.0))
                self.log(f"{cmd['deck']} 對準 {d['pos']:.2f}s，開 Sync")
                self.reply("prepared", cmd, "ready")
        elif name == "arm":
            leader = cmd.get("leader") or self.current
            if leader not in self.decks or not self.decks[leader]["playing"]:
                self.reply("error", cmd, "leader is not playing")
            elif self.decks[leader]["pos"] >= cmd["atSec"]:
                self.reply("error", cmd, "boundary already passed")
            else:
                if self.armed:
                    self.cancel("replaced by a new arm command")
                self.armed = {"deck": cmd["deck"], "leader": leader, "atSec": float(cmd["atSec"]),
                              "requestId": cmd.get("requestId")}
                self.log(f"排程：{leader} 到 {cmd['atSec']:.2f}s 時起播 {cmd['deck']}")
                self.reply("armed", cmd, "waiting for boundary", leader=leader,
                           leaderPos=self.decks[leader]["pos"])
        elif name == "cancel_arm":
            if self.armed:
                self.cancel("cancelled by user")
            else:
                self.reply("ack", cmd, "nothing armed")
        elif name and name.startswith("ui_"):
            # 改過的 Mixxx 會把這些畫在介面上；假的 Mixxx 只記下最新一份
            if name == "ui_map":
                parts = self.ui.setdefault("map_parts", {})
                if cmd.get("part") == 0:
                    parts.clear()
                    self.ui["map_header"] = cmd
                parts[cmd.get("part")] = cmd.get("points") or []
                if len(parts) == cmd.get("parts"):
                    self.ui["map"] = {**self.ui["map_header"],
                                      "points": [p for i in sorted(parts) for p in parts[i]]}
            elif name == "ui_structure":
                self.ui.setdefault("structure", {})[cmd.get("deck")] = cmd
            else:
                self.ui[name[3:]] = cmd
            if name == "ui_message":
                self.log(f"[介面訊息] {cmd.get('text')}")

    def ui_event(self, action: str, **data) -> None:
        """模擬在 Mixxx 介面上按了按鈕。"""
        self.send({"type": "ui", "action": action, **data})

    def cancel(self, reason: str) -> None:
        a, self.armed = self.armed, None
        self.send({"type": "cancelled", "deck": a["deck"], "leader": a["leader"], "atSec": a["atSec"],
                   "reason": reason, "requestId": a.get("requestId")})
        self.log(f"取消排程：{reason}")

    def tick(self, dt: float) -> None:
        for d in self.decks.values():
            if d["playing"]:
                d["pos"] = min(DURATION, d["pos"] + dt)
        a = self.armed
        if a and self.decks[a["leader"]]["pos"] >= a["atSec"]:
            lead = self.decks[a["leader"]]["pos"]
            self.decks[a["deck"]]["playing"] = True
            self.armed = None
            self.launched_at = time.time()
            self.log(f"起播 {a['deck']}（晚 {1000 * (lead - a['atSec']):.0f} ms）")
            self.send({"type": "launched", "deck": a["deck"], "leader": a["leader"], "atSec": a["atSec"],
                       "leaderPos": lead, "lateMs": 1000 * (lead - a["atSec"]), "requestId": a.get("requestId")})

    def mix(self) -> None:
        """把「正在播」換到另一個 deck（模擬 DJ 把推子推過去）。"""
        other = next(g for g in self.decks if g != self.current) if self.current else "[Channel1]"
        od = self.decks[other]
        if not od["track"] or not (od["fresh"] or od["playing"]):
            return
        if self.current:
            self.decks[self.current]["playing"] = False
        od.update(playing=True, fresh=False)
        self.current = other
        self.launched_at = None
        self.log(f"混到 {other}：track {od['track']['id']}")
        self.send({"type": "now_playing", "deck": other, "track": od["track"]})


async def main() -> None:
    ap = argparse.ArgumentParser(description="模擬改過的 Mixxx（KmeansDjBridge）")
    ap.add_argument("--backend-port", type=int, default=9100)
    ap.add_argument("--port", type=int, default=9101)
    ap.add_argument("--start", type=int, default=1, help="一開始 Deck 1 正在播的曲目編號（0 = 空）")
    ap.add_argument("--auto-mix", type=float, default=0, help="起播後幾秒把正在播換過去（0 = 不自動）")
    args = ap.parse_args()
    loop = asyncio.get_running_loop()
    _, fake = await loop.create_datagram_endpoint(
        lambda: FakeMixxx(args.backend_port, args.start or None), local_addr=("127.0.0.1", args.port))
    last, n = time.time(), 0
    while True:
        await asyncio.sleep(0.1)
        now = time.time()
        fake.tick(now - last)
        last = now
        n += 1
        if any(d["playing"] for d in fake.decks.values()) or fake.armed:
            fake.send(fake.positions())
        if n % 50 == 0:
            fake.send(fake.status())
        if args.auto_mix and fake.launched_at and now - fake.launched_at >= args.auto_mix:
            fake.mix()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
