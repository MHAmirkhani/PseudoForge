#!/usr/bin/env python3
"""Build isolated stock, patched, and compiler/tuning engine variants for Phase 3."""
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import time

ROOT = pathlib.Path("/home/mammadzi/Pseudo Maker/pseudoforge")
CACHE = pathlib.Path("/home/mammadzi/.cache/pseudoforge/phase3-source-audit/builds")
OUT = ROOT / "experiments" / "phase3-source-audit"
HOST_ENGINES = pathlib.Path.home() / ".pseudoforge" / "engines"


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def make_isolated_prefix(name: str) -> pathlib.Path:
    prefix = CACHE / name
    if prefix.exists():
        shutil.rmtree(prefix)
    (prefix / "bin").mkdir(parents=True, exist_ok=True)
    (prefix / "build").mkdir(parents=True, exist_ok=True)
    # Symlink shared libxc/gsl/cmake/ninja from host engines prefix if present (read-only reuse)
    for sub in ("lib", "include", "share", "lib64"):
        src = HOST_ENGINES / sub
        if src.exists() and not (prefix / sub).exists():
            os.symlink(src, prefix / sub)
    for tool in ("ninja",):
        src_t = HOST_ENGINES / "build" / tool
        if src_t.exists():
            os.symlink(src_t, prefix / "build" / tool)
    for cm in sorted((HOST_ENGINES / "build").glob("cmake-*")):
        os.symlink(cm, prefix / "build" / cm.name)
    return prefix


def run_build(eng: str, variant: str, env_extra: dict[str, str], binaries: list[str]) -> dict:
    prefix = make_isolated_prefix(f"{eng}-{variant}")
    rc_file = prefix / "pseudoforgerc"
    rc_file.write_text("# isolated phase3 rc\n")
    env = os.environ.copy()
    env.update({
        "PF_ROOT": str(ROOT),
        "PF_LIB": str(ROOT / "lib"),
        "PF_DATA": str(ROOT / "data"),
        "PF_RC": str(rc_file),
        "ENGINE_DIR": str(prefix),
        "PF_BUILD_ISOLATED": "1",
        "PF_BUILD_PREFER_ARCHIVE": "1",
        "HOME": str(prefix / "home"),
    })
    (prefix / "home").mkdir(exist_ok=True)
    # Symlink cmake in PATH if not globally installed
    for cm in sorted((HOST_ENGINES / "build").glob("cmake-*/bin")):
        env["PATH"] = f"{cm}:{env.get('PATH', '')}"
    env.update(env_extra)

    cmd = f'. "$PF_LIB/core.sh"; . "$PF_LIB/config.sh"; . "$PF_LIB/engines.sh"; . "$PF_LIB/deps.sh"; . "$PF_LIB/build.sh"; pf_config_defaults; build_engine "{eng}" --yes'
    t0 = time.monotonic()
    r = subprocess.run(["bash", "-c", cmd], env=env, capture_output=True, text=True, timeout=600)
    dt = time.monotonic() - t0
    log_path = prefix / "build" / f"{eng}-build.log"
    log_txt = log_path.read_text(errors="replace") if log_path.exists() else ""
    warnings = [ln for ln in log_txt.splitlines() if "warning:" in ln.lower() or "illegal preprocessor" in ln.lower()]
    bins = {}
    for b in binaries:
        bp = prefix / "bin" / b
        if bp.exists():
            bins[b] = {"path": str(bp), "sha256": sha256(bp), "size": bp.stat().st_size}
    return {
        "engine": eng,
        "variant": variant,
        "env": env_extra,
        "returncode": r.returncode,
        "elapsed_s": round(dt, 3),
        "log_path": str(log_path),
        "warning_count": len(warnings),
        "sample_warnings": warnings[:5],
        "binaries": bins,
        "stdout_tail": r.stdout.splitlines()[-8:],
        "stderr_tail": r.stderr.splitlines()[-8:],
    }


