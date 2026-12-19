"""Shared real-capability compatibility discovery, safe-control listing, and guided protocol generation."""
from __future__ import annotations

import concurrent.futures
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import shutil
from tempfile import TemporaryDirectory
from typing import Any

import pf_auto_reference as auto_ref
import pf_consumer as consumer_adapter
import pf_elk_reference as elk_ref

FORMATS = {"fhi98pp": "cpi", "gth": "gth", "adpack": "openmx"}
DEFAULT_CONSUMER_FOR_FMT = {
    "upf": "qe",
    "cpi": "abinit",
    "gth": "cp2k",
    "openmx": "openmx",
}
NATIVE_ADPACK_SOLVER = {"full": "dirac", "scalar": "sdirac", "nonrel": "sch"}
ENGINE_STATIC_NOTES = {
    "fhi98pp": "outputs .cpi (ABINIT l_max<=3); non-redistributable upstream terms",
    "oncvpsp": "positive-energy ghost screening runs post-generation",
    "adpack": "Log_DeriF diagnostics run post-generation; OpenMX cutoff floor 400/450/500 Ry",
    "ape": "bound-ghost screening runs during generation",
    "uspp": "fixed-width 4f10.5 cards; requires reform.x companion",
    "gth": "requires refit (atom.x + pseudo.x); CP2K or ABINIT consumer",
}
SAFE_MATRIX_STATUSES = {"searchable", "lockable"}


def _parameter_matrix_index(root: Path) -> dict[tuple[str, str], dict[str, str]]:
    """Load the authoritative Phase 5.5 parameter classification when present."""
    path = root / "experiments" / "phase5.5" / "parameter_matrix.tsv"
    if not path.is_file():
        return {}
    index: dict[tuple[str, str], dict[str, str]] = {}
    with path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            eng = (row.get("engine") or "").strip()
            native = (row.get("native_name") or "").strip()
            alias = (row.get("pseudoforge_alias") or "").strip()
            if eng and native:
                index[(eng, native)] = row
            if eng and alias and alias != "-":
                index[(eng, alias)] = row
    return index


def _consumer_status(fmt: str, consumer_overrides: dict[str, str] | None = None, pw_bin: str | None = None) -> tuple[str, bool, str | None]:
    overrides = consumer_overrides or {}
    if fmt == "upf":
        chosen = overrides.get("upf") or pw_bin or os.environ.get("PW_BIN") or "pw.x"
        path = shutil.which(chosen)
        if not path and not pw_bin and not os.environ.get("PW_BIN"):
            cand = Path.home() / ".pseudoforge" / "bin" / "pw.x"
            if cand.is_file() and os.access(cand, os.X_OK):
                path = str(cand)
        return "qe", bool(path), path
    chosen = overrides.get(fmt) or DEFAULT_CONSUMER_FOR_FMT.get(fmt, "qe")
    # Support gth -> abinit or cp2k override
    if fmt == "gth" and chosen == "cp2k":
        try:
            b = consumer_adapter.resolve_consumer_binary("cp2k")
            return "cp2k", True, str(b)
        except (consumer_adapter.ConsumerFailure, ValueError, OSError):
            try:
                b = consumer_adapter.resolve_consumer_binary("abinit")
                return "abinit", True, str(b)
            except (consumer_adapter.ConsumerFailure, ValueError, OSError):
                return "cp2k", False, None
    try:
        b = consumer_adapter.resolve_consumer_binary(chosen)
        return chosen, True, str(b)
    except (consumer_adapter.ConsumerFailure, ValueError, OSError):
        return chosen, False, None


