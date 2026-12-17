#!/usr/bin/env python3
"""Parallel independent matched replay for Pilot 3 (Zr PBE/full) verified finalists."""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import pf_design as design  # noqa: E402
import pf_material_search as material  # noqa: E402


def _replay_one(task: dict) -> tuple[str, dict]:
    pilot = pathlib.Path("/home/mammadzi/.cache/pseudoforge/phase4-pilots/zr-pbe-full-openmx")
    proto_path = pilot / "material-inputs/protocol.json"
    pw = pathlib.Path.home() / ".pseudoforge/bin/pw.x"
    env = dict(os.environ, RUN_LD1_TESTS="0", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMPI_MCA_btl="^uct")

    eng = task["engine"]
    fam = task["family"]
    prof = task["profile"]
    ms = task["ms"]
    key = f"{eng}/{fam}/{ms['id']}"

    with tempfile.TemporaryDirectory(prefix=f"zr-replay-{eng}-{fam}-") as td:
        td_path = pathlib.Path(td)
        proj = td_path / f"{eng}-{fam}"
        cmd = [
            str(ROOT / "pseudoforge"), "generate", "-e", "Zr", "-t", fam,
            "-p", prof, "--engine", eng, "-x", "pbe", "-r", "full",
            *design.option_args(ms.get("options") or {}), "-o", str(proj),
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        orig_upf = pilot / ms["output"]
        rebuilt_upf = (sorted((proj / "pseudos").glob("*.UPF")) + sorted((proj / "pseudos").glob("*.upf")))[0]
        orig_sha = hashlib.sha256(orig_upf.read_bytes()).hexdigest()
        reb_sha = hashlib.sha256(rebuilt_upf.read_bytes()).hexdigest()

        # Check non-date header equivalence cleanly in addition to SHA-256.
        strip_date = lambda s: "\n".join(line for line in s.splitlines() if "date=" not in line and "Generated" not in line)
        semantic_upf_match = strip_date(orig_upf.read_text(errors="replace")) == strip_date(rebuilt_upf.read_text(errors="replace"))

        p2 = design.load_protocol(
            proto_path,
            reference_candidate={"id": f"{eng}-{fam}-replay", "engine": eng, "family": fam, "profile": prof, "ecutwfc": 60.0, "ecutrho": 480.0},
        )
        p2["timeout_seconds"] = 1800
        splits_res = {}
        trial_stub = {
            "id": f"{eng}-{fam}-replay",
            "status": "generated",
            "output": str(rebuilt_upf.relative_to(td_path)),
            "sha256": reb_sha,
            "valence_electrons": ms["valence_electrons"],
            "valence_compatible": True,
        }
        arm_stub = {"engine": eng, "family": fam, "profile": prof}
        for sp in ("train", "test", "audit"):
            res = material.assess(
                design, p2, trial_stub, td_path, pw, env, lambda: None, sp,
                work_dir=td_path / f"w-{eng}-{fam}-{sp}", arm=arm_stub, consumers={"upf": {"path": str(pw), "available": True}}, target={"element": "Zr"},
            )
            if not res.get("resolved"):
                raise RuntimeError(f"Replay {key} {sp} unresolved: {res}")
            splits_res[sp] = {
                "passes": res["passes"],
                "err": res["error"],
                "meV_atom": res["error"] * 5.0 if res.get("error") is not None else None,
                "drift": res.get("drift"),
            }
        recorded = {
            "train": ms["training"]["error"],
            "test": ms["qualification"]["error"],
            "audit": ms["audit"]["error"],
        }
        max_diff = max(abs(splits_res[k]["err"] - recorded[k]) for k in recorded)
        return key, {
            "recorded_sha256": ms["sha256"],
            "orig_file_sha256": orig_sha,
            "rebuilt_upf_sha256": reb_sha,
            "exact_sha_match": orig_sha == reb_sha == ms["sha256"],
            "semantic_upf_match_ignoring_date": semantic_upf_match,
            "replayed": splits_res,
            "recorded_err": recorded,
            "max_err_diff": max_diff,
        }


def main() -> int:
    pilot = pathlib.Path("/home/mammadzi/.cache/pseudoforge/phase4-pilots/zr-pbe-full-openmx")
    d = json.loads((pilot / "native-screen.json").read_text())
    tasks = []
    for arm in d["arms"]:
        ms = arm.get("material_selection")
        if isinstance(ms, dict) and "output" in ms:
            tasks.append({
                "engine": arm["engine"],
                "family": arm["family"],
                "profile": arm.get("active_profile") or arm["profile"],
                "ms": ms,
            })
    out_path = pathlib.Path("/home/mammadzi/.cache/pseudoforge/phase4-pilots/zr_replay_verified.json")
    out_rep = json.loads(out_path.read_text()) if out_path.is_file() else {}
    pending = [t for t in tasks if f"{t['engine']}/{t['family']}/{t['ms']['id']}" not in out_rep]
    if not pending:
        print("All Zr finalists already replayed cleanly.")
        return 0
    with concurrent.futures.ProcessPoolExecutor(max_workers=len(pending)) as ex:
        for key, rec in ex.map(_replay_one, pending):
            out_rep[key] = rec
            out_path.write_text(json.dumps(out_rep, indent=2) + "\n")
            print(f"Replayed {key}: max_err_diff={rec['max_err_diff']:.3e}, semantic_upf_match={rec['semantic_upf_match_ignoring_date']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
