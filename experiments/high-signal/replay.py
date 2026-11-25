"""Replay campaign admission, paired search and reported QE validation."""

import argparse
from collections import Counter
import json
from math import comb
from pathlib import Path

from campaign import STATIC_LEVELS, choose
from qualification import numerical, qe_series, stock_gate
from screen import changes
from study import digest, read


def audit_candidate(work, lock, stock, element, candidate):
    limits = lock["limits"]
    families = lock["blocks"][element][3:]
    scopes = stock["blocks"][element]
    rows = {}
    for name in families:
        reference = scopes["reference"][name]
        if candidate.endswith("-stock"):
            arm = candidate.removesuffix("-stock")
            data = scopes["stock"][arm][name]
        else:
            data = qe_series(lock, work / "heldout" / element / candidate, name, STATIC_LEVELS)
        drift = numerical(data)
        if drift is None:
            rows[name] = {"passes": False, "failures": data["failures"]}
            continue
        errors = changes(data["series"]["audit"], reference["value"])
        uncertainty = [drift["sum"][i] + reference["resolution"][i] for i in (0, 1)]
        passes = (errors[0] + uncertainty[0] <= limits["energy_meV_atom"]
                  and errors[1] + uncertainty[1] <= limits["force_Ry_bohr"]
                  and max(drift["box"][0], drift["cutoff"][0]) < limits["drift_meV_atom"]
                  and max(drift["box"][1], drift["cutoff"][1]) < limits["force_drift_Ry_bohr"])
        rows[name] = {"passes": passes, "errors": errors, "empirical_resolution": uncertainty,
                      "observed_numeric": drift, "qe_seconds": sum(data["seconds"].values())}
    return {"passes": all(row["passes"] for row in rows.values()), "prototypes": rows}


def compare(base, challenger, limits):
    """Return conservative empirical intervals based on finite measured probes."""
    if not base or not challenger:
        return {"outcome": "missing selection"}
    if not all("errors" in value for row in (base, challenger) for value in row["prototypes"].values()):
        return {"outcome": "incomplete audited pair"}
    by_prototype = {}
    for name, a in base["prototypes"].items():
        b = challenger["prototypes"][name]
        gain, force_gain = (x-y for x, y in zip(a["errors"], b["errors"], strict=True))
        uncertainty, force_uncertainty = (x+y for x, y in zip(a["empirical_resolution"],
                                                              b["empirical_resolution"], strict=True))
        by_prototype[name] = {"energy_gain_meV_atom": gain, "energy_resolution": uncertainty,
                             "force_gain_Ry_bohr": force_gain, "force_resolution": force_uncertainty}
    evidence = list(by_prototype.values())
    robust = all(row["energy_gain_meV_atom"] >= limits["useful_gain_meV_atom"]
                 and row["energy_gain_meV_atom"] > limits["signal_multiple"] * row["energy_resolution"]
                 and row["force_gain_Ry_bohr"] >= -row["force_resolution"] for row in evidence)
    below = all(row["energy_gain_meV_atom"] + row["energy_resolution"] < limits["useful_gain_meV_atom"]
                for row in evidence)
    label = ("resolved practical improvement" if robust and challenger["passes"] else
             "below practical floor on audited prototypes" if below else
             "no resolved improvement across both prototypes")
    return {"outcome": label, "by_prototype": by_prototype}


