"""Standalone evidence delivery assembler and clean-extract deterministic verifier."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

from native_audit import inspect
from study import (
    ACWF_OXIDES_AE, ACWF_OXIDES_FLEUR, ACWF_OXIDES_WIEN2K,
    CACHE_ROOT, ROOT, canonical_json, sha256_file,
)


def _copy_if_exists(src: Path, dst: Path) -> None:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)


def _stage(root, delivery, revision, include_native, oxide_dir, headline_elk, report_dir):
    # Top-level executive artifacts
    for name in ("DECISION_MEMO.md", "REPORT.md", "claim-register.json"):
        _copy_if_exists(report_dir / name, delivery / name)

    # Frozen lock & references
    _copy_if_exists(root / "campaign-lock.json", delivery / "campaign-lock.json")
    _copy_if_exists(root / "campaign-lock.json.sha256", delivery / "campaign-lock.json.sha256")
    _copy_if_exists(root / "references.json", delivery / "references.json")
    for reference in (ACWF_OXIDES_AE, ACWF_OXIDES_FLEUR, ACWF_OXIDES_WIEN2K):
        _copy_if_exists(reference, delivery / "references" / reference.name)
    _copy_if_exists(root / "replay-summary.json", delivery / "replay-summary.json")

    # The summaries drive the original decision replay.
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

    if include_native:
        omit = shutil.ignore_patterns("scratch", "__pycache__")
        for name in ("intake", "runs", "kfine_cache", "fixed_upfs", "stock_upfs", "plan_checks"):
            source = root / name
            if source.is_dir():
                shutil.copytree(source, delivery / name, dirs_exist_ok=True, ignore=omit)
        (delivery / "native-ledger.json").write_text(canonical_json(inspect(delivery)))

    # Omit solver wavefunctions and restart files from the new Elk checks.
    omit_restart = shutil.ignore_patterns("scratch", "*.bin", "STATE.OUT", "EVEC*.OUT")
    for directory, name in ((oxide_dir, "oxide-transfer"), (headline_elk, "headline-elk")):
        if directory is not None:
            shutil.copytree(directory, delivery / name, ignore=omit_restart)

    # Figures, manuscript assets, harness scripts
    for src_sub in ("figures", "manuscript"):
        sdir = (report_dir if src_sub == "manuscript" else root) / src_sub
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
        ["git", "archive", "--format=tar.gz", "-o", str(src_tar), revision],
        cwd=ROOT,
        check=True,
    )
    (src_dir / "SOURCE_SHA256").write_text(f"{sha256_file(src_tar)}  {src_tar.name}\n")
    (src_dir / "SOURCE_COMMIT").write_text(revision + "\n")

    # Deterministic SHA256SUMS for every file in delivery
    sums = []
    for path in sorted(p for p in delivery.rglob("*") if p.is_file() and p.name != "SHA256SUMS"):
        rel = path.relative_to(delivery).as_posix()
        sums.append(f"{sha256_file(path)}  {rel}")
    (delivery / "SHA256SUMS").write_text("\n".join(sums) + "\n")

    return len(sums)


def build_delivery_bundle(cache_root: Path | None = None, verify: bool = True, *,
                          output_dir: Path | None = None, source_ref: str = "HEAD",
                          include_native: bool = True, oxide_dir: Path | None = None,
                          headline_elk: Path | None = None, report_dir: Path | None = None) -> dict:
    root = (cache_root or CACHE_ROOT).resolve()
    output = (output_dir or root).resolve()
    output.mkdir(parents=True, exist_ok=True)
    revision = subprocess.check_output(["git", "rev-parse", "--verify", f"{source_ref}^{{commit}}"],
                                       cwd=ROOT, text=True).strip()
    name = "PseudoForge-final-campaign-native-evidence.tar.gz" if include_native else "PseudoForge-final-campaign-summary.tar.gz"
    tar_path = output / name
    with tempfile.TemporaryDirectory(prefix=".delivery-", dir=output) as td:
        staging = Path(td)
        delivery = staging / "bundle"
        delivery.mkdir()
        count = _stage(root, delivery, revision, include_native, oxide_dir, headline_elk, report_dir or root)
        candidate = staging / name
        with tarfile.open(candidate, "w:gz", compresslevel=6) as tf:
            tf.add(delivery, arcname="PseudoForge-final-campaign")
        tar_sha = sha256_file(candidate)
        verified = verify_clean_extract(candidate, delivery / "replay-summary.json") if verify else False
        checksum = staging / f"{name}.sha256"
        checksum.write_text(f"{tar_sha}  {name}\n")
        candidate.replace(tar_path)
        checksum.replace(output / checksum.name)
    return {"tarball": str(tar_path), "tarball_sha256": tar_sha, "files_count": count,
            "source_commit": revision, "clean_extract_verified": verified}


def verify_clean_extract(tar_path: Path, expected_summary_path: Path) -> bool:
    """Extract bundle into a fresh temp directory, check SHA256SUMS, and verify deterministic replay."""
    expected_bytes = Path(expected_summary_path).read_bytes()
    with tempfile.TemporaryDirectory(prefix="pf_verify_extract_", dir=tar_path.parent) as td:
        with tarfile.open(tar_path, "r:gz") as tf:
            tf.extractall(td, filter="data")
        extracted = Path(td) / "PseudoForge-final-campaign"
        subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=extracted, check=True, capture_output=True, text=True)
        source = extracted / "source"
        subprocess.run(["sha256sum", "-c", "SOURCE_SHA256"], cwd=source, check=True, capture_output=True)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        subprocess.run([sys.executable, str(extracted / "harness" / "replay.py"), "--cache-root", str(extracted)],
                       check=True, capture_output=True, env=env)
        if (extracted / "replay-summary.json").read_bytes() != expected_bytes:
            raise AssertionError("Replayed summary in clean extract differs from delivered replay-summary.json")
        expected_ledger = extracted / "native-ledger.json"
        oxide = extracted / "oxide-transfer"
        headline = extracted / "headline-elk"
        if expected_ledger.is_file() or oxide.is_dir() or headline.is_dir():
            checkout = Path(td) / "checkout"
            checkout.mkdir()
            with tarfile.open(source / "PseudoForge-source.tar.gz", "r:gz") as tf:
                tf.extractall(checkout, filter="data")
            scripts = checkout / "experiments" / "final-campaign"
            if expected_ledger.is_file():
                ledger = subprocess.check_output([sys.executable, str(scripts / "native_audit.py"), str(extracted)], env=env)
                if ledger != expected_ledger.read_bytes():
                    raise AssertionError("Native ledger differs after reparsing extracted QE outputs")
            if oxide.is_dir():
                results = subprocess.check_output([sys.executable, str(scripts / "oxide_transfer.py"),
                                                   str(oxide), "--replay"], env=env)
                if results != (oxide / "results.json").read_bytes():
                    raise AssertionError("Oxide transfer metrics differ after reparsing extracted raw outputs")
            if headline.is_dir():
                subprocess.run([sys.executable, str(scripts / "reference.py"),
                                "--replay-verification", str(extracted)], check=True, capture_output=True, env=env)
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-root", type=Path, default=CACHE_ROOT)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--source-ref", default="HEAD")
    parser.add_argument("--oxide-transfer", type=Path)
    parser.add_argument("--headline-elk", type=Path)
    parser.add_argument("--report-dir", type=Path)
    parser.add_argument("--summary-only", action="store_true")
    parser.add_argument("--no-verify", action="store_true")
    args = parser.parse_args(argv)
    out = build_delivery_bundle(args.cache_root, verify=not args.no_verify, output_dir=args.output_dir,
                                source_ref=args.source_ref, include_native=not args.summary_only,
                                oxide_dir=args.oxide_transfer, headline_elk=args.headline_elk,
                                report_dir=args.report_dir)
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
