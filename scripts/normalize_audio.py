#!/usr/bin/env python3
"""Short-clip-safe loudness normalization and MP3 conversion for mispronunciation audio.

Usage:
  python3 scripts/normalize_audio.py --single <input> <output.mp3>
  python3 scripts/normalize_audio.py --batch <audio_dir> [--list <audio-list.json>]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TARGET_LUFS = -16.0
MAX_TP_DB = -1.5
FALLBACK_MEAN_DB = -18.0
MIN_GAIN_DB = -15.0
MAX_GAIN_DB = 18.0
LIMITER_LINEAR = 0.841  # ~ -1.5 dBFS
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac", ".webm"}

DEFAULT_LIST_PATH = Path("docs/mispronunciation/audio-list.json")


def _parse_float(value: object) -> float | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in ("", "-inf", "inf", "nan"):
        return None
    try:
        return float(text)
    except ValueError:
        return None


def measure_loudness(input_path: Path) -> tuple[float | None, float | None, str]:
    """Measure integrated loudness (LUFS) and true peak (dBTP) using ffmpeg loudnorm.

    Falls back to volumedetect mean/max volume when loudnorm reports -inf (e.g. very short clips).
    Returns (level_db, peak_db, mode) where mode is 'loudnorm' or 'volumedetect'.
    """
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        str(input_path),
        "-af",
        f"loudnorm=I={TARGET_LUFS}:TP={MAX_TP_DB}:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg loudnorm measurement failed for {input_path}: {proc.stderr[-500:]}")

    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr, re.S)
    if match:
        try:
            data = json.loads(match.group(0))
            input_i = _parse_float(data.get("input_i"))
            input_tp = _parse_float(data.get("input_tp"))
            if input_i is not None and input_tp is not None:
                return input_i, input_tp, "loudnorm"
        except json.JSONDecodeError:
            pass

    # Fallback for ultra-short clips (< 0.4s) where integrated LUFS is undefined.
    vd_cmd = [
        "ffmpeg",
        "-hide_banner",
        "-nostats",
        "-i",
        str(input_path),
        "-af",
        "volumedetect",
        "-f",
        "null",
        "-",
    ]
    vd_proc = subprocess.run(vd_cmd, capture_output=True, text=True, check=False)
    if vd_proc.returncode != 0:
        raise RuntimeError(f"ffmpeg volumedetect failed for {input_path}: {vd_proc.stderr[-500:]}")

    mean_m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", vd_proc.stderr)
    max_m = re.search(r"max_volume:\s*([-\d.]+)\s*dB", vd_proc.stderr)
    mean_v = _parse_float(mean_m.group(1)) if mean_m else None
    max_v = _parse_float(max_m.group(1)) if max_m else None
    if mean_v is not None and max_v is not None:
        return mean_v, max_v, "volumedetect"

    return None, None, "none"


def build_filter_chain(input_level: float | None, input_peak: float | None, mode: str) -> tuple[str, float]:
    if mode == "loudnorm" and input_level is not None and input_peak is not None:
        raw_gain = TARGET_LUFS - input_level
    elif mode == "volumedetect" and input_level is not None and input_peak is not None:
        raw_gain = FALLBACK_MEAN_DB - input_level
    else:
        return "anull", 0.0

    gain_db = max(MIN_GAIN_DB, min(MAX_GAIN_DB, raw_gain))
    est_peak = input_peak + gain_db
    if est_peak > MAX_TP_DB:
        af = f"volume={gain_db:.2f}dB,alimiter=limit={LIMITER_LINEAR}:attack=5:release=50:level=disabled"
    else:
        af = f"volume={gain_db:.2f}dB"
    return af, gain_db


def normalize_file(
    input_path: str | Path,
    output_mp3_path: str | Path,
    target_lufs: float = TARGET_LUFS,
    max_tp: float = MAX_TP_DB,
) -> dict:
    """Normalize input audio file linearly and encode as 44.1 kHz mono 64 kbps MP3."""
    src = Path(input_path)
    dst = Path(output_mp3_path)
    if not src.exists():
        raise FileNotFoundError(f"Input audio not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    global TARGET_LUFS, MAX_TP_DB
    prev_target, prev_tp = TARGET_LUFS, MAX_TP_DB
    TARGET_LUFS, MAX_TP_DB = target_lufs, max_tp
    try:
        level, peak, mode = measure_loudness(src)
        af, gain_db = build_filter_chain(level, peak, mode)
    finally:
        TARGET_LUFS, MAX_TP_DB = prev_target, prev_tp

    fd, tmp_name = tempfile.mkstemp(prefix=".norm-", suffix=".mp3", dir=str(dst.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-af",
            af,
            "-ac",
            "1",
            "-ar",
            "44100",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "64k",
            "-write_xing",
            "1",
            "-map_metadata",
            "-1",
            str(tmp_path),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise RuntimeError(f"ffmpeg encode failed for {src}: {proc.stderr[-500:]}")
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, dst)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)

    return {
        "src": str(src),
        "dst": str(dst),
        "mode": mode,
        "input_level": level,
        "input_peak": peak,
        "gain_db": round(gain_db, 2),
        "filter": af,
    }


def update_audio_list(audio_dir: str | Path, list_json_path: str | Path) -> list[str]:
    """Scan audio_dir for .mp3 files and write sorted JSON list."""
    adir = Path(audio_dir)
    lpath = Path(list_json_path)
    files = sorted(p.name for p in adir.iterdir() if p.is_file() and p.suffix.lower() == ".mp3")
    lpath.parent.mkdir(parents=True, exist_ok=True)
    lpath.write_text(json.dumps(files, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return files


def batch_normalize(audio_dir: str | Path, list_json_path: str | Path) -> None:
    adir = Path(audio_dir)
    if not adir.is_dir():
        raise NotADirectoryError(f"Not a directory: {adir}")

    entries = sorted(p for p in adir.iterdir() if p.is_file() and p.suffix.lower() in AUDIO_EXTS)
    # Check for stem collisions where both .wav and .mp3 exist.
    by_stem: dict[str, list[Path]] = {}
    for p in entries:
        by_stem.setdefault(p.stem, []).append(p)
    collisions = {k: [x.name for x in v] for k, v in by_stem.items() if len(v) > 1}
    if collisions:
        raise RuntimeError(f"Stem collisions found in {adir}: {collisions}")

    print(f"Normalizing {len(entries)} audio files in {adir} ...")
    converted = 0
    for idx, src in enumerate(entries, 1):
        dst = adir / f"{src.stem}.mp3"
        info = normalize_file(src, dst)
        if src != dst and src.exists():
            src.unlink()
            converted += 1
        if idx % 25 == 0 or idx == len(entries):
            print(f"  [{idx}/{len(entries)}] {dst.name} ({info['mode']}, gain={info['gain_db']:+.2f} dB)")

    files = update_audio_list(adir, list_json_path)
    total_bytes = sum((adir / name).stat().st_size for name in files)
    print(f"Done: {len(files)} MP3 files ({converted} converted from other formats), total {total_bytes / (1024 * 1024):.2f} MB")
    print(f"Updated {list_json_path}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize audio loudness and convert to mono 64k MP3.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--single", nargs=2, metavar=("INPUT", "OUTPUT_MP3"), help="Normalize a single audio file.")
    group.add_argument("--batch", metavar="AUDIO_DIR", help="Normalize all audio files in a directory.")
    parser.add_argument("--list", dest="list_path", default=None, help="Path to audio-list.json (for --batch).")
    args = parser.parse_args()

    if args.single:
        info = normalize_file(args.single[0], args.single[1])
        print(json.dumps(info, ensure_ascii=False))
        return 0

    audio_dir = Path(args.batch)
    list_path = Path(args.list_path) if args.list_path else (audio_dir.parent / "audio-list.json")
    batch_normalize(audio_dir, list_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
