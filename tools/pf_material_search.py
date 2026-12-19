"""Score native search candidates against a frozen material benchmark across UPF and non-UPF consumers."""
import json
import math
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from pf_auto_reference import VALENCE, format_valence_guidance, prepare, valence_advisory
import pf_elk_reference as elk
import pf_consumer as consumer_adapter
from pf_native_diagnostics import REJECTED_GHOSTS
from pf_search_policy import candidate_cost, rank_candidates, validate_selection


def prepare_reference(design, args, output, target, arms, settings, check_stop):
    arm = next((arm for arm in arms if arm["format"] == "upf"), arms[0])
    wave = design.finite(settings.get("ecutwfc", 90.0), "ecutwfc", positive=True)
    rho = design.finite(settings.get("ecutrho", wave * (4 if all(a["family"] == "nc" for a in arms) else 10)),
                        "ecutrho", positive=True)
    if arm["format"] == "upf":
        candidate = {"id": "reference-settings", "engine": arm["engine"], "family": arm["family"],
                     "profile": arm["profile"], "ecutwfc": wave, "ecutrho": rho, "stock": True}
    else:
        candidate = {"id": "reference-settings", "engine": "ld1", "family": arm["family"],
                     "profile": "psl-high", "ecutwfc": wave, "ecutrho": rho, "stock": True}
    with TemporaryDirectory(prefix="pseudoforge-material-") as temporary:
        source = args.material_reference
        evidence = {"provider": "import" if source else "acwf"}
        receipts_dir = None
        if source and source.name == "protocol.json" and (source.parent / "elk/metadata.json").is_file():
            project = source.parent.parent
            for name in ("reference.json", "native-screen.json"):
                manifest = project / name
                if manifest.is_file():
                    recorded = json.loads(manifest.read_text())
                    recorded = recorded.get("material_reference", recorded)
                    if recorded.get("provider") == "elk" and recorded.get("protocol") == str(source.relative_to(project)):
                        design.verify_inputs(source.parent, recorded["input_hashes"])
                        receipts_dir = source.parent / "elk"
                        evidence["provider"] = "elk"
                        break
            if receipts_dir is None:
                raise ValueError("import the Elk protocol together with its original report and archived evidence")
        if source is None:
            catalog_fit = (target["xc"], target["relativity"]) == ("pbe", "scalar")
            provider = args.reference_source
            if provider != "elk" and catalog_fit:
                try:
                    source = prepare(Path(temporary), target["element"],
                                     [value.strip().lower() for value in (args.phases or "diamond,fcc,bcc").split(",")],
                                     args.valence, wave=wave, rho=rho, cache=args.reference_cache,
                                     base_mesh=args.reference_k_mesh or 6, fine_mesh=args.reference_fine_k_mesh or 8)
                except (ValueError, OSError):
                    if provider != "auto":
                        raise
            if source is None and provider in ("elk", "auto"):
                valence = args.valence if args.valence is not None else VALENCE.get(target["element"])
                if valence is None:
                    raise ValueError(format_valence_guidance(
                        target["element"],
                        "Elk needs the intended core/valence partition",
                    ))
                source, evidence = elk.prepare(design, args, target, Path(temporary), wave=wave, rho=rho,
                                               valence=valence, check_stop=check_stop)
                if args.plan:
                    evidence["qe_refinements"] = args.qe_refinements
                    return None, evidence
                receipts_dir = Path(temporary) / "elk"
            elif source is None:
                raise ValueError("automatic ACWF benchmarks require scalar-relativistic PBE")
        protocol = design.load_protocol(source, reference_candidate=candidate)
        if getattr(args, "pw_timeout", None) is not None or os.environ.get("PW_TIMEOUT"):
            protocol["timeout_seconds"] = design.resolve_pw_timeout(
                args, protocol.get("timeout_seconds"), target["relativity"]
            )
        if any(protocol[key] != target[key] for key in ("element", "xc", "relativity")):
            raise ValueError("material reference element, XC and relativity must match the search")
        if "valence_electrons" not in protocol or "convergence" not in protocol:
            raise ValueError("material reference requires fixed valence and a convergence ladder")
        if args.qe_refinements is not None:
            protocol["convergence"]["max_refinements"] = args.qe_refinements
            design.convergence_settings(protocol)
        valence = protocol["valence_electrons"]
        if args.valence is not None and not math.isclose(valence, args.valence, rel_tol=0, abs_tol=1e-6):
            raise ValueError("material reference does not match --valence")
        cases = protocol["benchmarks"]
        if not any(case["split"] == "audit" for case in cases):
            raise ValueError("material reference requires an independent audit split")
        if any(case["reference"]["kind"] != "all-electron" for case in cases):
            raise ValueError("material reference requires all-electron observables in every split")
        archive = output / "material-inputs"
        hashes = design.archive_protocol(protocol, source.read_bytes(), archive)
        if receipts_dir:
            shutil.copytree(receipts_dir, archive / "elk")
            receipts = design.native_files(archive / "elk")
            design.sync_evidence(receipts, archive)
            hashes.update({str(file.relative_to(archive)): design.digest(file) for file in receipts})
        protocol = design.load_protocol(archive / "protocol.json")
    metadata = {"description": protocol.get("reference_description"), "ecutwfc": wave, "ecutrho": rho,
                "valence_electrons": valence, "input_hashes": hashes,
                "qe_refinements": protocol["convergence"].get("max_refinements", 0),
                "provider": evidence["provider"], "protocol": str((archive / "protocol.json").relative_to(output))}
    if evidence["provider"] == "elk":
        metadata["provider_evidence"] = "material-inputs/elk/metadata.json"
    if adv := valence_advisory(target["element"], valence):
        metadata["valence_advisory"] = adv
    return protocol, metadata


