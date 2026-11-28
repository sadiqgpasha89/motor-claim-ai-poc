"""Synthetic sample evidence. Generates real PNG damage photos (illustrations, not photographs) with the standard
library only, so the demo has openable images without bundling binary assets. All imagery is synthetic."""

from __future__ import annotations

import struct
import zlib
from functools import lru_cache

W, H = 480, 300
GROUND_Y = 232
PALETTE = [(196, 52, 52), (46, 84, 160), (214, 214, 220), (38, 40, 46), (30, 120, 90), (222, 168, 40)]


def _png(rows: list[bytearray], text: str = "") -> bytes:
    raw = b"".join(b"\x00" + bytes(r) for r in rows)

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0))
    if text:  # per-file metadata chunk: keeps each photo's SHA-256 unique, as real uploads are
        out += chunk(b"tEXt", b"Comment\x00" + text.encode("latin-1", "ignore"))
    return out + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


class _Canvas:
    def __init__(self) -> None:
        self.rows = [bytearray(W * 3) for _ in range(H)]

    def rect(self, x0: int, y0: int, x1: int, y1: int, c: tuple[int, int, int]) -> None:
        x0, x1 = max(0, x0), min(W, x1)
        px = bytes(c) * max(0, x1 - x0)
        for y in range(max(0, y0), min(H, y1)):
            self.rows[y][x0 * 3:x1 * 3] = px

    def disc(self, cx: int, cy: int, r: int, c: tuple[int, int, int]) -> None:
        for y in range(max(0, cy - r), min(H, cy + r + 1)):
            dx = int((r * r - (y - cy) ** 2) ** 0.5)
            self.rect(cx - dx, y, cx + dx + 1, y + 1, c)

    def trapezoid(self, y0: int, y1: int, top: tuple[int, int], bottom: tuple[int, int], c: tuple[int, int, int]) -> None:
        for y in range(y0, y1):
            t = (y - y0) / max(1, y1 - y0)
            self.rect(int(top[0] + (bottom[0] - top[0]) * t), y, int(top[1] + (bottom[1] - top[1]) * t), y + 1, c)

    def line(self, x0: int, y0: int, x1: int, y1: int, c: tuple[int, int, int], w: int = 2) -> None:
        n = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(n + 1):
            self.disc(x0 + (x1 - x0) * i // n, y0 + (y1 - y0) * i // n, w, c)


def _car(cv: _Canvas, body: tuple[int, int, int]) -> None:
    for y in range(GROUND_Y):  # sky gradient
        g = 228 - y // 5
        cv.rect(0, y, W, y + 1, (g, g + 6, min(255, g + 14)))
    cv.rect(0, GROUND_Y, W, H, (92, 96, 104))
    cv.rect(0, GROUND_Y + 40, W, GROUND_Y + 44, (222, 196, 80))
    cv.rect(70, 150, 410, 214, body)  # lower body
    cv.trapezoid(98, 150, (150, 340), (112, 390), body)  # cabin
    cv.trapezoid(108, 150, (160, 330), (128, 372), (170, 205, 225))  # glass
    cv.rect(244, 108, 248, 150, body)  # B pillar
    cv.rect(70, 196, 410, 214, tuple(max(0, v - 40) for v in body))  # sill
    for cx in (140, 346):
        cv.disc(cx, 214, 34, (24, 24, 28))
        cv.disc(cx, 214, 18, (180, 184, 190))
        cv.disc(cx, 214, 6, (60, 62, 68))
    cv.rect(402, 160, 414, 178, (250, 236, 170))  # headlamp (front = right)
    cv.rect(66, 160, 76, 178, (190, 40, 40))  # tail lamp (rear = left)


def _dent(cv: _Canvas, cx: int, cy: int, r: int) -> None:
    cv.disc(cx, cy, r, (74, 36, 36))
    cv.disc(cx - 2, cy - 2, int(r * 0.7), (118, 54, 54))
    cv.disc(cx - 4, cy - 4, int(r * 0.35), (160, 160, 168))
    for dx, dy in ((r + 10, -6), (-r - 12, 8), (6, r + 10), (-8, -r - 8)):
        cv.line(cx, cy, cx + dx, cy + dy, (40, 22, 22), 1)


@lru_cache(maxsize=64)
def _base(zone: str, colour: int) -> bytes:
    cv = _Canvas()
    _car(cv, PALETTE[colour % len(PALETTE)])
    if zone == "front":
        _dent(cv, 392, 176, 22); _dent(cv, 372, 150, 14)
    elif zone == "rear":
        _dent(cv, 88, 176, 22); _dent(cv, 108, 150, 14)
    elif zone == "side":
        _dent(cv, 200, 176, 20); _dent(cv, 290, 168, 16); cv.line(150, 190, 330, 160, (60, 60, 66), 1)
    elif zone == "roof":
        _dent(cv, 240, 100, 18); _dent(cv, 290, 104, 12)
    elif zone == "glass":
        cv.line(180, 112, 300, 148, (250, 250, 255), 1); cv.line(220, 108, 250, 148, (250, 250, 255), 1); cv.line(200, 130, 330, 118, (250, 250, 255), 1)
    elif zone == "water":
        for y in range(150, GROUND_Y + 30):
            cv.rect(0, y, W, y + 1, (52, 120, 170) if (y // 6) % 2 else (70, 140, 190))
        cv.rect(0, 150, W, 154, (210, 232, 245))
    elif zone == "fire":
        cv.rect(300, 96, 420, 214, (36, 30, 28)); cv.disc(360, 140, 40, (250, 140, 30)); cv.disc(372, 124, 22, (255, 210, 70))
        cv.disc(330, 160, 26, (230, 90, 24)); cv.disc(400, 170, 20, (60, 54, 50))
    elif zone == "theft":
        cv.rect(0, 0, W, H, (36, 40, 52)); cv.rect(150, 215, 330, 240, (60, 64, 76))
    elif zone == "tyre":
        _dent(cv, 346, 214, 16)
    return b"".join(bytes(r) for r in cv.rows)


def zone_for(loss_type: str, components: list[str]) -> str:
    if loss_type == "flood":
        return "water"
    if loss_type == "fire":
        return "fire"
    if loss_type == "theft":
        return "theft"
    votes: dict[str, int] = {}
    for c in components:
        z = ("front" if c.startswith(("front_bumper", "bonnet", "headlamp", "radiator")) else
             "rear" if c.startswith(("rear_bumper", "boot", "tail")) else
             "roof" if c == "roof" else "glass" if c == "windshield" else "tyre" if c == "tyre" else
             "side" if "door" in c or "fender" in c or "mirror" in c else "front")
        votes[z] = votes.get(z, 0) + 1
    return max(votes, key=votes.get) if votes else "side"


def damage_photo(zone: str, colour: int, tag: str) -> bytes:
    """A unique PNG per claim (tag goes into the file's metadata)."""
    base = _base(zone, colour)
    rows = [bytearray(base[i * W * 3:(i + 1) * W * 3]) for i in range(H)]
    return _png(rows, tag)
