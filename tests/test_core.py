import math
import sqlite3

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend import kmeans as km
from backend.engine import Engine
from backend.keys import CamelotKey, camelot_delta, camelot_from_mixxx_key_id, parse_key
from backend.library import DemoTrackFactory, demo_library, load_mixxx
from backend.server import create_app
from backend.space import SpaceParams, fold_tempo, to_cartesian, to_cylinder


# ------------------------------------------------------------ 調性

@pytest.mark.parametrize("text,code", [
    ("Am", "8A"), ("C", "8B"), ("G", "9B"), ("Em", "9A"), ("F", "7B"), ("Dm", "7A"),
    ("C#m", "12A"), ("Db", "3B"), ("F#", "2B"), ("Bbm", "3A"), ("B", "1B"), ("G#m", "1A"),
    ("8A", "8A"), ("12b", "12B"), ("A minor", "8A"), ("1d", "8B"), ("1m", "8A"),
])
def test_parse_key(text, code):
    assert parse_key(text).code == code


def test_mixxx_key_ids():
    assert camelot_from_mixxx_key_id(1).code == "8B"    # C 大調
    assert camelot_from_mixxx_key_id(22).code == "8A"   # A 小調
    assert camelot_from_mixxx_key_id(0) is None


def test_name_roundtrip():
    for n in range(1, 13):
        for minor in (True, False):
            k = CamelotKey(n, minor)
            assert parse_key(k.name) == k


def test_delta_wraps():
    assert camelot_delta(9, 8) == 1
    assert camelot_delta(7, 8) == -1
    assert camelot_delta(2, 8) == -6
    assert camelot_delta(1, 12) == 1


# ------------------------------------------------------------ 空間

def test_adjacent_keys_closer_than_opposite():
    p = SpaceParams()
    a = np.array(to_cartesian(*to_cylinder(8, 124, 0.5, p)))
    b = np.array(to_cartesian(*to_cylinder(9, 124, 0.5, p)))
    c = np.array(to_cartesian(*to_cylinder(2, 124, 0.5, p)))
    d = np.array(to_cartesian(*to_cylinder(12, 124, 0.5, p)))
    e = np.array(to_cartesian(*to_cylinder(1, 124, 0.5, p)))
    assert np.linalg.norm(a - b) < np.linalg.norm(a - c)
    assert math.isclose(np.linalg.norm(d - e), np.linalg.norm(a - b))  # 12 和 1 也相鄰


def test_fold_tempo():
    assert fold_tempo(70, 85) == 140
    assert fold_tempo(174, 85) == 87


# ------------------------------------------------------------ k-means

def blobs(seed=0):
    rng = np.random.default_rng(seed)
    centers = np.array([[0, 0, 0], [5, 0, 0], [0, 5, 0], [0, 0, 5]], float)
    return np.vstack([c + rng.normal(0, 0.3, (40, 3)) for c in centers])


def test_kmeans_finds_blobs_and_j_never_increases():
    X = blobs()
    res = km.fit(X, 4, seed=1)
    assert len(set(res.labels[:40])) == 1 and len(set(res.labels)) == 4
    js = [f.inertia for f in res.history if f.inertia is not None]
    assert all(b <= a + 1e-9 for a, b in zip(js, js[1:]))
    assert res.converged


def test_warm_start_converges_fast():
    X = blobs()
    res = km.fit(X, 4, seed=1)
    X2 = np.vstack([X, [[5.1, 0.2, 0.1]]])
    warm = km.fit_warm(X2, res.centroids)
    assert warm.n_iter <= 3
    assert np.array_equal(warm.labels[:-1], res.labels)


def test_align_colors_is_permutation_invariant():
    C = np.array([[0, 0, 0], [5, 0, 0], [0, 5, 0]], float)
    perm = C[[2, 0, 1]] + 0.01
    assert km.align_colors(C, [7, 3, 5], perm) == [5, 7, 3]
    bigger = np.vstack([perm, [[9, 9, 9]]])
    assert km.align_colors(C, [7, 3, 5], bigger) == [5, 7, 3, 0]


def test_silhouette_high_for_separated_blobs():
    X = blobs()
    res = km.fit(X, 4, seed=1)
    assert km.silhouette(X, res.labels) > 0.8


# ------------------------------------------------------------ 引擎與 API

def test_engine_add_track_keeps_clusters_stable():
    e = Engine(demo_library(120), k=5)
    f = DemoTrackFactory(120)
    e.add_tracks([f.make()])
    ev = e.last_event
    assert ev["type"] == "add" and ev["mode"] == "warm"
    assert ev["changedWarm"] <= ev["changedColdRaw"]


