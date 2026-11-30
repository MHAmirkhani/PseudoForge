"""Unified selection, Pareto frontier, bandit reward, and resolution stopping policies.

Shared by both ``pf_design`` (`design PROTOCOL --auto`) and ``pf_native_screen`` /
``pf_joint_search`` / ``pf_material_search`` (`design --optimize` / `--joint-search`)
so objective ranking, cohort validity boundaries, trial rewards, and resolution
stopping diagnostics follow one contract across every generator and consumer.
"""
from __future__ import annotations

import math

SELECTION_OBJECTIVES = ("cost", "accuracy", "pareto")

NON_COMPARABILITY_NOTE = (
    "Native/cutoff scores across distinct formulations (NC/US/PAW), valence electron "
    "counts, or DFT consumers have non-comparable total-energy and cutoff baselines and "
    "are ranked only within matched cohorts. Cross-cohort selection is valid only when "
    "comparing relative deviations against a shared all-electron material reference."
)


def validate_selection(value, default="cost"):
    """Validate selection objective in ('cost', 'accuracy', 'pareto')."""
    chosen = default if value is None else value
    if chosen not in SELECTION_OBJECTIVES:
        raise ValueError("selection must be cost, accuracy or pareto")
    return chosen


def _finite_number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return float(value)
    return None


def candidate_cost(item, assessment=None):
    """Extract the finite execution cost in seconds from an assessment or trial record."""
    for source in (assessment, item):
        if isinstance(source, dict):
            for key in ("cost_seconds", "wall_seconds", "trial_wall_seconds"):
                val = _finite_number(source.get(key))
                if val is not None and val >= 0.0:
                    return val
    return 0.0


def trial_reward(passes, error):
    """Map measured training error and feasibility to a [0, 1] bandit/GP reward.

    Stable feasible trials earn ``[0.5, 1.0]`` (for normalized errors ``<= 1.0``);
    measured infeasible trials earn ``< 0.5``; failed trials earn ``0.0``.
    """
    err = _finite_number(error)
    if err is None:
        return 0.0
    if passes:
        return 1.0 - 0.5 * err
    return 0.49 / (1.0 + max(0.0, err))


def pareto_frontier(items, *, get_id, get_error, get_cost, get_passes=lambda _item: True):
    """Return feasible non-dominated items minimizing ``(cost, error)``."""
    feasible = []
    objectives = {}
    for item in items:
        if not get_passes(item):
            continue
        err = _finite_number(get_error(item))
        cst = _finite_number(get_cost(item))
        if err is None or cst is None:
            continue
        key = get_id(item)
        objectives[key] = (cst, err)
        feasible.append(item)
    frontier = []
    for item in feasible:
        obj = objectives[get_id(item)]
        dominated = any(
            all(a <= b for a, b in zip(objectives[get_id(other)], obj))
            and any(a < b for a, b in zip(objectives[get_id(other)], obj))
            for other in feasible
        )
        if not dominated:
            frontier.append(item)
    return frontier


def utopia_scale(items, *, get_error, get_cost):
    """Return ``(min_err, span_err, min_cost, span_cost)`` across finite items."""
    errors = [val for item in items if (val := _finite_number(get_error(item))) is not None]
    costs = [val for item in items if (val := _finite_number(get_cost(item))) is not None]
    min_err = min(errors, default=0.0)
    min_cost = min(costs, default=0.0)
    span_err = max((max(errors, default=0.0) - min_err), 1e-12)
    span_cost = max((max(costs, default=0.0) - min_cost), 1e-12)
    return min_err, span_err, min_cost, span_cost