SPECS = [
    ("adpack", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["adpack"]),
    ("adpack", "patched", {}, ["adpack"]),
    ("gth", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["atom.x", "pseudo.x"]),
    ("gth", "patched", {}, ["atom.x", "pseudo.x"]),
    ("gth", "patched_o3", {"PF_BUILD_OPT_LEVEL": "3"}, ["atom.x", "pseudo.x"]),
    ("uspp", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["runatom.x", "reform.x"]),
    ("uspp", "patched", {}, ["runatom.x", "reform.x"]),
    ("uspp", "patched_o3", {"PF_BUILD_OPT_LEVEL": "3"}, ["runatom.x", "reform.x"]),
    ("fhi98pp", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["fhipp.x", "pslp.x"]),
    ("fhi98pp", "patched", {}, ["fhipp.x", "pslp.x"]),
    ("fhi98pp", "patched_o3", {"PF_BUILD_OPT_LEVEL": "3"}, ["fhipp.x", "pslp.x"]),
    ("oncvpsp", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["oncvpsp.x", "oncvpspnr.x", "oncvpspr.x"]),
    ("oncvpsp", "patched", {}, ["oncvpsp.x", "oncvpspnr.x", "oncvpspr.x"]),
    ("oncvpsp", "patched_o2_ieee", {"PF_BUILD_OPT_LEVEL": "2"}, ["oncvpsp.x", "oncvpspnr.x", "oncvpspr.x"]),
    ("oncvpsp", "patched_o3_ieee", {"PF_BUILD_OPT_LEVEL": "3"}, ["oncvpsp.x", "oncvpspnr.x", "oncvpspr.x"]),
    ("opium", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["opium"]),
    ("opium", "patched", {}, ["opium"]),
    ("opium", "patched_o3_mix", {"PF_BUILD_OPT_LEVEL": "3", "PF_OPIUM_MAXIT": "15000", "PF_OPIUM_PSEUDO_MIXING": "0.3"}, ["opium"]),
    ("atompaw", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["atompaw", "atompaw_aeonly"]),
    ("atompaw", "patched", {}, ["atompaw", "atompaw_aeonly"]),
    ("atompaw", "patched_o2", {"PF_BUILD_OPT_LEVEL": "2"}, ["atompaw", "atompaw_aeonly"]),
    ("ape", "stock", {"PF_BUILD_UNPATCHED": "1"}, ["ape"]),
    ("ape", "patched", {}, ["ape"]),
    ("ape", "patched_o2", {"PF_BUILD_OPT_LEVEL": "2"}, ["ape"]),
]

def run_adpack_compat_variant(variant: str, *, apply_0001_0002: bool) -> dict:
    """Build isolated ADPACK unpatched-compat or pre-0003 baseline for exact apples-to-apples timings."""
    import tarfile
    prefix = make_isolated_prefix(f"adpack-{variant}")
    (prefix / "home").mkdir(exist_ok=True)
    log_path = prefix / "build" / "adpack-build.log"
    bp = prefix / "bin" / "adpack"
    (prefix / "pseudoforgerc").write_text(f"# isolated phase3 rc\nADPACK_BIN={bp}\n")
    src_arc = ROOT / "engines-src" / "adpack2.2.tar.gz"
    ext = prefix / "build" / "src"
    ext.mkdir(parents=True, exist_ok=True)
    with tarfile.open(src_arc) as tf:
        tf.extractall(ext)
    src = ext / "adpack2.2"
    mk = src / "source" / "makefile"
    mk_txt = mk.read_text()
    cflags = "gcc -Dnoomp -std=c99 -O3 -fcommon" + ("" if apply_0001_0002 else " -Wno-implicit-function-declaration")
    mk_txt = mk_txt.replace(
        "CC      = gcc -Dnoomp -O3 -I/usr/local/include -I/home/ozaki/include",
        f"CC      = {cflags}",
    )
    # Match lib/build.sh sed rule dynamically
    lines = []
    for ln in mk_txt.splitlines():
        if ln.startswith("CC") and "gcc" in ln and "ozaki" in ln:
            ln = f"CC      = {cflags}"
        elif ln.startswith("LIB") and "ozaki" in ln:
            ln = "LIB     = -lblas -llapack"
        lines.append(ln)
    mk.write_text("\n".join(lines) + "\n")
    if apply_0001_0002:
        for p in ("0001-check-radial-grid-and-scf-bounds.patch", "0002-validate-radial-interval-and-native-invocation.patch"):
            r = subprocess.run(["patch", "-d", str(src), "-p1", "-F0", "--batch", "--forward"],
                               input=(ROOT / "lib/patches/adpack" / p).read_bytes(), capture_output=True)
            assert r.returncode == 0, r.stderr.decode()
    t0 = time.monotonic()
    r = subprocess.run(["make", "-B", "-j4"], cwd=src / "source", capture_output=True, text=True)
    dt = time.monotonic() - t0
    log_txt = r.stdout + "\n" + r.stderr
    log_path.write_text(log_txt)
    warnings = [ln for ln in log_txt.splitlines() if "warning:" in ln.lower()]
    if r.returncode == 0 and (src / "source/adpack").exists():
        shutil.copy2(src / "source/adpack", bp)
    bins = {"adpack": {"path": str(bp), "sha256": sha256(bp), "size": bp.stat().st_size}} if bp.exists() else {}
    return {
        "engine": "adpack", "variant": variant, "env": {"apply_0001_0002": str(apply_0001_0002)},
        "returncode": r.returncode, "elapsed_s": round(dt, 3), "log_path": str(log_path),
        "warning_count": len(warnings), "sample_warnings": warnings[:5], "binaries": bins,
        "stdout_tail": r.stdout.splitlines()[-5:], "stderr_tail": r.stderr.splitlines()[-5:],
    }