def ineligible_reason(protocol, trial):
    """Return structured reason when a generated trial fails cheap L1-L4 pre-screening before DFT."""
    ghost = trial.get("ghost_check", {}).get("status")
    if ghost in REJECTED_GHOSTS:
        return "atomic_precheck_failed", f"native ghost status: {ghost}"
    if trial.get("status") != "generated":
        return "generator_failed", trial.get("error", "candidate generation did not produce an artifact")
    if not trial.get("valence_compatible", True) or not math.isclose(
        trial.get("valence_electrons", 0), protocol["valence_electrons"], rel_tol=0, abs_tol=1e-6
    ):
        return "valence_mismatch", f"valence {trial.get('valence_electrons')} differs from protocol {protocol['valence_electrons']}"
    if trial.get("native", {}).get("transferability") in ("ghost", "fail"):
        return "atomic_precheck_failed", f"atomic transferability={trial.get('native', {}).get('transferability')}"
    if (trial.get("logderivative_nonconvergence_count") or 0) > 0:
        return "atomic_precheck_failed", "atomic log-derivative non-convergence before DFT"
    return None


def eligible(protocol, trial):
    return ineligible_reason(protocol, trial) is None


def assess(design, protocol, trial, output, pw, env, check_stop, split, *,
           deadline=None, work_dir=None, arm=None, consumers=None, target=None):
    if trial.get("status") != "generated" or not trial.get("output"):
        return {
            "resolved": False,
            "passes": False,
            "consumer": (consumers or {}).get((arm or {}).get("format", "upf"), {}).get("consumer", "qe"),
            "format": (arm or {}).get("format", "upf"),
            "failure_stage": "generator_failed",
            "failure_reason": trial.get("error", "candidate generation did not produce an artifact"),
        }
    potential = output / trial["output"]
    project = potential.parent.parent
    fmt = (arm or {}).get("format", "upf")
    if fmt != "upf":
        c_meta = (consumers or {}).get(fmt, {})
        if not c_meta.get("available"):
            return {
                "resolved": False, "passes": False,
                "consumer": c_meta.get("consumer", consumer_adapter.consumer_for_format(fmt)),
                "format": fmt,
                "failure_stage": "consumer_failed",
                "failure_reason": c_meta.get("reason", f"no consumer configured for format {fmt}"),
            }
        try:
            if design.digest(potential) != trial["sha256"]:
                raise ValueError("candidate changed before non-UPF consumer evaluation")
        except (ValueError, OSError) as error:
            return {
                "resolved": False, "passes": False, "consumer": c_meta.get("consumer"),
                "format": fmt, "failure_stage": "conversion_failed", "failure_reason": str(error),
            }
        target_dir = Path(work_dir) if work_dir is not None else (project / f"material-{split}")
        # Ensure benchmark relative input paths resolve against frozen material-inputs/
        lead_cand = (protocol.get("candidates") or [{}])[0]
        scoped_proto = {
            **protocol,
            "_inputs_root": str(output / "material-inputs"),
            "ecutwfc": lead_cand.get("ecutwfc", protocol.get("ecutwfc", 90.0)),
            "ecutrho": lead_cand.get("ecutrho", protocol.get("ecutrho", 360.0)),
        }
        el = (target or protocol).get("element", protocol["element"])
        xc = (target or protocol).get("xc", protocol["xc"])
        rel = (target or protocol).get("relativity", protocol["relativity"])
        res = consumer_adapter.assess_native_artifact(
            fmt=fmt,
            artifact_path=potential,
            protocol=scoped_proto,
            output_dir=target_dir,
            element=el,
            xc=xc,
            rel=rel,
            consumer=c_meta.get("consumer"),
            solver=c_meta.get("path"),
            env=env,
            project_dir=project,
            pao_dir=c_meta.get("pao_dir"),
            basis_file=c_meta.get("basis"),
            split=split,
            check_stop=check_stop,
        )
        return {
            "resolved": res["resolved"],
            "passes": res["passes"],
            "error": res["error"],
            "drift": res["drift"] if res["drift"] is not None else 0.0,
            "cost_seconds": res["cost_seconds"],
            "cpu_seconds": res.get("cpu_seconds"),
            "consumer": res["consumer"],
            "format": res["format"],
            "failure_stage": res["failure_stage"],
            "failure_reason": res["failure_reason"],
            "assessment": res,
        }

    try:
        if design.digest(potential) != trial["sha256"]:
            raise ValueError("candidate changed before QE evaluation")
        for symbol, path in protocol["fixed_pseudos"].items():
            partner = potential.parent / (symbol + ".fixed.UPF")
            if not partner.exists():
                shutil.copyfile(path, partner)
            if design.digest(partner) != design.digest(path):
                raise ValueError(f"fixed partner {symbol} changed before QE evaluation")
        cases = [case for case in protocol["benchmarks"] if case["split"] == split]
        target_dir = Path(work_dir) if work_dir is not None else (project / f"material-{split}")
        result = design.evaluate(protocol, protocol["candidates"][0], project, cases, pw, env,
                                 deadline=deadline, check_stop=check_stop, work_dir=target_dir,
                                 evidence_root=output)
    except (ValueError, OSError) as error:
        return {"resolved": False, "passes": False, "consumer": "qe", "format": "upf",
                "failure_stage": "consumer_failed", "failure_reason": str(error), "error_message": str(error)}
    record = result["convergence"]
    margins = [entry[comparison]["worst_normalized_drift"] for entry in record["levels"]
               for comparison in ("from_previous", "from_base") if comparison in entry]
    projected = consumer_adapter.from_qe_assessment(result, fmt="upf")
    return {"resolved": record["passes"], "passes": result["passes"], "error": result["worst_normalized_error"],
            "drift": max(margins, default=0) * protocol["convergence"]["tolerance_fraction"],
            "cost_seconds": result.get("cost_seconds"),
            "cpu_seconds": result.get("cpu_seconds"),
            "consumer": "qe", "format": "upf", "failure_stage": projected["failure_stage"],
            "failure_reason": projected["failure_reason"], "assessment": result}