def rank_tuple(error, cost, objective, item_id="", *, on_frontier=True, scale=None):
    """Return a deterministic sort key honoring cost, accuracy, or Pareto tradeoff."""
    validate_selection(objective)
    err = _finite_number(error)
    cst = _finite_number(cost)
    err_val = float("inf") if err is None else err
    cst_val = float("inf") if cst is None else cst
    if objective == "accuracy":
        return (err_val, cst_val, item_id)
    if objective == "cost":
        return (cst_val, err_val, item_id)
    if scale is not None and math.isfinite(err_val) and math.isfinite(cst_val):
        min_e, span_e, min_c, span_c = scale
        e_norm = 0.0 if span_e <= 1e-12 and err_val == min_e else (err_val - min_e) / span_e
        c_norm = 0.0 if span_c <= 1e-12 and cst_val == min_c else (cst_val - min_c) / span_c
        dist = math.hypot(e_norm, c_norm)
    elif math.isfinite(err_val) and math.isfinite(cst_val):
        dist = math.hypot(max(0.0, err_val), math.log1p(max(0.0, cst_val)))
    else:
        dist = float("inf")
    return (0 if on_frontier else 1, dist, err_val, cst_val, item_id)


def rank_candidates(items, objective, *, get_id, get_error, get_cost, get_passes=lambda _item: True):
    """Sort feasible candidates under ``objective`` and return sorted list + summary."""
    validate_selection(objective)
    feasible = [item for item in items if get_passes(item)]
    frontier = pareto_frontier(feasible, get_id=get_id, get_error=get_error, get_cost=get_cost)
    frontier_ids = {get_id(item) for item in frontier}
    scale = utopia_scale(feasible, get_error=get_error, get_cost=get_cost)
    ranked = sorted(
        feasible,
        key=lambda item: rank_tuple(
            get_error(item),
            get_cost(item),
            objective,
            get_id(item),
            on_frontier=get_id(item) in frontier_ids,
            scale=scale,
        ),
    )
    return {
        "ranked": ranked,
        "frontier_ids": [get_id(item) for item in frontier],
        "ordered_ids": [get_id(item) for item in ranked],
        "selected_id": get_id(ranked[0]) if ranked else None,
        "utopia_scale": {
            "min_error": scale[0], "span_error": scale[1],
            "min_cost_seconds": scale[2], "span_cost_seconds": scale[3],
        },
    }


def _summarize_cohort(records, selection):
    ranked = rank_candidates(
        records,
        selection,
        get_id=lambda r: r["cohort_key"],
        get_error=lambda r: r["error"],
        get_cost=lambda r: r["cost_seconds"],
        get_passes=lambda r: bool(r.get("passes")),
    )
    frontier_set = set(ranked["frontier_ids"])
    entries = []
    for r in ranked["ranked"]:
        entries.append({
            "id": r["id"],
            "engine": r["engine"],
            "family": r["family"],
            "valence_electrons": r.get("valence_electrons"),
            "consumer": r.get("consumer"),
            "format": r.get("format"),
            "error": r["error"],
            "cost_seconds": r["cost_seconds"],
            "metric": r.get("metric"),
            "scope": r.get("scope"),
            "on_frontier": r["cohort_key"] in frontier_set,
            "options": r.get("options"),
        })
    selected = entries[0] if entries else None
    return {
        "selection_objective": selection,
        "frontier_ids": [e["id"] for e in entries if e["on_frontier"]],
        "ordered_ids": [e["id"] for e in entries],
        "selected_id": selected["id"] if selected else None,
        "selected_engine": selected["engine"] if selected else None,
        "selected_family": selected["family"] if selected else None,
        "entries": entries,
    }


