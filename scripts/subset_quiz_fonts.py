#!/usr/bin/env python3
"""Subset GenSekiGothic2 TW (L, R, M, B, H) fonts to WOFF2 for the mispronunciation quiz."""

from __future__ import annotations

import argparse
import os
import unicodedata
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_FONT_DIR = Path("/tmp/genseki")
OUT_DIR = ROOT / "docs" / "fonts"

SOURCE_FILES = [
    ROOT / "other_chars.txt",
    ROOT / "kautian.csv",
    ROOT / "docs" / "mispronunciation" / "entries.txt",
    ROOT / "docs" / "mispronunciation" / "index.html",
    ROOT / "docs" / "mistranslation" / "index.md",
    ROOT / "docs" / "mispronunciation" / "quiz.html",
]

WEIGHTS = [
    ("L", 300),
    ("R", 400),
    ("M", 500),
    ("B", 700),
    ("H", 900),
]

SAFETY_UI_CHARS = "≠=→←↺↻✓✕·—…（）「」『』【】×＋－／＼｜：；，。？！～●○▲▼★☆✓✗"


def collect_codepoints() -> set[int]:
    chars: set[str] = set()

    # ASCII printable characters
    for cp in range(0x20, 0x7F):
        chars.add(chr(cp))

    # Tailo / POJ combining marks
    for cp in range(0x0300, 0x030E):
        chars.add(chr(cp))
    chars.add("\u0358")
    chars.add("\u035E")

    # Safety UI symbols & punctuation
    chars.update(SAFETY_UI_CHARS)

    for path in SOURCE_FILES:
        if not path.is_file():
            print(f"[skip] missing optional source: {path.relative_to(ROOT)}")
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        chars.update(text)
        # Ensure decomposed/precomposed variants of diacritics are both covered
        chars.update(unicodedata.normalize("NFD", text))
        chars.update(unicodedata.normalize("NFC", text))

    # Drop ASCII control characters except standard space
    return {ord(ch) for ch in chars if ord(ch) >= 0x20 and ch != "\ufeff"}


def subset_font(src_path: Path, dst_path: Path, unicodes: set[int]) -> None:
    options = subset.Options()
    options.flavor = "woff2"
    options.layout_features = ["*"]
    options.desubroutinize = False
    options.hinting = False
    options.name_IDs = ["*"]
    options.glyph_names = False

    font = TTFont(str(src_path))
    cmap = font.getBestCmap() or {}
    subsetter = subset.Subsetter(options=options)
    subsetter.populate(unicodes=unicodes)
    subsetter.subset(font)

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    font.save(str(dst_path))
    font.close()

    size_kb = os.path.getsize(dst_path) / 1024
    # Report coverage of entries.txt specifically for transparency
    entries_path = ROOT / "docs" / "mispronunciation" / "entries.txt"
    entries_missing: list[str] = []
    if entries_path.is_file():
        entries_text = entries_path.read_text(encoding="utf-8")
        out_font = TTFont(str(dst_path))
        out_cmap = out_font.getBestCmap() or {}
        out_font.close()
        for ch in sorted(set(entries_text)):
            cp = ord(ch)
            if cp < 0x20 or cp in (0x2060, 0x00A0, 0xFEFF):
                continue
            if cp not in out_cmap:
                entries_missing.append(f"{ch!r}(U+{cp:04X})")
    status = "OK" if not entries_missing else f"missing={entries_missing[:10]}"
    src_in = len(unicodes & set(cmap.keys()))
    print(f"[done] {dst_path.name}: {size_kb:.1f} KiB ({size_kb/1024:.2f} MiB), glyphs matched={src_in}, entries.txt {status}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--font-dir",
        type=Path,
        default=DEFAULT_FONT_DIR,
        help="Directory containing GenSekiGothic2TW-{L,R,B,H}.otf",
    )
    args = parser.parse_args()

    unicodes = collect_codepoints()
    print(f"Collected {len(unicodes)} unique codepoints.")

    for suffix, _weight in WEIGHTS:
        src = args.font_dir / f"GenSekiGothic2TW-{suffix}.otf"
        if not src.is_file():
            raise FileNotFoundError(f"Source font not found: {src}")
        dst = OUT_DIR / f"GenSekiGothic2TW-{suffix}-subset.woff2"
        subset_font(src, dst, unicodes)


if __name__ == "__main__":
    main()
