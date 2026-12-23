"""曲庫來源：Mixxx 的 SQLite 資料庫，或示範資料。"""
from __future__ import annotations

import os
import platform
import random
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from .keys import CamelotKey, camelot_from_mixxx_key_id, parse_key


@dataclass
class Track:
    id: str
    title: str
    artist: str = ""
    bpm: float = 0.0
    key: CamelotKey | None = None
    energy: float | None = None
    genre: str = ""
    album: str = ""
    duration: float = 0.0
    location: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def analyzable(self) -> bool:
        """有 BPM 和調性才能放進空間；能量缺的話用預設值。"""
        return self.key is not None and self.bpm > 0

    @property
    def energy_or_default(self) -> float:
        return 0.5 if self.energy is None else float(self.energy)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "artist": self.artist,
            "bpm": round(self.bpm, 2),
            "key": self.key.code if self.key else None,
            "keyName": self.key.name if self.key else None,
            "camelot": self.key.number if self.key else None,
            "minor": self.key.minor if self.key else None,
            "energy": None if self.energy is None else round(float(self.energy), 3),
            "energyMissing": self.energy is None,
            "genre": self.genre,
            "duration": round(self.duration, 1),
        }


# ---------------------------------------------------------------- Mixxx

def default_mixxx_db_paths() -> list[Path]:
    home = Path.home()
    system = platform.system()
    cands: list[Path] = []
    if system == "Windows":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            cands.append(Path(local) / "Mixxx" / "mixxxdb.sqlite")
    elif system == "Darwin":
        cands.append(home / "Library/Containers/org.mixxx.mixxx/Data/Library/Application Support/Mixxx/mixxxdb.sqlite")
        cands.append(home / "Library/Application Support/Mixxx/mixxxdb.sqlite")
    else:
        cands.append(home / ".mixxx/mixxxdb.sqlite")
        cands.append(home / ".local/share/mixxx/mixxxdb.sqlite")
    return cands


def find_mixxx_db() -> Path | None:
    for p in default_mixxx_db_paths():
        if p.is_file():
            return p
    return None


def _connect_ro(db_path: Path) -> sqlite3.Connection:
    # 唯讀開啟：Mixxx 執行中也可以讀，而且保證不會改到它的資料
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=2.0)
    conn.row_factory = sqlite3.Row
    return conn


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}


def load_mixxx(db_path: str | Path) -> list[Track]:
    """讀 Mixxx 曲庫裡已分析過的曲目（BPM、調性）。"""
    conn = _connect_ro(Path(db_path))
    try:
        lib_cols = _columns(conn, "library")
        want = [c for c in ("id", "artist", "title", "album", "genre", "bpm", "key", "key_id",
                            "duration", "location", "mixxx_deleted",
                            "beats", "beats_version", "samplerate") if c in lib_cols]
        sel = ", ".join(f"l.{c}" for c in want)
        has_loc = "location" in lib_cols and _columns(conn, "track_locations")
        if has_loc:
            sql = f"SELECT {sel}, tl.location AS path FROM library l LEFT JOIN track_locations tl ON l.location = tl.id"
        else:
            sql = f"SELECT {sel} FROM library l"
        if "mixxx_deleted" in lib_cols:
            sql += " WHERE COALESCE(l.mixxx_deleted, 0) = 0"
        tracks: list[Track] = []
        for row in conn.execute(sql):
            row = dict(row)
            key = camelot_from_mixxx_key_id(row.get("key_id")) or parse_key(row.get("key"))
            extra = {"mixxx_id": row["id"]}
            from .structure import decode_mixxx_beats  # 延遲匯入，避免循環
            grid = decode_mixxx_beats(row.get("beats_version"), row.get("beats"), row.get("samplerate"))
            if grid:
                extra["grid_bpm"], extra["grid_first"] = grid
            title = row.get("title") or Path(row.get("path") or "").stem or f"track {row['id']}"
            tracks.append(Track(
                id=f"mixxx:{row['id']}",
                title=title,
                artist=row.get("artist") or "",
                bpm=float(row.get("bpm") or 0.0),
                key=key,
                genre=row.get("genre") or "",
                album=row.get("album") or "",
                duration=float(row.get("duration") or 0.0),
                location=row.get("path") or "",
                extra=extra,
            ))
        return tracks
    finally:
        conn.close()


# ---------------------------------------------------------------- 示範資料

# (風格, BPM 範圍, 能量範圍, 小調機率)
DEMO_STYLES = [
    ("Deep house", (118, 124), (0.25, 0.50), 0.7),
    ("Tech house", (124, 128), (0.50, 0.75), 0.7),
    ("Techno", (128, 138), (0.65, 0.95), 0.85),
    ("Drum and bass", (170, 176), (0.70, 1.00), 0.8),
    ("Hip hop", (85, 98), (0.35, 0.65), 0.6),
    ("Disco", (112, 120), (0.45, 0.70), 0.3),
    ("Downtempo", (90, 110), (0.05, 0.30), 0.6),
    ("Dubstep", (138, 142), (0.70, 0.95), 0.85),
]


def _demo_track(rng: random.Random, idx: int, style=None) -> Track:
    name, (b0, b1), (e0, e1), p_minor = style or rng.choice(DEMO_STYLES)
    minor = rng.random() < p_minor
    # 風格內的調性略為集中，讓示範資料更像真實曲庫
    base = {"Deep house": 8, "Tech house": 6, "Techno": 5, "Drum and bass": 10,
            "Hip hop": 2, "Disco": 11, "Downtempo": 9, "Dubstep": 4}[name]
    number = (base - 1 + round(rng.gauss(0, 1.6))) % 12 + 1
    bpm = round(rng.uniform(b0, b1) * 2) / 2
    energy = min(1.0, max(0.0, rng.uniform(e0, e1) + rng.gauss(0, 0.04)))
    return Track(
        id=f"demo:{idx}",
        title=f"Demo {name.lower()} {idx:03d}",
        artist="Demo artist",
        bpm=bpm,
        key=CamelotKey(number, minor),
        energy=round(energy, 3),
        genre=name,
        duration=round(rng.uniform(180, 420), 1),
    )


def demo_library(n: int = 160, seed: int = 7) -> list[Track]:
    rng = random.Random(seed)
    return [_demo_track(rng, i + 1) for i in range(n)]


class DemoTrackFactory:
    """「中途加歌」示範用：每次產生一首新的示範曲目。"""

    def __init__(self, start_idx: int, seed: int = 99):
        self.idx = start_idx
        self.rng = random.Random(seed)

    def make(self, style_name: str | None = None) -> Track:
        self.idx += 1
        style = None
        if style_name:
            style = next((s for s in DEMO_STYLES if s[0].lower() == style_name.lower()), None)
        return _demo_track(self.rng, self.idx, style)
