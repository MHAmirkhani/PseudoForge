"""Symmetric atomic signature probe, mechanism-compatibility gate, and donor transfer planner."""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path

from study import CACHE_ROOT, ROOT


def generate_stock_upf(block: dict, out_dir: Path | None = None) -> Path:
    """Generate and cache the stock baseline UPF for one campaign block."""
    target_dir = out_dir or (CACHE_ROOT / "stock_upfs" / block["block_id"])
    existing = sorted(target_dir.rglob("*.UPF")) if target_dir.exists() else []
    if existing:
        return existing[0]
    target_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(ROOT / "pseudoforge"),
        "generate",
        "-e",
        block["element"],
        "--engine",
        block["engine"],
        "-t",
        block["family"],
        "-p",
        block["profile"],
        "-x",
        "pbe",
        "-r",
        "scalar",
        "--no-autofix",
        "-o",
        str(target_dir),
    ]
    subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, text=True)
    upfs = sorted(target_dir.rglob("*.UPF"))
    if len(upfs) != 1:
        raise RuntimeError(f"Expected 1 stock UPF for {block['block_id']}, found {len(upfs)}")
    return upfs[0]


def _extract_tag_block(text: str, tag: str) -> str | None:
    m = re.search(rf"<{tag}\b[^>]*>(.*?)</{tag}>", text, re.S)
    return m.group(1) if m else None


def _floats(block: str) -> list[float]:
    return [float(tok.replace("D", "E").replace("d", "e")) for tok in block.split()]


def _mean_radius_sq(r: list[float], vals: list[float]) -> float | None:
    n = min(len(r), len(vals))
    if n < 3:
        return None
    num = 0.0
    den = 0.0
    for i in range(n - 1):
        dr = r[i + 1] - r[i]
        w = 0.5 * (vals[i] * vals[i] + vals[i + 1] * vals[i + 1])
        rm = 0.5 * (r[i] + r[i + 1])
        num += w * rm * dr
        den += w * dr
    return num / den if den > 1e-12 else None


def _mean_radius_rho(r: list[float], rho: list[float]) -> float | None:
    n = min(len(r), len(rho))
    if n < 3:
        return None
    num = 0.0
    den = 0.0
    for i in range(n - 1):
        dr = r[i + 1] - r[i]
        w = 0.5 * (rho[i] + rho[i + 1])
        rm = 0.5 * (r[i] + r[i + 1])
        num += w * rm * dr
        den += w * dr
    return num / den if den > 1e-12 else None