def replay(work):
    screen = read(work / "screen-lock.json")
    for name, value in screen["reference_files_sha256"].items():
        if digest(work / "references" / name) != value:
            raise ValueError(f"{name}: published reference file differs from lock")
    stage = read(work / "stock-qualification.json")
    # The sealed JSON uses arrays for in-memory numerical edge tuples.
    recomputed = json.loads(json.dumps(stock_gate(work), allow_nan=False))
    if recomputed != stage:
        raise ValueError("recomputed stock admission differs from sealed result")
    result = {"stock": stage, "policy_comparison_performed": False}
    if (work / "stop.json").exists():
        stop = read(work / "stop.json")
        if (stop["stock_qualification_sha256"] != digest(work / "stock-qualification.json")
                or stop["eligible"] != stage["eligible"]
                or len(stage["eligible"]) >= screen["search"]["minimum_eligible_blocks"]):
            raise ValueError("stop rule was not satisfied")
        return {**result, "stop": stop}
    campaign = read(work / "campaign-lock.json")
    if (campaign["screen_sha256"] != digest(work / "screen-lock.json")
            or campaign["stock_qualification_sha256"] != digest(work / "stock-qualification.json")):
        raise ValueError("campaign lock differs from archived screening results")
    selections_path = work / "sealed-selections.json"
    selections = read(selections_path)
    done = read(work / "campaign-completed.json")
    if (selections["campaign_sha256"] != digest(work / "campaign-lock.json")
            or done["selections_sha256"] != digest(selections_path)):
        raise ValueError("sealed selection changed")
    policies, outcomes = Counter(), {}
    for element in campaign["eligible"]:
        selected = choose(work, screen, stage, campaign["options"][element], element, execute_donor=False)
        if selected != selections["blocks"][element]:
            raise ValueError(f"{element}: recomputed search differs from sealed selection")
        cache = {}
        def audit(identifier):
            if identifier and identifier not in cache:
                cache[identifier] = audit_candidate(work, screen, stage, element, identifier)
            return cache.get(identifier)
        comparisons, choices = {}, {}
        for mode, rows in selected["selection"].items():
            audited_rows = []
            for row in rows:
                test = audit(row["selected"])
                policies[(mode, row["policy"], "audited-qualified" if test and test["passes"]
                          else "no-qualified-selection")] += 1
                audited_rows.append({**row, "audit_passes": bool(test and test["passes"])})
            choices[mode] = audited_rows
            fixed = {row["seed"]: row["selected"] for row in rows if row["policy"] == "single-oncv-bayesian"}
            comparisons[mode] = [{"policy": row["policy"], "seed": row["seed"],
                                  **compare(audit(fixed[row["seed"]]), audit(row["selected"]), screen["limits"])}
                                 for row in rows if row["policy"] != "single-oncv-bayesian"]
        donor = selected["donor"]
        donor_result = {"outcome": donor.get("reason", "predictive gate rejected the proposal")}
        if donor["admitted"]:
            receipt = read(work / "training" / element / "ld1-donor" / "native-receipt.json")
            if "failure" in receipt:
                donor_result = {"outcome": receipt["failure"]}
            else:
                donor_result = compare(audit("ld1-stock"), audit("ld1-donor"), screen["limits"])
        outcomes[element] = {"selection": choices, "audits": cache, "comparisons": comparisons,
                             "donor": donor, "direct_donor_comparison": donor_result}
    consistency = {}
    for policy in screen["search"]["policies"][1:]:
        pairs = [[row["outcome"] for row in values["comparisons"]["ordinary"] if row["policy"] == policy]
                 for values in outcomes.values()]
        wins = sum(all(value == "resolved practical improvement" for value in rows) for rows in pairs)
        n = len(pairs)
        consistency[policy] = {"unanimous_seed_wins_by_block": wins, "eligible_blocks": n,
                               "descriptive_equal_sign_tail": sum(comb(n, i) for i in range(wins, n+1)) / 2**n,
                               "note": "Block-level descriptive sign count. Seeds share the same physical cases."}
    return {**result, "policy_comparison_performed": True, "outcomes": outcomes,
            "policy_counts": [{"mode": mode, "policy": policy, "outcome": outcome, "count": count}
                              for (mode, policy, outcome), count in sorted(policies.items())],
            "block_consistency": consistency}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    args = parser.parse_args()
    print(json.dumps(replay(args.work.resolve(strict=True)), indent=2, allow_nan=False, sort_keys=True))


if __name__ == "__main__":
    main()
