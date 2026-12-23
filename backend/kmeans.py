"""手寫 k-means（Lloyd 演算法），只用 numpy。

除了分群結果，也記錄每一步的過程，前端用來播放動畫：
    assign 步驟：每個點指派給最近的中心   c_i = argmin_j ||x_i - μ_j||²
    update 步驟：中心移到所屬點的平均     μ_j = mean{x_i : c_i = j}
目標函數  J = Σ_i ||x_i - μ_{c_i}||²  在每一步都不會上升。
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import linear_sum_assignment


@dataclass
class Frame:
    kind: str                # "init" | "assign" | "update"
    centroids: np.ndarray    # (k, d)
    labels: np.ndarray | None
    inertia: float | None

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "centroids": np.round(self.centroids, 4).tolist(),
            "labels": None if self.labels is None else self.labels.tolist(),
            "inertia": None if self.inertia is None else round(float(self.inertia), 5),
        }


@dataclass
class KMeansResult:
    centroids: np.ndarray
    labels: np.ndarray
    inertia: float
    n_iter: int
    converged: bool
    history: list[Frame] = field(default_factory=list)


def sq_dist(X: np.ndarray, C: np.ndarray) -> np.ndarray:
    """(N, d) 與 (k, d) 之間的平方歐氏距離矩陣 (N, k)。"""
    return ((X[:, None, :] - C[None, :, :]) ** 2).sum(axis=2)


def inertia_of(X: np.ndarray, C: np.ndarray, labels: np.ndarray) -> float:
    return float(((X - C[labels]) ** 2).sum())


def kmeans_pp_init(X: np.ndarray, k: int, rng: np.random.Generator) -> np.ndarray:
    """k-means++：第一個中心隨機，之後依「到最近中心距離²」的比例抽樣，讓中心分散。"""
    n = len(X)
    centers = [X[rng.integers(n)]]
    d2 = ((X - centers[0]) ** 2).sum(axis=1)
    for _ in range(1, k):
        total = d2.sum()
        if total <= 0:
            idx = rng.integers(n)
        else:
            idx = rng.choice(n, p=d2 / total)
        centers.append(X[idx])
        d2 = np.minimum(d2, ((X - X[idx]) ** 2).sum(axis=1))
    return np.array(centers, dtype=float)


def lloyd(X: np.ndarray, init: np.ndarray, max_iter: int = 100, tol: float = 1e-7,
          record: bool = True) -> KMeansResult:
    C = np.array(init, dtype=float).copy()
    k = len(C)
    history: list[Frame] = [Frame("init", C.copy(), None, None)] if record else []
    labels = np.zeros(len(X), dtype=int)
    converged = False
    it = 0
    for it in range(1, max_iter + 1):
        # assign
        D = sq_dist(X, C)
        new_labels = D.argmin(axis=1)
        if record:
            history.append(Frame("assign", C.copy(), new_labels.copy(), inertia_of(X, C, new_labels)))
        # update
        newC = C.copy()
        for j in range(k):
            members = new_labels == j
            if members.any():
                newC[j] = X[members].mean(axis=0)
            else:
                # 空群：搬到目前離自己中心最遠的點，避免中心消失
                far = D[np.arange(len(X)), new_labels].argmax()
                newC[j] = X[far]
                new_labels[far] = j
        shift = float(((newC - C) ** 2).sum())
        same = it > 1 and np.array_equal(new_labels, labels)
        C, labels = newC, new_labels
        if record:
            history.append(Frame("update", C.copy(), labels.copy(), inertia_of(X, C, labels)))
        if same or shift <= tol:
            converged = True
            break
    return KMeansResult(C, labels, inertia_of(X, C, labels), it, converged, history)


def fit(X: np.ndarray, k: int, n_init: int = 6, seed: int | None = 0,
        max_iter: int = 100) -> KMeansResult:
    """冷啟動：跑 n_init 次 k-means++，取 J 最小的那次。"""
    k = max(1, min(k, len(X)))
    rng = np.random.default_rng(seed)
    best: KMeansResult | None = None
    for _ in range(n_init):
        res = lloyd(X, kmeans_pp_init(X, k, rng), max_iter=max_iter)
        if best is None or res.inertia < best.inertia - 1e-12:
            best = res
    assert best is not None
    return best


def fit_warm(X: np.ndarray, prev_centroids: np.ndarray, max_iter: int = 100) -> KMeansResult:
    """熱啟動：用上一輪的中心當初始值。加一首歌時通常只要幾次迭代就收斂，群也不會大搬家。"""
    k = min(len(prev_centroids), len(X))
    return lloyd(X, prev_centroids[:k], max_iter=max_iter)


def align_colors(prev_centroids: np.ndarray | None, prev_colors: list[int] | None,
                 new_centroids: np.ndarray) -> list[int]:
    """用匈牙利演算法把新中心配對到舊中心，沿用舊的顏色編號，避免重新分群後顏色亂跳。

    k 變大時，多出來的群拿還沒用過的最小編號；k 變小時，只保留配對到的舊編號。
    """
    k = len(new_centroids)
    if prev_centroids is None or prev_colors is None or len(prev_centroids) == 0:
        return list(range(k))
    cost = sq_dist(new_centroids, prev_centroids)  # (k_new, k_old)
    rows, cols = linear_sum_assignment(cost)
    colors = [-1] * k
    for r, c in zip(rows, cols):
        colors[r] = prev_colors[c]
    used = set(c for c in colors if c >= 0)
    nxt = 0
    for i in range(k):
        if colors[i] < 0:
            while nxt in used:
                nxt += 1
            colors[i] = nxt
            used.add(nxt)
    return colors


def silhouette(X: np.ndarray, labels: np.ndarray, max_points: int = 1500,
               seed: int = 0) -> float | None:
    """平均輪廓係數，介於 -1 和 1，越大代表群分得越開。

        a(i) = 點 i 到同群其他點的平均距離
        b(i) = 點 i 到「最近的其他群」所有點的平均距離
        s(i) = (b - a) / max(a, b)

    用矩陣一次算完所有點對每一群的平均距離，不用逐點迴圈。
    """
    uniq = np.unique(labels)
    if len(uniq) < 2 or len(X) < 3:
        return None
    idx = np.arange(len(X))
    if len(X) > max_points:
        idx = np.random.default_rng(seed).choice(len(X), max_points, replace=False)
    Xs, ls = X[idx], labels[idx]
    D = np.sqrt(np.maximum(sq_dist(Xs, Xs), 0.0))
    clusters = np.unique(ls)
    onehot = (ls[:, None] == clusters[None, :]).astype(float)      # (m, c)
    sizes = onehot.sum(axis=0)                                       # (c,)
    sums = D @ onehot                                                # 每個點到每一群的距離總和
    own = np.searchsorted(clusters, ls)
    own_size = sizes[own]
    with np.errstate(divide="ignore", invalid="ignore"):
        a = sums[np.arange(len(ls)), own] / np.maximum(own_size - 1, 1)   # 自己到自己的距離是 0，所以分母減 1
        mean_other = sums / sizes[None, :]
    mean_other[np.arange(len(ls)), own] = np.inf
    b = mean_other.min(axis=1)
    denom = np.maximum(a, b)
    s = np.where((own_size > 1) & (denom > 0), (b - a) / np.where(denom > 0, denom, 1), 0.0)
    return float(s.mean())


def sweep_k(X: np.ndarray, k_values, seed: int = 0) -> list[dict]:
    """手肘法與輪廓係數：不同 k 的 J 和 silhouette。"""
    out = []
    for k in k_values:
        if k > len(X):
            break
        res = fit(X, k, n_init=3, seed=seed, max_iter=60)
        out.append({
            "k": int(k),
            "inertia": round(res.inertia, 4),
            "silhouette": None if k < 2 else round(silhouette(X, res.labels) or 0.0, 4),
        })
    return out


def elbow_k(sweep: list[dict]) -> int | None:
    """手肘點（Kneedle 的簡化版）：把 J 對 k 的曲線正規化到 [0, 1]，
    找離「頭尾連線」最遠的那個 k，也就是 J 開始降不太下去的轉折點。"""
    pts = [(d["k"], d["inertia"]) for d in sweep]
    if len(pts) < 3:
        return None
    ks = np.array([p[0] for p in pts], float)
    js = np.array([p[1] for p in pts], float)
    kn = (ks - ks[0]) / (ks[-1] - ks[0])
    jn = (js - js.min()) / ((js.max() - js.min()) or 1.0)
    # 頭尾連線：(0, jn[0]) → (1, jn[-1])；J 是遞減的凸曲線，曲線在連線下方
    line = jn[0] + (jn[-1] - jn[0]) * kn
    gap = line - jn
    return int(ks[int(gap.argmax())])


def choose_k(sweep: list[dict], k_min: int, k_max: int, tol: float = 0.02) -> dict | None:
    """自動選 k：在 [k_min, k_max] 裡找輪廓係數最高的；
    分數和最高分差不到 tol 的 k 都算「一樣好」，取其中最小的（群越少越好用）。"""
    cands = [d for d in sweep if k_min <= d["k"] <= k_max and d.get("silhouette") is not None]
    if not cands:
        return None
    best = max(d["silhouette"] for d in cands)
    chosen = min(d["k"] for d in cands if d["silhouette"] >= best - tol)
    chosen_s = next(d["silhouette"] for d in cands if d["k"] == chosen)
    best_k = next(d["k"] for d in cands if d["silhouette"] == best)
    return {
        "k": chosen,
        "silhouette": chosen_s,
        "bestK": best_k,
        "bestSilhouette": best,
        "elbowK": elbow_k(sweep),
        "range": [k_min, k_max],
        "tol": tol,
    }