def pareto_cohorts(records, selection="accuracy"):
    """Build formulation/valence/consumer-scoped Pareto frontiers and valid cross-cohort AE summary."""
    validate_selection(selection)
    grouped = {}
    material_records = []
    for index, rec in enumerate(records):
        tagged = {
            **rec,
            "cohort_key": f"{rec.get('engine')}:{rec.get('family')}:{rec.get('id')}:{index}",
        }
        key = (
            rec.get("family"),
            rec.get("valence_electrons"),
            rec.get("consumer") or rec.get("format"),
            rec.get("comparator_mode") or "native",
        )
        grouped.setdefault(key, []).append(tagged)
        if rec.get("comparator_mode") == "material_reference" and rec.get("passes"):
            material_records.append(tagged)

    cohorts = []
    for (family, valence, consumer, mode), items in sorted(grouped.items(), key=lambda pair: str(pair[0])):
        summary = _summarize_cohort(items, selection)
        if not summary["entries"]:
            continue
        cohorts.append({
            "cohort": {
                "family": family,
                "valence_electrons": valence,
                "consumer": consumer,
                "comparator_mode": mode,
                "comparable": True,
            },
            **summary,
        })

    cross_cohort = None
    if material_records:
        summary = _summarize_cohort(material_records, selection)
        consumers = sorted({r.get("consumer") or r.get("format") for r in material_records if r.get("consumer") or r.get("format")})
        families = sorted({r.get("family") for r in material_records if r.get("family")})
        valences = sorted({r.get("valence_electrons") for r in material_records if r.get("valence_electrons") is not None})
        cross_cohort = {
            "validity_domain": {
                "comparator_mode": "material_reference",
                "comparable_on_ae_reference": True,
                "formulations_included": families,
                "consumers_included": consumers,
                "distinct_valences": valences,
                "note": (
                    "Candidates across permitted formulations share gauge-invariant relative "
                    "energy errors against the frozen all-electron reference. Production "
                    "wall/cutoff cost reflects the configured DFT consumer and basis."
                ),
            },
            **summary,
        }

    return {
        "selection_objective": selection,
        "non_comparability_note": NON_COMPARABILITY_NOTE,
        "cohorts": cohorts,
        "cross_cohort_material": cross_cohort,
    }


def resolution_stop_reason(
    *,
    state,
    anchor_id,
    final_step,
    sweeps,
    axes,
    center_score,
    tolerance,
    patience,
    evidence_count,
    comparable_neighbors,
    total_neighbors,
    remaining_moves=0,
    uncertainty=0.0,
    stopped_by=None,
):
    """Build structured metadata explaining why local resolution search halted."""
    stale = 0
    last_center = None
    for sweep in reversed(sweeps):
        if last_center is None:
            last_center = sweep.get("center")
        if sweep.get("center") == last_center:
            stale += 1
        else:
            break
    min_change = None
    if center_score is not None and len(center_score) >= 2:
        min_change = max(abs(center_score[1]) * tolerance, uncertainty or 0.0)
    if state == "locally converged":
        reason = "exhausted valid directions at minimum resolution with sustained comparable evidence"
    elif state == "catalogue unavailable":
        reason = "typed search space could not be extracted for this arm"
    elif state == "no tunable controls":
        reason = "arm exposes zero free native or shared control axes"
    elif state == "budget limited":
        reason = stopped_by or "global trial or time budget exhausted before full resolution exhaustion"
    elif not center_score:
        reason = "anchor could not be resolved on a finite comparable metric"
    elif evidence_count < patience:
        reason = f"comparable evidence count ({evidence_count}) below required patience ({patience})"
    elif comparable_neighbors < total_neighbors:
        reason = "one or more tested neighbors failed generation, valence match, or convergence checks"
    else:
        reason = "search stopped without confirming local convergence"
    return {
        "state": state,
        "stopped_by": stopped_by or state,
        "anchor_id": anchor_id,
        "final_step": final_step,
        "sweeps_completed": len(sweeps),
        "directions_tested": sorted(axes),
        "remaining_feasible_moves": remaining_moves,
        "expected_minimum_change": min_change,
        "uncertainty": uncertainty,
        "comparable_evidence_trials": evidence_count,
        "required_patience": patience,
        "stale_improvement_sweeps": stale,
        "all_neighbors_comparable": total_neighbors == comparable_neighbors,
        "reason": reason,
    }
