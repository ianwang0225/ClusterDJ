"""系統狀態：曲庫、空間、分群、正在播的歌、推薦。"""
from __future__ import annotations

import math
import time

import numpy as np

from . import kmeans as km
from .keys import camelot_delta
from .library import Track
from .naming import name_clusters
from .space import SpaceParams, embed

AUTO_K_MIN = 3        # 自動選 k 的範圍下限
AUTO_K_MAX = 10       # 上限
AUTO_TRACKS_PER_CLUSTER = 20  # 每群平均至少這麼多首，才夠在群內接一個小時左右
AUTO_K_TOL = 0.02     # 輪廓係數差距在這之內就算一樣好，取比較小的 k


class Engine:
    def __init__(self, tracks: list[Track], k: int = 6, params: SpaceParams | None = None,
                 seed: int = 0):
        self.params = params or SpaceParams()
        self.k = k
        self.seed = seed
        self.tracks: list[Track] = []
        self.by_id: dict[str, Track] = {}
        self.active: list[Track] = []
        self.X = np.zeros((0, 3))
        self.result: km.KMeansResult | None = None
        self.colors: list[int] = []
        self.now_playing: str | None = None
        self.played: list[str] = []
        self.last_event: dict = {}
        self.version = 0
        self._sweep_cache: tuple[int, list[dict]] | None = None
        self.auto_k = False
        self.auto_info: dict | None = None
        self._add(tracks)
        self._embed()
        self._fit_cold(reason="init")

    # ------------------------------------------------------------ 內部

    def _add(self, tracks: list[Track]) -> list[Track]:
        added = []
        for t in tracks:
            if t.id in self.by_id:
                continue
            self.tracks.append(t)
            self.by_id[t.id] = t
            added.append(t)
        self.active = [t for t in self.tracks if t.analyzable]
        return added

    def _embed(self) -> None:
        self.X = embed(self.active, self.params) if self.active else np.zeros((0, 3))
        self.index = {t.id: i for i, t in enumerate(self.active)}

    def _commit(self, res: km.KMeansResult, event: dict) -> None:
        prev_c = self.result.centroids if self.result is not None else None
        prev_colors = self.colors or None
        self.colors = km.align_colors(prev_c, prev_colors, res.centroids)
        self.result = res
        self.k = len(res.centroids)
        self.version += 1
        self._sweep_cache = None
        event.update({
            "time": time.time(),
            "iterations": res.n_iter,
            "inertia": round(res.inertia, 4),
        })
        self.last_event = event

    def _fit_cold(self, reason: str) -> None:
        if len(self.X) == 0:
            self.result, self.colors = None, []
            return
        self.seed += 1
        res = km.fit(self.X, self.k, seed=self.seed)
        self._commit(res, {"type": reason, "mode": "cold"})

    def _snapshot(self) -> tuple[list[str], list[int]]:
        """加歌前的狀態：(曲目 id 順序, 每首的顏色編號)。"""
        return [t.id for t in self.active], self._color_labels()

    def _fit_warm(self, reason: str, before: tuple[list[str], list[int]] | None = None) -> None:
        if len(self.X) == 0:
            return
        if self.result is None or len(self.result.centroids) != self.k:
            self._fit_cold(reason)
            return
        compare = before is not None and len(before[1]) > 0
        res = km.fit_warm(self.X, self.result.centroids)
        event = {"type": reason, "mode": "warm"}
        if compare:
            old_ids, old_labels = before
            # 對照組：同樣的資料從頭冷啟動，看看有多少首歌的群「被換掉」
            cold = km.fit(self.X, self.k, seed=self.seed + 1000)
            event["coldIterations"] = cold.n_iter
            event["coldInertia"] = round(cold.inertia, 4)
            prev_c, prev_colors = self.result.centroids, self.colors
            warm_colors = km.align_colors(prev_c, prev_colors, res.centroids)
            pos = {tid: i for i, tid in enumerate(old_ids)}
            changed_warm = changed_cold_raw = changed_cold_aligned = 0
            cold_aligned = km.align_colors(prev_c, prev_colors, cold.centroids)
            for t in self.active:
                if t.id not in pos:
                    continue
                before = old_labels[pos[t.id]]
                i = self.index[t.id]
                changed_warm += warm_colors[res.labels[i]] != before
                changed_cold_raw += int(cold.labels[i]) != before
                changed_cold_aligned += cold_aligned[cold.labels[i]] != before
            event.update({
                "changedWarm": int(changed_warm),
                "changedColdRaw": int(changed_cold_raw),
                "changedColdAligned": int(changed_cold_aligned),
            })
        self._commit(res, event)

    def _color_labels(self) -> list[int]:
        if self.result is None:
            return []
        return [self.colors[l] for l in self.result.labels]

    # ------------------------------------------------------------ 操作

    def add_tracks(self, tracks: list[Track], compare: bool = True) -> list[Track]:
        before = self._snapshot() if compare else None
        added = [t for t in self._add(tracks) if t.analyzable]
        if not added:
            return []
        self._embed()
        self._fit_warm("add", before=before)
        added_ids = [t.id for t in added]
        if self.auto_k:
            event = self.last_event  # 熱啟動的比較數據
            self._apply_auto_k("add", hysteresis=True)
            event.update({k: v for k, v in self.last_event.items() if k in ("autoK", "autoKChanged")})
            self.last_event = event
        self.last_event["added"] = added_ids
        return added

    def set_k(self, k: int, manual: bool = True) -> None:
        if manual:
            self.auto_k = False  # 手動指定 k 就關掉自動模式
        self.k = max(1, min(int(k), max(1, len(self.active))))
        self._fit_cold("set_k")

    # ------------------------------------------------------------ 自動選 k

    def auto_k_range(self) -> tuple[int, int]:
        n = len(self.active)
        hi = min(AUTO_K_MAX, max(AUTO_K_MIN, n // AUTO_TRACKS_PER_CLUSTER), max(2, n - 1))
        lo = min(AUTO_K_MIN, hi)
        return max(2, lo), max(2, hi)

    def evaluate_k(self) -> dict | None:
        """對範圍內每個 k 跑 k-means，算輪廓係數，回傳選擇結果（不改變目前分群）。"""
        if len(self.X) < 6:
            return None
        lo, hi = self.auto_k_range()
        data = km.sweep_k(self.X, range(1, hi + 1), seed=self.seed)
        info = km.choose_k(data, lo, hi, AUTO_K_TOL)
        if info is not None:
            cur = next((d for d in data if d["k"] == self.k), None)
            info["currentSilhouette"] = cur["silhouette"] if cur else None
        return info

    def set_auto_k(self, enabled: bool) -> None:
        self.auto_k = bool(enabled)
        if self.auto_k:
            self._apply_auto_k("auto_k", hysteresis=False)
        else:
            self.version += 1

    def _apply_auto_k(self, reason: str, hysteresis: bool) -> None:
        """hysteresis=True（加歌、調權重之後）：新的 k 要明顯比較好才換，避免 k 跳來跳去。"""
        info = self.evaluate_k()
        self.auto_info = info
        if info is None:
            self.version += 1
            return
        target = info["k"]
        if hysteresis and target != self.k:
            cur_s = info.get("currentSilhouette")
            if cur_s is not None and info["silhouette"] < cur_s + AUTO_K_TOL:
                target = self.k
                info["kept"] = True
        if target != self.k:
            old_k = self.k
            self.k = target
            self._fit_cold(reason)
            self.last_event["autoKChanged"] = [old_k, target]
        else:
            self.version += 1
        self.last_event["autoK"] = info

    def set_params(self, data: dict) -> None:
        self.params.update(data)
        self._embed()
        self._fit_warm("params")
        if self.auto_k:
            self._apply_auto_k("params", hysteresis=True)

    def sync_tracks(self, fresh: list[Track]) -> bool:
        """用重新讀取的 Mixxx 曲庫更新曲目（Mixxx 剛分析完 BPM、調性、beatgrid），
        並加入新歌。能量保留。有變動就熱啟動重新分群，回傳是否有變動。"""
        changed = False
        new = []
        grid_keys = ("grid_bpm", "grid_first")
        for f in fresh:
            t = self.by_id.get(f.id)
            if t is None:
                new.append(f)
                continue
            # 曲風、專輯只影響群的名稱，不用重新分群
            t.genre, t.album = f.genre, f.album
            before = (t.bpm, t.key, t.location, tuple(t.extra.get(k) for k in grid_keys))
            after = (f.bpm, f.key, f.location, tuple(f.extra.get(k) for k in grid_keys))
            if before != after:
                t.bpm, t.key, t.location = f.bpm, f.key, f.location
                t.title, t.artist, t.genre, t.duration = f.title, f.artist, f.genre, f.duration
                for k in grid_keys:
                    if k in f.extra:
                        t.extra[k] = f.extra[k]
                    else:
                        t.extra.pop(k, None)
                changed = True
        if new:
            self._add(new)
        self.active = [t for t in self.tracks if t.analyzable]
        if not (changed or new):
            return False
        self._embed()
        self._fit_warm("sync")
        if self.auto_k:
            self._apply_auto_k("sync", hysteresis=True)
        return True

    def refresh_features(self, reason: str = "energy") -> None:
        """曲目的能量等特徵改變後：重新映射到空間，用熱啟動重新分群。"""
        self._embed()
        self._fit_warm(reason)
        if self.auto_k:
            self._apply_auto_k(reason, hysteresis=True)

    def rerun(self) -> None:
        self._fit_cold("rerun")

    def set_now_playing(self, track_id: str | None) -> None:
        if track_id is not None and track_id not in self.by_id:
            raise KeyError(track_id)
        if track_id == self.now_playing:
            return
        self.now_playing = track_id
        if track_id:
            self.played.append(track_id)
        self.version += 1

    # ------------------------------------------------------------ 推薦

    def _describe(self, cur: Track, cand: Track, dist: float) -> dict:
        i = self.index[cand.id]
        return {
            "id": cand.id,
            "title": cand.title,
            "artist": cand.artist,
            "key": cand.key.code,
            "bpm": cand.bpm,
            "energy": None if cand.energy is None else round(cand.energy, 3),
            "distance": round(dist, 3),
            "deltaKey": camelot_delta(cand.key.number, cur.key.number),
            "sameMode": cand.key.minor == cur.key.minor,
            "deltaBpmPct": round(100 * (cand.bpm / cur.bpm - 1), 1) if cur.bpm else None,
            "deltaEnergy": round(cand.energy_or_default - cur.energy_or_default, 3),
            "color": self.colors[self.result.labels[i]],
            "played": cand.id in self.played,
        }

    def recommend(self, track_id: str | None = None, n_same: int = 5, n_bridge: int = 3) -> dict | None:
        """群內：同一群裡最近的歌（維持氛圍）。跨群：往其他群走時最好的「橋」。"""
        tid = track_id or self.now_playing
        if not tid or self.result is None or tid not in self.index:
            return None
        cur = self.by_id[tid]
        i0 = self.index[tid]
        x0 = self.X[i0]
        labels = self.result.labels
        my = labels[i0]
        d = np.sqrt(((self.X - x0) ** 2).sum(axis=1))
        played = set(self.played)

        same = [i for i in np.argsort(d)
                if i != i0 and labels[i] == my and self.active[i].id not in played]
        same_out = [self._describe(cur, self.active[i], float(d[i])) for i in same[:n_same]]

        C = self.result.centroids
        cdist = np.sqrt(((C - x0) ** 2).sum(axis=1))
        bridges = []
        for j in np.argsort(cdist):
            if j == my:
                continue
            members = [i for i in np.where(labels == j)[0] if self.active[i].id not in played]
            if not members:
                continue
            best = min(members, key=lambda i: d[i])
            item = self._describe(cur, self.active[best], float(d[best]))
            item["toCluster"] = self.colors[j]
            item["centroidDistance"] = round(float(cdist[j]), 3)
            bridges.append(item)
            if len(bridges) >= n_bridge:
                break
        return {"current": tid, "cluster": self.colors[my], "sameCluster": same_out, "bridges": bridges}

    # ------------------------------------------------------------ 輸出

    def sweep(self, k_max: int = 12) -> list[dict]:
        if self._sweep_cache and self._sweep_cache[0] == self.version:
            return self._sweep_cache[1]
        if len(self.X) < 3:
            return []
        data = km.sweep_k(self.X, range(1, min(k_max, len(self.X)) + 1), seed=self.seed)
        self._sweep_cache = (self.version, data)
        return data

    def state(self, include_history: bool = True) -> dict:
        res = self.result
        tracks_out = []
        for t in self.tracks:
            d = t.to_dict()
            if t.id in self.index and res is not None:
                i = self.index[t.id]
                d["pos"] = [round(float(v), 4) for v in self.X[i]]
                d["cluster"] = int(res.labels[i])
                d["color"] = self.colors[res.labels[i]]
            else:
                d["pos"] = None
            tracks_out.append(d)
        centroids = []
        names = name_clusters(self.active, res.labels, len(res.centroids)) if res is not None else []
        if res is not None:
            sizes = np.bincount(res.labels, minlength=len(res.centroids))
            for j, c in enumerate(res.centroids):
                members = [self.active[i] for i in np.where(res.labels == j)[0]]
                bpms = [m.bpm for m in members]
                energies = [m.energy_or_default for m in members]
                # 群的「平均調性」：角度用向量平均（環狀資料不能直接平均編號）
                ang = math.atan2(c[1], c[0]) % (2 * math.pi)
                centroids.append({
                    "index": j,
                    "color": self.colors[j],
                    "pos": [round(float(v), 4) for v in c],
                    "size": int(sizes[j]),
                    "bpmMedian": round(float(np.median(bpms)), 1) if bpms else None,
                    "energyMean": round(float(np.mean(energies)), 3) if energies else None,
                    "camelotMean": round(ang / (2 * math.pi) * 12, 2) or 12.0,
                    "name": names[j]["name"],
                    "subtitle": names[j]["subtitle"],
                    "tags": names[j]["tags"],
                })
        return {
            "version": self.version,
            "k": self.k,
            "params": self.params.to_dict(),
            "tracks": tracks_out,
            "activeCount": len(self.active),
            "unanalyzedCount": len(self.tracks) - len(self.active),
            "centroids": centroids,
            "inertia": None if res is None else round(res.inertia, 4),
            "iterations": None if res is None else res.n_iter,
            "silhouette": None if res is None else (lambda s: None if s is None else round(s, 4))(
                km.silhouette(self.X, res.labels)),
            "history": [f.to_dict() for f in res.history] if (res is not None and include_history) else [],
            "colorsByIndex": self.colors,
            "historyOrder": [t.id for t in self.active],
            "nowPlaying": self.now_playing,
            "played": self.played[-50:],
            "recommend": self.recommend(),
            "lastEvent": self.last_event,
            "autoK": {
                "enabled": self.auto_k,
                "range": list(self.auto_k_range()),
                "tol": AUTO_K_TOL,
                "tracksPerCluster": AUTO_TRACKS_PER_CLUSTER,
                "info": self.auto_info,
            },
        }
