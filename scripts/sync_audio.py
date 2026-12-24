#!/usr/bin/env python3
"""Fetch queued MOE Taiwanese dictionary audio files and normalize inbox uploads.

Reads:
  docs/mispronunciation/audio-queue.json
  docs/mispronunciation/audio-inbox/*

Writes:
  docs/mispronunciation/audio/*.mp3
  docs/mispronunciation/audio-queue.json (removes completed jobs, keeps failed ones with error)
  docs/mispronunciation/audio-list.json

Also supports dry-run testing of a single job:
  python3 scripts/sync_audio.py --dry-run-job '<json>' --out /tmp/test.mp3
"""

from __future__ import annotations

import argparse
import html as htmlmod
import json
import os
import re
import sys
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import normalize_audio  # noqa: E402

ROOT = SCRIPT_DIR.parent
MISP_DIR = ROOT / "docs" / "mispronunciation"
AUDIO_DIR = MISP_DIR / "audio"
INBOX_DIR = MISP_DIR / "audio-inbox"
QUEUE_PATH = MISP_DIR / "audio-queue.json"
LIST_PATH = MISP_DIR / "audio-list.json"

MOE_ORIGIN = "https://sutian.moe.edu.tw"
MIRROR_MANIFEST_URL = "https://chhoetaigi.github.io/KipSutianDataMirror/public/manifest.json"
MIRROR_BASE_PREFIX = "https://chhoetaigi.github.io/KipSutianDataMirror/public/"
ALLOWED_DIRECT_HOSTS = {"sutian.moe.edu.tw", "chhoetaigi.github.io"}
HEADERS = {"User-Agent": "minnan-research-audio-sync/1.0"}


def safe_mp3_name(name: str) -> str:
    raw = str(name or "").strip()
    if not raw or "/" in raw or "\\" in raw or ".." in raw or "\x00" in raw:
        raise ValueError(f"Invalid target filename: {name!r}")
    base = Path(raw).stem if raw.lower().endswith(tuple(normalize_audio.AUDIO_EXTS)) else raw
    if not base or base in (".", ".."):
        raise ValueError(f"Invalid target filename stem: {name!r}")
    return f"{base}.mp3"


def http_get_bytes(url: str, timeout: int = 30) -> bytes:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DIRECT_HOSTS:
        raise ValueError(f"Disallowed URL host: {url}")
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def norm_text(text: str) -> str:
    t = htmlmod.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    return re.sub(r"[\s\u3000.,!?;:()（）「」『』。，、！？；：—\-]+", "", t).lower()


def extract_entry_id(job: dict) -> int | None:
    eid = job.get("entryId")
    if eid is not None and str(eid).strip().isdigit():
        return int(str(eid).strip())
    url = str(job.get("url") or "")
    m = re.search(r"/su/(\d+)", url)
    if m:
        return int(m.group(1))
    return None


def select_moe_audio_src(page_html: str, job: dict) -> str:
    """Select the best /media/senn/...mp3 URL from a sutian.moe.edu.tw word page."""
    kind = str(job.get("kind") or "word").strip().lower()
    target_reading = norm_text(str(job.get("reading") or ""))
    target_hanji = norm_text(str(job.get("hanji") or ""))

    buttons = []
    for m in re.finditer(r"<button[^>]*class=\"[^\"]*imtong-liua[^\"]*\"[^>]*data-src=\"(/media/senn/[^\"]+\.mp3)\"[^>]*>", page_html):
        src = m.group(1)
        start = max(0, m.start() - 350)
        end = min(len(page_html), m.end() + 120)
        ctx = norm_text(page_html[start : m.start()])
        ctx_wide = norm_text(page_html[start:end])
        buttons.append((src, ctx, ctx_wide))

    if not buttons:
        # Fallback regex if attribute order changes
        for m in re.finditer(r"data-src=\"(/media/senn/[^\"]+\.mp3)\"", page_html):
            src = m.group(1)
            start = max(0, m.start() - 350)
            end = min(len(page_html), m.end() + 120)
            buttons.append((src, norm_text(page_html[start : m.start()]), norm_text(page_html[start:end])))

    if not buttons:
        raise RuntimeError("No audio buttons found on MOE dictionary page")

    if kind == "example":
        candidates = [b for b in buttons if "/leku/" in b[0]]
        if not candidates:
            raise RuntimeError("No example (/leku/) audio buttons found on MOE page")
        # Prefer exact hanji + reading context match immediately before button
        if target_hanji:
            for src, ctx, ctx_wide in candidates:
                if target_hanji in ctx:
                    return src
            for src, ctx, ctx_wide in candidates:
                if target_hanji in ctx_wide:
                    return src
        if target_reading:
            for src, ctx, ctx_wide in candidates:
                if target_reading in ctx:
                    return src
            for src, ctx, ctx_wide in candidates:
                if target_reading in ctx_wide:
                    return src
        raise RuntimeError(f"Could not match example audio for hanji={job.get('hanji')!r} reading={job.get('reading')!r}")

    # Word audio: exclude /leku/ example recordings
    candidates = [b for b in buttons if "/leku/" not in b[0]]
    if not candidates:
        raise RuntimeError("No word audio buttons found on MOE page")
    if len(candidates) == 1:
        return candidates[0][0]
    if target_reading:
        for src, ctx, ctx_wide in candidates:
            if target_reading in ctx:
                return src
        for src, ctx, ctx_wide in candidates:
            if target_reading in ctx_wide:
                return src
    return candidates[0][0]


