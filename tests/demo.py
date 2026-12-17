#!/usr/bin/env python3
"""Make a messy folder of fake files next to the project and open it in the window. Never touches real files."""
import random, struct, sys, zlib
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME / "scripts"))
import app  # noqa: E402

SKIES = [((143, 211, 244), (45, 143, 191), (243, 217, 164)), ((247, 160, 114), (156, 90, 110), (94, 58, 88)),
         ((191, 227, 198), (125, 179, 124), (78, 125, 91)), ((32, 52, 90), (19, 30, 56), (90, 91, 140)),
         ((246, 201, 214), (229, 115, 138), (255, 240, 225))]


def picture(k, n=160):
    """A small landscape as PNG: sky, sun, two hills."""
    rnd = random.Random(k)
    sky, far, near = SKIES[k % 5]
    sx, sy, a, b = rnd.randrange(30, 130), rnd.randrange(25, 60), rnd.randrange(80, 105), rnd.randrange(115, 135)
    rows = bytearray()
    for y in range(n):
        rows.append(0)
        for x in range(n):
            hill, ground = a + 14 * abs((x + k * 23) % 80 - 40) / 40, b + 8 * abs((x + k * 11) % 120 - 60) / 60
            sun = (x - sx) ** 2 + (y - sy) ** 2 < 190
            rows += bytes(near if y > ground else far if y > hill else (255, 236, 160) if sun else sky)
    chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", n, n, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(rows))) + chunk(b"IEND", b""))


def main():
    n = 1
    while (HOME / f"Fake messy folder {n}").exists():
        n += 1
    d = HOME / f"Fake messy folder {n}"
    d.mkdir()
    for i in range(45):
        (d / f"IMG_{2231 + i}.png").write_bytes(picture(i))
    (d / "IMG_2231 (1).png").write_bytes(picture(0))
    for kind, names in {"pdf": [f"invoice {i}" for i in range(1, 25)], "docx": ["CV final", "CV final v2", "letter", "notes"],
                        "mp3": [f"track {i}" for i in range(1, 13)], "mp4": ["trip", "birthday"], "zip": ["backup", "project"],
                        "xlsx": ["budget"], "exe": ["setup"], "xyz": ["mystery"]}.items():
        for name in names:
            (d / f"{name}.{kind}").write_text(f"fake {name}", encoding="utf-8")
    return app.main([str(d)])


if __name__ == "__main__":
    sys.exit(main())
