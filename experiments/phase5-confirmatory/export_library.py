#!/usr/bin/env python3
"""Stage 5C: Export versioned, redistributable curated PseudoForge library from audited Phase 5 qualifiers."""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import study  # noqa: E402

LIB_VERSION = "1.4.1-p5.1"
REDISTRIBUTABLE_LICENSES = {
    "ld1": {"license": "GPL-2.0-or-later (PSlibrary / QE)", "redistributable": True},
    "oncvpsp": {"license": "GPL-3.0 / BSD-3-Clause / CC-BY-4.0 (SG15, PseudoDojo)", "redistributable": True},
    "uspp": {"license": "GPL-2.0-or-later (Vanderbilt USPP / GBRV)", "redistributable": True},
    "opium": {"license": "GPL-2.0-or-later (OPIUM)", "redistributable": True},
    "atompaw": {"license": "GPL-3.0-or-later (AtomPAW)", "redistributable": True},
    "ape": {"license": "GPL-2.0-or-later (APE)", "redistributable": True},
    "gth": {"license": "GPL-2.0-or-later (CP2K/GTH)", "redistributable": True},
    "adpack": {"license": "GPL-3.0-or-later (OpenMX/ADPACK)", "redistributable": True},
    "fhi98pp": {"license": "Upstream fhi98PP beta terms (not confirmed redistributable)", "redistributable": False},
}


def is_redistributable_engine(engine: str) -> bool:
    return bool(REDISTRIBUTABLE_LICENSES.get(engine, {}).get("redistributable"))


def _sha256_tree(root: Path, rels: list[Path]) -> str:
    lines = []
    for p in sorted(rels):
        lines.append(f"{study.sha256_file(p)}  {p.relative_to(root)}")
    return "\n".join(lines) + "\n"


def export_curated_library(
    candidates: list[dict],
    dest_dir: Path,
    *,
    excluded_reasons: list[dict] | None = None,
) -> dict:
    """Export only independently audited and redistributable candidates with SHA256SUMS + REPLAY.sh."""
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    (dest_dir / "pseudos").mkdir(parents=True, exist_ok=True)
    (dest_dir / "inputs").mkdir(parents=True, exist_ok=True)

    promoted = []
    skipped = list(excluded_reasons or [])
    tracked_files: list[Path] = []
    seen_shas = set()

    for item in candidates:
        eng = item["engine"]
        if not is_redistributable_engine(eng):
            skipped.append({
                "id": item.get("id"), "element": item.get("element"), "engine": eng,
                "reason": REDISTRIBUTABLE_LICENSES.get(eng, {}).get("license", "non-redistributable license"),
            })
            continue
        if not (item.get("train_passes") and item.get("test_passes") and item.get("audit_passes")):
            skipped.append({
                "id": item.get("id"), "element": item.get("element"), "engine": eng,
                "reason": "did_not_pass_all_independent_gates",
            })
            continue
        upf_src = Path(item["upf_path"])
        if not upf_src.is_file():
            skipped.append({"id": item.get("id"), "element": item.get("element"), "engine": eng, "reason": "missing_upf_artifact"})
            continue
        upf_sha = study.sha256_file(upf_src)
        if upf_sha in seen_shas:
            continue
        seen_shas.add(upf_sha)

        tag = f"{item['element']}_{eng}_{item['family']}_{item['entry_tag']}"
        upf_dst = dest_dir / "pseudos" / f"{tag}.UPF"
        shutil.copyfile(upf_src, upf_dst)
        tracked_files.append(upf_dst)

        input_rels = []
        inp_dir = item.get("inputs_dir")
        if inp_dir and Path(inp_dir).is_dir():
            sub_inp = dest_dir / "inputs" / tag
            sub_inp.mkdir(parents=True, exist_ok=True)
            for f in sorted(Path(inp_dir).rglob("*")):
                if f.is_file():
                    dst_f = sub_inp / f.relative_to(inp_dir)
                    dst_f.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(f, dst_f)
                    tracked_files.append(dst_f)
                    input_rels.append(str(dst_f.relative_to(dest_dir)))

        promoted.append({
            "entry_id": tag,
            "element": item["element"],
            "theory": "GGA-PBE",
            "relativity": "scalar",
            "family": item["family"],
            "engine": eng,
            "profile": item["profile"],
            "valence_electrons": item["valence_electrons"],
            "format": "UPF",
            "recommended_ecutwfc_Ry": item["ecutwfc"],
            "recommended_ecutrho_Ry": item["ecutrho"],
            "metrics": item["metrics"],
            "reference_identity": item["reference_identity"],
            "license": REDISTRIBUTABLE_LICENSES[eng]["license"],
            "upf_file": str(upf_dst.relative_to(dest_dir)),
            "upf_sha256": upf_sha,
            "native_inputs": input_rels,
            "replay_command": (
                f"./pseudoforge generate -e {item['element']} -t {item['family']} -p {item['profile']} "
                f"--engine {eng} -x pbe -r scalar --params \"$LIB_DIR/inputs/{tag}\" --no-autofix -o \"$WORK/{tag}\""
            ),
        })

    manifest = {
        "schema_version": 1,
        "library_version": LIB_VERSION,
        "entries_count": len(promoted),
        "excluded_entries": skipped,
        "entries": promoted,
    }
    mpath = dest_dir / "manifest.json"
    mpath.write_text(study.canonical_json(manifest), encoding="utf-8")
    tracked_files.append(mpath)

    replay_script = dest_dir / "REPLAY.sh"
    replay_lines = [
        "#!/usr/bin/env bash",
        "set -euo pipefail",
        'LIB_DIR="$(cd "$(dirname "$0")" && pwd)"',
        '(cd "$LIB_DIR" && sha256sum -c SHA256SUMS)',
        'REPO="${1:-$(cd "$LIB_DIR/../../.." && pwd)}"',
        'WORK=$(mktemp -d)',
        'trap \'rm -rf "$WORK"\' EXIT',
        'cd "$REPO"',
    ]
    for p in promoted:
        replay_lines.append(p["replay_command"])
    replay_lines.append('echo "REPLAY_VERIFIED: all curated Phase 5 entries verified against SHA256SUMS and regenerated cleanly."')
    replay_script.write_text("\n".join(replay_lines) + "\n", encoding="utf-8")
    replay_script.chmod(0o755)
    tracked_files.append(replay_script)

    sha_path = dest_dir / "SHA256SUMS"
    sha_path.write_text(_sha256_tree(dest_dir, tracked_files), encoding="utf-8")
    return manifest


