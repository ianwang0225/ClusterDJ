"""調性轉換：各種寫法 → Camelot 編號 (1–12) 與大小調 (A=小調, B=大調)。

Camelot 輪的規則：
- 大調 (B)：C 大調 = 8B，每往上一個五度 (+7 半音) 編號 +1
- 小調 (A)：關係小調和關係大調同號，例如 Am = 8A（關係大調 C = 8B）
"""
from __future__ import annotations

import re
from dataclasses import dataclass

PITCH_CLASS = {
    "C": 0, "B#": 0,
    "C#": 1, "DB": 1,
    "D": 2,
    "D#": 3, "EB": 3,
    "E": 4, "FB": 4,
    "F": 5, "E#": 5,
    "F#": 6, "GB": 6,
    "G": 7,
    "G#": 8, "AB": 8,
    "A": 9,
    "A#": 10, "BB": 10,
    "B": 11, "CB": 11,
}

MAJOR_NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
MINOR_NAMES = ["Cm", "C#m", "Dm", "D#m", "Em", "Fm", "F#m", "Gm", "G#m", "Am", "Bbm", "Bm"]


@dataclass(frozen=True)
class CamelotKey:
    number: int  # 1..12
    minor: bool  # True = A (小調), False = B (大調)

    @property
    def code(self) -> str:
        return f"{self.number}{'A' if self.minor else 'B'}"

    @property
    def name(self) -> str:
        """傳統調名，例如 Am、C。"""
        pc = pitch_class_of(self)
        return MINOR_NAMES[pc] if self.minor else MAJOR_NAMES[pc]


def camelot_from_pitch(pitch_class: int, minor: bool) -> CamelotKey:
    """主音的音高類別 (C=0 … B=11) → Camelot。"""
    major_pc = (pitch_class + 3) % 12 if minor else pitch_class % 12
    number = (7 * major_pc + 7) % 12 + 1
    return CamelotKey(number, minor)


def pitch_class_of(key: CamelotKey) -> int:
    major_pc = (7 * (key.number - 8)) % 12  # 7 是 7 在 mod 12 下的反元素
    return (major_pc - 3) % 12 if key.minor else major_pc


def camelot_from_mixxx_key_id(key_id: int | None) -> CamelotKey | None:
    """Mixxx 的 ChromaticKey 編號：1–12 = C 大調…B 大調，13–24 = C 小調…B 小調，0 = 無效。"""
    if key_id is None:
        return None
    try:
        k = int(key_id)
    except (TypeError, ValueError):
        return None
    if 1 <= k <= 12:
        return camelot_from_pitch(k - 1, minor=False)
    if 13 <= k <= 24:
        return camelot_from_pitch(k - 13, minor=True)
    return None


_CAMELOT_RE = re.compile(r"^\s*(1[0-2]|[1-9])\s*([ABab])\s*$")
_OPENKEY_RE = re.compile(r"^\s*(1[0-2]|[1-9])\s*([dmDM])\s*$")
_NAME_RE = re.compile(
    r"^\s*([A-Ga-g])\s*([#♯b♭]?)\s*(m|min|minor|maj|major|M)?\s*$"
)


def parse_key(text: str | None) -> CamelotKey | None:
    """解析常見的調性寫法：'8A'、'Am'、'A minor'、'C#m'、'Db'、'1d'（Open Key）。"""
    if not text:
        return None
    s = str(text).strip()
    m = _CAMELOT_RE.match(s)
    if m:
        return CamelotKey(int(m.group(1)), m.group(2).upper() == "A")
    m = _OPENKEY_RE.match(s)
    if m:
        # Open Key：1d = C 大調 = 8B，1m = Am = 8A
        n = (int(m.group(1)) + 6) % 12 + 1
        return CamelotKey(n, m.group(2).lower() == "m")
    m = _NAME_RE.match(s.replace(" ", ""))
    if not m:
        m = _NAME_RE.match(s)
    if m:
        letter = m.group(1).upper()
        acc = m.group(2).replace("♯", "#").replace("♭", "b")
        quality = m.group(3) or ""
        root = letter + ("#" if acc == "#" else "B" if acc == "b" else "")
        if root not in PITCH_CLASS:
            return None
        minor = quality in ("m", "min", "minor")
        return camelot_from_pitch(PITCH_CLASS[root], minor)
    return None


def camelot_delta(n: int, n0: int) -> int:
    """方案二的相對座標：Δk = ((n - n0 + 6) mod 12) - 6，範圍 [-6, 5]。"""
    return ((n - n0 + 6) % 12) - 6
