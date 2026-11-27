"""Standalone evidence delivery assembler and clean-extract deterministic verifier."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile

from replay import replay_campaign
from study import ACWF_OXIDES_AE, CACHE_ROOT, ROOT, canonical_json, sha256_file


def _copy_if_exists(src: Path, dst: Path) -> None:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def build_delivery_bundle(cache_root: Path | None = None, verify: bool = True) -> dict:
    root = cache_root or CACHE_ROOT
    delivery = root / "delivery"
    if delivery.exists():
        shutil.rmtree(delivery)
    delivery.mkdir(parents=True, exist_ok=True)

    # Top-level executive artifacts
    for name in ("DECISION_MEMO.md", "REPORT.md", "claim-register.json"):
        _copy_if_exists(root / name, delivery / name)

    # Frozen lock & references
    _copy_if_exists(root / "campaign-lock.json", delivery / "campaign-lock.json")
    _copy_if_exists(root / "campaign-lock.json.sha256", delivery / "campaign-lock.json.sha256")
    _copy_if_exists(root / "references.json", delivery / "references.json")
    _copy_if_exists(ACWF_OXIDES_AE, delivery / "references" / ACWF_OXIDES_AE.name)
    _copy_if_exists(root / "replay-summary.json", delivery / "replay-summary.json")

    # Archived raw intake and search run evidence
    lock = json.loads((root / "campaign-lock.json").read_text())
    for blk in lock["blocks"]:
        bid = blk["block_id"]
        _copy_if_exists(
            root / "intake" / bid / "design_base_fine" / "report.json",
            delivery / "intake" / bid / "design_base_fine" / "report.json",
        )
        _copy_if_exists(
            root / "intake" / bid / "design_kfine" / "report.json",
            delivery / "intake" / bid / "design_kfine" / "report.json",
        )
        for pol in ("uniform", "bayesian", "donor"):
            for seed in lock["seeds"]:
                rdir = root / "runs" / bid / pol / f"seed_{seed}"
                ddir = delivery / "runs" / bid / pol / f"seed_{seed}"
                for fname in ("report.json", "fine_confirmation.json", "donor_plan.json"):
                    _copy_if_exists(rdir / fname, ddir / fname)
                _copy_if_exists(rdir / "bundle" / "protocol.json", ddir / "bundle" / "protocol.json")

    # Figures, manuscript assets, harness scripts
    for src_sub in ("figures", "manuscript"):
        sdir = root / src_sub
        if sdir.is_dir():
            for f in sorted(sdir.iterdir()):
                if f.is_file():
                    _copy_if_exists(f, delivery / src_sub / f.name)

    harness_dir = Path(__file__).resolve().parent
    for pyf in sorted(harness_dir.glob("*.py")) + [harness_dir / "README.md"]:
        _copy_if_exists(pyf, delivery / "harness" / pyf.name)

    # Source snapshot
    src_dir = delivery / "source"
    src_dir.mkdir(parents=True, exist_ok=True)
    src_tar = src_dir / "PseudoForge-source.tar.gz"
    subprocess.run(
        ["git", "archive", "--format=tar.gz", "-o", str(src_tar), "HEAD"],
        cwd=ROOT,
        check=True,
    )
    (src_dir / "SOURCE_SHA256").write_text(f"{sha256_file(src_tar)}  {src_tar.name}\n")

    # Deterministic SHA256SUMS for every file in delivery
    sums = []
    for path in sorted(p for p in delivery.rglob("*") if p.is_file() and p.name != "SHA256SUMS"):
        rel = path.relative_to(delivery).as_posix()
        sums.append(f"{sha256_file(path)}  {rel}")
    (delivery / "SHA256SUMS").write_text("\n".join(sums) + "\n")

    tar_path = root / "PseudoForge-final-campaign-evidence.tar.gz"
    with tarfile.open(tar_path, "w:gz") as tf:
        tf.add(delivery, arcname="PseudoForge-final-campaign")
    tar_sha = sha256_file(tar_path)
    tar_path.with_suffix(".tar.gz.sha256").write_text(f"{tar_sha}  {tar_path.name}\n")

    verified = False
    if verify:
        verified = verify_clean_extract(tar_path, delivery / "replay-summary.json")

    return {
        "delivery_dir": str(delivery),
        "tarball": str(tar_path),
        "tarball_sha256": tar_sha,
        "files_count": len(sums),
        "clean_extract_verified": verified,
    }


def verify_clean_extract(tar_path: Path, expected_summary_path: Path) -> bool:
    """Extract bundle into a fresh temp directory, check SHA256SUMS, and verify deterministic replay."""
    expected_bytes = Path(expected_summary_path).read_bytes()
    with tempfile.TemporaryDirectory(prefix="pf_verify_extract_") as td:
        with tarfile.open(tar_path, "r:gz") as tf:
            tf.extractall(td, filter="data")
        extracted = Path(td) / "PseudoForge-final-campaign"
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=extracted, check=True, capture_output=True, text=True)
        # Re-run replay cleanly inside an isolated copy of extracted directory
        summary = replay_campaign(extracted)
        if canonical_json(summary).encode() != expected_bytes:
            raise AssertionError("Replayed summary in clean extract differs from delivered replay-summary.json")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-root", type=Path, default=CACHE_ROOT)
    parser.add_argument("--no-verify", action="store_true")
    args = parser.parse_args(argv)
    out = build_delivery_bundle(args.cache_root, verify=not args.no_verify)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
