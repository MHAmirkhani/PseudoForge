#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# load-index.sh -- load native/index.tsv into SQLite.
#
# The files are the source of truth; `pseudoforge native index` derives the
# TSV from them; this loads the TSV into the table the server queries. Three
# steps, one direction, no second opinion.
#
# Idempotent: the table is replaced, not appended to.
# ---------------------------------------------------------------------------
set -euo pipefail

PF_VAR_DIR=${PF_VAR_DIR:-/var/lib/pseudoforge}
DB=$PF_VAR_DIR/db/pseudoforge.db
IDX=$PF_VAR_DIR/native/index.tsv

[ -f "$IDX" ] || { echo "no index: run pseudoforge native index" >&2; exit 1; }
[ -f "$DB" ]  || { echo "no database: run the migration first" >&2; exit 1; }

python3 - "$DB" "$IDX" <<'PYEOF'
import sqlite3
import sys

db, idx = sys.argv[1], sys.argv[2]
rows = []
with open(idx, encoding="utf-8") as fh:
    for lineno, line in enumerate(fh, 1):
        if line.startswith("#") or not line.strip():
            continue
        parts = line.rstrip("\r\n").split("\t")
        if len(parts) == 11:
            id_, el, xc, fam, rel, eng, fmt, path, size_s, sha, prov = parts
            profile, encoding = "", ""
        elif len(parts) == 13:
            id_, el, xc, fam, rel, eng, fmt, profile, encoding, path, size_s, sha, prov = parts
        else:
            raise SystemExit(
                f"{idx}:{lineno}: expected 11 or 13 tab-separated columns, got {len(parts)}"
            )
        try:
            size = int(size_s)
        except ValueError as exc:
            raise SystemExit(f"{idx}:{lineno}: invalid integer size {size_s!r}") from exc
        rows.append((id_, el, xc, fam, rel, eng, fmt, profile, encoding, path, size, sha, prov))

conn = sqlite3.connect(db)
try:
    with conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(native_files)")}
        if "profile" not in cols:
            conn.execute("ALTER TABLE native_files ADD COLUMN profile TEXT")
        if "encoding" not in cols:
            conn.execute("ALTER TABLE native_files ADD COLUMN encoding TEXT")
        conn.execute("DELETE FROM native_files")
        conn.executemany(
            "INSERT OR REPLACE INTO native_files "
            "(id, element, xc, family, relativity, engine, native_format, profile, encoding, path, size, sha256, provenance_path) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
finally:
    conn.close()

print(f"loaded {len(rows)} row(s) into native_files")
PYEOF