def atomic_signature(upf_path: Path) -> dict:
    """Extract deterministic symmetric physical descriptors from a UPF v1 or v2 file."""
    text = Path(upf_path).read_text(errors="replace")
    r_block = _extract_tag_block(text, "PP_R")
    rho_block = _extract_tag_block(text, "PP_RHOATOM")
    r_vals = _floats(r_block) if r_block else []
    rho_vals = _floats(rho_block) if rho_block else []
    r_mean_rho = _mean_radius_rho(r_vals, rho_vals)

    channel_radii: dict[str, float] = {}
    z_valence = None
    lmax = None

    if "<UPF" in text[:400]:
        hdr_m = re.search(r"<PP_HEADER\b([^>]*)>", text, re.S)
        hdr = hdr_m.group(1) if hdr_m else ""
        zm = re.search(r'z_valence="([^"]+)"', hdr)
        lm = re.search(r'l_max="([^"]+)"', hdr)
        z_valence = float(zm.group(1)) if zm else None
        lmax = int(float(lm.group(1))) if lm else None
        for chi_m in re.finditer(r"<PP_CHI\.(\d+)\b([^>]*)>(.*?)</PP_CHI\.\1>", text, re.S):
            attrs, body = chi_m.group(2), chi_m.group(3)
            lm_c = re.search(r'\bl="([^"]+)"', attrs)
            if lm_c and r_vals:
                l_val = int(float(lm_c.group(1)))
                mean_r = _mean_radius_sq(r_vals, _floats(body))
                if mean_r is not None:
                    channel_radii.setdefault(str(l_val), mean_r)
    else:
        hdr_block = _extract_tag_block(text, "PP_HEADER") or ""
        zm = re.search(r"^\s*([0-9.eE+-]+)\s+Z valence", hdr_block, re.M)
        lm = re.search(r"^\s*(\d+)\s+Max angular momentum", hdr_block, re.M)
        z_valence = float(zm.group(1)) if zm else None
        lmax = int(lm.group(1)) if lm else None
        pswfc = _extract_tag_block(text, "PP_PSWFC") or ""
        wfc_lines = pswfc.splitlines()
        cur_label = None
        cur_vals: list[float] = []
        parsed_wfc: list[tuple[int, list[float]]] = []
        l_map = {"S": 0, "P": 1, "D": 2, "F": 3}
        for line in wfc_lines:
            if "Wavefunction" in line:
                if cur_label is not None and cur_vals:
                    l_ch = l_map.get(cur_label[0].upper())
                    if l_ch is not None:
                        parsed_wfc.append((l_ch, cur_vals))
                tok = line.strip().split()[0]
                cur_label = tok
                cur_vals = []
            else:
                if cur_label is not None and line.strip():
                    cur_vals.extend(_floats(line))
        if cur_label is not None and cur_vals:
            l_ch = l_map.get(cur_label[0].upper())
            if l_ch is not None:
                parsed_wfc.append((l_ch, cur_vals))
        for l_ch, vals in parsed_wfc:
            mean_r = _mean_radius_sq(r_vals, vals)
            if mean_r is not None:
                channel_radii.setdefault(str(l_ch), mean_r)

    if z_valence is None or r_mean_rho is None:
        raise ValueError(f"Could not parse atomic signature from {upf_path}")
    if lmax is None:
        lmax = max((int(k) for k in channel_radii), default=0)

    return {
        "z_valence": float(z_valence),
        "lmax": int(lmax),
        "r_mean_rho_bohr": float(r_mean_rho),
        "channel_mean_r_bohr": channel_radii,
    }


def atomic_distance(sig_a: dict, sig_b: dict) -> float:
    """Symmetric physical atomic signature distance between two stock UPFs."""
    dz = (sig_a["z_valence"] - sig_b["z_valence"]) / 4.0
    drho = (sig_a["r_mean_rho_bohr"] - sig_b["r_mean_rho_bohr"]) / 0.5
    shared_l = sorted(set(sig_a["channel_mean_r_bohr"]) & set(sig_b["channel_mean_r_bohr"]))
    if shared_l:
        dl2 = sum(
            ((sig_a["channel_mean_r_bohr"][l] - sig_b["channel_mean_r_bohr"][l]) / 0.5) ** 2
            for l in shared_l
        ) / len(shared_l)
    else:
        dl2 = 1.0
    return float(math.sqrt(dz * dz + drho * drho + dl2))


def _tunable_control_keys(block: dict) -> set[str]:
    out = set()
    for cand in block["candidates"]:
        opts = cand.get("options", {})
        for k, v in opts.items():
            if k == "engine_options":
                for entry in v:
                    out.add(f"engine_options.{entry.partition('=')[0]}")
            else:
                out.add(k)
    return out


def check_mechanism_compatibility(
    donor_block: dict,
    target_block: dict,
    donor_sig: dict,
    target_sig: dict,
) -> dict:
    """Enforce explicit engine, formulation, control-space, and angular-shell gate."""
    reasons = []
    if donor_block["engine"] != target_block["engine"]:
        reasons.append(f"engine mismatch ({donor_block['engine']} != {target_block['engine']})")
    if donor_block["family"] != target_block["family"]:
        reasons.append(f"family mismatch ({donor_block['family']} != {target_block['family']})")
    if donor_block["profile"] != target_block["profile"]:
        reasons.append(f"profile mismatch ({donor_block['profile']} != {target_block['profile']})")
    shared = sorted(_tunable_control_keys(donor_block) & _tunable_control_keys(target_block))
    if not shared:
        reasons.append("no shared tunable control coordinates")
    if donor_sig["lmax"] != target_sig["lmax"]:
        reasons.append(f"valence l_max mismatch ({donor_sig['lmax']} != {target_sig['lmax']})")
    dist = atomic_distance(donor_sig, target_sig)
    return {
        "donor_block_id": donor_block["block_id"],
        "donor_element": donor_block["element"],
        "compatible": len(reasons) == 0,
        "reasons": reasons,
        "shared_controls": shared,
        "atomic_distance": dist,
    }


