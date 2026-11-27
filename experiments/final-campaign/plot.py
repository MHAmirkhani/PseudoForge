"""Publication-grade figures from archived replay-summary.json and campaign-lock.json."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from study import CACHE_ROOT

FALLBACK_PLOT_PY = Path.home() / ".cache" / "pseudoforge" / "paired-resolution.KVnojE" / "plot-env" / "bin" / "python"


def _ensure_matplotlib():
    try:
        import matplotlib  # noqa: F401
        return True
    except ModuleNotFoundError:
        return False


def make_figures(cache_root: Path | None = None) -> list[Path]:
    root = cache_root or CACHE_ROOT
    if not _ensure_matplotlib():
        if FALLBACK_PLOT_PY.is_file() and os.environ.get("PF_PLOT_REEXEC") != "1":
            env = dict(os.environ, PF_PLOT_REEXEC="1", PYTHONPATH=str(Path(__file__).resolve().parent))
            subprocess.run([str(FALLBACK_PLOT_PY), __file__, "--cache-root", str(root)], check=True, env=env)
            fig_dir = root / "figures"
            return sorted(fig_dir.glob("*.png")) + sorted(fig_dir.glob("*.pdf"))
        raise RuntimeError("matplotlib is unavailable in current python and fallback plot-env was not found")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.family": "serif",
        "font.size": 9.5,
        "axes.labelsize": 10,
        "axes.titlesize": 10.5,
        "legend.fontsize": 8.5,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "figure.dpi": 150,
        "savefig.dpi": 300,
    })

    summary = json.loads((root / "replay-summary.json").read_text())
    lock = json.loads((root / "campaign-lock.json").read_text())
    fig_dir = root / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    generated: list[Path] = []

    blocks = lock["blocks"]
    block_ids = [b["block_id"] for b in blocks]
    short_names = [f"{b['element']}\n({b['engine']})" for b in blocks]
    policies = ["stock", "uniform", "bayesian", "donor"]
    colors = {"stock": "#6b7280", "uniform": "#2563eb", "bayesian": "#059669", "donor": "#d97706"}
    labels = {"stock": "Stock baseline", "uniform": "Uniform search", "bayesian": "Bayesian GP-UCB", "donor": "Donor-gated GP"}

    # Figure 1: Held-out relative energy error and numerical drift across blocks
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.2, 4.3), constrained_layout=True)
    x = list(range(len(block_ids)))
    width = 0.19

    for j, pol in enumerate(policies):
        errs = []
        err_lo = []
        err_hi = []
        drifts = []
        dr_lo = []
        dr_hi = []
        for bid in block_ids:
            bsum = summary["blocks"].get(bid, {})
            if pol == "stock":
                d = bsum.get("stock", {}).get("decision", {})
                ev = d.get("max_relative_energy_error_meV_atom")
                dv = d.get("max_numerical_drift_meV_atom")
                errs.append(ev if ev is not None else 0.0)
                err_lo.append(0.0)
                err_hi.append(0.0)
                drifts.append(dv if dv is not None else 0.0)
                dr_lo.append(0.0)
                dr_hi.append(0.0)
            else:
                runs = bsum.get("policies", {}).get(pol, {}).get("runs", [])
                vals_e = [r["decision"]["max_relative_energy_error_meV_atom"] for r in runs if r["decision"]["max_relative_energy_error_meV_atom"] is not None]
                vals_d = [r["decision"]["max_numerical_drift_meV_atom"] for r in runs if r["decision"]["max_numerical_drift_meV_atom"] is not None]
                if vals_e:
                    me = sum(vals_e) / len(vals_e)
                    errs.append(me)
                    err_lo.append(max(0.0, me - min(vals_e)))
                    err_hi.append(max(0.0, max(vals_e) - me))
                else:
                    errs.append(0.0)
                    err_lo.append(0.0)
                    err_hi.append(0.0)
                if vals_d:
                    md = sum(vals_d) / len(vals_d)
                    drifts.append(md)
                    dr_lo.append(max(0.0, md - min(vals_d)))
                    dr_hi.append(max(0.0, max(vals_d) - md))
                else:
                    drifts.append(0.0)
                    dr_lo.append(0.0)
                    dr_hi.append(0.0)
        xs = [xi + (j - 1.5) * width for xi in x]
        ax1.bar(xs, errs, width=width * 0.92, yerr=[err_lo, err_hi], capsize=2.5, color=colors[pol], label=labels[pol], edgecolor="black", linewidth=0.5)
        ax2.bar(xs, drifts, width=width * 0.92, yerr=[dr_lo, dr_hi], capsize=2.5, color=colors[pol], label=labels[pol], edgecolor="black", linewidth=0.5)

    ax1.axhline(5.0, color="#dc2626", linestyle="--", linewidth=1.3, label="5.0 meV/atom gate")
    ax1.set_xticks(x)
    ax1.set_xticklabels(short_names)
    ax1.set_ylabel("Max held-out |ΔE| error (meV/atom)")
    ax1.set_title("(a) Held-out physical relative energy error (mean ± seed range)")
    ax1.legend(loc="upper right", frameon=True)
    ax1.grid(axis="y", alpha=0.25)

    ax2.axhline(1.0, color="#dc2626", linestyle="--", linewidth=1.3, label="1.0 meV/atom drift gate")
    ax2.axhline(0.3, color="#9333ea", linestyle=":", linewidth=1.1, label="0.3 meV/atom Criterion A")
    ax2.set_xticks(x)
    ax2.set_xticklabels(short_names)
    ax2.set_ylabel("Max numerical drift (meV/atom)")
    ax2.set_title("(b) Held-out cutoff + k-mesh numerical drift")
    ax2.legend(loc="upper left", frameon=True)
    ax2.grid(axis="y", alpha=0.25)

    for ext in ("pdf", "png"):
        p = fig_dir / f"fig1_energy_and_drift.{ext}"
        fig.savefig(p, bbox_inches="tight")
        generated.append(p)
    plt.close(fig)

    # Figure 2: Held-out optical-phonon force observable improvement vs combined uncertainty
    fig, ax = plt.subplots(figsize=(9.5, 4.2), constrained_layout=True)
    proto_labels = []
    impr_bayes = []
    unc_vals = []
    resolved_flags = []
    for bid in block_ids:
        bsum = summary["blocks"].get(bid, {})
        runs = bsum.get("policies", {}).get("bayesian", {}).get("runs", [])
        if not runs:
            continue
        f_keys = sorted({k for r in runs for k in r["decision"].get("force_observables", {})})
        for fk in f_keys:
            proto_labels.append(f"{bid.split('-')[0]}\n{fk}")
            imps = [r["decision"]["force_observables"][fk]["force_improvement_Ry_bohr"] * 1000.0 for r in runs if fk in r["decision"].get("force_observables", {})]
            uncs = [r["decision"]["force_observables"][fk]["combined_force_uncertainty_Ry_bohr"] * 1000.0 for r in runs if fk in r["decision"].get("force_observables", {})]
            res_cnt = sum(1 for r in runs if fk in r["decision"].get("force_observables", {}) and r["decision"]["force_observables"][fk]["resolved"])
            impr_bayes.append(sum(imps) / len(imps))
            unc_vals.append(max(uncs))
            resolved_flags.append(res_cnt >= (len(runs) // 2 + 1))

    if proto_labels:
        px = list(range(len(proto_labels)))
        bar_cols = ["#059669" if rf else "#9ca3af" for rf in resolved_flags]
        ax.bar(px, impr_bayes, width=0.52, color=bar_cols, edgecolor="black", linewidth=0.5, label="Mean Δ|F_err| (Bayesian − Stock)")
        ax.bar(px, unc_vals, width=0.28, color="none", edgecolor="#dc2626", hatch="///", linewidth=1.2, label="Combined QE + Elk uncertainty band")
        ax.axhline(0.0, color="black", linewidth=0.8)
        ax.set_xticks(px)
        ax.set_xticklabels(proto_labels, fontsize=8)
        ax.set_ylabel("Force error reduction vs uncertainty (mRy/bohr)")
        ax.set_title("Held-out displaced-ion force observable vs combined numerical & Elk FP-LAPW+lo uncertainty")
        ax.legend(loc="upper right", frameon=True)
        ax.grid(axis="y", alpha=0.25)
    for ext in ("pdf", "png"):
        p = fig_dir / f"fig2_force_observable.{ext}"
        fig.savefig(p, bbox_inches="tight")
        generated.append(p)
    plt.close(fig)

    # Figure 3: Policy comparison under matched budget + donor gate status
    fig, ax = plt.subplots(figsize=(9.5, 4.0), constrained_layout=True)
    for j, pol in enumerate(["uniform", "bayesian", "donor"]):
        trials_mean = []
        for bid in block_ids:
            runs = summary["blocks"].get(bid, {}).get("policies", {}).get(pol, {}).get("runs", [])
            trials_mean.append(sum(r["trials_completed"] for r in runs) / len(runs) if runs else 0.0)
        xs = [xi + (j - 1) * 0.25 for xi in x]
        bars = ax.bar(xs, trials_mean, width=0.23, color=colors[pol], label=labels[pol], edgecolor="black", linewidth=0.5)
        for bi, b_rect in enumerate(bars):
            bid = block_ids[bi]
            runs = summary["blocks"].get(bid, {}).get("policies", {}).get(pol, {}).get("runs", [])
            pcount = summary["blocks"].get(bid, {}).get("policies", {}).get(pol, {}).get("passes_all_three_count", 0)
            tag = f"{pcount}/{len(runs)}" if runs else "-"
            ax.text(b_rect.get_x() + b_rect.get_width() / 2.0, b_rect.get_height() + 0.3, tag, ha="center", va="bottom", fontsize=7.5)
    ax.set_xticks(x)
    ax.set_xticklabels(short_names)
    ax.set_ylabel("Completed training evaluations within equal budget")
    ax.set_title("Search throughput and held-out qualification count (pass/seeds) per policy under matched core-hours")
    ax.legend(loc="upper right", frameon=True)
    ax.grid(axis="y", alpha=0.25)
    for ext in ("pdf", "png"):
        p = fig_dir / f"fig3_policy_comparison.{ext}"
        fig.savefig(p, bbox_inches="tight")
        generated.append(p)
    plt.close(fig)

    return generated


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-root", type=Path, default=CACHE_ROOT)
    args = parser.parse_args(argv)
    files = make_figures(args.cache_root)
    print(f"Generated {len(files)} figure files in {args.cache_root / 'figures'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
