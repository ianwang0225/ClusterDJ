"""FastAPI 伺服器：REST API + WebSocket 即時推送 + 提供前端網頁 + Mixxx 橋。

啟動：
    python -m backend.server --demo                 # 示範資料
    python -m backend.server                        # 自動尋找 Mixxx 曲庫，並開啟 Mixxx 橋
    python -m backend.server --db path/to/mixxxdb.sqlite
然後用瀏覽器開 http://127.0.0.1:8000
"""
from __future__ import annotations

import argparse
import os
import asyncio
import contextlib
import json
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .assist import Assistant, StructureStore
from .engine import Engine
from .jobs import Jobs
from . import settings as settings_mod
from .library import Track, demo_library, find_mixxx_db, load_mixxx
from .mixxx_bridge import MixxxBridge
from .mixxx_ui import MixxxUi
from .space import SpaceParams

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
PLAYLIST_SAME = 10     # 播放清單裡的群內推薦數量
PLAYLIST_BRIDGES = 5   # 播放清單裡的跨群推薦數量


class Hub:
    """管理 WebSocket 連線，狀態改變時推給所有前端。"""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def broadcast(self, payload: dict) -> None:
        text = json.dumps(payload, ensure_ascii=False)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(text)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)


def load_tracks(db: Path | None, compute_energy: bool) -> list[Track]:
    tracks = load_mixxx(db)
    try:
        from .energy import attach_energy
        n = attach_energy(tracks, compute_missing=compute_energy)
        print(f"[energy] {n} 首有能量值")
    except ImportError:
        print("[energy] 沒有安裝 librosa，能量一律用 0.5")
    return tracks