def candidate_profiles(engine: dict[str, Any], profiles: list[dict[str, Any]], family: str, xc: str, rel: str, preference: str = "auto") -> list[str]:
    """Return compatible generatable profiles ordered by preference without hardcoding guesses."""
    name = engine["id"]
    default_prof = engine.get("default_profile") or ""
    valid_profiles = [p for p in profiles if isinstance(p, dict) and "generatable" in p]
    matched: list[str] = []
    for p in valid_profiles:
        if not p.get("generatable"):
            continue
        if p.get("engine") != name:
            continue
        pid = p.get("id") or ""
        if pid == "pseudoforge-auto":
            continue
        fams = (p.get("families") or "").split()
        xcs = (p.get("xc") or "").split()
        rels = (p.get("relativity") or "").split()
        if family not in fams:
            continue
        if xcs and "varies" not in xcs and xc not in xcs:
            continue
        if rels and "varies" not in rels and rel not in rels:
            continue
        matched.append(pid)
    ordered: list[str] = []
    if default_prof and default_prof in matched:
        ordered.append(default_prof)
    elif not valid_profiles and default_prof and default_prof != "pseudoforge-auto":
        ordered.append(default_prof)
    for pid in matched:
        if pid not in ordered:
            ordered.append(pid)
    if preference != "library":
        ordered.append("pseudoforge-auto")
    return list(dict.fromkeys(ordered))


def _native_generate_cmd(root: Path, target: dict[str, Any], engine_name: str, family: str, fmt: str, profile: str, output: Path, options: list[str] | None = None) -> list[str]:
    cmd = [
        str(root / "pseudoforge"), "generate",
        "-e", target["element"],
        "-x", target["xc"],
        "-r", target["relativity"],
        "-t", family,
        "-p", profile,
        "--engine", engine_name,
        "--format", fmt,
        "--source", "local",
        "--no-autofix",
        "-j", "1",
    ]
    if engine_name == "gth":
        cmd += ["--refit", "--refit-cycles", "40"]
    if options:
        cmd.extend(options)
    cmd += ["-o", str(output)]
    return cmd


def _probe_engine_family(
    design: Any,
    engine: dict[str, Any],
    profiles: list[dict[str, Any]],
    target: dict[str, Any],
    family: str,
    xc_status: str,
    *,
    consumer_overrides: dict[str, str] | None,
    pw_bin: str | None,
    profile_preference: str,
    dry_run_checks: bool,
    preview_root: Path | None,
    fixed_options: dict[str, Any] | None = None,
    check_stop: Any = None,
) -> dict[str, Any]:
    name = engine["id"]
    fmt = FORMATS.get(name, "upf")
    consumer_name, consumer_avail, consumer_path = _consumer_status(fmt, consumer_overrides, pw_bin)
    notes: list[str] = []
    if note := ENGINE_STATIC_NOTES.get(name):
        notes.append(note)

    supported_fams = (engine.get("families") or "").split()
    base_result: dict[str, Any] = {
        "family": family,
        "eligible": False,
        "status": "unsupported",
        "format": fmt,
        "consumer": consumer_name,
        "consumer_available": consumer_avail,
        "consumer_path": consumer_path,
        "recommended_profile": None,
        "profile_kind": None,
        "published_profiles": [],
        "reason": None,
        "notes": notes,
        "uncertainty": "atomic runtime checks (ghosts/SCF convergence) execute during generation" if dry_run_checks else "static capability check only (--dry-run skipped)",
    }

    if family not in supported_fams:
        base_result["reason"] = f"does not generate {family} (supports: {', '.join(supported_fams)})"
        return base_result
    if target["relativity"] == "full" and name == "gth":
        base_result["reason"] = "GTH fitting/export route has no validated spin-orbit output"
        return base_result
    if xc_status == "proxy":
        base_result["reason"] = f"functional '{target['xc']}' is a proxy, not native; choose a native functional"
        return base_result
    if not engine.get("available"):
        base_result["status"] = "unavailable"
        base_result["reason"] = f"generator executable unavailable (run: pseudoforge engines build {name})"
        return base_result

    candidates = candidate_profiles(engine, profiles, family, target["xc"], target["relativity"], preference=profile_preference)
    if not candidates:
        base_result["reason"] = (
            f"no published library profile for {target['element']}/{family}/{target['xc']}/{target['relativity']}"
            if profile_preference == "library"
            else f"no matching profile for {family}/{target['xc']}/{target['relativity']}"
        )
        return base_result

    opt_args = design.option_args(fixed_options or {})
    chosen_profile: str | None = None
    last_reason: str | None = None
    compatible_profiles: list[str] = []
    stock_preview_rel: str | None = None

    for profile in candidates:
        if check_stop is not None:
            check_stop()
        cmd = _native_generate_cmd(design.ROOT, target, name, family, fmt, profile, Path("/tmp/pf-unused-preview"), opt_args)
        reason = design.command_refusal(cmd)
        if reason is not None:
            last_reason = reason
            continue
        if dry_run_checks and preview_root is not None:
            preview_dir = preview_root / f"{name}-{family}-{profile}"
            preview_dir.parent.mkdir(parents=True, exist_ok=True)
            log = preview_dir.with_name(preview_dir.name + ".log")
            dry_cmd = [*cmd[:-1], str(preview_dir), "--dry-run"]
            try:
                design.execute(dry_cmd, design.ROOT, log, dict(os.environ), 90, check_stop=check_stop)
            except (ValueError, OSError) as error:
                detail = str(error)
                if log.is_file():
                    line = next((ln for ln in reversed(log.read_text(errors="replace").splitlines())
                                 if ln.startswith(("ERROR ", "WARN "))), None)
                    if line:
                        parts = line.split(maxsplit=1)
                        detail = " ".join((parts[1] if len(parts) > 1 else line).split())
                last_reason = detail
                continue
            if name == "adpack":
                deck = preview_dir / "inputs" / f"{target['element']}.adpack.inp"
                native = re.search(r"(?im)^\s*eq\.type\s+(\S+)", deck.read_text(errors="replace")) if deck.is_file() else None
                want = NATIVE_ADPACK_SOLVER[target["relativity"]]
                if not native or native[1].lower() != want:
                    last_reason = f"ADPACK input solver ({native[1] if native else 'missing'}) does not match requested relativity ({target['relativity']} -> {want})"
                    continue
            if chosen_profile is None:
                stock_preview_rel = str(preview_dir.name)
        compatible_profiles.append(profile)
        if chosen_profile is None:
            chosen_profile = profile
            if not dry_run_checks:
                # Still keep gathering compatible published library names statically.
                continue

    if chosen_profile is None:
        base_result["status"] = "incompatible"
        base_result["reason"] = last_reason or f"no valid native deck for {target['element']}/{family}/{target['xc']}/{target['relativity']}"
        return base_result

    if not consumer_avail:
        notes.append(f"downstream consumer '{consumer_name}' not found on PATH; atomic checks still run")

    base_result.update({
        "eligible": True,
        "status": "compatible",
        "recommended_profile": chosen_profile,
        "profile_kind": "auto" if chosen_profile == "pseudoforge-auto" else "library",
        "published_profiles": [p for p in compatible_profiles if p != "pseudoforge-auto"],
        "compatible_profiles": compatible_profiles,
        "reason": None,
        "stock_preview_name": stock_preview_rel,
    })
    return base_result


