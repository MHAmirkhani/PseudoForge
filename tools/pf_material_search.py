"""Score native search candidates against a frozen QE material benchmark."""
import math
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from pf_auto_reference import prepare


def prepare_reference(design, args, output, target, arms, settings):
    arm = next((arm for arm in arms if arm["format"] == "upf"), None)
    if arm is None:
        raise ValueError("none of the compatible generators exports a QE-ready UPF")
    wave = settings.get("ecutwfc", 90.0)
    rho = settings.get("ecutrho", wave * (4 if all(a["family"] == "nc" for a in arms) else 10))
    candidate = {"id": "reference-settings", "engine": arm["engine"], "family": arm["family"],
                 "profile": arm["profile"], "ecutwfc": wave, "ecutrho": rho, "stock": True}
    with TemporaryDirectory(prefix="pseudoforge-material-") as temporary:
        source = args.material_reference
        if source is None:
            if (target["xc"], target["relativity"]) != ("pbe", "scalar"):
                raise ValueError("automatic ACWF benchmarks require scalar-relativistic PBE")
            phases = [value.strip().lower() for value in (args.phases or "diamond,fcc,bcc").split(",")]
            source = prepare(Path(temporary), target["element"], phases, args.valence, wave=wave, rho=rho,
                             cache=args.reference_cache, base_mesh=6 if args.reference_k_mesh is None
                             else args.reference_k_mesh, fine_mesh=8 if args.reference_fine_k_mesh is None
                             else args.reference_fine_k_mesh)
        protocol = design.load_protocol(source, reference_candidate=candidate)
        if any(protocol[key] != target[key] for key in ("element", "xc", "relativity")):
            raise ValueError("material reference element, XC and relativity must match the search")
        if "valence_electrons" not in protocol or "convergence" not in protocol:
            raise ValueError("material reference requires fixed valence and a convergence ladder")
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
        protocol = design.load_protocol(archive / "protocol.json")
    metadata = {"description": protocol.get("reference_description"), "ecutwfc": wave, "ecutrho": rho,
                "valence_electrons": valence, "input_hashes": hashes,
                "protocol": str((archive / "protocol.json").relative_to(output))}
    return protocol, metadata


def eligible(protocol, trial):
    return (trial["status"] == "generated" and trial.get("valence_compatible", True)
            and trial.get("native", {}).get("transferability") != "ghost"
            and math.isclose(trial.get("valence_electrons", 0), protocol["valence_electrons"],
                             rel_tol=0, abs_tol=1e-6))


def assess(design, protocol, trial, output, pw, env, check_stop, split, *, deadline=None):
    potential = output / trial["output"]
    project = potential.parent.parent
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
        result = design.evaluate(protocol, protocol["candidates"][0], project, cases, pw, env,
                                 deadline=deadline, check_stop=check_stop, work_dir=project / f"material-{split}",
                                 evidence_root=output)
    except (ValueError, OSError) as error:
        return {"resolved": False, "passes": False, "error_message": str(error)}
    record = result["convergence"]
    margins = [entry[comparison]["worst_normalized_drift"] for entry in record["levels"]
               for comparison in ("from_previous", "from_base") if comparison in entry]
    return {"resolved": record["passes"], "passes": result["passes"], "error": result["worst_normalized_error"],
            "drift": max(margins, default=0) * protocol["convergence"]["tolerance_fraction"],
            "assessment": result}


def audit_difference(stock, candidate, tolerance):
    if not (stock and stock["resolved"] and candidate["resolved"]):
        return {"status": "unresolved"}
    old, new = stock["error"], candidate["error"]
    allowance = max(old * tolerance, stock["drift"] + candidate["drift"])
    gain = old - new
    return {"status": "improved" if gain > allowance else "regressed" if gain < -allowance else "unresolved",
            "before": old, "after": new, "allowance": allowance,
            "reduction_percent": 100 * gain / old if old else None}


def qualify(design, protocol, output, arms, report, pw, env, check_stop, tolerance):
    results = report["material_finalists"] = []
    for arm in arms:
        if not arm["trials"]:
            continue
        stock = arm["trials"][0]
        baseline = stock.get("material_training", {})
        candidates = [row for row in arm["trials"] if row.get("material_training", {}).get("passes")
                      and (not row["binary_variant"] or row.get("search_values") or row.get("same_native_inputs"))]
        if not candidates:
            continue
        candidates.sort(key=lambda row: row["material_training"]["error"])
        if baseline.get("passes"):
            candidates = [row for row in candidates if audit_difference(baseline, row["material_training"], tolerance)
                          ["status"] == "improved"] + [stock]
        shortlist = candidates[:3]
        if baseline.get("passes") and stock not in shortlist:
            shortlist.append(stock)
        qualification = arm["material_qualification"] = []
        for trial in shortlist:
            test = assess(design, protocol, trial, output, pw, env, check_stop, "test")
            qualification.append({"id": trial["id"], "assessment": test})
            if test["passes"]:
                break
        else:
            arm["material_selection"] = {"state": "no finalist passed qualification"}
            continue
        # The chosen trial is locked before either audit; never replace it using audit data.
        row = {"id": trial["id"], "engine": arm["engine"], "family": arm["family"], "output": trial["output"],
               "sha256": trial["sha256"], "options": trial["options"], "binary": trial["binary"],
               "valence_electrons": trial["valence_electrons"],
               "training": trial["material_training"], "qualification": test}
        arm["material_selection"] = row
        design.write_json(output / "native-screen.json", report)
        row["audit"] = assess(design, protocol, trial, output, pw, env, check_stop, "audit")
        if eligible(protocol, stock):
            row["stock_audit"] = (row["audit"] if stock is trial
                                  else assess(design, protocol, stock, output, pw, env, check_stop, "audit"))
        row["comparison_to_stock"] = audit_difference(row.get("stock_audit"), row["audit"], tolerance)
        results.append(row)
        design.write_json(output / "native-screen.json", report)
    # Rank the locked results by training, and only then expose the audit verdict.
    cohorts = {}
    for row in sorted(results, key=lambda row: row["training"]["error"]):
        cohorts.setdefault(row["family"], row)
    report["material_recommendations"] = [row for row in cohorts.values() if row["audit"]["passes"]]