def audit_difference(stock, candidate, tolerance):
    if not (stock and stock["resolved"] and candidate["resolved"]):
        return {"status": "unresolved"}
    old, new = stock["error"], candidate["error"]
    allowance = max(old * tolerance, stock["drift"] + candidate["drift"])
    gain = old - new
    return {"status": "improved" if gain > allowance else "regressed" if gain < -allowance else "unresolved",
            "before": old, "after": new, "allowance": allowance,
            "reduction_percent": 100 * gain / old if old else None}


def _run_qualify_step(design, protocol, arm, trial, output, pw, env, check_stop, split, report, save_fn):
    checkpoint = report.get("checkpoint")
    if not isinstance(checkpoint, dict):
        return assess(design, protocol, trial, output, pw, env, check_stop, split)
    import time
    accounting = report.setdefault("resource_accounting", {})
    prior = [
        entry for entry in checkpoint.get("interruptions", [])
        if entry.get("phase") == "qualifying" and entry.get("engine") == arm["engine"]
        and entry.get("family") == arm["family"] and entry.get("id") == trial["id"]
        and entry.get("split") == split
    ]
    project = (output / trial["output"]).parent.parent if trial.get("output") else (output / f"{arm['engine']}-{arm['family']}" / trial["id"])
    work_dir = (project / f"material-{split}") if not prior else (
        output / ".attempts" / f"{arm['engine']}-{arm['family']}" / trial["id"] / f"material-{split}-{len(prior) + 1}"
    )
    checkpoint["active"] = design.active_attempt(
        trial["id"], work_dir, "qualifying", engine=arm["engine"], family=arm["family"], split=split,
    )
    save_fn()
    t0 = time.monotonic()
    cpu0 = design.child_cpu_seconds()
    interrupted = None
    try:
        kwargs = {}
        if prior:
            kwargs["work_dir"] = work_dir
        if report.get("consumers") is not None:
            kwargs["arm"] = arm
            kwargs["consumers"] = report.get("consumers")
            kwargs["target"] = report.get("target")
        result = assess(design, protocol, trial, output, pw, env, check_stop, split, **kwargs)
    except design.DesignInterrupted as err:
        interrupted = err
        result = None
    dt = time.monotonic() - t0
    dcpu = max(0.0, design.child_cpu_seconds() - cpu0)
    accounting["qualifying_wall_seconds"] = accounting.get("qualifying_wall_seconds", 0.0) + dt
    accounting["qualifying_cpu_seconds"] = accounting.get("qualifying_cpu_seconds", 0.0) + dcpu
    active = checkpoint["active"]
    checkpoint["active"] = None
    if interrupted is not None:
        checkpoint["paused"] = True
        checkpoint["interruptions"].append({**active, "signal": interrupted.signum, "cpu_seconds": dcpu, "wall_seconds": dt})
        save_fn()
        raise interrupted
    if result.get("assessment") and work_dir.exists():
        files = [p for p in sorted(work_dir.rglob("*")) if p.is_file()]
        if files:
            design.sync_evidence(files, output)
    return result