def create_app(engine: Engine, *, demo: bool, db: Path | None = None,
               watch: bool = False, compute_energy: bool = False,
               bridge_ports: tuple[int, int] | None = None) -> FastAPI:
    startup: list = []
    shutdown: list = []

    @contextlib.asynccontextmanager
    async def lifespan(_app):
        for fn in startup:
            await fn()
        yield
        for fn in shutdown:
            await fn()

    app = FastAPI(title="k-means DJ", lifespan=lifespan)
    app.state.startup = startup  # main() 可以加啟動時要做的事
    hub = Hub()
    lock = asyncio.Lock()
    prefix = "demo" if demo else "mixxx"
    bridge: MixxxBridge | None = None

    def full_state() -> dict:
        s = engine.state()
        s["mixxx"] = bridge.snapshot() if bridge else {"enabled": False}
        return s

    def sync_playlist() -> None:
        """把目前的推薦（群內在前、跨群的橋在後）同步到 Mixxx 的播放清單。"""
        if bridge is None or not bridge.connected:
            return
        if PLAYLIST_SAME == 0 and PLAYLIST_BRIDGES == 0:
            return  # 偏好設定關掉了播放清單同步
        rec = engine.recommend(n_same=PLAYLIST_SAME, n_bridge=PLAYLIST_BRIDGES)
        if rec is None:
            return
        bridge.set_recommendations([r["id"] for r in rec["sameCluster"] + rec["bridges"]])

    async def run(fn, *args):
        async with lock:
            await asyncio.to_thread(fn, *args)
            sync_playlist()
            state = full_state()
            assistant.request_analysis()
            push_ui()
        await hub.broadcast({"type": "state", "state": state})
        return state

    def push_ui(force: bool = False) -> None:
        """把分群圖、推薦樹、段落、接歌選項推到 Mixxx 介面（內容沒變就不送）。"""
        if ui is not None:
            ui.push_all(force=force)

    async def push_state():
        async with lock:
            state = full_state()
        await hub.broadcast({"type": "state", "state": state})

    # ------------------------------------------------------------ Mixxx 橋

    last_snapshot = {"value": None}

    async def on_bridge_event(msg: dict) -> None:
        if msg.get("type") == "bye" and getattr(app.state, "on_mixxx_exit", None):
            # 被 Mixxx 啟動的後端：Mixxx 關掉就跟著結束
            app.state.on_mixxx_exit()
            return
        kind = msg.get("type")
        if kind == "positions":
            # 接歌選項會隨播放位置改變（過了的段落邊界要拿掉），每 0.5 秒更新一次
            if ui is not None and assistant.due_full():
                async with lock:
                    ui.push_assist()
            return
        if kind == "ui" and ui is not None:
            await ui.handle(msg, run=run, push_state=push_state)
            return
        if kind in ("prepared", "armed", "launched", "cancelled"):
            await hub.broadcast({"type": "bridge", "event": msg})
            if ui is not None:
                async with lock:
                    ui.push_assist()
            return
        if kind == "now_playing":
            track = msg.get("track") or {}
            if track.get("id") is None:
                await push_state()
                return
            tid = f"{prefix}:{track['id']}"
            if tid not in engine.by_id and db is not None:
                # 可能是剛加進 Mixxx、還沒讀進來的歌
                tracks = await asyncio.to_thread(load_tracks, db, compute_energy)
                await run(engine.add_tracks, tracks)
            if tid in engine.by_id:
                await run(engine.set_now_playing, tid)
                return
        if kind in ("hello", "status") and "settings" in msg:
            await apply_settings(msg["settings"])
        if kind == "hello":
            async with lock:
                sync_playlist()  # Mixxx 剛啟動：立刻把推薦清單補上
                push_ui(force=True)
        if kind in ("loaded", "status") and ui is not None:
            async with lock:
                assistant.request_analysis()
                ui.push_structures()
                ui.push_assist()
        if kind in ("ack", "error"):
            await hub.broadcast({"type": "bridge", "event": msg})
        snap = json.dumps(bridge.snapshot(), sort_keys=True) if bridge else None
        if snap != last_snapshot["value"]:
            last_snapshot["value"] = snap
            await push_state()

    if bridge_ports is not None:
        bridge = MixxxBridge(on_bridge_event, listen_port=bridge_ports[0],
                             mixxx_port=bridge_ports[1], id_prefix=prefix)

        async def watchdog():
            # 偵測 Mixxx 斷線（關掉或當掉）並通知前端
            while True:
                await asyncio.sleep(3.0)
                snap = json.dumps(bridge.snapshot(), sort_keys=True)
                if snap != last_snapshot["value"]:
                    last_snapshot["value"] = snap
                    await push_state()
                if not bridge.connected:
                    bridge.send({"cmd": "ping"})
                    ui.last.clear()  # 重新連上時全部重送
                elif bridge.last_recs is None:
                    async with lock:
                        sync_playlist()  # 後端比 Mixxx 晚開、或 Mixxx 重開過
                        push_ui(force=True)

        async def start_bridge():
            await bridge.start()
            app.state.bridge_task = asyncio.create_task(watchdog())

        async def stop_bridge():
            app.state.bridge_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await app.state.bridge_task
            bridge.close()

        startup.append(start_bridge)
        shutdown.append(stop_bridge)

    store = StructureStore(demo)
    assistant = Assistant(engine, bridge, store, demo)
    ui = MixxxUi(engine, bridge, assistant, store) if bridge is not None else None
    jobs = Jobs(engine, store, demo)
    if ui is not None:
        ui.jobs = jobs

    async def notify_jobs():
        if ui is not None:
            ui.push_jobs()

    async def energy_finished():
        await run(engine.refresh_features, "energy")

    async def start_energy(tracks=None):
        asyncio.ensure_future(jobs.run_energy(lock=lock, notify=notify_jobs,
                                              on_finished=energy_finished, tracks=tracks))
        await asyncio.sleep(0)

    async def refresh_from_db():
        """Mixxx 剛分析完 BPM／調性／beatgrid：重新讀資料庫，更新曲目並重新分群。"""
        if db is None:
            return
        fresh = await asyncio.to_thread(load_mixxx, db)
        async with lock:
            if engine.sync_tracks(fresh):
                from .energy import attach_energy
                await asyncio.to_thread(attach_energy, engine.tracks)
                sync_playlist()
                state = full_state()
            else:
                state = None
            push_ui()   # 曲風改了也要更新群的名稱
        if state is not None:
            await hub.broadcast({"type": "state", "state": state})

    def send_genres(items):
        if bridge is not None:
            bridge.send({"cmd": "set_genres", "items": items})

    async def genre_finished():
        # 曲風只影響群的名稱：重新推給 Mixxx 和網頁
        async with lock:
            sync_playlist()
            state = full_state()
            push_ui()
        await hub.broadcast({"type": "state", "state": state})

    async def start_genre(tracks=None):
        asyncio.ensure_future(jobs.run_genre(notify=notify_jobs, send_genres=send_genres,
                                             on_finished=genre_finished, tracks=tracks))
        await asyncio.sleep(0)

    current_settings: dict = {}

    async def apply_settings(raw) -> None:
        """Mixxx 偏好設定（Add-ons 頁）改了：套用並重新推薦。"""
        new = settings_mod.clean(raw)
        if new == current_settings:
            return
        old = dict(current_settings)
        current_settings.clear()
        current_settings.update(new)
        settings_mod.apply(new, assistant=assistant, jobs=jobs)
        print(f"[settings] 套用 Mixxx 的偏好設定", flush=True)
        auto_keys = ("auto_k_min", "auto_k_max", "tracks_per_cluster")
        if old and engine.auto_k and any(old.get(k) != new[k] for k in auto_keys):
            await run(engine.set_auto_k, True)   # 自動選 k 的範圍變了：重新選
        else:
            async with lock:
                sync_playlist()
                if ui is not None:
                    ui.push_all()

    if ui is not None:
        ui.start_energy = start_energy
        ui.start_genre = start_genre
        ui.refresh_from_db = refresh_from_db
    store.on_progress = notify_jobs

    async def on_structure_done():
        if ui is not None:
            async with lock:
                ui.push_structures()
                ui.push_assist()
                ui.push_jobs()

    async def start_store():
        app.state.store_task = asyncio.create_task(store.worker(on_structure_done))
        await asyncio.sleep(0)
        assistant.request_analysis()

    async def stop_store():
        app.state.store_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await app.state.store_task

    startup.append(start_store)
    shutdown.append(stop_store)

    # ------------------------------------------------------------ API

    @app.get("/api/jobs")
    async def get_jobs():
        return jobs.payload()

    @app.post("/api/jobs/{kind}")
    async def control_job(kind: str, body: dict = Body(default={})):
        """整個曲庫的能量、段落或曲風分析。body: {"action": "start" | "stop"}"""
        action = body.get("action", "start")
        if kind not in ("energy", "structure", "genre") or action not in ("start", "stop"):
            raise HTTPException(404, "unknown job")
        if action == "stop":
            {"energy": jobs.stop_energy, "structure": jobs.stop_structure, "genre": jobs.stop_genre}[kind]()
        else:
            reason = jobs.check()
            if reason:
                raise HTTPException(409, reason)
            if kind == "genre":
                await start_genre()
            elif kind == "energy":
                await start_energy()
            else:
                jobs.start_structure()
        await notify_jobs()
        return jobs.payload()

    @app.get("/api/state")
    async def get_state():
        async with lock:
            return full_state()

    @app.get("/api/info")
    async def info():
        return {"demo": demo, "db": str(db) if db else None, "watch": watch,
                "bridge": bridge is not None}

    @app.post("/api/k")
    async def set_k(body: dict = Body(...)):
        return await run(engine.set_k, int(body.get("k", engine.k)))

    @app.post("/api/auto_k")
    async def auto_k(body: dict = Body(...)):
        return await run(engine.set_auto_k, bool(body.get("enabled", True)))

    @app.post("/api/params")
    async def set_params(body: dict = Body(...)):
        return await run(engine.set_params, body)

    @app.post("/api/rerun")
    async def rerun():
        return await run(engine.rerun)

    @app.post("/api/now_playing")
    async def now_playing(body: dict = Body(...)):
        tid = body.get("id")
        if tid is not None and tid not in engine.by_id:
            raise HTTPException(404, "track not found")
        return await run(engine.set_now_playing, tid)

    @app.post("/api/reload")
    async def reload():
        if db is None:
            raise HTTPException(400, "示範模式沒有資料庫可以重新讀取")
        tracks = await asyncio.to_thread(load_tracks, db, compute_energy)
        return await run(engine.add_tracks, tracks)

    @app.get("/api/sweep")
    async def sweep(k_max: int = 12):
        async with lock:
            data = await asyncio.to_thread(engine.sweep, k_max)
        return JSONResponse({"version": engine.version, "sweep": data})

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        await ws.accept()
        hub.clients.add(ws)
        try:
            async with lock:
                state = full_state()
            await ws.send_text(json.dumps({"type": "state", "state": state}, ensure_ascii=False))
            while True:
                await ws.receive_text()  # 目前前端不從 WS 送指令，只保持連線
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(ws)

    if watch and db is not None:
        from .mixxx_watch import MixxxWatcher

        watcher = MixxxWatcher(db)

        async def poll_loop():
            while True:
                await asyncio.sleep(2.0)
                ev = await asyncio.to_thread(watcher.poll)
                if ev["library_changed"]:
                    tracks = await asyncio.to_thread(load_tracks, db, compute_energy)
                    await run(engine.add_tracks, tracks)
                mid = ev["now_playing_mixxx_id"]
                # 有 Mixxx 橋的時候，正在播的歌以橋為準
                if mid is not None and not (bridge and bridge.connected) and f"mixxx:{mid}" in engine.by_id:
                    await run(engine.set_now_playing, f"mixxx:{mid}")

        async def start_watch():
            app.state.watch_task = asyncio.create_task(poll_loop())

        async def stop_watch():
            app.state.watch_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await app.state.watch_task

        startup.append(start_watch)
        shutdown.append(stop_watch)

    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
    return app


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser(description="k-means DJ 曲目分群伺服器")
    ap.add_argument("--db", help="mixxxdb.sqlite 的路徑（省略則自動尋找）")
    ap.add_argument("--demo", action="store_true", help="用示範資料，不讀 Mixxx")
    ap.add_argument("--demo-size", type=int, default=160)
    ap.add_argument("--k", type=int, default=6, help="初始群數")
    ap.add_argument("--auto-k", action="store_true", help="啟動時就開啟自動選 k")
    ap.add_argument("--watch", action="store_true", help="（實驗性）輪詢 Mixxx 資料庫，偵測新歌與正在播的歌")
    ap.add_argument("--compute-energy", action="store_true", help="用 librosa 計算還沒算過的能量（較慢）")
    ap.add_argument("--no-bridge", action="store_true", help="不開啟 Mixxx 橋")
    ap.add_argument("--bridge", action="store_true", help="示範模式也開啟 Mixxx 橋（搭配 tools/fake_mixxx.py 測試）")
    ap.add_argument("--bridge-port", type=int, default=9100, help="接收 Mixxx 事件的埠")
    ap.add_argument("--mixxx-port", type=int, default=9101, help="送指令給 Mixxx 的埠")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--data-dir", help="分析快取（能量、段落）存放的資料夾；省略則放在專案資料夾")
    ap.add_argument("--parent-pid", type=int,
                    help="（Mixxx 啟動後端時使用）這個程序結束或 Mixxx 送出 bye 時，後端跟著結束")
    args = ap.parse_args()

    if args.data_dir:
        from . import energy as _energy
        from . import structure as _structure
        data = Path(args.data_dir)
        data.mkdir(parents=True, exist_ok=True)
        from . import genre as _genre
        _energy.CACHE_FILE = data / "energy_cache.json"
        _structure.CACHE_FILE = data / "structure_cache.json"
        _genre.CACHE_FILE = data / "genre_cache.json"
        print(f"[data] 分析快取放在 {data}")

    db: Path | None = None
    if args.demo:
        tracks = demo_library(args.demo_size)
        print(f"[demo] 產生 {len(tracks)} 首示範曲目")
    else:
        db = Path(args.db) if args.db else find_mixxx_db()
        if db is None or not db.is_file():
            raise SystemExit("找不到 Mixxx 資料庫。用 --db 指定路徑，或加 --demo 先用示範資料。")
        tracks = load_tracks(db, args.compute_energy)
        ok = sum(t.analyzable for t in tracks)
        print(f"[mixxx] {db}：{len(tracks)} 首，其中 {ok} 首有 BPM 和調性")
        if ok == 0:
            raise SystemExit("曲庫裡沒有分析過的曲目，請先在 Mixxx 裡分析（Analyze）。")

    use_bridge = (args.bridge or not args.demo) and not args.no_bridge
    engine = Engine(tracks, k=args.k, params=SpaceParams())
    if args.auto_k:
        engine.set_auto_k(True)
        print(f"[auto k] 選了 k = {engine.k}")
    app = create_app(engine, demo=args.demo, db=db, watch=args.watch,
                     compute_energy=args.compute_energy,
                     bridge_ports=(args.bridge_port, args.mixxx_port) if use_bridge else None)
    print(f"開啟 http://{args.host}:{args.port}", flush=True)
    server = uvicorn.Server(uvicorn.Config(app, host=args.host, port=args.port, log_level="warning"))
    if args.parent_pid:
        def stop():
            print("[mixxx] Mixxx 已關閉，後端結束", flush=True)
            server.should_exit = True
        app.state.on_mixxx_exit = stop

        async def watch_parent():
            while not server.should_exit:
                await asyncio.sleep(3)
                if not process_alive(args.parent_pid):
                    stop()

        async def start_watch_parent():
            app.state.parent_task = asyncio.create_task(watch_parent())
        app.state.startup.append(start_watch_parent)
    server.run()


def process_alive(pid: int) -> bool:
    """程序還在不在。Windows 不能用 os.kill(pid, 0)（那會直接結束程序）。"""
    if os.name == "nt":
        import ctypes
        SYNCHRONIZE = 0x00100000
        WAIT_TIMEOUT = 0x102
        k32 = ctypes.windll.kernel32
        handle = k32.OpenProcess(SYNCHRONIZE, False, pid)
        if not handle:
            return False
        try:
            return k32.WaitForSingleObject(handle, 0) == WAIT_TIMEOUT
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


if __name__ == "__main__":
    main()
