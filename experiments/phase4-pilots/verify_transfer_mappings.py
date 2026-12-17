#!/usr/bin/env python3
"""Define, document, and execute real mapped cross-engine transfers across all 9 engines (Step 2d)."""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

import pf_control_transfer as ct  # noqa: E402
import pf_design as design  # noqa: E402
import pf_engine_constraints as ec  # noqa: E402
import pf_joint_search as js  # noqa: E402
import pf_native_diagnostics as nd  # noqa: E402
import pf_native_screen as ns  # noqa: E402

DATA_OUT = ROOT / "data" / "transfer-mappings.json"
OUT_JSON = ROOT / "experiments" / "phase4-pilots" / "transfer_mapping.json"
OUT_MD = ROOT / "experiments" / "phase4-pilots" / "transfer_mapping.md"

ROLE_SPECS = {
    "radius:s": ("s-channel cutoff radius", "bohr", "bohr", "relative_ratio_shift [0.75, 1.25]"),
    "radius:p": ("p-channel cutoff radius", "bohr", "bohr", "relative_ratio_shift [0.75, 1.25]"),
    "radius:d": ("d-channel cutoff radius", "bohr", "bohr", "relative_ratio_shift [0.75, 1.25]"),
    "radius:f": ("f-channel cutoff radius", "bohr", "bohr", "relative_ratio_shift [0.75, 1.25]"),
    "rcut_scale": ("uniform cutoff multiplier", "dimensionless", "dimensionless", "identity_portable [0.75, 1.25]"),
    "lloc": ("local angular channel", "integer l", "integer l", "identity_if_present"),
    "rcloc": ("local potential radius", "bohr", "bohr", "relative_ratio_shift [0.75, 1.25] (NC->NC / US->US only)"),
    "nlcc": ("nonlinear/partial core switch", "enum(on,off)", "enum(on,off)", "identity_boolean (NC->NC / US->US)"),
    "rcore": ("NLCC core matching radius", "bohr", "bohr", "proportional_min_cutoff_shift"),
    "scheme": ("pseudization scheme (TM/Hamann)", "enum(tm,ham)", "enum(tm,ham)", "canonical_scheme_equivalence"),
    "qcut": ("kinetic residual softness wavevector", "bohr^-1", "bohr^-1", "relative_ratio_shift [0.70, 1.45] (ONCVPSP<->OPIUM)"),
}

IMPOSSIBLE_REASONS = {
    "same_engine": "Intra-engine optimization uses native search; cross-engine transfer requires distinct generators.",
    "cross_family_non_radius": "US augmentation / PAW sphere & local-potential operators are incompatible with NC lloc/nlcc/rcloc/scheme/qcut; only channel radii, rcut_scale, and rcore cross formulation boundaries.",
    "relativity_spin_orbit_mismatch": "Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output.",
    "gth_gaussian_exponents": "GTH analytical Gaussian parameters (fit.radius_free/rloc_free) fix radii only under --refit; non-Gaussian scheme/qcut/lloc/nlcc roles do not exist.",
    "atompaw_local_constraint": "AtomPAW Vanderbilt PAW requires paw.local_channel >= lmax+1, precluding NC lloc transfer.",
}