def qualify(design, protocol, output, arms, report, pw, env, check_stop, tolerance, *,
            save_fn=None, selection="accuracy"):
    validate_selection(selection)
    save = save_fn or (lambda: design.write_json(output / "native-screen.json", report))
    results = report.setdefault("material_finalists", [])
    for arm in arms:
        if not arm["trials"]:
            continue
        existing_sel = arm.get("material_selection")
        if isinstance(existing_sel, dict) and existing_sel.get("state") == "no finalist passed qualification":
            continue
        stock = arm["trials"][0]
        baseline = stock.get("material_training", {})
        candidates = [row for row in arm["trials"] if not row.get("baseline_only")
                      and row.get("material_training", {}).get("passes")
                      and (not row["binary_variant"] or row.get("search_values") or row.get("same_native_inputs"))]
        if not candidates:
            continue
        ranked_arm = rank_candidates(
            candidates,
            selection,
            get_id=lambda row: row["id"],
            get_error=lambda row: row["material_training"]["error"],
            get_cost=lambda row: candidate_cost(row, row["material_training"]),
        )["ranked"]
        if baseline.get("passes") and not stock.get("baseline_only"):
            preferred, remaining = [], []
            for row in ranked_arm:
                if row is stock:
                    continue
                diff = audit_difference(baseline, row["material_training"], tolerance)
                cheaper = (selection in ("cost", "pareto") and diff["status"] == "unresolved"
                           and candidate_cost(row, row["material_training"]) < candidate_cost(stock, baseline))
                (preferred if diff["status"] == "improved" or cheaper else remaining).append(row)
            ranked_arm = [*preferred, stock, *remaining]

        if isinstance(existing_sel, dict) and existing_sel.get("id"):
            row = existing_sel
            trial = next(t for t in arm["trials"] if t["id"] == row["id"])
        else:
            qualification = arm.setdefault("material_qualification", [])
            done_by_id = {entry["id"]: entry["assessment"] for entry in qualification}
            winner = None
            winner_test = None
            for trial in ranked_arm:
                if trial["id"] in done_by_id:
                    test = done_by_id[trial["id"]]
                else:
                    test = _run_qualify_step(design, protocol, arm, trial, output, pw, env, check_stop, "test", report, save)
                    qualification.append({"id": trial["id"], "assessment": test})
                    save()
                if test["passes"]:
                    winner = trial
                    winner_test = test
                    break
            else:
                arm["material_selection"] = {"state": "no finalist passed qualification"}
                save()
                continue
            trial = winner
            # The chosen trial is locked before either audit; never replace it using audit data.
            row = {"id": trial["id"], "engine": arm["engine"], "family": arm["family"], "output": trial["output"],
                   "sha256": trial["sha256"], "options": trial["options"], "binary": trial["binary"],
                   "valence_electrons": trial["valence_electrons"],
                   "training": trial["material_training"], "qualification": winner_test}
            arm["material_selection"] = row
            save()

        if "audit" not in row:
            row["audit"] = _run_qualify_step(design, protocol, arm, trial, output, pw, env, check_stop, "audit", report, save)
            save()
        if eligible(protocol, stock) and "stock_audit" not in row:
            row["stock_audit"] = (
                row["audit"] if stock is trial
                else _run_qualify_step(design, protocol, arm, stock, output, pw, env, check_stop, "audit", report, save)
            )
            save()
        row["comparison_to_stock"] = audit_difference(row.get("stock_audit"), row["audit"], tolerance)
        if not any(item["engine"] == row["engine"] and item["family"] == row["family"] for item in results):
            results.append(row)
        save()
    # Rank the locked results using training evidence under the declared objective, then expose audited winners.
    ranked_finalists = rank_candidates(
        results,
        selection,
        get_id=lambda row: f"{row['engine']}:{row['family']}:{row['id']}",
        get_error=lambda row: row["training"]["error"],
        get_cost=lambda row: candidate_cost(row, row["training"]),
    )["ranked"]
    verified = [row for row in ranked_finalists if row["audit"]["passes"]]
    report["verified_material_finalists"] = verified
    cohorts = {}
    for row in verified:
        cohorts.setdefault(row["family"], row)
    report["material_recommendations"] = list(cohorts.values())
    # Never replace a pre-audit overall winner using audit outcomes without an untouched set.
    if ranked_finalists and ranked_finalists[0]["audit"]["passes"]:
        top = ranked_finalists[0]
        consumers = sorted({r["training"].get("consumer") or "qe" for r in ranked_finalists})
        families = sorted({r["family"] for r in ranked_finalists})
        report["overall_material_recommendation"] = {
            **top,
            "selection_objective": selection,
            "validity_domain": {
                "scope": "cross-formulation" if len(families) > 1 else "single-formulation",
                "formulations_compared": families,
                "consumers_compared": consumers,
                "comparator": "shared all-electron material reference",
                "note": (
                    "One finalist per engine and formulation was locked before its audit. "
                    "The overall recommendation requires the pre-audit top finalist to pass "
                    "its independent audit."
                ),
            },
        }
        report.pop("overall_selection_status", None)
    else:
        report.pop("overall_material_recommendation", None)
        if ranked_finalists:
            report["overall_selection_status"] = "locked_winner_failed_audit"
        else:
            report.pop("overall_selection_status", None)
