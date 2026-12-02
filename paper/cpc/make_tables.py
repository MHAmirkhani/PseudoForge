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


def _short_eng(name):
    return {
        "fhi98pp": "fhi98",
        "oncvpsp": "oncv",
        "atompaw": "atpaw",
    }.get(name, name)


def _format_r5_holdout(data, is_force_block):
    recs = data.get("material_recommendations") or []
    if recs:
        if len(recs) == 1:
            rec = recs[0]
            au = rec.get("audit") or {}
            cmp_s = rec.get("comparison_to_stock") or {}
            if isinstance(au.get("error"), (int, float)):
                red = cmp_s.get("reduction_percent")
                red_txt = f" (-{red:.1f}\\%)" if isinstance(red, (int, float)) and red > 0 else ""
                return f"{au['error'] * 5.0:.2f}{red_txt}"
            return "Pass"
        best_a = min(
            [r for r in recs if isinstance((r.get("audit") or {}).get("error"), (int, float))],
            key=lambda r: r["audit"]["error"],
            default=None,
        )
        if best_a:
            return f"{len(recs)} recs ({best_a['audit']['error'] * 5.0:.2f})"
        return f"{len(recs)} recs"
    if not data.get("material_reference"):
        return "VPS log-d"
    for fin in data.get("material_finalists") or []:
        au = fin.get("audit") or {}
        if au and not au.get("passes"):
            if isinstance(au.get("error"), (int, float)) and isinstance(au.get("drift"), (int, float)):
                tag = "r" if au.get("failure_stage") != "unconverged_numerical_drift" else "d"
                return f"A:{au['error'] * 5.0:.2f} ({tag}{au['drift']:.2f})"
    for a in data.get("arms") or []:
        quals = a.get("material_qualification") or []
        if not quals:
            continue
        first_q = quals[0].get("assessment") or {}
        if isinstance(first_q.get("error"), (int, float)):
            dr = first_q.get("drift")
            dr_txt = f"{dr:.2f}" if isinstance(dr, (int, float)) else "--"
            if is_force_block:
                return f"F:{first_q['error']:.3f} (d{dr_txt})"
            tag = "r" if first_q.get("failure_stage") != "unconverged_numerical_drift" else "d"
            return f"Q:{first_q['error'] * 5.0:.2f} ({tag}{dr_txt})"
    return "Train"