def material_reference_status(target: dict[str, Any], reference_cache: Path | None = None) -> dict[str, Any]:
    el = target["element"]
    xc = target["xc"]
    rel = target["relativity"]
    acwf_scope = (xc == "pbe" and rel == "scalar")
    cache_path = Path(reference_cache) if reference_cache else (
        Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
        / "pseudoforge" / "reference" / auto_ref.FILENAME
    )
    acwf_cached = acwf_scope and cache_path.is_file()
    elk_path: str | None = None
    try:
        elk_path = str(elk_ref.executable())
    except (ValueError, OSError):
        elk_path = None
    elk_avail = bool(elk_path)
    default_val = auto_ref.VALENCE.get(el)
    val_opts = auto_ref.valence_options(el)
    val_required = default_val is None
    adv = auto_ref.valence_advisory(el, target.get("valence_electrons"))

    if acwf_scope:
        reason = (
            f"Pinned ACWF PBE/scalar catalog matches {el}"
            + (" (cached locally)." if acwf_cached else " (will download and verify SHA-256 on run).")
        )
        rec_source = "acwf"
        rec_action = "Use --reference-source acwf (or omit for automatic ACWF selection)."
    elif elk_avail:
        val_hint = ""
        if val_required and target.get("valence_electrons") is None and val_opts:
            choices = "/".join(str(o["valence"]) for o in val_opts)
            val_hint = f" with --valence {val_opts[0]['valence']} (options: {choices})"
        reason = (
            f"Pinned ACWF catalog covers scalar-relativistic PBE only; "
            f"{el}/{xc}/{rel} requires local Elk all-electron generation or an imported protocol JSON."
        )
        rec_source = "elk"
        rec_action = f"Use --reference-source elk{val_hint} (local Elk detected), --material-reference FILE, or --native-screen (atomic checks only)."
    else:
        reason = (
            f"Pinned ACWF catalog covers scalar-relativistic PBE only, and local Elk was not found for {el}/{xc}/{rel}."
        )
        rec_source = "none"
        rec_action = "Install Elk (ELK_BIN), supply --material-reference FILE, or run --native-screen (atomic checks only)."

    return {
        "acwf_scope": acwf_scope,
        "acwf_available": acwf_scope,
        "acwf_cached": acwf_cached,
        "elk_available": elk_avail,
        "elk_path": elk_path,
        "default_valence": default_val,
        "valence_required": val_required,
        "valence_options": val_opts,
        "valence_advisory": adv,
        "recommended_source": rec_source,
        "reason": reason,
        "recommended_action": rec_action,
    }