def main():
    CACHE.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    only_engines = set(os.environ.get("ONLY_ENGINES", "").split(",")) - {""}
    existing = {}
    if (OUT / "builds_manifest.json").exists() and only_engines:
        old = json.loads((OUT / "builds_manifest.json").read_text())
        for item in old.get("builds", []):
            existing[(item["engine"], item["variant"])] = item
    results = []
    for eng, variant, env_extra, binaries in SPECS:
        if only_engines and eng not in only_engines and (eng, variant) in existing:
            results.append(existing[(eng, variant)])
            continue
        print(f"Building {eng}/{variant} ...", flush=True)
        res = run_build(eng, variant, env_extra, binaries)
        results.append(res)
        ok = res["returncode"] == 0 and all(b in res["binaries"] for b in binaries)
        print(f"  -> rc={res['returncode']} ok={ok} dt={res['elapsed_s']}s warns={res['warning_count']}", flush=True)
        if not ok:
            print("  STDOUT:", res["stdout_tail"], "STDERR:", res["stderr_tail"])
    for variant, flag in (("stock_compat", False), ("pre0003", True)):
        if only_engines and "adpack" not in only_engines and ("adpack", variant) in existing:
            results.append(existing[("adpack", variant)])
            continue
        print(f"Building adpack/{variant} ...", flush=True)
        res = run_adpack_compat_variant(variant, apply_0001_0002=flag)
        results.append(res)
        print(f"  -> rc={res['returncode']} ok={'adpack' in res['binaries']} dt={res['elapsed_s']}s warns={res['warning_count']}", flush=True)
    ld1_path = pathlib.Path("/opt/espresso/7.6/ld1.x")
    ld1_info = {
        "engine": "ld1",
        "variant": "host_binary_only",
        "path": str(ld1_path),
        "sha256": sha256(ld1_path) if ld1_path.exists() else None,
        "note": "No full compilable QE tarball bundled locally (~200MB asset; cached qe-7.5.tar.gz truncated at 51M); atomic/src inspected from pre-EOF members and host QE 7.6 ld1.x evaluated directly across wrapper/native parameter regimes.",
    }
    manifest = {"builds": results, "ld1": ld1_info}
    (OUT / "builds_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    # Expect adpack/stock strict-c99 upstream build to fail intentionally (-std=c99 missing dstevx_)
    failed = [r for r in results if r["returncode"] != 0 and not (r["engine"] == "adpack" and r["variant"] == "stock")]
    print(f"Done: {len(results)-len(failed)}/{len(results)} expected-buildable succeeded (adpack/stock strict-c99 fail expected and recorded).")
    raise SystemExit(1 if failed else 0)

if __name__ == "__main__":
    main()