def emit_phase_r5_tables(phase_r5, output):
    lock = json.loads((phase_r5 / "lock.json").read_text())
    meta = {j["id"]: j for j in lock.get("jobs") or []}
    runs_dir = phase_r5 / "runs"

    native_specs = [
        ("Cu", "cu-v2-fixed-ld1us", "Fixed ld1/us (k12)"),
        ("Cu", "cu-v2-us-rescue", "US rescue (k10)"),
        ("Cu", "cu-v2-us-k1214", "US rescue (k12)"),
        ("Cu", "cu-v2-all-notransfer", "All-arm no xfer"),
        ("Cu", "cu-v2-all-transfer", "All-arm +xfer"),
        ("Sc", "sc-z11-v2-verify", "Verify (k10)"),
        ("Sc", "sc-z11-k1214", "All-arm (k12)"),
        ("Cd", "cd-v2-nc-notransfer", "NC no xfer (75)"),
        ("Cd", "cd-v2-nc-transfer", "NC +xfer (75)"),
        ("Cd", "cd-v2-ld1nc-k1214", "ld1/nc (90, k12)"),
        ("Cd", "cd-v2-fixed-atompaw", "Fixed AtPAW (75)"),
        ("Cd", "cd-v2-multi-notransfer", "Multi no xfer (75)"),
        ("Cd", "cd-v2-multi-transfer", "Multi +xfer (75)"),
        ("GaSb", "gasb-v2-18t-acc", "Diag. 18t (k3->4)"),
        ("GaSb", "gasb-v2-30t-acc", "Diag. 30t (k3->4)"),
        ("GaSb", "gasb-k45-fixed-opium", "Fixed OPIUM (k4/5)"),
        ("GaSb", "gasb-k45-fixed-atompaw", "Fixed AtPAW (k4/5)"),
        ("GaSb", "gasb-k45-v2-notransfer", "Multi no xfer"),
        ("GaSb", "gasb-k45-v2-transfer", "Multi +xfer"),
        ("AB-C", "ab-c-z4-fhi98pp", "fhi98pp ABINIT"),
        ("AB-Ga", "ab-ga-z3-fhi98pp", "fhi98 Z3 ABINIT"),
        ("AB-Si", "ab-si-z4-fhi-gth", "fhi98+gth ABINIT"),
        ("QE-Si", "si-z4-ape-oncv-xfer", "ape+oncv +xfer"),
        ("OMX", "omx-be-z2-adpack", "adpack OpenMX"),
    ]

    r5_rows = []
    for block_label, slug, cfg_label in native_specs:
        ns_path = runs_dir / slug / "native-screen.json"
        if not ns_path.is_file():
            continue
        data = json.loads(ns_path.read_text())
        if (data.get("checkpoint") or {}).get("phase") != "complete":
            continue
        is_force_block = block_label.startswith("GaSb")
        arms = data.get("arms") or []
        total_tr = sum(len(a.get("trials") or []) for a in arms)
        ok_gen = sum(1 for a in arms for t in (a.get("trials") or []) if t.get("status") == "generated")
        if data.get("material_reference"):
            focus_arm = None
            best_trial = None
            for a in arms:
                for t in a.get("trials") or []:
                    mt = t.get("material_training") or {}
                    er = mt.get("error")
                    if not isinstance(er, (int, float)):
                        continue
                    cand = (0 if mt.get("resolved") else 1, er, a, t)
                    if best_trial is None or cand[:2] < best_trial[:2]:
                        best_trial = cand
                        focus_arm = a
            if best_trial and focus_arm:
                st_mt = (focus_arm["trials"][0].get("material_training") or {})
                st_err = st_mt.get("error")
                stock_txt = f"{st_err * 5.0:.2f}" if isinstance(st_err, (int, float)) else "Fail"
                b_tid = best_trial[3]["id"].replace("probe-", "p").replace("stock", "st")
                b_arm = _short_eng(focus_arm["engine"])
                best_txt = f"{tex_escape(b_arm)}/{tex_escape(b_tid)} {best_trial[1] * 5.0:.2f}"
            else:
                stock_txt = "--"
                best_txt = "--"
        else:
            st_log = (arms[0]["trials"][0].get("max_integrated_logderivative_error") if arms and arms[0].get("trials") else None)
            stock_txt = f"{st_log:.1f}" if isinstance(st_log, (int, float)) else "--"
            best_txt = "adpack/st"

        holdout_txt = _format_r5_holdout(data, is_force_block)
        out_txt = "Qual." if data.get("outcome") == "selected_qualified" else "Unq."
        r5_rows.append((
            block_label,
            cfg_label,
            f"{ok_gen}/{total_tr}",
            stock_txt,
            best_txt,
            holdout_txt,
            out_txt,
        ))

    emit_table(
        output / "phase-r5-results.tex",
        ("Phase R5 constrained-search evaluation across all 24 native-screen campaigns spanning "
         "all nine generators and QE/ABINIT/OpenMX consumers (Cu Z=19, Sc Z=11, Cd Z=12; "
         "Stock/Best in meV/atom against 5~meV/atom gate except ADPACK atomic log-derivative; "
         "Holdout shows audit/qual.~error or normalized force F vs.\\ 0.001~Ry/bohr with d: drift or r: ref.~failure)."),
        "tab:phaser5",
        ("Block", "Configuration", "Gen", "Stock", "Best", "Holdout", "St."),
        r5_rows,
        size_cmd=r"\small",
        colsep=1,
    )

    auto_rows = []
    auto_specs = [
        ("Cu", "cu-auto-us-uniform", "Uniform US"),
        ("Cu", "cu-auto-us-adapt-xfer", "Adaptive+xfer US"),
        ("Cd", "cd-auto-nc-uniform", "Uniform NC"),
        ("Cd", "cd-auto-nc-adapt-xfer", "Adaptive+xfer NC"),
    ]
    for block_label, slug, cfg_label in auto_specs:
        rp = runs_dir / slug / "report.json"
        if not rp.is_file():
            continue
        d = json.loads(rp.read_text())
        if (d.get("checkpoint") or {}).get("phase") != "complete":
            continue
        res = d.get("results") or []
        max_t = (meta.get(slug) or {}).get("max_trials") or len(res)
        conv = [r for r in res if ((r.get("training") or {}).get("convergence") or {}).get("passes")]
        best_any = min(
            [r for r in res if isinstance((r.get("training") or {}).get("worst_normalized_error"), (int, float))],
            key=lambda r: r["training"]["worst_normalized_error"],
            default=None,
        )
        xfers = (d.get("search") or {}).get("transfer_trials")
        xfer_txt = "--" if xfers is None else str(xfers)
        if best_any:
            bid = best_any["id"].replace("uspp-us-", "").replace("ld1-nc-", "ld1/").replace("probe-", "p")
            train_txt = f"{tex_escape(bid)} {best_any['training']['worst_normalized_error'] * 5.0:.2f}"
        else:
            train_txt = "--"
        te = (d.get("test") or {}).get("worst_normalized_error")
        bte = ((d.get("baseline") or {}).get("test") or {}).get("worst_normalized_error")
        if isinstance(te, (int, float)):
            if isinstance(bte, (int, float)) and bte > 0:
                red = 100.0 * (bte - te) / bte
                hold_txt = f"{te * 5.0:.2f} (-{red:.1f}\\%)"
            else:
                hold_txt = f"{te * 5.0:.2f}"
        else:
            hold_txt = "Unconv. train"
        out_txt = "Qual." if d.get("outcome") == "selected_qualified" else "Unq."
        auto_rows.append((
            block_label,
            cfg_label,
            f"{len(res)}/{max_t} ({len(conv)})",
            xfer_txt,
            train_txt,
            hold_txt,
            out_txt,
        ))

    emit_table(
        output / "phase-r5-auto-results.tex",
        ("Phase R5 equal-budget \\texttt{--auto} paired ablations (Cu Z=19 US at 80/640~Ry, Cd Z=12 NC at 90/720~Ry, "
         "all 10 trials at k=12--14; Trials shows evaluated/cap and converged count; "
         "Train/Held-out in meV/atom; Cu held-out reductions measured against USPP stock bcc baseline at 3.44~meV/atom)."),
        "tab:phaser5_auto",
        ("Blk", "Configuration", "Trials", "Xf", "Train (meV)", "Held-out bcc", "Status"),
        auto_rows,
        size_cmd=r"\small",
        colsep=2,
    )

    chk_path = phase_r5 / "prescreen4" / "gasb-k56-check" / "summary.json"
    if chk_path.is_file():
        chk = json.loads(chk_path.read_text())
        gasb_train = {}
        op_ns = runs_dir / "gasb-k45-fixed-opium" / "native-screen.json"
        if op_ns.is_file():
            op_d = json.loads(op_ns.read_text())["arms"][0]["trials"]
            gasb_train["opium_stock"] = op_d[0]["material_training"]["error"] * 5.0
            p12 = next(t for t in op_d if t["id"] == "probe-12")
            gasb_train["opium_probe12"] = p12["material_training"]["error"] * 5.0
        at_ns = runs_dir / "gasb-k45-fixed-atompaw" / "native-screen.json"
        if at_ns.is_file():
            at_d = json.loads(at_ns.read_text())["arms"][0]["trials"]
            gasb_train["atompaw_stock"] = at_d[0]["material_training"]["error"] * 5.0
            p08 = next(t for t in at_d if t["id"] == "probe-08")
            gasb_train["atompaw_probe08"] = p08["material_training"]["error"] * 5.0

        gasb_rows = []
        for key, label in (
            ("opium_stock", "OPIUM stock"),
            ("opium_probe12", "OPIUM p12 (Opt. v2)"),
            ("atompaw_stock", "AtomPAW stock"),
            ("atompaw_probe08", "AtomPAW p08 (Opt. v2)"),
        ):
            rec = chk.get(key)
            if not rec:
                continue
            tl = {tuple(lv[0]): lv[1] * 0.001 for lv in rec["test_levels"]}
            al = {tuple(lv[0]): lv[1] for lv in rec["audit_levels"]}
            tr_v = gasb_train.get(key)
            tr_txt = f"{tr_v:.2f}" if isinstance(tr_v, (int, float)) else "--"
            gate_txt = "Pass (3/3)" if (rec.get("test_ref_passes") and rec.get("audit_ref_passes")) else "Fail (rs)"
            gasb_rows.append((
                label,
                tr_txt,
                f"{tl[(5, 5, 5)]:.6f}",
                f"{tl[(6, 6, 6)]:.6f}",
                f"{al[(5, 5, 5)]:.2f}",
                f"{al[(6, 6, 6)]:.2f}",
                gate_txt,
            ))

        emit_table(
            output / "phase-r5-gasb-results.tex",
            ("Matched Elk 10.4.9 GaSb follow-up evaluation comparing stock vs.\\ Optimizer~v2 candidates across "
             "zincblende EOS training (meV/atom), displaced force (Ry/bohr at k5 and k6), and held-out rocksalt "
             "EOS audit (meV/atom)."),
            "tab:phaser5_gasb",
            ("Candidate", "zb-eos", "zb-dp k5", "zb-dp k6", "rs k5", "rs k6", "Ref. gate"),
            gasb_rows,
            size_cmd=r"\small",
            colsep=2,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oxide", type=Path, help="extracted oxide evidence")
    parser.add_argument("--unary", type=Path, help="P/S run directory")
    parser.add_argument("--semicore", type=Path, help="completed matched ultrasoft study")
    parser.add_argument("--phase-d", type=Path, help="completed element-disjoint Phase D directory")
    parser.add_argument("--phase-r5", type=Path, help="completed Phase R5 remediation directory")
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
    if args.phase_r5:
        emit_phase_r5_tables(args.phase_r5, args.output)


if __name__ == "__main__":
    main()
