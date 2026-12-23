"""把分群圖、推薦樹、接歌助手的資料推到 Mixxx 介面（改過的 Mixxx 會畫出來）。

Mixxx 這邊只負責畫圖和按鈕；分群、推薦、段落分析、接歌選項都還是在後端算。
每種資料只在內容改變時才送，Mixxx 重開（收到 hello）時全部重送。

後端 → Mixxx：
    ui_map        2D 分群圖：每首歌的 (角度, 半徑, 能量, 群)，太多首時分段送
    ui_tree       推薦樹：群內 / 往各群的橋
    ui_structure  某個 deck 上那首歌的段落（畫在整首概覽圖下方）
    ui_assist     接歌助手：要接的歌、所有接歌選項、提示
    ui_jobs       整個曲庫的能量／段落分析進度

Mixxx → 後端（type = "ui"）：
    set_k / auto_k / select_target / launch / refresh /
    analyze（Mixxx「分析」頁的下拉選單）/ stop_analysis
"""
from __future__ import annotations

import json
import math

import numpy as np

from .assist import Assistant, StructureStore
from .mixxx_bridge import MixxxBridge, track_number
from .naming import name_clusters

PALETTE = ['#5B8FF9', '#F6BD16', '#5AD8A6', '#E8684A', '#9270CA', '#FF9D4D',
           '#6DC8EC', '#FF99C3', '#A0D911', '#269A99', '#C9A27E', '#F0F0F0']
MAP_CHUNK = 300          # 一個 UDP 封包最多放幾首（每首約 40 bytes）
TREE_SAME = 12
TREE_PER_CLUSTER = 6
BPM_TICKS = (70, 80, 90, 100, 110, 120, 130, 140, 150, 160, 170, 180, 190, 200)

STATUS_HINT = {
    "no-librosa": "要先安裝 librosa 才能分析段落：pip install librosa",
    "pending": "正在分析段落結構…",
    "no-file": "找不到音檔，無法分析段落",
    "failed": "段落分析失敗",
    "missing": "等待分析…",
}

BRIDGE_ERRORS = {
    "deck is playing": "那個 deck 正在播放",
    "no free deck": "沒有空的 deck",
    "track not found": "Mixxx 曲庫裡找不到這首歌",
    "track not loaded": "那個 deck 還沒載好歌",
    "position out of range": "切入點超出歌曲長度",
    "leader is not playing": "正在播的 deck 停了",
    "boundary already passed": "那個段落邊界已經過了",
}


def color_of(c: int) -> str:
    return PALETTE[c % len(PALETTE)]


def _bpm_t(bpm: float, p) -> float:
    lo, hi = math.log2(p.bpm_min), math.log2(p.bpm_max)
    return float(np.clip((math.log2(max(bpm, 1.0)) - lo) / (hi - lo), 0.0, 1.0))