def test_recommendations_exclude_current_and_played():
    e = Engine(demo_library(120), k=5)
    first = e.active[0].id
    e.set_now_playing(first)
    rec = e.recommend()
    ids = [r["id"] for r in rec["sameCluster"] + rec["bridges"]]
    assert first not in ids
    nxt = rec["sameCluster"][0]["id"]
    e.set_now_playing(nxt)
    ids2 = [r["id"] for r in e.recommend()["sameCluster"]]
    assert first not in ids2 and nxt not in ids2


def test_api_roundtrip():
    e = Engine(demo_library(80), k=4)
    client = TestClient(create_app(e, demo=True))
    s = client.get("/api/state").json()
    assert s["k"] == 4 and len(s["centroids"]) == 4
    s = client.post("/api/k", json={"k": 6}).json()
    assert s["k"] == 6
    assert client.post("/api/add_demo", json={"count": 2}).status_code in (404, 405)  # 中途加歌已移除
    tid = s["historyOrder"][0]
    s = client.post("/api/now_playing", json={"id": tid}).json()
    assert s["recommend"]["current"] == tid
    assert len(client.get("/api/sweep").json()["sweep"]) == 12
    with client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "state"


# ------------------------------------------------------------ Mixxx 資料庫

def test_load_fake_mixxx_db(tmp_path):
    db = tmp_path / "mixxxdb.sqlite"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE track_locations (id INTEGER PRIMARY KEY, location TEXT);
        CREATE TABLE library (id INTEGER PRIMARY KEY, artist TEXT, title TEXT, genre TEXT,
            bpm REAL, key TEXT, key_id INTEGER, duration REAL, location INTEGER, mixxx_deleted INTEGER);
        INSERT INTO track_locations VALUES (1, '/music/a.mp3'), (2, '/music/b.mp3'), (3, '/music/c.mp3');
        INSERT INTO library VALUES (1, 'X', 'Song A', 'House', 124.0, 'Am', 22, 300, 1, 0);
        INSERT INTO library VALUES (2, 'Y', 'Song B', 'Techno', 130.0, '', 0, 320, 2, 0);
        INSERT INTO library VALUES (3, 'Z', 'Deleted', 'Techno', 128.0, 'C', 1, 320, 3, 1);
    """)
    conn.commit()
    conn.close()
    tracks = load_mixxx(db)
    assert [t.title for t in tracks] == ["Song A", "Song B"]
    assert tracks[0].key.code == "8A" and tracks[0].location == "/music/a.mp3"
    assert not tracks[1].analyzable


# ------------------------------------------------------------ Mixxx 橋

def test_bridge_roundtrip_with_fake_mixxx():
    import asyncio
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from backend.mixxx_bridge import MixxxBridge
    from tools.fake_mixxx import FakeMixxx

    async def scenario():
        events = []

        async def on_event(msg):
            events.append(msg)

        loop = asyncio.get_running_loop()
        bridge = MixxxBridge(on_event, listen_port=19100, mixxx_port=19101, id_prefix="demo")
        await bridge.start()
        _, fake = await loop.create_datagram_endpoint(
            lambda: FakeMixxx(19100, start_track=3), local_addr=("127.0.0.1", 19101))
        await asyncio.sleep(0.2)
        assert bridge.connected
        assert any(e["type"] == "now_playing" and e["track"]["id"] == 3 for e in events)

        bridge.load("demo:7")
        await asyncio.sleep(0.2)
        ack = [e for e in events if e["type"] == "ack"]
        assert ack and ack[0]["deck"] == "[Channel2]" and ack[0]["trackId"] == 7
        assert bridge.snapshot()["decks"][1]["trackId"] == "demo:7"

        # 正在播的 deck 不可以被覆蓋
        bridge.send({"cmd": "load", "trackId": 9, "deck": "[Channel1]"})
        await asyncio.sleep(0.2)
        assert any(e["type"] == "error" and e["message"] == "deck is playing" for e in events)

        fake.mix()
        await asyncio.sleep(0.2)
        assert events[-1]["type"] == "now_playing" and events[-1]["track"]["id"] == 7
        fake.transport.close()
        bridge.close()

    asyncio.run(scenario())


def test_state_reports_disconnected_bridge():
    e = Engine(demo_library(40), k=3)
    client = TestClient(create_app(e, demo=True, bridge_ports=(19200, 19201)))
    with client:
        assert client.get("/api/state").json()["mixxx"]["connected"] is False


def test_bridge_syncs_recommendation_playlist():
    import asyncio
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from tools.fake_mixxx import FakeMixxx

    e = Engine(demo_library(60), k=4)
    app = create_app(e, demo=True, bridge_ports=(19300, 19301))
    with TestClient(app) as client:
        holder = {}

        async def start_fake():
            loop = asyncio.get_running_loop()
            _, fake = await loop.create_datagram_endpoint(
                lambda: FakeMixxx(19300, start_track=int(e.active[0].id.split(":")[1])),
                local_addr=("127.0.0.1", 19301))
            holder["fake"] = fake
            await asyncio.sleep(0.5)

        client.portal.call(start_fake)
        fake = holder["fake"]
        s = client.get("/api/state").json()
        assert s["mixxx"]["connected"] and s["nowPlaying"] == e.active[0].id
        rec = s["recommend"]
        want = [int(r["id"].split(":")[1]) for r in rec["sameCluster"]][:3]
        assert fake.recommendations[:3] == want          # 群內推薦排在播放清單最前面
        assert len(fake.recommendations) == len(set(fake.recommendations))
        before = list(fake.recommendations)
        client.post("/api/k", json={"k": 2})
        client.portal.call(asyncio.sleep, 0.3)
        assert fake.recommendations != before or s["k"] == 2  # 分群改變後清單會重新同步
        fake.transport.close()


# ------------------------------------------------------------ 自動選 k 與命名

def test_auto_k_finds_blob_count():
    rng = np.random.default_rng(3)
    centers = [[0, 0, 0], [4, 0, 0], [0, 4, 0], [0, 0, 4], [4, 4, 4]]
    X = np.vstack([np.array(c) + rng.normal(0, 0.5, (60, 3)) for c in centers])
    sweep = km.sweep_k(X, range(1, 11))
    info = km.choose_k(sweep, 3, 10)
    assert info["k"] == 5
    assert km.elbow_k(sweep) == 5


def test_choose_k_prefers_fewer_clusters_when_scores_tie():
    sweep = [{"k": 3, "inertia": 9, "silhouette": 0.40}, {"k": 4, "inertia": 6, "silhouette": 0.41},
             {"k": 5, "inertia": 5, "silhouette": 0.415}]
    info = km.choose_k(sweep, 3, 5, tol=0.02)
    assert info["k"] == 3 and info["bestK"] == 5


def test_engine_auto_k_and_manual_override():
    e = Engine(demo_library(160), k=8)
    e.set_auto_k(True)
    lo, hi = e.auto_k_range()
    assert e.auto_k and lo <= e.k <= hi == 8
    e.set_k(6)
    assert not e.auto_k and e.k == 6


def test_cluster_names_are_unique_and_descriptive():
    e = Engine(demo_library(160), k=8)
    cs = e.state()["centroids"]
    names = [c["name"] for c in cs]
    assert len(set(names)) == len(names)
    assert all(any(w in c["name"] for w in ("低能量", "中能量", "高能量")) for c in cs)
    assert all("BPM" in c["subtitle"] for c in cs)


def test_circular_key_wraps():
    from backend.naming import circular_key
    n, r = circular_key([12, 1, 12, 1])
    assert n in (12, 1) and r > 0.9      # 12 和 1 相鄰，平均不會跑到 6–7
    n, r = circular_key([1, 7])
    assert r < 0.1                        # 正對面：完全分散


def test_auto_k_api():
    e = Engine(demo_library(120), k=6)
    client = TestClient(create_app(e, demo=True))
    s = client.post("/api/auto_k", json={"enabled": True}).json()
    assert s["autoK"]["enabled"] and s["autoK"]["info"]["k"] == s["k"]
    s = client.post("/api/k", json={"k": 5}).json()
    assert not s["autoK"]["enabled"]


# ------------------------------------------------------------ 段落分析與接歌助手

librosa = pytest.importorskip("librosa", reason="段落分析需要 librosa")


@pytest.mark.parametrize("bpm,grid_offset_beats", [(124, 1), (128, 6), (174, 3)])
def test_structure_finds_downbeats_phrases_and_labels(bpm, grid_offset_beats):
    from backend.structure import SR, analyze_audio
    from tests.synth import SECTIONS, render

    y, sr, truth = render(bpm=bpm, seed=bpm)
    y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    T = 60 / bpm
    # Mixxx 的第一拍不一定是重拍：故意給一個錯開幾拍的 grid
    r = analyze_audio(y, SR, bpm, truth["first_downbeat"] + grid_offset_beats * T)
    assert abs(r["firstDownbeat"] - truth["first_downbeat"]) < 0.01
    assert r["phraseOffsetBars"] == 0
    expected = sum([[name] * (bars // 8) for name, bars in SECTIONS], [])
    assert [p["label"] for p in r["phrases"]] == expected


def test_structure_handles_pickup_bars():
    from backend.structure import SR, analyze_audio
    from tests.synth import render

    secs = [("intro", 4), ("intro", 16), ("build", 8), ("drop", 16), ("breakdown", 16), ("outro", 16)]
    y, sr, truth = render(bpm=126, seed=5, sections=secs)
    y = librosa.resample(y, orig_sr=sr, target_sr=SR)
    r = analyze_audio(y, SR, 126, 0.75 + 2 * 60 / 126)
    assert r["phraseOffsetBars"] == 4


def test_decode_mixxx_beatgrid_formats():
    import struct as _s
    from backend.structure import decode_mixxx_beats

    def varint(n):
        n &= (1 << 64) - 1
        out = b""
        while True:
            b, n = n & 0x7F, n >> 7
            if n:
                out += bytes([b | 0x80])
            else:
                return out + bytes([b])

    def grid(bpm, frame):
        a = b"\x09" + _s.pack("<d", bpm)
        c = b"\x08" + varint(frame)
        return b"\x0a" + varint(len(a)) + a + b"\x12" + varint(len(c)) + c

    assert decode_mixxx_beats("BeatGrid-2.0", grid(124.0, 33075), 44100) == (124.0, 0.75)
    assert decode_mixxx_beats("BeatGrid-2.0", grid(128.0, -2205), 44100) == (128.0, -0.05)
    assert decode_mixxx_beats("BeatGrid-1.0", _s.pack("<dd", 120.0, 22050.0), 44100) == (120.0, 0.5)
    assert decode_mixxx_beats(None, b"", 44100) is None


def test_position_info_counts_bars_to_next_phrase():
    from backend.library import demo_library
    from backend.structure import position_info
    from backend.transitions import demo_structure

    s = demo_structure(demo_library(5)[2])
    T = s["period"]
    p1 = s["phrases"][1]["startSec"]
    info = position_info(s, p1 - 5 * T)       # 第二段開始前 5 拍
    assert info["nextSec"] == p1
    assert (info["barsToNext"], info["beatsRemainder"]) == (1, 1)
    assert info["beat"] == 4 and info["phrase"] == 0


def test_transition_options_prefer_smooth_energy_and_skip_past_boundaries():
    from backend.library import demo_library
    from backend.transitions import demo_structure, transition_options

    lib = demo_library(10)
    cur, nxt = demo_structure(lib[2]), demo_structure(lib[5])
    pos = cur["phrases"][3]["startSec"] + 1
    opts = transition_options(cur, pos, nxt)
    assert opts and all(o["boundarySec"] > pos for o in opts)
    assert opts == sorted(opts, key=lambda o: -o["score"])
    # 對方沒有鼓的段落會被扣分，不會排在第一
    assert opts[0]["entryLabel"] not in ("build", "breakdown")


def test_mixxx_ui_receives_map_tree_structures_and_launches():
    import asyncio
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from backend import mixxx_ui
    from tools.fake_mixxx import FakeMixxx

    mixxx_ui.MAP_CHUNK = 25  # 測試分段傳送
    e = Engine(demo_library(60), k=4)
    app = create_app(e, demo=True, bridge_ports=(19400, 19401))
    with TestClient(app) as client:
        holder = {}

        async def start_fake():
            loop = asyncio.get_running_loop()
            _, fake = await loop.create_datagram_endpoint(
                lambda: FakeMixxx(19400, start_track=int(e.active[0].id.split(":")[1])),
                local_addr=("127.0.0.1", 19401))
            holder["fake"] = fake
            for _ in range(6):
                fake.tick(0.1)
                fake.send(fake.positions())
                await asyncio.sleep(0.05)

        async def wait(cond, n=100):
            for _ in range(n):
                if cond():
                    return True
                if "fake" in holder:  # 像真的 Mixxx 一樣持續回報播放位置
                    holder["fake"].send(holder["fake"].positions())
                await asyncio.sleep(0.05)
            return False

        client.portal.call(start_fake)
        fake = holder["fake"]
        ui = fake.ui

        # 分群圖：分段送，拼起來是全部的歌
        assert client.portal.call(wait, lambda: "map" in ui and "tree" in ui and "assist" in ui)
        m = ui["map"]
        assert len(m["points"]) == 60 and len(m["clusters"]) == 4 and m["k"] == 4
        assert m["now"] == int(e.now_playing.split(":")[1])
        assert all(0 <= p[3] <= 1 and 1 <= p[1] <= 12 for p in m["points"])

        # 推薦樹：群內 + 往其他每一群
        t = ui["tree"]
        assert t["now"]["id"] == m["now"] and t["same"]["tracks"]
        assert len(t["bridges"]) == 3 and all(b["tracks"] for b in t["bridges"])

        # 正在播的 deck 的段落
        assert ui["structure"]["[Channel1]"]["phrases"]

        # 在 Mixxx 介面上改 k
        fake.ui_event("set_k", k=5)
        assert client.portal.call(wait, lambda: ui["map"]["k"] == 5 and len(ui["map"]["clusters"]) == 5)

        # 選一首要接的歌，接歌選項跟著換
        target = t["bridges"][0]["tracks"][0]["id"]
        fake.ui_event("select_target", trackId=target)
        assert client.portal.call(wait, lambda: (ui["assist"].get("target") or {}).get("id") == target
                                  and ui["assist"]["options"])
        opts = ui["assist"]["options"]
        assert ui["assist"]["target"]["phrases"]

        # 排程：最快的那個選項
        o = min(opts, key=lambda x: x["boundarySec"])
        fake.ui_event("launch", targetId=target, entrySec=o["entrySec"], boundarySec=o["boundarySec"])
        assert client.portal.call(wait, lambda: fake.armed is not None)
        deck = fake.armed["deck"]
        assert fake.decks[deck]["track"]["id"] == target
        assert fake.decks[deck]["pos"] == pytest.approx(o["entrySec"])

        async def run_until_launch():
            for _ in range(4000):
                fake.tick(0.25)
                if fake.decks[deck]["playing"]:
                    return True
            return False

        assert client.portal.call(run_until_launch)

        # 已經過了的邊界：Mixxx 介面上要顯示錯誤
        fake.ui_event("launch", targetId=target, entrySec=0.0, boundarySec=0.01)
        assert client.portal.call(wait, lambda: "message" in ui)
        assert "無法排程" in ui["message"]["text"]
        fake.transport.close()


def test_library_jobs_energy_and_structure(tmp_path, monkeypatch):
    """從介面按「分析能量」「分析段落」：只算缺的、可以停、算完會重新分群。"""
    import asyncio
    from backend import energy as en
    from backend import structure as st
    from backend.assist import StructureStore
    from backend.jobs import Jobs
    from backend.keys import parse_key
    from backend.library import Track
    from tests.synth import write_wav

    monkeypatch.setattr(en, "CACHE_FILE", tmp_path / "energy_cache.json")
    monkeypatch.setattr(st, "CACHE_FILE", tmp_path / "structure_cache.json")
    short = [("intro", 8), ("drop", 8), ("outro", 8)]
    tracks = []
    for i, (bpm, key) in enumerate([(124, "8A"), (128, "9A"), (126, "8B"), (174, "2A")]):
        path = str(tmp_path / f"t{i}.wav")
        write_wav(path, bpm=bpm, seed=i, sections=short)
        tracks.append(Track(id=f"mixxx:{i + 1}", title=f"t{i}", bpm=bpm, key=parse_key(key), location=path))
    tracks.append(Track(id="mixxx:9", title="gone", bpm=120, key=parse_key("8A"), location=str(tmp_path / "x.wav")))
    e = Engine(tracks, k=2)
    v0 = e.version
    store = StructureStore(demo=False)
    jobs = Jobs(e, store, demo=False)
    assert jobs.check() is None
    p = jobs.payload()
    assert p["energy"]["ready"] == 0 and p["energy"]["total"] == 4      # 找不到音檔的不算
    assert p["structure"]["total"] == 4

    async def scenario():
        lock = asyncio.Lock()
        notes = []
        finished = []

        async def notify():
            notes.append(jobs.payload())

        async def on_finished():
            e.refresh_features("energy")
            finished.append(True)

        await jobs.run_energy(lock=lock, notify=notify, on_finished=on_finished)
        assert all(t.energy is not None for t in tracks[:4])
        assert finished and e.version > v0 and e.last_event["type"] == "energy"
        assert "新算了 4 首" in jobs.energy.last_result
        # 第二次：全部都在快取裡，不用重算
        await jobs.run_energy(lock=lock, notify=notify, on_finished=on_finished)
        assert jobs.energy.total == 0 and len(finished) == 1

        done = asyncio.Event()

        async def structure_done():
            if not store.batch["running"]:
                done.set()

        worker = asyncio.create_task(store.worker(structure_done))
        await asyncio.sleep(0)
        assert jobs.start_structure() == 4
        await asyncio.wait_for(done.wait(), 120)
        worker.cancel()
        return jobs.payload()

    p = asyncio.run(scenario())
    assert p["energy"]["ready"] == 4
    assert p["structure"]["ready"] == 4 and p["structure"]["done"] == 4 and not p["structure"]["running"]
    assert jobs.start_structure() == 0                                   # 都分析過了


def test_structure_batch_can_be_stopped(tmp_path, monkeypatch):
    import asyncio
    from backend import structure as st
    from backend.assist import StructureStore
    from backend.keys import parse_key
    from backend.library import Track

    monkeypatch.setattr(st, "CACHE_FILE", tmp_path / "structure_cache.json")
    calls = []
    monkeypatch.setattr(st, "analyze_track", lambda t: calls.append(t.id) or {"phrases": [], "bpm": 120})
    tracks = []
    for i in range(5):
        path = tmp_path / f"t{i}.wav"
        path.write_bytes(b"x")
        tracks.append(Track(id=f"mixxx:{i}", title=f"t{i}", bpm=120, key=parse_key("8A"), location=str(path)))
    store = StructureStore(demo=False)
    store.librosa = True

    async def scenario():
        async def on_done():
            if store.batch["done"] == 2:
                store.stop_batch()
        worker = asyncio.create_task(store.worker(on_done))
        await asyncio.sleep(0)
        store.start_batch(tracks)
        store.request(tracks[4], priority=0)   # 表演中需要的歌先做
        for _ in range(50):
            await asyncio.sleep(0.02)
        worker.cancel()

    asyncio.run(scenario())
    assert calls[0] == "mixxx:4"
    assert len(calls) == 3 and not store.batch["running"]


def test_sync_tracks_after_mixxx_analysis():
    """Mixxx 分析完（BPM、調性、beatgrid 變了、多了新歌）→ 重新讀資料庫後更新並熱啟動。"""
    import copy
    lib = demo_library(40)
    e = Engine(copy.deepcopy(lib), k=3)
    v0 = e.version
    assert e.sync_tracks(copy.deepcopy(lib)) is False          # 沒變就不重新分群
    fresh = copy.deepcopy(lib)
    fresh[0].bpm = 174.0
    fresh[0].extra["grid_bpm"], fresh[0].extra["grid_first"] = 174.0, 0.12
    new = copy.deepcopy(lib[1])
    new.id, new.title = "demo:new", "new"
    fresh.append(new)
    energy0 = e.by_id[lib[0].id].energy
    assert e.sync_tracks(fresh) is True
    t = e.by_id[lib[0].id]
    assert t.bpm == 174.0 and t.extra["grid_first"] == 0.12 and t.energy == energy0
    assert "demo:new" in e.index and e.version > v0 and e.last_event["type"] == "sync"


def test_structure_batch_subset_and_results(tmp_path, monkeypatch):
    from backend import structure as st
    from backend.assist import StructureStore
    from backend.keys import parse_key
    from backend.library import Track

    monkeypatch.setattr(st, "CACHE_FILE", tmp_path / "structure_cache.json")
    store = StructureStore(demo=False)
    store.librosa = True
    tracks = []
    for i in range(3):
        path = tmp_path / f"t{i}.wav"
        path.write_bytes(b"x")
        tracks.append(Track(id=f"mixxx:{i}", title=f"t{i}", bpm=120, key=parse_key("8A"), location=str(path)))
    store.memo["mixxx:0"] = {"phrases": []}
    assert store.start_batch(tracks[:1]) == 0
    assert "已經分析過" in store.batch["result"]


def test_process_alive_and_installer_helpers():
    import os
    import subprocess
    import sys
    from backend.server import process_alive
    from tools import install

    assert process_alive(os.getpid())
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not process_alive(p.pid)
    new = install.new_files_in_patch()
    assert "src/kmeansdj/kmeansdjbridge.cpp" in new and "res/skins/LateNight/kmeansdj_rack.xml" in new
    assert "src/coreservices.cpp" not in new


# ------------------------------------------------------------ 曲風

def test_melspectrogram_matches_essentia():
    """前處理要和 Essentia 的 TensorflowInputMusiCNN 一模一樣，模型才判斷得準。"""
    from pathlib import Path
    from backend.genre import melspectrogram, patches

    data = np.load(Path(__file__).parent / "data" / "musicnn_ref.npz")
    mel = melspectrogram(data["y16"])
    assert mel.shape == data["ref"].shape
    assert np.abs(mel - data["ref"]).max() < 1e-3
    p = patches(np.zeros((1000, 96), np.float32))
    assert p.shape == (1 + (1000 - 128) // 62, 128, 96)


def _fake_style_model(tmp_path, favourite: int):
    """和 Discogs-EffNet 一樣的輸入輸出（[N,128,96] → 400 個風格分數 + 1280 維 embedding）。"""
    import json as _json
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    w = np.full((96, 400), -0.5, np.float32)
    w[:, favourite] = 0.5
    graph = helper.make_graph(
        [helper.make_node("ReduceMean", ["melspectrogram"], ["m"], axes=[1], keepdims=0),
         helper.make_node("MatMul", ["m", "W"], ["logits"]),
         helper.make_node("Sigmoid", ["logits"], ["activations"]),
         helper.make_node("MatMul", ["m", "E"], ["embeddings"])],
        "fake",
        [helper.make_tensor_value_info("melspectrogram", TensorProto.FLOAT, ["N", 128, 96])],
        [helper.make_tensor_value_info("embeddings", TensorProto.FLOAT, ["N", 1280]),
         helper.make_tensor_value_info("activations", TensorProto.FLOAT, ["N", 400])],
        [numpy_helper.from_array(w, "W"), numpy_helper.from_array(np.zeros((96, 1280), np.float32), "E")])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, tmp_path / "discogs-effnet-bsdynamic-1.onnx")
    labels = [f"Electronic---Style {i}" for i in range(400)]
    labels[favourite] = "Electronic---Future Jazz"
    (tmp_path / "discogs-effnet-bs64-1.json").write_text(_json.dumps({"classes": labels}))


def test_genre_job_musicbrainz_then_model(tmp_path, monkeypatch):
    pytest.importorskip("onnxruntime")
    pytest.importorskip("onnx")
    from backend import genre as gn
    from backend.keys import parse_key
    from backend.library import Track
    from tests.synth import write_wav

    monkeypatch.setattr(gn, "CACHE_FILE", tmp_path / "genre_cache.json")
    _fake_style_model(tmp_path, favourite=123)
    wav = str(tmp_path / "a.wav")
    write_wav(wav, bpm=124, seed=1, sections=[("intro", 8), ("drop", 8)])

    tracks = [
        Track(id="mixxx:1", title="a", artist="Snail's House,", album="Pixel Galaxy", location=wav, extra={"mixxx_id": 1}),
        Track(id="mixxx:2", title="b", artist="Snail's House", album="Pixel Galaxy", location=wav, extra={"mixxx_id": 2}),
        Track(id="mixxx:3", title="c", artist="Nobody Knows", album="?", location=wav, extra={"mixxx_id": 3}),
        Track(id="mixxx:4", title="d", artist="X", genre="Techno", location=wav, extra={"mixxx_id": 4}),
    ]
    for t in tracks:
        t.key, t.bpm = parse_key("8A"), 124.0
    calls = []

    def fetch(path, params):
        calls.append(path)
        if path == "release-group/":
            if "Pixel Galaxy" in params["query"]:
                return {"release-groups": [{"id": "rg1", "score": 100}]}
            return {"release-groups": []}
        if path == "release-group/rg1":
            return {"genres": [{"name": "electronic", "count": 1}, {"name": "future bass", "count": 3}]}
        if path == "artist/":
            return {"artists": []}
        raise AssertionError(path)

    job = gn.GenreJob()
    results = []
    counts = job.run(tracks, lambda: None, lambda t, g, s: results.append((t.id, g, s)),
                     fetch=fetch, model=gn.StyleModel(tmp_path))
    assert ("mixxx:1", "Future Bass", "musicbrainz") in results
    assert ("mixxx:2", "Future Bass", "musicbrainz") in results          # 同一張專輯只查一次
    assert ("mixxx:3", "Future Jazz", "model") in results                # 網路查不到 → 聲音模型
    assert all(r[0] != "mixxx:4" for r in results)                       # 已經有曲風的不動
    assert calls.count("release-group/rg1") == 1
    assert counts["musicbrainz"] == 2 and counts["model"] == 1 and job.total == 3
    # 第二次：全部從快取來，不再上網、不再跑模型
    calls.clear()
    for t in tracks[:3]:
        t.genre = ""
    counts2 = job.run(tracks, lambda: None, lambda *a: None, fetch=fetch, model=object())
    assert calls == [] and counts2["musicbrainz"] == 2 and counts2["model"] == 1


def test_genre_job_network_down_uses_model_only(tmp_path, monkeypatch):
    pytest.importorskip("onnxruntime")
    pytest.importorskip("onnx")
    from backend import genre as gn
    from backend.library import Track
    from tests.synth import write_wav

    monkeypatch.setattr(gn, "CACHE_FILE", tmp_path / "genre_cache.json")
    _fake_style_model(tmp_path, favourite=7)
    wav = str(tmp_path / "a.wav")
    write_wav(wav, bpm=124, seed=1, sections=[("intro", 8), ("drop", 8)])
    tracks = [Track(id=f"mixxx:{i}", title=str(i), artist="A", album="B", location=wav) for i in range(3)]
    tries = []

    def fetch(path, params):
        tries.append(path)
        raise OSError("no network")

    counts = gn.GenreJob().run(tracks, lambda: None, lambda *a: None, fetch=fetch, model=gn.StyleModel(tmp_path))
    assert len(tries) == 1 and counts["model"] == 3                      # 連不上一次就不再試
    assert gn.load_cache() and not any(k.startswith("mb:") for k in gn.load_cache())


def test_nice_genre_names():
    from backend.genre import nice_genre
    assert nice_genre("future bass") == "Future Bass"
    assert nice_genre("Electronic---Drum n Bass") == "Drum n Bass"
    assert nice_genre("edm") == "EDM"
    assert nice_genre("drum and bass") == "Drum and Bass"


def test_settings_clean_converts_and_clamps():
    from backend import settings as st

    assert st.clean(None) == st.DEFAULTS
    s = st.clean({
        "auto_k_min": "5", "auto_k_max": "3",      # max 小於 min → 跟著 min
        "rec_same": "999", "max_options": "0",     # 超出範圍 → 夾住
        "sync_playlist": "0", "arm_sync": "1",
        "genre_min_score": "0.35", "min_lead_beats": "abc",  # 壞值 → 預設
        "unknown": 7,
    })
    assert s["auto_k_min"] == 5 and s["auto_k_max"] == 5
    assert s["rec_same"] == 50 and s["max_options"] == 1
    assert s["sync_playlist"] is False and s["arm_sync"] is True
    assert abs(s["genre_min_score"] - 0.35) < 1e-9
    assert s["min_lead_beats"] == st.DEFAULTS["min_lead_beats"]
    assert "unknown" not in s


def test_settings_apply_reaches_modules():
    from types import SimpleNamespace
    from backend import engine as eng, genre as gn, mixxx_ui as mui, server as srv
    from backend import settings as st

    saved = (eng.AUTO_K_MIN, eng.AUTO_K_MAX, eng.AUTO_TRACKS_PER_CLUSTER, mui.TREE_SAME,
             mui.TREE_PER_CLUSTER, srv.PLAYLIST_SAME, srv.PLAYLIST_BRIDGES, gn.MIN_ACTIVATION)
    try:
        assistant = SimpleNamespace()
        jobs = SimpleNamespace()
        s = st.clean({"auto_k_min": 4, "auto_k_max": 7, "rec_same": 9, "sync_playlist": "0",
                      "arm_sync": 0, "max_options": 3, "genre_model": 0, "genre_min_score": 0.2})
        st.apply(s, assistant=assistant, jobs=jobs)
        assert (eng.AUTO_K_MIN, eng.AUTO_K_MAX, mui.TREE_SAME) == (4, 7, 9)
        assert srv.PLAYLIST_SAME == 0 and srv.PLAYLIST_BRIDGES == 0
        assert assistant.arm_sync is False and assistant.max_options == 3
        assert jobs.genre_use_model is False and jobs.genre_use_network is True
        assert abs(gn.MIN_ACTIVATION - 0.2) < 1e-9
    finally:
        (eng.AUTO_K_MIN, eng.AUTO_K_MAX, eng.AUTO_TRACKS_PER_CLUSTER, mui.TREE_SAME,
         mui.TREE_PER_CLUSTER, srv.PLAYLIST_SAME, srv.PLAYLIST_BRIDGES, gn.MIN_ACTIVATION) = saved
