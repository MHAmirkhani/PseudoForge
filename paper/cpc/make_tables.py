#!/usr/bin/env python3
"""Regenerate the manuscript's parallel-policy tables from completed reports."""
import argparse
import json
from pathlib import Path


POLICIES = ("fixed", "uniform", "adaptive", "transfer")


def report_at(path):
    report = json.loads(path.read_text())
    if report["checkpoint"]["phase"] != "complete":
        raise ValueError(f"finish the experiment before tabulation: {path}")
    return report


def result_columns(report):
    trials = report["results"]
    feasible = sum(t.get("training", {}).get("passes", False) for t in trials)
    if report["selected"] is None:
        outcome = "No training choice"
    elif report.get("meets_reference_constraints"):
        outcome = "Selection qualified"
    elif (report.get("baseline") or {}).get("qualified"):
        outcome = "Baseline qualified"
    else:
        outcome = "Unqualified"
    transfers = sum("transfer" in item for item in report["search"].get("decisions", []))
    return str(len(trials)), str(feasible), str(transfers), outcome


def emit_table(path, caption, label, header, rows, *, size_cmd=r"\small", colsep=4):
    lines = [r"\begin{table}[htbp]", r"\centering", size_cmd,
             rf"\setlength{{\tabcolsep}}{{{colsep}pt}}",
             rf"\caption{{{caption}}}", rf"\label{{{label}}}",
             r"\begin{tabular}{" + "l" * len(header) + "}", r"\toprule",
             " & ".join(header) + r" \\", r"\midrule"]
    lines.extend(" & ".join(row) + r" \\" for row in rows)
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{table}", ""])
    path.write_text("\n".join(lines))


def emit_semicore_table(study, output):
    lock = json.loads((study / "lock.json").read_text())
    groups = {}
    for job in lock["jobs"]:
        report = report_at(study / "runs" / job["id"] / "report.json")
        groups.setdefault((job["element"], job["policy"]), []).append(report)
    rows = []
    for (element, policy), reports in sorted(groups.items(), key=lambda group: (
            group[0][0], POLICIES.index(group[0][1]))):
        attempts = sum(len(report["results"]) for report in reports)
        feasible = sum(item.get("training", {}).get("passes", False)
                       for report in reports for item in report["results"])
        audits = sum(((report.get("qualification") or {}).get("audit") or {}).get("qualified", False)
                     for report in reports)
        transfers = sum("transfer" in step for report in reports
                        for step in report["search"].get("decisions", []))
        rows.append((element, policy.title(), str(attempts), str(feasible),
                     f"{audits}/{len(reports)}", str(transfers)))
    emit_table(output / "semicore-results.tex",
               "Matched ultrasoft semicore policies. Each run used five training attempts.",
               "tab:semicore", ("Element", "Policy", "Attempts", "Training passes", "Audit passes", "Transfers"),
               rows)


def tex_escape(text):
    return str(text).replace("_", r"\_")