def fetch_from_moe(job: dict) -> tuple[bytes, str]:
    direct_url = str(job.get("url") or "").strip()
    if direct_url.lower().endswith(".mp3"):
        return http_get_bytes(direct_url), direct_url

    entry_id = extract_entry_id(job)
    if entry_id is None:
        raise RuntimeError("Missing entryId or MOE /su/<id>/ URL")

    page_url = f"{MOE_ORIGIN}/zh-hant/su/{entry_id}/"
    page_html = http_get_bytes(page_url, timeout=25).decode("utf-8", "ignore")
    data_src = select_moe_audio_src(page_html, job)
    audio_url = MOE_ORIGIN + data_src
    return http_get_bytes(audio_url, timeout=30), audio_url


def fetch_from_mirror(job: dict) -> tuple[bytes, str]:
    mirror_file = str(job.get("mirrorFile") or "").strip()
    if not mirror_file:
        raise RuntimeError("No mirrorFile available for fallback")
    if "/" in mirror_file or "\\" in mirror_file or ".." in mirror_file:
        raise ValueError(f"Invalid mirrorFile: {mirror_file!r}")
    if not mirror_file.lower().endswith(".mp3"):
        mirror_file += ".mp3"

    manifest = json.loads(http_get_bytes(MIRROR_MANIFEST_URL, timeout=15).decode("utf-8"))
    ver = str(manifest.get("latest_version_dir") or "").strip()
    if not ver or not re.fullmatch(r"[\w.-]+", ver):
        raise RuntimeError("Invalid mirror manifest version")

    kind = str(job.get("kind") or "word").strip().lower()
    subdir = "leku" if kind == "example" else "sutiau"
    url = f"{MIRROR_BASE_PREFIX}{ver}/imtong/{subdir}/{urllib.parse.quote(mirror_file)}"
    return http_get_bytes(url, timeout=30), url


def fetch_and_normalize_job(job: dict, out_path: Path) -> dict:
    source_used = ""
    raw_bytes: bytes | None = None
    moe_err: Exception | None = None

    try:
        raw_bytes, source_used = fetch_from_moe(job)
    except Exception as exc:
        moe_err = exc
        print(f"  MOE fetch failed ({exc}); trying mirror fallback...")

    if raw_bytes is None:
        try:
            raw_bytes, source_used = fetch_from_mirror(job)
        except Exception as mirror_exc:
            raise RuntimeError(f"MOE failed: {moe_err}; Mirror failed: {mirror_exc}") from mirror_exc

    if len(raw_bytes) < 256:
        raise RuntimeError(f"Downloaded file unexpectedly small ({len(raw_bytes)} bytes) from {source_used}")

    fd, tmp_name = tempfile.mkstemp(prefix=".dl-", suffix=".mp3")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_bytes(raw_bytes)
        info = normalize_audio.normalize_file(tmp_path, out_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    return {"source": source_used, "raw_bytes": len(raw_bytes), **info}


def process_inbox() -> int:
    if not INBOX_DIR.is_dir():
        return 0
    processed = 0
    for item in sorted(INBOX_DIR.iterdir()):
        if not item.is_file() or item.name.startswith("."):
            continue
        if item.suffix.lower() not in normalize_audio.AUDIO_EXTS:
            print(f"Skipping unsupported inbox file: {item.name}")
            continue
        out_name = safe_mp3_name(item.name)
        out_path = AUDIO_DIR / out_name
        print(f"Normalizing inbox upload {item.name} -> {out_name}")
        info = normalize_audio.normalize_file(item, out_path)
        print(f"  ok ({info['mode']}, gain={info['gain_db']:+.2f} dB)")
        item.unlink()
        processed += 1
    return processed


def process_queue() -> tuple[int, int]:
    if not QUEUE_PATH.exists():
        return 0, 0
    queue = json.loads(QUEUE_PATH.read_text(encoding="utf-8") or "[]")
    if not isinstance(queue, list):
        raise RuntimeError("audio-queue.json must be a JSON array")
    if not queue:
        return 0, 0

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    remaining: list[dict] = []
    done = 0

    for job in queue:
        if not isinstance(job, dict):
            continue
        try:
            target_name = safe_mp3_name(job.get("filename", ""))
            out_path = AUDIO_DIR / target_name
            print(f"Syncing {target_name} (entryId={job.get('entryId')}, kind={job.get('kind', 'word')})")
            info = fetch_and_normalize_job(job, out_path)
            print(f"  ok from {info['source']} ({info['mode']}, gain={info['gain_db']:+.2f} dB)")
            done += 1
        except Exception as exc:
            print(f"  ERROR: {exc}")
            failed_job = dict(job)
            failed_job["error"] = str(exc)
            remaining.append(failed_job)

    QUEUE_PATH.write_text(json.dumps(remaining, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return done, len(remaining)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch MOE dictionary audio and normalize inbox uploads.")
    parser.add_argument("--dry-run-job", help="JSON object for a single job test.")
    parser.add_argument("--out", help="Output MP3 path for --dry-run-job.")
    args = parser.parse_args()

    if args.dry_run_job:
        if not args.out:
            parser.error("--out is required with --dry-run-job")
        job = json.loads(args.dry_run_job)
        info = fetch_and_normalize_job(job, Path(args.out))
        print(json.dumps(info, ensure_ascii=False))
        return 0

    inbox_count = process_inbox()
    done_count, failed_count = process_queue()
    files = normalize_audio.update_audio_list(AUDIO_DIR, LIST_PATH)
    print(f"Sync complete: inbox={inbox_count}, fetched={done_count}, failed={failed_count}, total_mp3={len(files)}")
    # Return non-zero only if nothing else ran cleanly? Keep 0 so workflow still commits succeeded files & error messages.
    return 0


if __name__ == "__main__":
    sys.exit(main())
