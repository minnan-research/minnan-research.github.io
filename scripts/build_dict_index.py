#!/usr/bin/env python3
"""Build compact MOE Taiwanese dictionary search indexes from official kautian.ods.

Outputs:
  docs/mispronunciation/dict-words.json
  docs/mispronunciation/dict-examples.json
"""

from __future__ import annotations

import datetime as dt
import io
import json
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ODS_URL = "https://sutian.moe.edu.tw/media/senn/ods/kautian.ods"
MIRROR_MANIFEST_URL = "https://chhoetaigi.github.io/KipSutianDataMirror/public/manifest.json"
MIRROR_BASE_PREFIX = "https://chhoetaigi.github.io/KipSutianDataMirror/public/"
FALLBACK_MIRROR_VER = "20261019-0109"

NS_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
NS_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "mispronunciation"


def fetch_bytes(url: str, timeout: int = 45) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "minnan-research-dict-indexer/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def get_mirror_base() -> str:
    try:
        manifest = json.loads(fetch_bytes(MIRROR_MANIFEST_URL, timeout=15).decode("utf-8"))
        ver = str(manifest.get("latest_version_dir") or "").strip()
        if ver and re.fullmatch(r"[\w.-]+", ver):
            return MIRROR_BASE_PREFIX + ver
    except Exception as exc:
        print(f"Warning: could not fetch mirror manifest ({exc}); using fallback {FALLBACK_MIRROR_VER}")
    return MIRROR_BASE_PREFIX + FALLBACK_MIRROR_VER


def read_sheet_rows(xml_root: ET.Element, sheet_name: str) -> list[list[str]]:
    table_tag = f"{{{NS_TABLE}}}table"
    name_attr = f"{{{NS_TABLE}}}name"
    row_tag = f"{{{NS_TABLE}}}table-row"
    cell_tag = f"{{{NS_TABLE}}}table-cell"
    rep_rows_attr = f"{{{NS_TABLE}}}number-rows-repeated"
    rep_cols_attr = f"{{{NS_TABLE}}}number-columns-repeated"
    office_val_attr = f"{{{NS_OFFICE}}}value"

    for tbl in xml_root.findall(f".//{table_tag}"):
        if tbl.attrib.get(name_attr) != sheet_name:
            continue
        rows: list[list[str]] = []
        for row in tbl.findall(row_tag):
            rep_r = int(row.attrib.get(rep_rows_attr, "1"))
            if rep_r > 50:
                continue
            vals: list[str] = []
            for cell in row.findall(cell_tag):
                rep_c = int(cell.attrib.get(rep_cols_attr, "1"))
                if rep_c > 20:
                    continue
                txt = "".join(cell.itertext()).strip()
                if not txt:
                    val = cell.attrib.get(office_val_attr, "").strip()
                    if val:
                        # Avoid trailing .0 on integer IDs stored as floats in ODS
                        if re.fullmatch(r"\d+\.0+", val):
                            val = val.split(".", 1)[0]
                        txt = val
                vals.extend([txt] * rep_c)
            if any(vals):
                rows.append(vals)
        return rows
    raise RuntimeError(f"Sheet '{sheet_name}' not found in kautian.ods")


def clean_hanji(text: str) -> str:
    return re.sub(r"【[^】]*】", "", text).strip()


def build_indexes() -> None:
    print(f"Downloading {ODS_URL} ...")
    ods_bytes = fetch_bytes(ODS_URL, timeout=60)
    print(f"Downloaded {len(ods_bytes) / (1024 * 1024):.2f} MB")

    mirror_base = get_mirror_base()
    print(f"Mirror base: {mirror_base}")

    with zipfile.ZipFile(io.BytesIO(ods_bytes)) as zf:
        root = ET.fromstring(zf.read("content.xml"))

    words_rows = read_sheet_rows(root, "詞目")
    examples_rows = read_sheet_rows(root, "例句")

    # 詞目 header: ['詞目id', '詞目類型', '漢字', '羅馬字', '分類', '羅馬字音檔檔名']
    w_hdr = words_rows[0]
    w_id_i = w_hdr.index("詞目id")
    w_hj_i = w_hdr.index("漢字")
    w_tl_i = w_hdr.index("羅馬字")
    w_au_i = w_hdr.index("羅馬字音檔檔名")

    words: list[list[object]] = []
    for r in words_rows[1:]:
        if len(r) <= max(w_id_i, w_hj_i, w_tl_i):
            continue
        raw_id = r[w_id_i].strip()
        hanji = clean_hanji(r[w_hj_i])
        tailo = r[w_tl_i].strip()
        audio_file = r[w_au_i].strip() if len(r) > w_au_i else ""
        if not raw_id.isdigit() or not hanji or not tailo:
            continue
        words.append([int(raw_id), hanji, tailo, audio_file])

    # 例句 header: ['詞目id', '義項id', '例句順序', '漢字', '羅馬字', '華語', '音檔檔名']
    e_hdr = examples_rows[0]
    e_id_i = e_hdr.index("詞目id")
    e_hj_i = e_hdr.index("漢字")
    e_tl_i = e_hdr.index("羅馬字")
    e_au_i = e_hdr.index("音檔檔名")

    examples: list[list[object]] = []
    for r in examples_rows[1:]:
        if len(r) <= max(e_id_i, e_hj_i, e_tl_i, e_au_i):
            continue
        raw_id = r[e_id_i].strip()
        hanji = r[e_hj_i].strip()
        tailo = r[e_tl_i].strip()
        audio_file = r[e_au_i].strip()
        if not raw_id.isdigit() or not hanji or not audio_file:
            continue
        examples.append([int(raw_id), hanji, tailo, audio_file])

    today = dt.date.today().isoformat()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    words_path = OUT_DIR / "dict-words.json"
    examples_path = OUT_DIR / "dict-examples.json"

    words_payload = {"updated": today, "mirrorBase": mirror_base, "items": words}
    examples_payload = {"updated": today, "mirrorBase": mirror_base, "items": examples}

    words_path.write_text(json.dumps(words_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    examples_path.write_text(json.dumps(examples_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print(f"Wrote {words_path} ({len(words)} words, {words_path.stat().st_size / 1024:.1f} KB)")
    print(f"Wrote {examples_path} ({len(examples)} examples, {examples_path.stat().st_size / 1024:.1f} KB)")


if __name__ == "__main__":
    build_indexes()
    sys.exit(0)