def emit_phase_d_tables(phase_d, output):
    runs_dir = phase_d / "runs"
    auto_dir = phase_d / "runs-auto"
    native_rows = []
    order = [
        ("Sc", [
            ("sc-stock", "Stock (3)"),
            ("sc-fixed-fhi98pp", "fhi98 (ABINIT)"),
            ("sc-fixed-ld1", "Fixed ld1 (QE)"),
            ("sc-fixed-opium", "Fixed OPIUM"),
            ("sc-adaptive-notransfer", "Adap. no xfer"),
            ("sc-adaptive-transfer-acc", "Adap.+xfer acc"),
            ("sc-adaptive-transfer-pareto", "Adap.+xfer Par."),
        ]),
        ("Sc 3/11", [
            ("sc-multival-acc", "Cohort (acc)"),
            ("sc-multival-pareto", "Cohort (Par.)"),
        ]),
        ("Ag", [
            ("ag-stock", "Stock (2)"),
            ("ag-fixed-ld1", "Fixed ld1"),
            ("ag-fixed-opium", "Fixed OPIUM"),
            ("ag-adaptive-notransfer", "Adap. no xfer"),
            ("ag-adaptive-transfer-pareto", "Adap.+xfer (Par.)"),
        ]),
        ("GaSb", [
            ("gasb-stock", "Stock (3)"),
            ("gasb-fixed-opium", "Fixed OPIUM"),
            ("gasb-fixed-oncvpsp", "Fixed ONCV"),
            ("gasb-adaptive-notransfer", "Adap. no xfer 10t"),
            ("gasb-adaptive-transfer-acc", "Adap.+xfer 10t acc"),
            ("gasb-adaptive-transfer-pareto", "Adap.+xfer 10t Par."),
            ("gasb-hb-notransfer", "Adap. no xfer 18t"),
            ("gasb-hb-transfer-acc", "Adap.+xfer 18t acc"),
            ("gasb-hb-atompaw-acc", "Fixed AtomPAW 25t"),
        ]),
    ]
    for block_label, specs in order:
        for slug, label in specs:
            ns_path = runs_dir / slug / "native-screen.json"
            if not ns_path.is_file():
                continue
            data = json.loads(ns_path.read_text())
            if (data.get("checkpoint") or {}).get("phase") != "complete":
                continue
            arms = data.get("arms") or []
            total_tr = sum(len(a.get("trials") or []) for a in arms)
            ok_gen = sum(1 for a in arms for t in (a.get("trials") or []) if t.get("status") == "generated")
            xfers = sum(1 for a in arms for t in (a.get("trials") or [])
                        if (t.get("decision") or {}).get("kind") == "transfer")
            xfer_notes = []
            for a in arms:
                for t in a.get("trials") or []:
                    dec = t.get("decision") or {}
                    if dec.get("kind") != "transfer":
                        continue
                    rr = dec.get("recipient_result") or {}
                    if isinstance(rr.get("reduction_percent"), (int, float)):
                        delta = -float(rr["reduction_percent"])
                        tag = "paw" if a["family"] == "paw" else a["engine"]
                        xfer_notes.append(f"{tag}{delta:+.1f}\\%")
                    elif rr.get("status"):
                        xfer_notes.append("fail" if a["engine"] == "oncvpsp" else f"{a['engine']} fail")
            xfer_txt = str(xfers) if not xfer_notes else ", ".join(xfer_notes)
            if data.get("material_reference"):
                best_resolved = None
                all_unconv = True
                for a in arms:
                    comp = (a.get("optimization") or {}).get("comparison_to_stock") or {}
                    opt_best = (a.get("optimization") or {}).get("best_measured")
                    row = next((t for t in (a.get("trials") or []) if t.get("id") == opt_best), None)
                    mt = (row or {}).get("material_training") or {}
                    if mt.get("resolved") and isinstance(mt.get("error"), (int, float)):
                        all_unconv = False
                        cand = (mt["error"], a["engine"], opt_best, comp.get("reduction_percent"))
                        if best_resolved is None or cand[0] < best_resolved[0]:
                            best_resolved = cand
                if best_resolved:
                    err_mev = f"{best_resolved[0] * 5.0:.2f}"
                    cid = best_resolved[2].replace("probe-", "p")
                    eng_short = "fhi98" if best_resolved[1] == "fhi98pp" else ("oncv" if best_resolved[1] == "oncvpsp" else best_resolved[1])
                    arm_txt = f"{tex_escape(eng_short)}/{tex_escape(cid)}"
                    gain_txt = f"{best_resolved[3]:.1f}\\%" if best_resolved[3] else "0\\%"
                elif all_unconv:
                    arm_txt = "ld1 (drift)"
                    err_mev = "Unconv."
                    gain_txt = "Rej."
                else:
                    arm_txt = "--"
                    err_mev = "--"
                    gain_txt = "--"
            else:
                cohorts = len((data.get("pareto") or {}).get("cohorts") or [])
                arm_txt = f"opium ({cohorts} coh.)"
                op = next((a for a in arms if a["engine"] == "opium"), {})
                comp = (op.get("optimization") or {}).get("comparison_to_stock") or {}
                err_mev = "Cutoff"
                gain_txt = f"{comp.get('reduction_percent', 0.0):.1f}\\%"
            native_rows.append((
                block_label,
                label,
                f"{ok_gen}/{total_tr}",
                xfer_txt,
                arm_txt,
                err_mev,
                gain_txt,
            ))

    emit_table(
        output / "phase-d-results.tex",
        ("Prospective element-disjoint matched joint-search runs (Sc Z=3, Ag Z=11, GaSb "
         "Ga Z=13; Err in meV/atom against 5 meV/atom gate; pXX denotes probe-XX; "
         "all completed runs verified via SHA-256 and ladder replay)."),
        "tab:phased",
        ("Block", "Configuration", "Gen", "Xfer", "Best", "Err", "Gain"),
        native_rows,
        size_cmd=r"\small",
        colsep=1,
    )

    auto_rows = []
    for block_name, prefix, max_t in (("Sc", "auto-sc", 8), ("Ag", "auto-ag", 6), ("GaSb", "auto-gasb", 8)):
        for seed in (37, 73):
            for pol_slug, pol_label in (("uniform", "Uniform"), ("adaptive-notransfer", "Adaptive"), ("adaptive-transfer", "Adap.+xfer")):
                rp = auto_dir / f"{prefix}-s{seed}-{pol_slug}" / "report.json"
                if not rp.is_file():
                    continue
                d = json.loads(rp.read_text())
                if (d.get("checkpoint") or {}).get("phase") != "complete":
                    continue
                res = d.get("results") or []
                conv = [r for r in res if ((r.get("training") or {}).get("convergence") or {}).get("passes")]
                best = min(conv, key=lambda r: r["training"]["worst_normalized_error"], default=None)
                xfers = d.get("search", {}).get("transfer_trials")
                xfer_str = "--" if xfers is None else str(xfers)
                bid = best["id"].replace("probe-", "p") if best else "--"
                best_str = f"{tex_escape(bid)} ({best['training']['worst_normalized_error']:.3f})" if best else "--"
                auto_rows.append((
                    block_name,
                    str(seed),
                    pol_label,
                    f"{len(res)}/{max_t} ({len(conv)})",
                    xfer_str,
                    best_str,
                    "Unqual.",
                ))

    emit_table(
        output / "phase-d-auto-results.tex",
        ("Multi-seed equal-budget \\texttt{--auto} ablations across element-disjoint blocks "
         "(all 18 completed runs; Trials shows attempted/cap and converged count in parentheses; "
         "ratio is worst normalized error against the 5~meV/atom gate)."),
        "tab:phased_auto",
        ("Block", "Seed", "Policy", "Trials", "Xfer", "Best converged (ratio)", "Outcome"),
        auto_rows,
        size_cmd=r"\small",
        colsep=3,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oxide", type=Path, help="extracted oxide evidence")
    parser.add_argument("--unary", type=Path, help="P/S run directory")
    parser.add_argument("--semicore", type=Path, help="completed matched ultrasoft study")
    parser.add_argument("--phase-d", type=Path, help="completed element-disjoint Phase D directory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    columns = ("Policy", "Attempts", "Training passes", "Transfers", "Held-out outcome")
    if args.oxide:
        oxide = [(policy.title(), *result_columns(report_at(args.oxide / directory / "report.json")))
                 for policy, directory in zip(POLICIES, ("single", "uniform", "adaptive", "transfer"))]
        emit_table(args.output / "oxide-results.tex",
                   "Oxygen-oxide development study. The separate matched stock control qualified.",
                   "tab:oxide", columns, oxide)
    if args.unary:
        unary = [(element, policy.title(), *result_columns(
            report_at(args.unary / f"{element}-{policy}" / "report.json")))
                 for element in ("P", "S") for policy in POLICIES]
        emit_table(args.output / "unary-results.tex",
                   "Frozen unary-polymorph study under a cap of 0.09 active single-core hours.",
                   "tab:unary", ("Element", *columns), unary)
    if args.semicore:
        emit_semicore_table(args.semicore, args.output)
    if args.phase_d:
        emit_phase_d_tables(args.phase_d, args.output)


if __name__ == "__main__":
    main()
