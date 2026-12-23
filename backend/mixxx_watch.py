"""（實驗性）不改 Mixxx 原始碼，用輪詢資料庫的方式取得新曲目與正在播的歌。

- 新曲目：library 表的最大 id 變大，代表 Mixxx 加入並分析了新歌
- 正在播：Mixxx 的播放歷史（Playlists.hidden = 2）最新的一筆

限制：Mixxx 要在歌「算是播放過」之後才寫入歷史，會比實際換歌晚一點；
真正即時的通知要等下一階段的 C++ patch。
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .library import _columns, _connect_ro

HISTORY_PLAYLIST_TYPE = 2  # Mixxx 的 PLHT_SET_LOG


class MixxxWatcher:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.last_max_id: int | None = None
        self.last_history_row: int | None = None

    def poll(self) -> dict:
        """回傳 {'library_changed': bool, 'now_playing_mixxx_id': int | None}。"""
        out = {"library_changed": False, "now_playing_mixxx_id": None}
        try:
            conn = _connect_ro(self.db_path)
        except sqlite3.Error:
            return out
        try:
            max_id = conn.execute("SELECT MAX(id) FROM library").fetchone()[0]
            if self.last_max_id is not None and max_id is not None and max_id > self.last_max_id:
                out["library_changed"] = True
            self.last_max_id = max_id

            pt_cols = _columns(conn, "PlaylistTracks")
            if pt_cols:
                order = "pt.pl_datetime_added DESC, pt.id DESC" if "pl_datetime_added" in pt_cols else "pt.id DESC"
                row = conn.execute(
                    f"""SELECT pt.id AS row_id, pt.track_id FROM PlaylistTracks pt
                        JOIN Playlists p ON p.id = pt.playlist_id
                        WHERE p.hidden = ? ORDER BY {order} LIMIT 1""",
                    (HISTORY_PLAYLIST_TYPE,),
                ).fetchone()
                if row is not None and row["row_id"] != self.last_history_row:
                    first = self.last_history_row is None
                    self.last_history_row = row["row_id"]
                    if not first:
                        out["now_playing_mixxx_id"] = row["track_id"]
        except sqlite3.Error:
            pass
        finally:
            conn.close()
        return out
