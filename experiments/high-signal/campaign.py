"""Run train-only candidate acquisition and native held-out replay."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import random
import re

from qualification import numerical, qe_series, stock_gate
from screen import ARMS, PARTNERS, changes, generate, run_proto
from study import design, digest, read, write

OFFSETS = {"oncvpsp": [-.14, -.08, .08, .14], "ld1": [-.08, .08]}
STATIC_LEVELS = ("cutoff", "box", "audit")


def radius(deck, engine, letter, valence):
    number = "spdf".index(letter)
    if engine == "oncvpsp":
        rows = [line.split() for line in deck.splitlines() if line.strip() and not line.lstrip().startswith("#")]
        _, _, core, count, xc, _ = rows[0]
        start = 1 + int(core)
        end = start + int(count)
        occupied = sum(float(row[2]) for row in rows[start:end] if int(row[1]) == number)
        if xc != "4" or sum(float(row[2]) for row in rows[start:end]) != valence:
            raise ValueError("ONCV deck has unmatched functional or valence")
        channel = next(row for row in rows[end + 1:end + 2 + int(rows[end][0])]
                       if int(row[0]) == number)
        actual = float(channel[1])
    else:
        rows = re.findall(r"^\s*\d+[A-Za-z]\s+\d+\s+(\d+)\s+(\S+)\s+\S+\s+(\S+)\s+\S+\s+\S+\s*$",
                          deck, re.M)
        if sum(float(occ) for _, occ, _ in rows) != valence:
            raise ValueError("ld1 deck has unmatched valence")
        occupied = sum(float(occ) for l, occ, _ in rows if int(l) == number)
        actual, = {float(value) for l, _, value in rows if int(l) == number}
    if not occupied or not 0 < actual < 5:
        raise ValueError("invalid occupied radial match")
    return actual


def stock_deck(work, element, engine):
    folder = work / "stock-native" / f"{element}-{engine}" / "inputs"
    extension = ".dat" if engine == "oncvpsp" else ".in"
    deck, = list(folder.glob("*" + extension))
    return deck


def candidate(id_, engine, letter, value=None):
    return {"id": id_, "engine": engine, "family": "nc", "profile": ARMS[engine],
            "ecutwfc": 90, "ecutrho": 360, "radius_bohr": value,
            "options": {} if value is None else {"channel_radii": [f"{letter}:{value:.7f}"]}}


def freeze_panel(work, stock, lock):
    expected = {}
    for element in stock["eligible"]:
        valence, letter, *_ = lock["blocks"][element]
        decks = {e: stock_deck(work, element, e) for e in ARMS}
        radii = {e: radius(path.read_text(), e, letter, valence) for e, path in decks.items()}
        trials = []
        for engine, base in radii.items():
            trials.append(candidate(engine + "-stock", engine, letter))
            for offset in OFFSETS[engine]:
                side = "p" if offset > 0 else "m"
                name = f"{engine}-{side}{abs(round(offset * 100))}"
                trials.append(candidate(name, engine, letter, round(base * (1 + offset), 7)))
        receiver = radii["ld1"]
        change = max(-.15 * receiver, min(.15 * receiver, .5 * (radii["oncvpsp"] - receiver)))
        expected[element] = {"radii": radii, "deck_sha256": {engine: digest(p) for engine, p in decks.items()},
                             "regular": trials, "donor": candidate("ld1-donor", "ld1", letter,
                                                                    round(receiver + change, 7))}
    output = work / "campaign-lock.json"
    with output.open("x") as manifest:
        json.dump({"screen_sha256": stock["screen_sha256"],
                   "stock_qualification_sha256": digest(work / "stock-qualification.json"),
                   "eligible": stock["eligible"], "options": expected, "search": lock["search"],
                   "limits": lock["limits"],
                   "codes_sha256": {str(p.name): digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))},
                   "strategies": {"ordinary": list(STATIC_LEVELS),
                                  "adaptive": "Evaluate work first. Eliminate only if an empirical stock "
                                  "bias interval plus a safety margin leaves no feasible training result. "
                                  "Escalate other candidates to cutoff, box and audit."}},
                  manifest, indent=2, allow_nan=False)
        manifest.write("\n")
    return expected


def physical_pseudos(work, target, path):
    fixed = {symbol: work / "stock-native" / read(work / "stock-native" / f"{symbol}-fixed.json")["path"]
             for symbol in PARTNERS}
    return {**fixed, target: path}


def measure_candidate(work, lock, element, focus, trial):
    cid, engine = trial["id"], trial["engine"]
    root = work / "training" / element / cid
    root.mkdir(parents=True)
    if cid.endswith("-stock"):
        receipt = read(work / "stock-native" / f"{element}.json")[engine]
        result = {**receipt, "path": str(Path("stock-native") / receipt["path"]),
                  "truth": str(Path("stock") / element / engine)}
    else:
        receipt = generate(lock, root / "native", element, engine, trial["profile"], trial["options"])
        result = dict(receipt)
        if "failure" not in receipt:
            psp = root / receipt["path"]
            valence, letter, *_ = lock["blocks"][element]
            name, = (root / "native" / "inputs").glob("*.dat" if engine == "oncvpsp" else "*.in")
            actual = radius(name.read_text(), engine, letter, valence)
            if receipt["valence"] != valence or abs(actual - trial["radius_bohr"]) > 2e-6:
                result["failure"] = "rendered radius or UPF valence differs from lock"
            else:
                run_proto(root, lock, focus, lock["levels"], physical_pseudos(work, element, psp),
                          lock["launcher"]["path"])
                result.update(path=str(psp.relative_to(work)), truth=str(root.relative_to(work)))
    write(root / "native-receipt.json", result)
    return result


def measured(work, lock, element, focus, trial):
    root = work / "training" / element / trial["id"]
    report = read(root / "native-receipt.json")
    if "failure" in report:
        return {**report, "levels": None}
    if digest(work / report["path"]) != report["sha256"]:
        raise ValueError(f"{root}: native UPF differs from receipt")
    return {**report, "levels": qe_series(lock, work / report["truth"], focus, lock["levels"])}


def training_score(data, reference, limits, stock, adaptive):
    if "failure" in data:
        return {"passes": False, "cost": data["seconds"], "reason": data["failure"]}
    levels = data["levels"]
    v = levels["series"]
    cost = data["seconds"]
    if adaptive:
        cost += levels["seconds"]["work"]
        coarse = v["work"]
        base = stock["series"]
        if coarse is not None and base["work"] is not None:
            edges = [changes(base["work"], base[name]) for name in STATIC_LEVELS]
            margins = [3 * max(edge[i] for edge in edges) + (1 if i == 0 else .0004) for i in (0, 1)]
            errors = changes(coarse, reference["value"])
            if errors[0] > limits["energy_meV_atom"] + margins[0] or errors[1] > limits["force_Ry_bohr"] + margins[1]:
                return {"passes": False, "cost": cost, "reason": "screened at work level", "work_errors": errors}
    cost += sum(levels["seconds"][name] for name in STATIC_LEVELS)
    drift = numerical(levels)
    if not drift:
        return {"passes": False, "cost": cost, "reason": "incomplete static levels"}
    e, f = changes(v["audit"], reference["value"])
    ratio = max(e / limits["energy_meV_atom"], f / limits["force_Ry_bohr"])
    passes = (e <= limits["energy_meV_atom"] and f <= limits["force_Ry_bohr"]
              and max(drift["cutoff"][0], drift["box"][0]) < limits["drift_meV_atom"]
              and max(drift["cutoff"][1], drift["box"][1]) < limits["force_drift_Ry_bohr"])
    return {"passes": passes, "ratio": ratio, "errors": [e, f], "drift": drift, "cost": cost}


def donor_prediction(data, stock, spec, limits):
    receiver = spec["radii"]["ld1"]
    baseline = data["ld1-stock"]
    minus, plus = data["ld1-m8"], data["ld1-p8"]
    measurements = [x["levels"]["series"]["audit"] if x.get("levels") else None
                    for x in (minus, baseline, plus)]
    if any(value is None for value in measurements):
        return {"admitted": False, "reason": "missing symmetric native training probe"}
    low, mid, high = [point["delta"] for point in measurements]
    shift = spec["donor"]["radius_bohr"] - receiver
    slope = (high - low) / (.16 * receiver)
    effect = slope * shift
    defect = abs((low + high) / 2 - mid) * (abs(shift) / (.08 * receiver)) ** 2
    ref = stock["reference"]["value"]["delta"]
    gain = abs(mid - ref) - abs(mid + effect - ref)
    uncertainty = stock["receiver"]["drift"]["sum"][0] + stock["reference"]["resolution"][0]
    admitted = gain > max(limits["useful_gain_meV_atom"], limits["signal_multiple"] * uncertainty, 2 * defect)
    return {"admitted": admitted, "slope_meV_atom_per_bohr": slope, "shift_bohr": shift,
            "predicted_gain_meV_atom": gain, "interpolation_defect_meV_atom": defect,
            "stock_resolution_meV_atom": uncertainty, "actual_donor_run_permitted": admitted,
            "calibration_seconds": minus["seconds"] + plus["seconds"] +
            sum(sum(x["levels"]["seconds"].values()) if x.get("levels") else 0 for x in (minus, plus))}


def select(candidates, scores, policy, seed, search):
    budget = search["training_core_hours"] * 3600
    attempts, acquisition, observed = [], [], []
    remaining = list(candidates)
    if policy == "single-oncv-bayesian":
        remaining = [item for item in remaining if item["engine"] == "oncvpsp"]
        remaining.sort(key=lambda item: item["id"])
        random.Random(seed).shuffle(remaining)
    else:
        remaining = [item for item, _ in design.order_trials([(item, None) for item in remaining],
                     {"strategy": "uniform", "seed": seed, "max_trials": len(remaining)})]
    domain = list(remaining)
    feasible = []
    for _ in range(min(search["maximum_trials"], len(remaining))):
        if policy == "single-oncv-bayesian" and observed:
            posterior = design.posterior_scores(remaining, observed, domain)
            best = max(range(len(posterior)), key=posterior.__getitem__)
            acquisition.append(posterior[best])
        else:
            best = 0
            acquisition.append(None)
        item = remaining.pop(best)
        row = scores[item["id"]]
        if row["cost"] > budget:
            attempts.append({"id": item["id"], "status": "budget-cut", "charged_seconds": budget})
            break
        budget -= row["cost"]
        attempts.append({"id": item["id"], "status": row.get("reason", "measured"), "charged_seconds": row["cost"]})
        if row["passes"]:
            e, f = row["errors"]
            feasible.append((row["ratio"], e, f, item["id"]))
        ratio = row.get("ratio")
        reward = (1 - .5 * ratio if row["passes"] else .49 / (1 + ratio)) if ratio is not None else 0
        observed.append((item, reward))
    return {"attempts": attempts, "acquisition_ucb": acquisition, "selected": min(feasible)[-1] if feasible else None,
            "charged_seconds": sum(row["charged_seconds"] for row in attempts)}


def choose(work, lock, stock, specs, element, *, execute_donor=True):
    _, _, focus, *_ = lock["blocks"][element]
    row = stock["blocks"][element]
    data = {trial["id"]: measured(work, lock, element, focus, trial) for trial in specs["regular"]}
    reference = row["reference"][focus]
    donor = donor_prediction(data, {"receiver": row["stock"]["ld1"][focus], "reference": reference},
                             specs, lock["limits"])
    pool = list(specs["regular"])
    donor_path = work / "training" / element / specs["donor"]["id"] / "native-receipt.json"
    if donor["admitted"] and not donor_path.exists():
        if not execute_donor:
            raise ValueError(f"{element}: admitted donor lacks native training evidence")
        measure_candidate(work, lock, element, focus, specs["donor"])
    if donor["admitted"]:
        data[specs["donor"]["id"]] = measured(work, lock, element, focus, specs["donor"])
    by_engine = row["stock"]
    results = {}
    for phase in ("ordinary", "adaptive"):
        scores = {name: training_score(obs, reference, lock["limits"], by_engine[name.split("-")[0]][focus],
                                       phase == "adaptive") for name, obs in data.items()}
        choices = []
        for policy in lock["search"]["policies"]:
            policy_scores = scores
            if policy == "donor-pool" and donor["admitted"]:
                # Preserve the randomized slot by giving the replacement
                # the same scheduling identifier, then restore its label.
                policy_scores = {**scores, "ld1-p8": scores["ld1-donor"]}
            for seed in lock["search"]["seeds"]:
                pick = select(pool, policy_scores, policy, seed, lock["search"])
                if policy == "donor-pool" and donor["admitted"]:
                    for attempt in pick["attempts"]:
                        if attempt["id"] == "ld1-p8":
                            attempt["id"] = "ld1-donor"
                    if pick["selected"] == "ld1-p8":
                        pick["selected"] = "ld1-donor"
                choices.append({"policy": policy, "seed": seed, **pick})
        results[phase] = choices
    return {"donor": donor, "selection": results}


def run(work, cores):
    lock = read(work / "screen-lock.json")
    stock = stock_gate(work)
    write(work / "stock-qualification.json", stock)
    if len(stock["eligible"]) < lock["search"]["minimum_eligible_blocks"]:
        write(work / "stop.json", {"reason": "insufficient eligible stock blocks",
              "stock_qualification_sha256": digest(work / "stock-qualification.json"),
              "eligible": stock["eligible"]})
        return 2
    specs = freeze_panel(work, stock, lock)
    def lanes(tasks, execute):
        def lane(index):
            os.sched_setaffinity(0, {cores[index]})
            return [execute(*job) for job in tasks[index::len(cores)]]
        with ThreadPoolExecutor(len(cores)) as pool:
            return [result for batch in pool.map(lane, range(len(cores))) for result in batch]
    lanes([(e, lock["blocks"][e][2], trial) for e, spec in specs.items() for trial in spec["regular"]],
          lambda e, focus, trial: measure_candidate(work, lock, e, focus, trial))
    selections = dict(lanes([(e,) for e in specs], lambda e: (e, choose(work, lock, stock, specs[e], e))))
    write(work / "sealed-selections.json", {"campaign_sha256": digest(work / "campaign-lock.json"),
          "blocks": selections})
    tests = []
    for element, result in selections.items():
        ids = {row["selected"] for rows in result["selection"].values() for row in rows if row["selected"]}
        if result["donor"]["admitted"]:
            donor = work / "training" / element / "ld1-donor" / "native-receipt.json"
            if "failure" not in read(donor):
                ids.add("ld1-donor")
        for cid in sorted(ids):
            if cid.endswith("-stock"):
                continue
            receipt = read(work / "training" / element / cid / "native-receipt.json")
            for name in lock["blocks"][element][3:]:
                tests.append((element, cid, name, work / receipt["path"]))
    lanes(tests, lambda e, cid, name, upf: run_proto(work / "heldout" / e / cid, lock, name, STATIC_LEVELS,
                                                  physical_pseudos(work, e, upf), lock["launcher"]["path"]))
    write(work / "campaign-completed.json", {"tested": len(tests), "affinity": cores,
          "selections_sha256": digest(work / "sealed-selections.json")})
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--cores", type=int, nargs="+", required=True)
    args = parser.parse_args()
    return run(args.work.resolve(strict=True), args.cores)


if __name__ == "__main__":
    raise SystemExit(main())