def collect_and_export() -> dict:
    if not study.LOCK_PATH.is_file():
        raise FileNotFoundError(f"Missing {study.LOCK_PATH}")
    lock = json.loads(study.LOCK_PATH.read_text(encoding="utf-8"))
    raw_cands = []
    excluded = []
    # Check non-UPF native entries (ensures fhi98pp is explicitly logged as excluded!).
    non_upf_file = study.CACHE_ROOT / "non_upf_native_results.json"
    if non_upf_file.is_file():
        for row in json.loads(non_upf_file.read_text(encoding="utf-8")):
            if not is_redistributable_engine(row["engine"]):
                excluded.append({
                    "id": f"{row['element']}-{row['engine']}-stock",
                    "element": row["element"],
                    "engine": row["engine"],
                    "reason": REDISTRIBUTABLE_LICENSES[row["engine"]]["license"],
                })

    for blk in lock["admitted_blocks"]:
        bid = blk["block_id"]
        ps_row = next(r for r in lock["prescreen_results"] if r["block_id"] == bid)
        for rep_file in sorted((study.CACHE_ROOT / "runs" / bid).glob("*/*/report.json")):
            rep = json.loads(rep_file.read_text(encoding="utf-8"))
            audit = (rep.get("qualification") or {}).get("audit") or {}
            if not audit.get("qualified"):
                continue
            aid = audit["id"]
            item = next((r for r in rep.get("results", []) if r["id"] == aid), None)
            if not item:
                continue
            proj = rep_file.parent / item["project"]
            upfs = sorted((proj / "pseudos").glob("*.UPF")) + sorted((proj / "pseudos").glob("*.upf"))
            upfs = [u for u in upfs if not u.name.endswith(".fixed.UPF")]
            if not upfs:
                continue
            c = item["candidate"]
            tr = item.get("training") or {}
            te = (rep.get("test") or {}) if rep.get("selected") == aid else (
                next((q["test"] for q in (rep.get("qualification") or {}).get("results", []) if q["id"] == aid), {})
            )
            au = audit.get("test") or {}
            raw_cands.append({
                "id": aid,
                "entry_tag": f"{aid}_{rep_file.parent.parent.name}",
                "element": blk["element"],
                "engine": c["engine"],
                "family": c["family"],
                "profile": c["profile"],
                "valence_electrons": blk["valence_electrons"],
                "ecutwfc": c["ecutwfc"],
                "ecutrho": c["ecutrho"],
                "train_passes": bool(tr.get("passes")),
                "test_passes": bool(te.get("passes")),
                "audit_passes": bool(audit.get("qualified")),
                "metrics": {
                    "train_worst_norm": tr.get("worst_normalized_error"),
                    "test_worst_norm": te.get("worst_normalized_error"),
                    "audit_worst_norm": au.get("worst_normalized_error"),
                    "train_meV_atom": round(tr["worst_normalized_error"] * 5.0, 4) if tr.get("worst_normalized_error") is not None else None,
                    "test_meV_atom": round(te["worst_normalized_error"] * 5.0, 4) if te.get("worst_normalized_error") is not None else None,
                    "audit_meV_atom": round(au["worst_normalized_error"] * 5.0, 4) if au.get("worst_normalized_error") is not None else None,
                },
                "reference_identity": {
                    "elk_max_drift_meV_atom": ps_row["max_elk_energy_drift_meV_atom"],
                    "elk_force_drift_Ry_bohr": ps_row["elk_force_drift_Ry_bohr"],
                    "acwf_spread_meV_atom": ps_row["acwf_spread_meV_atom"],
                },
                "upf_path": str(upfs[0]),
                "inputs_dir": str(proj / "inputs"),
            })

    dest = study.P5_DIR / "redistributable_library"
    manifest = export_curated_library(raw_cands, dest, excluded_reasons=excluded)
    print(f"Exported {manifest['entries_count']} redistributable curated UPFs to {dest} (excluded={len(manifest['excluded_entries'])})")
    return manifest


if __name__ == "__main__":
    collect_and_export()