class MixxxUi:
    def __init__(self, engine, bridge: MixxxBridge, assistant: Assistant, store: StructureStore):
        self.engine = engine
        self.bridge = bridge
        self.assistant = assistant
        self.store = store
        self.last: dict[str, str] = {}
        self.map_seq = 0
        self.jobs = None            # backend.jobs.Jobs，由 server 設定
        self.start_energy = None    # async (tracks=None)：在背景開始算能量
        self.refresh_from_db = None  # async ()：重新讀 Mixxx 資料庫（BPM、調性、beatgrid）
        self.start_genre = None     # async (tracks=None)：在背景補曲風

    # ------------------------------------------------------------ 送出

    def _send_if_changed(self, channel: str, payload: dict, force: bool) -> bool:
        text = json.dumps(payload, sort_keys=True, ensure_ascii=False)
        if not force and self.last.get(channel) == text:
            return False
        self.last[channel] = text
        self.bridge.send(payload)
        return True

    def push_all(self, force: bool = False) -> None:
        if self.bridge is None or not self.bridge.connected:
            return
        if force:
            self.last.clear()
        self.push_map()
        self.push_tree()
        self.push_structures()
        self.push_assist()
        self.push_jobs()

    def push_jobs(self, force: bool = False) -> None:
        if self.jobs is not None and self.bridge is not None and self.bridge.connected:
            self._send_if_changed("jobs", self.jobs.payload(), force)

    # ------------------------------------------------------------ 2D 分群圖

    def map_payload(self) -> dict:
        e = self.engine
        res = e.result
        p = e.params
        points = []
        if res is not None:
            for i, t in enumerate(e.active):
                num = track_number(t.id)
                if num is None:
                    continue
                bpm = t.bpm
                if p.fold_bpm:
                    from .space import fold_tempo
                    bpm = fold_tempo(bpm, p.fold_low)
                points.append([
                    num,
                    t.key.number,
                    0 if t.key.minor else 1,
                    round(_bpm_t(bpm, p), 4),
                    -1 if t.energy is None else round(float(t.energy), 3),
                    int(e.colors[res.labels[i]]),
                    round(float(t.bpm), 1),
                ])
        clusters = []
        if res is not None:
            names = name_clusters(e.active, res.labels, len(res.centroids))
            sizes = np.bincount(res.labels, minlength=len(res.centroids))
            for j, c in enumerate(res.centroids):
                ang = math.atan2(c[1], c[0]) % (2 * math.pi)
                clusters.append({
                    "color": int(e.colors[j]),
                    "hex": color_of(e.colors[j]),
                    "name": names[j]["name"],
                    "subtitle": names[j]["subtitle"],
                    "size": int(sizes[j]),
                    "camelot": round(ang / (2 * math.pi) * 12, 3) or 12.0,
                    "t": round(float(np.clip(c[2] / p.bpm_scale, 0, 1)), 4),
                })
        rec = e.recommend(n_same=TREE_SAME, n_bridge=12) or {"sameCluster": [], "bridges": []}
        target = self.assistant.target_id()
        auto_min, auto_max = e.auto_k_range()
        return {
            "points": points,
            "clusters": clusters,
            "ticks": [[b, round(_bpm_t(b, p), 4)] for b in BPM_TICKS if p.bpm_min <= b <= p.bpm_max],
            "now": track_number(e.now_playing) if e.now_playing else None,
            "target": track_number(target) if target else None,
            "same": [track_number(r["id"]) for r in rec["sameCluster"]],
            "bridges": [track_number(r["id"]) for r in rec["bridges"]],
            "k": e.k,
            "autoK": e.auto_k,
            "kMax": max(2, min(12, len(e.active) - 1)),
            "autoRange": [auto_min, auto_max],
            "silhouette": None,
        }

    def push_map(self, force: bool = False) -> None:
        full = self.map_payload()
        text = json.dumps(full, sort_keys=True, ensure_ascii=False)
        if not force and self.last.get("map") == text:
            return
        self.last["map"] = text
        self.map_seq += 1
        pts = full.pop("points")
        parts = max(1, math.ceil(len(pts) / MAP_CHUNK))
        for i in range(parts):
            msg = {"cmd": "ui_map", "seq": self.map_seq, "part": i, "parts": parts,
                   "points": pts[i * MAP_CHUNK:(i + 1) * MAP_CHUNK]}
            if i == 0:
                msg.update(full)
            self.bridge.send(msg)

    # ------------------------------------------------------------ 推薦樹

    def _item(self, r: dict) -> dict:
        return {
            "id": track_number(r["id"]),
            "title": r["title"],
            "artist": r["artist"],
            "key": r["key"],
            "bpm": round(r["bpm"], 1),
            "energy": r["energy"],
            "deltaKey": r["deltaKey"],
            "deltaBpmPct": r["deltaBpmPct"],
            "deltaEnergy": r["deltaEnergy"],
        }

    def tree_payload(self) -> dict:
        e = self.engine
        res = e.result
        now = e.by_id.get(e.now_playing) if e.now_playing else None
        out = {"cmd": "ui_tree", "now": None, "same": None, "bridges": []}
        if now is None or res is None or now.id not in e.index:
            return out
        rec = e.recommend(n_same=TREE_SAME, n_bridge=0)
        names = name_clusters(e.active, res.labels, len(res.centroids))
        my = res.labels[e.index[now.id]]
        out["now"] = {"id": track_number(now.id), "title": now.title, "artist": now.artist,
                      "key": now.key.code, "bpm": round(now.bpm, 1),
                      "cluster": names[my]["name"], "hex": color_of(e.colors[my])}
        out["same"] = {"name": names[my]["name"], "hex": color_of(e.colors[my]),
                       "tracks": [self._item(r) for r in rec["sameCluster"]]}

        # 往其他每一群：那一群裡離正在播的歌最近的幾首（最順的橋）
        x0 = e.X[e.index[now.id]]
        d = np.sqrt(((e.X - x0) ** 2).sum(axis=1))
        cd = np.sqrt(((res.centroids - x0) ** 2).sum(axis=1))
        played = set(e.played)
        for j in np.argsort(cd):
            if j == my:
                continue
            members = [i for i in np.where(res.labels == j)[0] if e.active[i].id not in played]
            members.sort(key=lambda i: d[i])
            tracks = [self._item(e._describe(now, e.active[i], float(d[i]))) for i in members[:TREE_PER_CLUSTER]]
            if tracks:
                out["bridges"].append({"name": names[j]["name"], "subtitle": names[j]["subtitle"],
                                       "hex": color_of(e.colors[j]), "tracks": tracks})
        return out

    def push_tree(self, force: bool = False) -> None:
        self._send_if_changed("tree", self.tree_payload(), force)

    # ------------------------------------------------------------ 概覽圖上的段落

    def push_structures(self, force: bool = False) -> None:
        """每個載入歌曲的 deck 都送它的段落，Mixxx 畫在整首概覽圖下方。"""
        for d in sorted(self.bridge.decks, key=lambda d: d.get("deck") or ""):
            deck = d.get("deck")
            tid = d.get("trackId")
            num = track_number(tid) if tid else None
            msg = {"cmd": "ui_structure", "deck": deck, "trackId": num, "phrases": None}
            if num is not None:
                t = self.engine.by_id.get(tid)
                s = self.store.get(t) if t else None
                if t is not None and s is None:
                    self.store.request(t)
                if s is not None:
                    msg.update({
                        "firstDownbeat": round(s["firstDownbeat"], 4),
                        "period": round(s["period"], 6),
                        "phrases": [[round(p["startSec"], 3), round(p["endSec"], 3), p["label"],
                                     round(p["energy"], 2), p["labelZh"]] for p in s["phrases"]],
                    })
            self._send_if_changed(f"structure:{deck}", msg, force)

    # ------------------------------------------------------------ 接歌助手

    def assist_payload(self) -> dict:
        a = self.assistant
        full = a.full()
        lead, tgt = full["leader"], full["target"]
        opts = []
        for o in full["options"]:
            wait = (f"{o['waitBars']} 小節" + (f" {o['waitRemainderBeats']} 拍" if o["waitRemainderBeats"] else "")
                    if o["waitBars"] > 0 else f"{o['waitRemainderBeats']} 拍")
            opts.append({
                "boundarySec": round(o["boundarySec"], 4),
                "entrySec": round(o["entrySec"], 4),
                "score": o["score"],
                "main": f"{wait}後 → 從第 {o['entryBar']} 小節（{o['entryLabelZh']}）切入",
                "sub": f"這首：{o['exitLabelZh']} → {o['nextLabelZh']}｜{'、'.join(o['reasons'])}",
            })
        hints = []
        tdeck = self.bridge.deck_of(tgt["id"]) if tgt.get("id") else None
        live = self.bridge.position_of(tdeck["deck"]) if tdeck else None
        if tdeck and ((live or {}).get("playing") if live else tdeck.get("playing")):
            # 已經接上了：等 crossfader 推過去、Mixxx 換主播之後會換下一首
            opts = []
            hints.append(f"要接的歌已經在 {tdeck['deck'].strip('[]').replace('Channel', 'Deck ')} 播放；"
                         "推過 crossfader 後會自動換下一首")
        if not full["connected"]:
            hints.append("後端還沒連上 Mixxx")
        for who, x in (("正在播的歌", lead), ("要接的歌", tgt)):
            if x and x.get("status") and x["status"] != "ready":
                hints.append(f"{who}：{STATUS_HINT.get(x['status'], x['status'])}")
        if lead.get("structure") and tgt.get("structure") and not opts and a.leader():
            hints.append("這首快播完了，或對方沒有適合的切入段落")
        ts = tgt.get("structure")
        return {
            "cmd": "ui_assist",
            "leaderTrackId": track_number(lead["id"]) if lead.get("id") else None,
            "target": None if not tgt.get("id") else {
                "id": track_number(tgt["id"]),
                "title": tgt["title"],
                "deck": tgt["deck"],
                "duration": ts["duration"] if ts else None,
                "phrases": [[round(p["startSec"], 3), round(p["endSec"], 3), p["label"], round(p["energy"], 2)]
                            for p in ts["phrases"]] if ts else None,
            },
            "options": opts,
            "hint": "；".join(hints),
        }

    def push_assist(self, force: bool = False) -> None:
        self._send_if_changed("assist", self.assist_payload(), force)

    # ------------------------------------------------------------ Mixxx 介面送來的操作

    async def handle(self, msg: dict, *, run, push_state) -> None:
        """run(fn, *args)：在鎖內改 engine 並廣播；push_state()：通知網頁。"""
        action = msg.get("action")
        prefix = self.assistant.prefix
        if action == "refresh":
            self.push_all(force=True)
        elif action == "set_k":
            k = int(msg.get("k", 0))
            if 1 <= k <= len(self.engine.active):
                await run(self.engine.set_k, k)
        elif action == "auto_k":
            await run(self.engine.set_auto_k, bool(msg.get("on")))
        elif action == "analyze":
            # Mixxx「分析」頁的下拉選單：{"what": ["energy", "structure"], "trackIds": [...], "refresh": bool}
            reason = self.jobs.check() if self.jobs else "後端沒有分析功能"
            if reason:
                self.bridge.send({"cmd": "ui_message", "text": reason})
                return
            if msg.get("refresh") and self.refresh_from_db is not None:
                await self.refresh_from_db()
            ids = msg.get("trackIds")
            tracks = None
            if ids is not None:
                tracks = [t for t in (self.engine.by_id.get(f"{prefix}:{i}") for i in ids) if t is not None]
            what = msg.get("what") or []
            if "energy" in what:
                await self.start_energy(tracks)
            if "structure" in what:
                self.jobs.start_structure(tracks)
            if "genre" in what and self.start_genre is not None:
                await self.start_genre(tracks)
            self.push_jobs()
        elif action == "stop_analysis" and self.jobs:
            self.jobs.stop_energy()
            self.jobs.stop_structure()
            self.jobs.stop_genre()
            self.push_jobs()
        elif action == "select_target":
            tid = f"{prefix}:{msg.get('trackId')}"
            if tid in self.engine.by_id:
                self.assistant.target = tid
                self.assistant.request_analysis()
                self.push_map()
                self.push_assist()
        elif action == "launch":
            tid = f"{prefix}:{msg.get('targetId')}"
            try:
                if tid not in self.engine.by_id:
                    raise RuntimeError("找不到這首歌")
                await self.assistant.launch(tid, float(msg["entrySec"]), float(msg["boundarySec"]))
            except Exception as e:  # noqa: BLE001 - 錯誤訊息直接顯示在 Mixxx 介面上
                text = BRIDGE_ERRORS.get(str(e), str(e)) or "Mixxx 沒有回應"
                self.bridge.send({"cmd": "ui_message", "text": f"無法排程：{text}"})
            self.push_assist()