def _parse_consumer_map(spec: list[str] | dict[str, str] | None) -> dict[str, str]:
    if not spec:
        return {}
    if isinstance(spec, dict):
        return {k.lower(): v.lower() for k, v in spec.items()}
    out: dict[str, str] = {}
    for item in spec:
        if "=" in item:
            k, v = item.split("=", 1)
            k, v = k.strip().lower(), v.strip().lower()
            if k in ("gth", "fhi98pp", "adpack"):
                k = FORMATS[k]
            out[k] = v
        else:
            v = item.strip().lower()
            if v in ("qe", "pw"):
                out["upf"] = "qe"
            elif v == "abinit":
                out["cpi"] = "abinit"
                out.setdefault("gth", "abinit")
            elif v == "cp2k":
                out["gth"] = "cp2k"
            elif v == "openmx":
                out["openmx"] = "openmx"
    return out


def discover_engines(
    design: Any,
    target: dict[str, Any],
    *,
    families: list[str] | None = None,
    requested_engines: list[str] | None = None,
    consumer_overrides: list[str] | dict[str, str] | None = None,
    pw_bin: str | None = None,
    profile_preference: str = "auto",
    dry_run_checks: bool = True,
    fixed_overrides: dict[str, dict[str, Any]] | None = None,
    reference_cache: Path | None = None,
    check_stop: Any = None,
) -> dict[str, Any]:
    """Inspect all 9 engines and explain exact compatibility, recommendations, and refusals."""
    el = target["element"].capitalize()
    xc = (target.get("xc") or "pbe").lower()
    rel = target.get("relativity") or "scalar"
    val = target.get("valence_electrons")
    clean_target: dict[str, Any] = {"element": el, "xc": xc, "relativity": rel}
    if val is not None:
        clean_target["valence_electrons"] = val

    elements = {row["symbol"] for row in design.local_catalog("/api/elements")}
    if el not in elements:
        raise ValueError(f"unknown element: {el}")
    if rel not in ("nonrel", "scalar", "full"):
        raise ValueError(f"unsupported relativity: {rel} (choose nonrel, scalar, or full)")
    xc_catalog = design.local_catalog("/api/xc")
    xc_row = next((row for row in xc_catalog if row["id"] == xc), None)
    if xc_row is None:
        raise ValueError(f"unknown XC functional: {xc}")
    xc_status = xc_row.get("status", "native")

    fams = list(families) if families else ["nc", "us", "paw"]
    if not fams or len(set(fams)) != len(fams) or set(fams) - {"nc", "us", "paw"}:
        raise ValueError("choose distinct families from nc,us,paw")

    registry = design.local_catalog("/api/engines")
    profiles = design.local_catalog("/api/profiles")
    known_ids = {e["id"] for e in registry}
    if requested_engines:
        req_clean = list(dict.fromkeys(e.strip().lower() for e in requested_engines if e.strip()))
        unknown = set(req_clean) - known_ids
        if unknown:
            raise ValueError(
                "unknown engines: " + ", ".join(sorted(unknown))
                + f" (valid engines: {', '.join(e['id'] for e in registry)})"
            )
    else:
        req_clean = None

    cons_map = _parse_consumer_map(consumer_overrides)
    fixed_map = fixed_overrides or {}

    def _run_all(preview_root: Path | None) -> list[dict[str, Any]]:
        tasks = [
            (eng, fam)
            for eng in registry
            for fam in fams
        ]

        def _worker(pair: tuple[dict[str, Any], str]) -> tuple[str, str, dict[str, Any]]:
            eng, fam = pair
            res = _probe_engine_family(
                design, eng, profiles, clean_target, fam, xc_status,
                consumer_overrides=cons_map,
                pw_bin=pw_bin,
                profile_preference=profile_preference,
                dry_run_checks=dry_run_checks,
                preview_root=preview_root,
                fixed_options=fixed_map.get(eng["id"], {}).get("options"),
                check_stop=check_stop,
            )
            return eng["id"], fam, res

        # Parallelize cheap subprocess dry-runs safely across distinct subdirectories.
        out_map: dict[tuple[str, str], dict[str, Any]] = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, max(1, len(tasks)))) as ex:
            for eid, fam, res in ex.map(_worker, tasks):
                out_map[(eid, fam)] = res

        engine_rows: list[dict[str, Any]] = []
        for eng in registry:
            eid = eng["id"]
            fam_results = [out_map[(eid, fam)] for fam in fams]
            elig_rows = [r for r in fam_results if r["eligible"]]
            first_elig = elig_rows[0] if elig_rows else None
            first_bad = fam_results[0] if fam_results else None
            row_reason = None if first_elig else "; ".join(
                f"{r['family']}: {r['reason']}" if len(fams) > 1 else str(r["reason"])
                for r in fam_results
            )
            engine_rows.append({
                "engine": eid,
                "label": eng.get("label", eid),
                "available": bool(eng.get("available")),
                "supported_families": (eng.get("families") or "").split(),
                "formats": eng.get("formats", []),
                "default_profile": eng.get("default_profile"),
                "eligible": bool(first_elig),
                "status": "compatible" if first_elig else (first_bad["status"] if first_bad else "unsupported"),
                "recommended_family": first_elig["family"] if first_elig else None,
                "recommended_profile": first_elig["recommended_profile"] if first_elig else None,
                "profile_kind": first_elig["profile_kind"] if first_elig else None,
                "published_profiles": sorted({p for r in elig_rows for p in r["published_profiles"]}),
                "recommended_format": first_elig["format"] if first_elig else FORMATS.get(eid, "upf"),
                "recommended_consumer": first_elig["consumer"] if first_elig else DEFAULT_CONSUMER_FOR_FMT.get(FORMATS.get(eid, "upf"), "qe"),
                "consumer_available": first_elig["consumer_available"] if first_elig else False,
                "reason": row_reason,
                "notes": first_elig["notes"] if first_elig else (first_bad["notes"] if first_bad else []),
                "family_results": fam_results,
            })
        return engine_rows

    if dry_run_checks:
        with TemporaryDirectory(prefix="pf-discover-") as td:
            engine_rows = _run_all(Path(td))
    else:
        engine_rows = _run_all(None)

    compatible = [r["engine"] for r in engine_rows if r["eligible"]]
    incompatible = [r["engine"] for r in engine_rows if not r["eligible"]]
    by_id = {r["engine"]: r for r in engine_rows}

    requested_refusals: list[dict[str, Any]] = []
    if req_clean is not None:
        selected = [e for e in req_clean if e in compatible]
        for e in req_clean:
            if e not in compatible:
                requested_refusals.append({
                    "engine": e,
                    "reason": by_id[e]["reason"],
                    "suggested_alternatives": compatible,
                })
        selection_reason = (
            f"User requested {', '.join(req_clean)}; {len(selected)} compatible"
            + (f", {len(requested_refusals)} incompatible." if requested_refusals else ".")
        )
    else:
        selected = list(compatible)
        selection_reason = (
            f"Auto-selected all {len(selected)} compatible engine(s) supporting "
            f"{el}, {xc}, {rel}, {'/'.join(fams)}."
            if selected
            else f"No compatible engines found for {el}, {xc}, {rel}, {'/'.join(fams)}."
        )

    mat_ref = material_reference_status(clean_target, reference_cache=reference_cache)
    return {
        "schema_version": 1,
        "target": clean_target,
        "families": fams,
        "profile_preference": profile_preference,
        "xc_status": xc_status,
        "dry_run_checks": dry_run_checks,
        "material_reference_status": mat_ref,
        "engines": engine_rows,
        "compatible_engines": compatible,
        "incompatible_engines": incompatible,
        "selected_engines": selected,
        "selection_reason": selection_reason,
        "requested_refusals": requested_refusals,
        "suggested_alternatives": compatible if requested_refusals else [],
    }


