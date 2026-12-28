#!/usr/bin/env python3
"""
00_verify_inputs.py — Verify upstream USC/eCFR manifest, external CRS/SCDB manifest, and SQLite indexes.
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AUTH_ROOT = REPO_ROOT.parent / "US-Federal-Code-CFR-Authority-Audit"
CROSSREF_ROOT = REPO_ROOT.parent / "US-Federal-Code-CrossRef-Audit"
sys.path.insert(0, str(CROSSREF_ROOT / "scripts"))
from audit_common import sha256_file  # noqa: E402


def verify(manifest_path: Path, base: Path, label: str) -> int:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    ok = bad = 0
    for m in data["files"]:
        rel = m["local_name"]
        fp = base / rel
        if not fp.exists():
            fp = base / "data" / "raw" / rel
        if not fp.exists():
            print(f"MISSING [{label}]: {rel}")
            bad += 1
            continue
        if sha256_file(fp) != m["sha256"]:
            print(f"MISMATCH [{label}]: {rel}")
            bad += 1
        else:
            ok += 1
    print(f"{label}: ok={ok} bad={bad} total={len(data['files'])}")
    return bad


def main() -> int:
    b1 = verify(REPO_ROOT / "data" / "MANIFEST_SHA256.json", AUTH_ROOT, "UPSTREAM_50")
    b2 = verify(REPO_ROOT / "data" / "EXT_SOURCES_MANIFEST_SHA256.json", REPO_ROOT / "data" / "ext_raw", "EXT_CRS_SCDB_3")
    ecfr_db = CROSSREF_ROOT / "intermediate" / "ecfr_index.sqlite"
    usc_db = AUTH_ROOT / "intermediate" / "usc_index_v2.sqlite"
    for db in (usc_db, ecfr_db):
        if not db.exists():
            print(f"MISSING DB: {db}")
            return 1
        print(f"DB OK: {db.name} bytes={db.stat().st_size} sha256={sha256_file(db)}")
    return 0 if (b1 + b2) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