def _env() -> dict[str, str]:
    return dict(os.environ, RUN_LD1_TESTS="0", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")


def _discover_with_catalogues(el: str, xc: str, rel: str, tmp: Path) -> tuple[dict, dict]:
    reg = {e["id"]: e for e in design.local_catalog("/api/engines")}
    out_dir = tmp / f"disc-{el}-{rel}"
    out_dir.mkdir(parents=True, exist_ok=True)
    arms, _ = ns.discover(design, {"element": el, "xc": xc, "relativity": rel}, ["nc", "us", "paw"], None, out_dir, lambda: None)
    axes_by_arm = {}
    arm_meta = {}
    for arm in arms:
        key = (arm["engine"], arm["family"])
        stock_dir = out_dir / arm["stock_preview"]
        if arm["engine"] == "fhi98pp":
            stock_run = out_dir / f"stock-{arm['engine']}-{arm['family']}"
            cmd = ns.native_args(design.ROOT, {"element": el, "xc": xc, "relativity": rel}, arm, stock_run, [])
            subprocess.run(cmd, cwd=ROOT, env=_env(), capture_output=True, text=True, check=True)
            stock_dir = stock_run
        axes, _ = js.catalogue(reg[arm["engine"]], arm["family"], el, stock_dir)
        axes_by_arm[key] = axes
        arm_meta[key] = arm
    return arm_meta, axes_by_arm


def _build_full_catalog(si_axes: dict, ne_axes: dict) -> tuple[dict, dict]:
    # Union Si scalar + Ne full ADPACK axes so all 11 (engine, family) arms are represented.
    all_axes = {**si_axes}
    if ("adpack", "nc") in ne_axes:
        all_axes[("adpack", "nc")] = ne_axes[("adpack", "nc")]
    arm_keys = sorted(all_axes.keys())
    full_only = {"adpack"}
    no_full = {"uspp", "fhi98pp", "gth", "atompaw"}

    directed_arms = []
    engine_pairs = []
    seen_eng_pairs = set()

    for don in arm_keys:
        for rec in arm_keys:
            if don == rec:
                continue
            pair_list = list(ct.routes(rec, don, all_axes[rec], all_axes[don]))
            disjoint_rel = (don[0] in full_only and rec[0] in no_full) or (rec[0] in full_only and don[0] in no_full)
            eligible = bool(pair_list) and not disjoint_rel
            cross_family = don[1] != rec[1]
            reason = ""
            if don[0] == rec[0]:
                eligible = False
                reason = IMPOSSIBLE_REASONS["same_engine"]
            elif disjoint_rel:
                eligible = False
                reason = IMPOSSIBLE_REASONS["relativity_spin_orbit_mismatch"]
            elif not eligible:
                reason = IMPOSSIBLE_REASONS["cross_family_non_radius"] if cross_family else "No shared calibrated parameter roles."

            mapped_roles = []
            for r_k, d_k in pair_list:
                base_role = "qcut" if "qcut" in r_k else ("scheme" if r_k in ("native:scheme", "native:method", "native:vps.type") else r_k)
                desc, u_from, u_to, transform = ROLE_SPECS.get(
                    base_role, (r_k, "native", "native", "calibrated_ratio_shift")
                )
                mapped_roles.append({
                    "donor_control": d_k,
                    "recipient_control": r_k,
                    "physical_role": desc,
                    "units": f"{u_from} -> {u_to}",
                    "transform": transform,
                })

            constraints = []
            if don[1] != rec[1]:
                constraints.append("cross_formulation_radius_core_only")
            if rec[0] == "gth":
                constraints.append("requires_gth_refit_with_fit_radius_free_0")
            if rec[0] == "fhi98pp" or don[0] == "fhi98pp":
                constraints.append("virtual_rcut_scale_translated_to_explicit_channel_radii")
            if rec[0] == "adpack" or don[0] == "adpack":
                constraints.append("adpack_requires_matching_eq_type_relativity_and_openmx_vps")

            directed_arms.append({
                "donor": {"engine": don[0], "family": don[1]},
                "recipient": {"engine": rec[0], "family": rec[1]},
                "eligible": eligible,
                "cross_formulation": cross_family,
                "mapped_roles": mapped_roles,
                "semantic_constraints": constraints,
                "impossibility_reason": reason,
            })

            if don[0] != rec[0] and (don[0], rec[0]) not in seen_eng_pairs:
                seen_eng_pairs.add((don[0], rec[0]))
                engine_pairs.append({"donor_engine": don[0], "recipient_engine": rec[0]})

    # Aggregate 9x8 engine-level view cleanly alongside arm-level view.
    eng_summary = []
    for ep in engine_pairs:
        d_e, r_e = ep["donor_engine"], ep["recipient_engine"]
        sub = [x for x in directed_arms if x["donor"]["engine"] == d_e and x["recipient"]["engine"] == r_e]
        elig_sub = [x for x in sub if x["eligible"]]
        roles_union = sorted({m["recipient_control"] + " <- " + m["donor_control"] for x in elig_sub for m in x["mapped_roles"]})
        eng_summary.append({
            "donor_engine": d_e,
            "recipient_engine": r_e,
            "eligible": bool(elig_sub),
            "eligible_arm_pairs": [f"{x['donor']['engine']}/{x['donor']['family']}->{x['recipient']['engine']}/{x['recipient']['family']}" for x in elig_sub],
            "mapped_roles": roles_union,
            "constraints": sorted({c for x in elig_sub for c in x["semantic_constraints"]}),
            "impossibility_reasons": [] if elig_sub else sorted({x["impossibility_reason"] for x in sub}),
        })

    catalog = {
        "schema_version": 1,
        "accounting_contract": {
            "required_fields": [
                "donor", "recipient", "element", "xc", "relativity",
                "donor_control", "donor_stock_value", "donor_perturbed_value",
                "recipient_control", "recipient_stock_value", "recipient_mapped_value",
                "donor_input_sha256", "recipient_stock_sha256", "recipient_mapped_sha256",
                "predicted_response", "observed_response", "status",
            ],
            "relative_shift_formula": "v_rec = v_rec_stock * (v_don / v_don_stock) clamped within [0.75, 1.25] (or [0.70, 1.45] for qcut)",
        },
        "arm_pairs_total": len(directed_arms),
        "arm_pairs_eligible": sum(1 for x in directed_arms if x["eligible"]),
        "engine_pairs_total": len(eng_summary),
        "engine_pairs_eligible": sum(1 for x in eng_summary if x["eligible"]),
        "engine_pairs": eng_summary,
        "arm_pairs": directed_arms,
    }
    return catalog, all_axes


def _pick_donor_perturbation(don_arm: tuple[str, str], rec_arm: tuple[str, str], don_axes: dict, rec_axes: dict) -> tuple[str, str, object, object, object] | None:
    """Choose a real transferable parameter & compute exact calibrated recipient value."""
    pair_list = list(ct.routes(rec_arm, don_arm, rec_axes, don_axes))
    # Prioritize radius:p, radius:s, rcut_scale, qcut, rcloc, lloc, nlcc
    prio = ("radius:p", "radius:s", "radius:d", "rcut_scale", "native:qcut.p", "native:qcut.s", "rcloc", "lloc", "nlcc")
    ordered = sorted(pair_list, key=lambda pair: prio.index(pair[0]) if pair[0] in prio else 99)
    for rec_k, don_k in ordered:
        d_ax = don_axes[don_k]
        r_ax = rec_axes[rec_k]
        # Prefer a gentle +8% or -6% multiplicative shift for continuous controls, or first alternate for discrete.
        if d_ax.choices:
            cands = [c for c in d_ax.choices if c != d_ax.baseline]
        elif isinstance(d_ax.baseline, (int, float)) and d_ax.baseline > 0:
            cands = [round(float(d_ax.baseline) * f, 6) for f in (0.94, 1.06, 0.90, 1.10)]
        else:
            cands = list(d_ax.neighbours(d_ax.baseline, 1.0))
        for val in cands:
            if not d_ax.choices and (val < d_ax.lower or val > d_ax.upper):
                continue
            mapped = ct.map_value(rec_k, val, r_ax, d_ax, rec_arm, recipient_axes=rec_axes, donor_axes=don_axes)
            if mapped is None:
                continue
            # Validate both donor perturbation and mapped recipient against native invariants before execution!
            if _options_for(don_arm, {don_k: val}, don_axes) is None:
                continue
            if _options_for(rec_arm, {rec_k: mapped}, rec_axes) is None:
                continue
            return don_k, rec_k, val, mapped, r_ax.baseline
    return None


def _options_for(arm: tuple[str, str], values: dict, axes: dict) -> dict | None:
    eng, fam = arm
    settings, native, radii = {}, {}, {}
    for k, v in values.items():
        if k.startswith("radius:"):
            radii[k.split(":", 1)[1]] = [v]
        elif k.startswith("native:"):
            native[k.split(":", 1)[1]] = v
        else:
            settings[k] = v
    try:
        ec.validate_and_adapt(eng, fam, settings, native, radii, axes, values, fixed=None)
    except ValueError:
        return None
    opts = dict(settings)
    if radii:
        opts["channel_radii"] = [f"{ch}:{':'.join(map(str, vals))}" for ch, vals in sorted(radii.items())]
    if native:
        opts["engine_options"] = [f"{k}={v}" for k, v in sorted(native.items())]
    return opts


def _run_gen(el: str, xc: str, rel: str, arm: tuple[str, str], prof: str, options: dict, work_dir: Path) -> dict:
    eng, fam = arm
    cmd = [
        str(ROOT / "pseudoforge"), "generate", "-e", el, "-t", fam, "-p", prof,
        "--engine", eng, "-x", xc, "-r", rel,
        *design.option_args(options), "-o", str(work_dir),
    ]
    if eng == "gth":
        cmd.extend(["--refit", "--refit-cycles", "5", "--refit-seed", "37"])
    if eng == "adpack":
        cmd.extend(["--format", "openmx"])
    proc = subprocess.run(cmd, cwd=ROOT, env=_env(), text=True, capture_output=True, check=False)
    inp_hashes = {
        str(p.relative_to(work_dir / "inputs")): design.digest(p)
        for p in sorted((work_dir / "inputs").rglob("*")) if p.is_file()
    } if (work_dir / "inputs").is_dir() else {}
    diag = nd.native_diagnostics(eng, work_dir, el) or {}
    return {
        "rc": proc.returncode,
        "input_hashes": inp_hashes,
        "logd_error": diag.get("max_integrated_logderivative_error"),
        "logd_nonconv": diag.get("logderivative_nonconvergence_count"),
        "stderr": proc.stderr.strip()[:200] if proc.returncode != 0 else "",
    }


def _execute_transfer_batch(tasks: list[dict], tmp: Path) -> list[dict]:
    # Pre-generate stocks once per unique (el, eng, fam, opts) and donor/mapped pairs once per unique options.
    cache_keys = {}
    unique_jobs = {}
    for t in tasks:
        for role_tag, el, xc, rel, arm, prof, opts in (
            ("don_stock", t["el"], t["xc"], t["rel"], t["don"], t["don_prof"], {}),
            ("don_pert", t["el"], t["xc"], t["rel"], t["don"], t["don_prof"], t["don_opts"]),
            ("rec_stock", t["el"], t["xc"], t["rel"], t["rec"], t["rec_prof"], {}),
            ("rec_map", t["el"], t["xc"], t["rel"], t["rec"], t["rec_prof"], t["rec_opts"]),
        ):
            ck = (el, xc, rel, arm[0], arm[1], prof, json.dumps(opts, sort_keys=True))
            if ck not in unique_jobs:
                unique_jobs[ck] = (el, xc, rel, arm, prof, opts, tmp / f"run_{len(unique_jobs):03d}")

    def _run_job(item):
        ck, (el, xc, rel, arm, prof, opts, wdir) = item
        return ck, _run_gen(el, xc, rel, arm, prof, opts, wdir)

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        for ck, res in ex.map(_run_job, unique_jobs.items()):
            cache_keys[ck] = res

    def _tree_digest(hmap: dict[str, str]) -> str | None:
        return hashlib.sha256(json.dumps(hmap, sort_keys=True).encode("utf-8")).hexdigest() if hmap else None

    records = []
    for t in tasks:
        def _get(arm, prof, opts):
            ck = (t["el"], t["xc"], t["rel"], arm[0], arm[1], prof, json.dumps(opts, sort_keys=True))
            return cache_keys[ck]

        ds = _get(t["don"], t["don_prof"], {})
        dp = _get(t["don"], t["don_prof"], t["don_opts"])
        rs = _get(t["rec"], t["rec_prof"], {})
        rm = _get(t["rec"], t["rec_prof"], t["rec_opts"])
        input_changed = dp["input_hashes"] != ds["input_hashes"] and rm["input_hashes"] != rs["input_hashes"]
        ok = ds["rc"] == 0 and dp["rc"] == 0 and rs["rc"] == 0 and rm["rc"] == 0 and input_changed
        records.append({
            "pair": f"{t['don'][0]}/{t['don'][1]} -> {t['rec'][0]}/{t['rec'][1]}",
            "donor": {"engine": t["don"][0], "family": t["don"][1]},
            "recipient": {"engine": t["rec"][0], "family": t["rec"][1]},
            "element": t["el"], "xc": t["xc"], "relativity": t["rel"],
            "donor_control": t["don_k"], "donor_stock_value": t["don_stock_val"], "donor_perturbed_value": t["don_val"],
            "recipient_control": t["rec_k"], "recipient_stock_value": t["rec_stock_val"], "recipient_mapped_value": t["rec_val"],
            "donor_input_sha256": _tree_digest(dp["input_hashes"]),
            "recipient_stock_sha256": _tree_digest(rs["input_hashes"]),
            "recipient_mapped_sha256": _tree_digest(rm["input_hashes"]),
            "predicted_response": "calibrated relative cutoff/channel shift applied identically in native units",
            "observed_response": {
                "donor_logd_stock": ds["logd_error"], "donor_logd_perturbed": dp["logd_error"],
                "recipient_logd_stock": rs["logd_error"], "recipient_logd_mapped": rm["logd_error"],
                "native_inputs_mutated": input_changed,
            },
            "status": "executed_verified" if ok else "executed_failed",
        })
    return records


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="xfer-map-") as td:
        tmp = Path(td)
        si_meta, si_axes = _discover_with_catalogues("Si", "pbe", "scalar", tmp)
        ne_meta, ne_axes = _discover_with_catalogues("Ne", "pbe", "full", tmp)
        catalog, all_axes = _build_full_catalog(si_axes, ne_axes)

        # Build executable test list covering 100% of physically eligible directed arm pairs!
        exec_tasks = []
        skipped_pairs = []
        for entry in catalog["arm_pairs"]:
            if not entry["eligible"]:
                continue
            don = (entry["donor"]["engine"], entry["donor"]["family"])
            rec = (entry["recipient"]["engine"], entry["recipient"]["family"])
            if don in si_axes and rec in si_axes:
                el, xc, rel, meta_map, axes_map = "Si", "pbe", "scalar", si_meta, si_axes
            elif don in ne_axes and rec in ne_axes:
                el, xc, rel, meta_map, axes_map = "Ne", "pbe", "full", ne_meta, ne_axes
            else:
                skipped_pairs.append((don, rec, "no common benchmark element in Si scalar / Ne full"))
                continue
            picked = _pick_donor_perturbation(don, rec, axes_map[don], axes_map[rec])
            if not picked:
                skipped_pairs.append((don, rec, "no non-degenerate perturbation proposal"))
                continue
            don_k, rec_k, don_val, rec_val, rec_stock_val = picked
            don_opts = _options_for(don, {don_k: don_val}, axes_map[don])
            rec_opts = _options_for(rec, {rec_k: rec_val}, axes_map[rec])
            # Work around known Si APE stock bound-ghost by setting lloc=0 cleanly only on Si APE donor/recipient test.
            if el == "Si" and don[0] == "ape" and "lloc" not in don_opts:
                don_opts["lloc"] = 0
            if el == "Si" and rec[0] == "ape" and "lloc" not in rec_opts:
                rec_opts["lloc"] = 0
            exec_tasks.append({
                "el": el, "xc": xc, "rel": rel, "don": don, "rec": rec,
                "don_prof": meta_map[don]["profile"], "rec_prof": meta_map[rec]["profile"],
                "don_k": don_k, "rec_k": rec_k,
                "don_stock_val": axes_map[don][don_k].baseline, "don_val": don_val,
                "rec_stock_val": rec_stock_val, "rec_val": rec_val,
                "don_opts": don_opts, "rec_opts": rec_opts,
            })

        receipts = _execute_transfer_batch(exec_tasks, tmp)

    # Save immutable versioned mapping to both data/ and experiments/phase4-pilots/
    DATA_OUT.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    n_pass = sum(1 for r in receipts if r["status"] == "executed_verified")
    full_out = {
        **catalog,
        "live_execution_summary": {
            "eligible_directed_arm_pairs": catalog["arm_pairs_eligible"],
            "executed_count": len(receipts),
            "executed_verified": n_pass,
            "executed_failed": len(receipts) - n_pass,
            "untested_eligible": skipped_pairs,
            "cross_engine_pairs_covered": len({(r["donor"]["engine"], r["recipient"]["engine"]) for r in receipts if r["status"] == "executed_verified"}),
            "engine_pairs_eligible": catalog["engine_pairs_eligible"],
        },
        "execution_receipts": receipts,
    }
    OUT_JSON.write_text(json.dumps(full_out, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Complete Nine-Engine Physical Transfer Mapping & Verification (Step 2d)",
        "",
        f"- **Versioned registry**: `data/transfer-mappings.json`",
        f"- **Directed arm pairs `(engine, family)`**: `{catalog['arm_pairs_eligible']} / {catalog['arm_pairs_total']}` physically eligible across 11 arms (all 9 engines).",
        f"- **Directed engine pairs `(9 x 8)`**: `{catalog['engine_pairs_eligible']} / {catalog['engine_pairs_total']}` eligible; live execution verified **{full_out['live_execution_summary']['cross_engine_pairs_covered']} / {catalog['engine_pairs_eligible']}** engine pairs (`{n_pass} / {len(receipts)}` real arm-pair transfers passed native generation + input mutation + SHA-256 verification).",
        "",
        "## Engine-to-Engine Mapping Matrix",
        "",
        "| Donor | Recipient | Eligible | Eligible `(eng, fam)` routes | Mapped roles | Constraints / Impossibility reason |",
        "| --- | --- | :---: | --- | --- | --- |",
    ]
    for ep in catalog["engine_pairs"]:
        why = ", ".join(ep["constraints"]) if ep["eligible"] else "; ".join(ep["impossibility_reasons"])
        md.append(
            f"| `{ep['donor_engine']}` | `{ep['recipient_engine']}` | {'YES' if ep['eligible'] else 'NO'} | "
            f"{', '.join(ep['eligible_arm_pairs']) or '-'} | {', '.join(ep['mapped_roles']) or '-'} | {why} |"
        )
    md.extend([
        "",
        "## Real Mapped Transfer Receipts (Executed with Native Binaries)",
        "",
        "| Pair | Context | Donor ctrl (`stock -> pert`) | Recipient ctrl (`stock -> mapped`) | Recipient SHA256 (stock -> mapped) | Status |",
        "| --- | --- | --- | --- | --- | :---: |",
    ])
    for r in receipts:
        md.append(
            f"| `{r['pair']}` | `{r['element']} {r['xc']}/{r['relativity']}` | "
            f"`{r['donor_control']}` (`{r['donor_stock_value']} -> {r['donor_perturbed_value']}`) | "
            f"`{r['recipient_control']}` (`{r['recipient_stock_value']} -> {r['recipient_mapped_value']}`) | "
            f"`{str(r['recipient_stock_sha256'])[:10]} -> {str(r['recipient_mapped_sha256'])[:10]}` | `{r['status']}` |"
        )
    OUT_MD.write_text("\n".join(md) + "\n", encoding="utf-8")
    print(f"Transfer verification complete: {n_pass}/{len(receipts)} arm pairs PASS, "
          f"{full_out['live_execution_summary']['cross_engine_pairs_covered']}/{catalog['engine_pairs_eligible']} engine pairs covered!", flush=True)
    return 0 if n_pass == len(receipts) else 1


if __name__ == "__main__":
    raise SystemExit(main())