def format_discovery_table(discovery: dict[str, Any]) -> str:
    """Render a concise human-readable compatibility table for all 9 engines."""
    t = discovery["target"]
    fams = ",".join(discovery["families"])
    lines = [
        f"Engine compatibility for {t['element']} (xc={t['xc']} [{discovery['xc_status']}], rel={t['relativity']}, families={fams}"
        + (f", Z_val={t['valence_electrons']:g}" if t.get("valence_electrons") is not None else "")
        + "):",
        "",
        f"{'ENGINE':9s} {'STATUS':12s} {'FAM':5s} {'PROFILE':17s} {'FORMAT/CONS':15s} DETAIL",
        "-" * 96,
    ]
    for row in discovery["engines"]:
        status = "compatible" if row["eligible"] else row["status"]
        fam = row["recommended_family"] or "-"
        prof = row["recommended_profile"] or "-"
        if row["eligible"] and row["profile_kind"] == "library":
            prof_lbl = f"{prof} (lib)"
        elif row["eligible"]:
            prof_lbl = prof
        else:
            prof_lbl = "-"
        fmt_cons = f"{row['recommended_format']}/{row['recommended_consumer']}" if row["eligible"] else "-"
        if row["eligible"]:
            note_bits = []
            if not row["consumer_available"]:
                note_bits.append(f"consumer '{row['recommended_consumer']}' missing")
            if row["notes"]:
                note_bits.append(row["notes"][0])
            detail = "; ".join(note_bits) if note_bits else "ready"
        else:
            detail = row["reason"] or "unsupported"
        lines.append(f"{row['engine']:9s} {status:12s} {fam:5s} {prof_lbl:17s} {fmt_cons:15s} {detail}")

    lines.append("")
    lines.append(f"Selected: {', '.join(discovery['selected_engines']) or '(none)'}")
    lines.append(f"Reason:   {discovery['selection_reason']}")
    if discovery.get("requested_refusals"):
        alts = ", ".join(discovery["suggested_alternatives"]) or "(none)"
        for ref in discovery["requested_refusals"]:
            lines.append(f"Refused:  {ref['engine']} -- {ref['reason']}")
        lines.append(f"Alternatives: {alts}")
    mr = discovery.get("material_reference_status") or {}
    if mr:
        lines.append(f"Reference: {mr.get('reason')}")
        lines.append(f"Next step: {mr.get('recommended_action')}")
        if mr.get("valence_advisory"):
            lines.append(f"Advisory:  {mr['valence_advisory']}")
    return "\n".join(lines)