def _cand_coords(block: dict, cand: dict) -> dict[str, object]:
    opts = cand.get("options", {})
    if block["engine"] == "opium":
        rc = float(opts.get("rcut_scale", 1.00))
        method = "opt"
        for eo in opts.get("engine_options", []):
            if eo.startswith("method="):
                method = eo.split("=", 1)[1]
        return {"rcut_scale": rc, "method": method}
    return {"rcut_scale": float(opts.get("rcut_scale", 1.00))}


def build_donor_transfer_plan(
    target_block: dict,
    donor_records: list[dict],
    signatures: dict[str, dict],
) -> dict:
    """Compute leave-one-block-out donor transfer candidates and gate decisions.

    Each entry in donor_records uses strictly observed TRAINING-stage candidate errors
    (never held-out test evaluations): {"block": <dict>, "train_trials": [{"candidate": <dict>, "score": <float>}]}.
    """
    target_id = target_block["block_id"]
    target_sig = signatures[target_id]
    gate_checks = []
    accepted = []

    for rec in donor_records:
        d_block = rec["block"]
        d_id = d_block["block_id"]
        if d_id == target_id:
            continue
        check = check_mechanism_compatibility(d_block, target_block, signatures[d_id], target_sig)
        gate_checks.append(check)
        if check["compatible"] and rec.get("train_trials"):
            accepted.append((check, rec))

    if not accepted:
        return {
            "target_block_id": target_id,
            "gate_status": "ABSTAIN_NO_COMPATIBLE_DONOR",
            "accepted_donors": [],
            "gate_checks": gate_checks,
            "selected_candidate_ids": [c["id"] for c in target_block["candidates"]],
            "candidate_prior_scores": {},
        }

    scored = []
    for cand in target_block["candidates"]:
        tc = _cand_coords(target_block, cand)
        num = 0.0
        den = 0.0
        for check, rec in accepted:
            d_block = rec["block"]
            w_atom = math.exp(-(check["atomic_distance"] ** 2) / 2.0)
            for tr in rec["train_trials"]:
                dc = _cand_coords(d_block, tr["candidate"])
                d_rc = (tc["rcut_scale"] - dc["rcut_scale"]) / 0.08
                d_m = 0.0 if tc.get("method") == dc.get("method") else 1.5
                w_param = math.exp(-0.5 * (d_rc * d_rc + d_m * d_m))
                w = w_atom * w_param
                num += w * float(tr["score"])
                den += w
        prior = num / den if den > 1e-12 else 0.0
        scored.append((prior, cand))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["id"]))
    top_k = max(8, len(target_block["candidates"]) // 3)
    chosen = [c for _, c in scored[:top_k]]
    chosen_ids = {c["id"] for c in chosen}
    for cand in target_block["candidates"]:
        if cand["id"].endswith("stock") and cand["id"] not in chosen_ids:
            chosen.append(cand)
            chosen_ids.add(cand["id"])

    return {
        "target_block_id": target_id,
        "gate_status": "ACCEPT_COMPATIBLE_DONORS",
        "accepted_donors": [
            {"donor_block_id": c["donor_block_id"], "atomic_distance": c["atomic_distance"]}
            for c, _ in accepted
        ],
        "gate_checks": gate_checks,
        "selected_candidate_ids": [c["id"] for c in chosen],
        "candidate_prior_scores": {c["id"]: s for s, c in scored},
    }
