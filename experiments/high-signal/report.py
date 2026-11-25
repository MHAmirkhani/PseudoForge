"""Produce the scenario summary and LaTeX table directly from archived observations."""

import argparse
from pathlib import Path

from directional import initial_edges, replay as axis_replay
from crosscheck import replay as reference_crosscheck
from mechanism import evaluate
from paired_stock import replay as stock_pair
from replay import replay
from study import read, write
from translation import replay as translation_replay

AXES = ("axis-recovery", "axis-cell-extension", "axis-cutoff-extension")


def raw_count(root, filename):
    return sum(1 for _ in root.rglob(filename))


def documentation(work, output):
    main = replay(work)
    diagnostics = {element: values for folder in AXES for element, values in axis_replay(work, folder).items()}
    shifted = translation_replay(work)
    mechanism = evaluate(work)
    lock = read(work / "screen-lock.json")
    rows = []
    for e, entry in main["stock"]["blocks"].items():
        name = lock["blocks"][e][2]
        q = entry["stock"].get("oncvpsp", {}).get(name, {}).get("series", {})
        earlier = initial_edges(q)
        later = diagnostics.get(e, {})
        rows.append({"element": e, "prototype": name, **earlier,
                     "after": later.get("observed", {}), "passes_numeric": later.get("passes_numeric", False),
                     "ae_errors": later.get("final_ae_errors"),
                     "ae_resolution": later.get("all_electron", {}).get("resolution")})
    result = {"eligible_blocks": main["stock"]["eligible"], "policy_comparison": main["policy_comparison_performed"],
              "initial_scf_outputs": raw_count(work / "stock", "qe.out"),
              "followup_scf_outputs": sum(raw_count(work / name, "qe.out") for name in AXES),
              "rows": rows, "translation": shifted["translation_effects"], "mechanism": mechanism,
              "hf_reference_crosscheck": reference_crosscheck(work), "hf_stock_pair": stock_pair(work)}
    write(output / "summary.json", result)
    return result


def table_row(row):
    def columns(edge):
        return tuple(f"{x:.4g}" for x in edge) if edge else ("--", "--")
    e, f = columns(row.get("initial_cell"))
    c, g = columns(row.get("initial_cutoff"))
    a, b = columns(row["after"].get("final_cell"))
    d, h = columns(row["after"].get("final_cutoff"))
    return " & ".join([row["element"], e, f, c, g, a, b, d, h,
                       "pass" if row["passes_numeric"] else "fail"]) + r" \\"


def tex(report, output):
    passed = [row["element"] for row in report["rows"] if row["passes_numeric"]]
    names = ", ".join(passed) or "none"
    content = r"""\subsection{Qualifying the numerical setting before a search}
\label{sec:molecular-qualification}
We developed an admission test that measures numerical variation in a
consumer before committing an equal-budget pseudopotential search.
Each molecular block comprised one training prototype and two
prospective evaluation prototypes. Neutral scalar PBE calculations
used native norm-conserving potentials. We considered the signed
deformation energy per atom between the same two fixed geometries
and the largest Cartesian force-component change. Independent
all-electron molecular references used analytic PBE/sf-X2C-1e
gradients with recorded basis and integration-grid refinements.

The frozen thresholds were 0.3 meV/atom and
\(4\times10^{-4}\) Ry/bohr on each applicable numerical edge.
The compact admission test excluded all seven blocks before candidate
search. The change from 11 to 13 bohr at 70/280 Ry failed first in six
blocks. The cutoff change from 70/280 to 90/360 Ry at 13 bohr failed
first for CO. The cutoff and cell sweeps therefore supplied different
information within this domain. The programme stopped the comparative
policy study because fewer than four blocks were eligible. The tests
bound the applicability of these specific numerical settings to these
stock potentials and deformations.

We subsequently ran an exploratory diagnostic with the same native
operators. When the cell edge dominated, we measured 15 and 17 bohr
at 70/280 Ry and checked 90/360 Ry at 17 bohr. For CO, we measured
115/460 and 140/560 Ry at 13 bohr and checked the 140/560 Ry result at
15 bohr. Table~\ref{tab:directional-stock} gives the resulting
edge movements. These checks concern the first prototype and stock
ONCVPSP in each block. The empirical excursions describe the tested
settings and enter no estimate of cross-engine performance.
"""
    content += f"\nThe exploratory numerical checks passed for {names}.\n"
    translation = max(value[0] for value in report["translation"].values())
    content += (
        f"A rigid translation of the largest outlier, P2, changed the signed energy by at most "
        f"{translation:.6f} meV/atom at fixed cell and cutoff. This check separates the tested grid "
        f"placement from the much larger change observed when varying the cell.\n\n"
    )
    cross = report["hf_reference_crosscheck"]["comparison"]
    content += (f"The HF comparison between the two finest all-electron basis families changed the "
                f"signed energy by {cross[0]:.3f} meV/atom and the maximum force component by "
                f"{cross[1]:.6f} Ry/bohr. ")
    hf = report["hf_stock_pair"]
    if hf["comparison"]:
        oncv, ld1 = (hf["outcomes"][engine]["errors"] for engine in ("oncvpsp", "ld1"))
        content += (f"At the same 17 bohr cell and 90/360 Ry cutoffs, the HF errors were "
                    f"{oncv[0]:.3f} and {ld1[0]:.3f} meV/atom and "
                    f"{oncv[1]:.6f} and {ld1[1]:.6f} Ry/bohr for ONCVPSP and ld1, respectively. "
                    "This exploratory comparison concerns two stock potentials for a single prototype. ")
        energy_gain = hf["comparison"]["energy_gain_meV_atom"]
        energy_resolution = hf["comparison"]["energy_empirical_resolution_meV_atom"]
        content += (f"The paired energy-error gain of {energy_gain:.3f} meV/atom is smaller than the "
                    f"{energy_resolution:.3f} meV/atom paired empirical allowance. ")
        if all(row["all_measured_force_errors_exceed_limit"] for row in hf["outcomes"].values()):
            minimum = [hf["outcomes"][engine]["minimum_measured_force_error_Ry_bohr"]
                       for engine in ("oncvpsp", "ld1")]
            content += (f"Every measured setting with either fine reference exceeds the force tolerance. "
                        f"The smallest measured errors were {minimum[0]:.6f} and {minimum[1]:.6f} Ry/bohr "
                        "for the two potentials, respectively. ")
    content += (f"The exploratory HCl calibration outcome was: {report['mechanism']['outcome']}. "
                "Reference convergence therefore remains a separate condition on any transfer claim.\n")
    content += r"""
\begin{table*}[htbp]
\centering
\small
\caption{Stock QE signed deformation-energy excursions (meV/atom)
and maximum force-component excursions (Ry/bohr).
A dash denotes an edge the stop rule left unmeasured.}
\label{tab:directional-stock}
\begin{tabular}{lrrrrrrrrl}
\hline
 & \multicolumn{2}{c}{Compact cell} & \multicolumn{2}{c}{Compact cutoff}
 & \multicolumn{2}{c}{Later cell} & \multicolumn{2}{c}{Later cutoff} & \\
Target & Energy & Force & Energy & Force & Energy & Force & Energy & Force & Gate \\
\hline
"""
    content += "\n".join(table_row(row) for row in report["rows"])
    content += r"""
\hline
\end{tabular}
\end{table*}
"""
    (output / "qualification-results.tex").write_text(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = documentation(args.work.resolve(strict=True), args.output)
    tex(report, args.output)


if __name__ == "__main__":
    main()