def format_selection_summary(
    target: dict[str, Any],
    families: list[str],
    arms: list[dict[str, Any]],
    refused: list[dict[str, Any]],
    *,
    requested_engines: list[str] | None = None,
    libraries_only: bool = False,
) -> str:
    """Format a concise explanation of selected and excluded engines for a design run."""
    header = (
        f"Engine discovery for {target['element']} "
        f"(xc={target['xc']}, rel={target['relativity']}, families={','.join(families)}"
        + (", libraries-only" if libraries_only else "")
        + "):"
    )
    selected = [f"{a['engine']}/{a['family']} ({a['profile']})" for a in arms]
    lines = [header]
    if requested_engines:
        lines.append(f"  Requested: {', '.join(requested_engines)}")
    lines.append(f"  Selected ({len(arms)}): " + (", ".join(selected) if selected else "(none)"))
    if refused:
        seen_excl: list[str] = []
        for row in refused:
            lbl = f"{row['engine']}/{row.get('family', '-')}: {row.get('reason', 'incompatible')}"
            if lbl not in seen_excl:
                seen_excl.append(lbl)
        lines.append(f"  Excluded ({len(seen_excl)}): " + "; ".join(seen_excl))
    return "\n".join(lines)


def safe_controls_for_engines(design: Any, engine_ids: list[str] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Return ONLY safe searchable/lockable controls per engine (never invariant/unsupported/hardcoded)."""
    registry = design.local_catalog("/api/engines")
    matrix = _parameter_matrix_index(design.ROOT)
    selected = set(engine_ids) if engine_ids else None
    out: dict[str, list[dict[str, Any]]] = {}

    for eng in registry:
        eid = eng["id"]
        if selected is not None and eid not in selected:
            continue
        rows: list[dict[str, Any]] = []
        seen: set[str] = set()
        # Shared/mapped controls exposed by the engine registry
        for ctrl in eng.get("controls", []):
            key = ctrl["key"]
            mode = ctrl.get("mode", "unsupported")
            if mode == "unsupported":
                continue
            mrow = matrix.get((eid, key))
            if mrow and mrow.get("status") not in SAFE_MATRIX_STATUSES:
                continue
            seen.add(key)
            rows.append({
                "engine": eid,
                "key": key,
                "spec_key": f"{eid}:{key}",
                "kind": "shared",
                "mode": mode,
                "status": mrow["status"] if mrow else "searchable",
                "type": mrow.get("unit", "") if mrow else "",
                "min": mrow.get("safe_bounds", "").split("..")[0].strip() if mrow and ".." in mrow.get("safe_bounds", "") else "",
                "max": mrow.get("safe_bounds", "").split("..")[-1].strip() if mrow and ".." in mrow.get("safe_bounds", "") else "",
                "description": (mrow.get("meaning") if mrow else f"Shared {key} control ({mode})"),
            })
        # Typed native expert controls from data/physics-controls.tsv
        for nopt in eng.get("native_options", []):
            key = nopt["key"]
            if key in seen:
                continue
            mrow = matrix.get((eid, key))
            if mrow and mrow.get("status") not in SAFE_MATRIX_STATUSES:
                continue
            seen.add(key)
            rows.append({
                "engine": eid,
                "key": key,
                "spec_key": f"{eid}:{key}",
                "kind": "native",
                "mode": "native",
                "status": mrow["status"] if mrow else "searchable",
                "type": nopt.get("type", ""),
                "min": nopt.get("minimum", ""),
                "max": nopt.get("maximum", ""),
                "unit": nopt.get("unit", ""),
                "default": mrow.get("default", "") if mrow else "",
                "description": nopt.get("description", ""),
            })
        out[eid] = rows
    return out


def generate_guided_protocol(
    discovery: dict[str, Any],
    *,
    mode: str,
    run_id: str | None = None,
    selected_engines: list[str] | None = None,
    budget_core_hours: float | None = None,
    max_trials: int | None = None,
    search_strategy: str | None = None,
    selection: str = "accuracy",
    reference_source: str | None = None,
    transfer_native: bool | None = None,
    ecutwfc: float | None = None,
    ecutrho: float | None = None,
    phases: list[str] | None = None,
    radius_scales: list[float] | None = None,
    fixed_native: list[str] | None = None,
    vary_native: list[str] | None = None,
    libraries_only: bool = False,
    no_time_limit: bool = False,
    stop_on_pass: bool = False,
    budget_mode: str = "time",
    pw_timeout: int | None = None,
    output_dir: str | None = None,
) -> dict[str, Any]:
    """Build a transparent, self-contained guided protocol JSON record."""
    target = dict(discovery["target"])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    rid = run_id or f"{target['element'].lower()}-{'-'.join(discovery['families'])}-{target['xc']}-{target['relativity']}-{stamp}"
    engines = list(selected_engines) if selected_engines is not None else list(discovery["selected_engines"])
    by_id = {r["engine"]: r for r in discovery["engines"]}
    recs = {
        e: {
            "family": by_id[e]["recommended_family"],
            "profile": by_id[e]["recommended_profile"],
            "profile_kind": by_id[e]["profile_kind"],
            "format": by_id[e]["recommended_format"],
            "consumer": by_id[e]["recommended_consumer"],
        }
        for e in engines
        if e in by_id and by_id[e]["eligible"]
    }
    cli = [
        "pseudoforge", "design",
        "--target", target["element"],
        "--xc", target["xc"],
        "--rel", target["relativity"],
        "--families", ",".join(discovery["families"]),
    ]
    if engines:
        cli += ["--engines", ",".join(engines)]
    if target.get("valence_electrons") is not None:
        cli += ["--valence", f"{target['valence_electrons']:g}"]
    if mode in ("native-run", "native-screen"):
        cli.append("--native-screen")
    else:
        cli.append("--optimize")
    if mode == "stock":
        cli.append("--stocks-only")
    if libraries_only or mode == "library":
        cli.append("--libraries-only")
    if mode in ("auto-plan", "expert-plan", "plan"):
        cli.append("--plan")
    if reference_source and reference_source != "available":
        cli += ["--reference-source", reference_source]
    if phases:
        cli += ["--phases", ",".join(phases)]
    if ecutwfc is not None:
        cli += ["--ecutwfc", f"{ecutwfc:g}"]
    if ecutrho is not None:
        cli += ["--ecutrho", f"{ecutrho:g}"]
    if budget_core_hours is not None and not no_time_limit:
        cli += ["--budget-core-hours", f"{budget_core_hours:g}"]
    if no_time_limit:
        cli.append("--no-time-limit")
    if stop_on_pass:
        cli.append("--stop-on-pass")
    if max_trials is not None:
        cli += ["--max-trials", str(int(max_trials))]
    if pw_timeout is not None:
        cli += ["--pw-timeout", str(int(pw_timeout))]
    # --native-screen/--optimize does not accept --search-strategy; keep strategy in metadata.
    if search_strategy and mode not in ("native-run", "native-screen", "stock", "library") and target["xc"] == "pbe" and target["relativity"] == "scalar":
        if reference_source == "acwf":
            pass  # --reference-source acwf runs via joint-search (--optimize)
    if selection:
        cli += ["--selection", selection]
    if transfer_native is False:
        cli.append("--no-native-transfer")
    for fx in (fixed_native or ()):
        cli += ["--fixed-native", fx]
    for vr in (vary_native or ()):
        cli += ["--vary-native", vr]
    if output_dir:
        cli += ["-o", output_dir]

    return {
        "schema_version": 1,
        "kind": "pseudoforge-guided-protocol",
        "run_id": rid,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "mode": mode,
        "target": target,
        "families": list(discovery["families"]),
        "engines": engines,
        "libraries_only": bool(libraries_only or mode == "library"),
        "engine_recommendations": recs,
        "search": {
            "strategy": search_strategy or "adaptive",
            "selection": selection,
            "budget_mode": budget_mode,
            "training_core_hours": None if no_time_limit else budget_core_hours,
            "no_time_limit": bool(no_time_limit),
            "stop_on_pass": bool(stop_on_pass),
            "pw_timeout": int(pw_timeout) if pw_timeout is not None else None,
            "max_trials": max_trials,
            "transfer_native": True if transfer_native is None else bool(transfer_native),
            "radius_scales": radius_scales,
            "fixed_native": list(fixed_native or ()),
            "vary_native": list(vary_native or ()),
        },
        "reference": {
            "source": reference_source,
            "phases": phases,
            "ecutwfc": ecutwfc,
            "ecutrho": ecutrho,
            "status": discovery["material_reference_status"],
        },
        "discovery": {
            "compatible_engines": discovery["compatible_engines"],
            "incompatible_engines": discovery["incompatible_engines"],
            "selection_reason": discovery["selection_reason"],
        },
        "cli_command": cli,
        "cli_command_shell": " ".join(shlex.quote(x) for x in cli),
    }


def save_guided_protocol(protocol: dict[str, Any], path: Path) -> Path:
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(protocol, indent=2) + "\n", encoding="utf-8")
    return path


def default_tui_protocol_path(run_id: str) -> Path:
    cache_home = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return cache_home / "pseudoforge" / "tui-protocols" / run_id / "protocol.json"


def default_design_output_dir(target: dict[str, Any], families: list[str]) -> Path:
    cache_home = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    el = target["element"].lower()
    fam = "-".join(families)
    return cache_home / "pseudoforge" / "design-runs" / f"{el}-{fam}-{target['xc']}-{target['relativity']}-{stamp}"
