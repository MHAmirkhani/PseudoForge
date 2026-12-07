# Phase 0 Baseline Report — Commit `60d0dfe` (`gemini/work`)

**Generated**: 2026-12-08 (UTC baseline snapshot at `2026-12-07`)  
**Repository**: `/home/mammadzi/Pseudo Maker/pseudoforge`  
**Git HEAD**: `60d0dfeedb049860aaf4386bf303d284066253d0` (`gemini/work`, `v1.4.1-43-g60d0dfe`; `main` at `4588270`, `v1.4.1` at `f110996`, `v1.4.0` / `origin/main` at `a48d905`)  
**Reported CLI version**: `PseudoForge 1.4.1 -- multi-engine pseudopotential generator and validator | by Mohammad H. Amirkhani <https://amirkhani.me>`

---

## 1. Host Environment, Compilers, and Consumer Runtimes

- **Host OS / CPU / RAM**: Linux WSL2 (`6.18.33.2-microsoft-standard-WSL2`), 12 logical CPUs (`AMD Ryzen 5 4600H`), 7.5 GiB RAM (6.2 GiB available).
- **Toolchain**: GCC/GFortran `15.2.0`, Open MPI `5.0.10`, `Python 3.14.4`, `ShellCheck 0.11.0`, `mkdocs 1.6.1`, `Node v22.12.0`, `server/.venv/bin/{uvicorn,mkdocs}`.
- **Native Generators (all 9 available locally)**:
  - `ld1.x` (`/opt/espresso/7.6/ld1.x`, SHA-256 `7de3694e...`)
  - `oncvpsp.x` (`~/.pseudoforge/engines/bin/oncvpsp.x`, SHA-256 `9c008074...`, plus `oncvpspnr.x`, `oncvpspr.x`)
  - `runatom.x` (`~/.pseudoforge/engines/bin/runatom.x`, SHA-256 `1325c2d4...`, plus `reform.x`)
  - `fhipp.x` (`~/.pseudoforge/engines/bin/fhipp.x`, SHA-256 `06190087...`, plus `pslp.x`, `6fd4ff76...`)
  - `opium` (`~/.pseudoforge/engines/bin/opium`, SHA-256 `de0cabba...`)
  - `pseudo.x` (`~/.pseudoforge/engines/bin/pseudo.x`, SHA-256 `c19b74fc...`, plus `atom.x`)
  - `atompaw` (`~/.pseudoforge/engines/bin/atompaw`, SHA-256 `abe832a1...`)
  - `ape` (`~/.pseudoforge/engines/bin/ape`, SHA-256 `ec07ebb4...`)
  - `adpack` (`~/.pseudoforge/engines/bin/adpack`, SHA-256 `23b81ecd...`)
- **DFT & All-Electron Consumers**:
  - Quantum ESPRESSO `pw.x` (`/opt/espresso/7.6/pw.x`, `483eb204...`; 1-rank wrapper `~/.pseudoforge/bin/pw.x`), `upfconv.x` (`/opt/espresso/7.6/upfconv.x`, `fd0ce7e8...`).
  - ABINIT (`~/.cache/pseudoforge/panel-runtime/mamba/envs/abinit/bin/abinit`, `a90424a9...`, shared libs clean).
  - OpenMX (`~/.cache/pseudoforge/cpc-qualification.zTdZrw/runtime/openmx/pkg/opt/openmx4.0/source/openmx`, `1d8c9500...`; requires runtime env like `final-nine.aP9HDs/openmx-launch`).
  - Elk (`~/.cache/pseudoforge/elk-test/root/usr/bin/elk-lapw`, `af23ea23...`; requires `LD_LIBRARY_PATH="$HOME/.cache/pseudoforge/elk-test/root/usr/lib/x86_64-linux-gnu"` for `libxcf03.so.9`).
  - CP2K: absent on disk (`cp2k` / `cp2k.psmp` / `cp2k.ssmp` not found; prior Nov 24 binary was ephemeral under `/tmp`).
- **Missing / Degraded Host QA Tools**: `unzip` absent (`apt` candidate `6.0-29ubuntu1`), `gnuplot` absent, `nginx` absent, Playwright browser cached at `~/.cache/ms-playwright/chromium-1254` without workspace `node_modules`.

---

## 2. Archived Dec 4 Si Evidence & Verified Prior Replays

All six Dec 4 Si experiment directories under `~/.cache/pseudoforge/` were archived deterministically into `experiments/baseline-60d0dfe/archives/` (`*.tar.gz`, gitignored), checksummed in [`DEC4_ARCHIVE_SHA256SUMS`](DEC4_ARCHIVE_SHA256SUMS), and verified across all `1,519` extracted inner files via [`DEC4_INNER_SHA256SUMS`](DEC4_INNER_SHA256SUMS) (`DEC4_EXTRACT_SHA256_OK: 1519 files`):

| Archive | SHA-256 |
| --- | --- |
| `si-ape-locked-audit.K9Dttp.tar.gz` | `2258d1743ac6fb506096de8e582c4ef79fec7433dde03bac84366f9dc4712c2e` |
| `si-four-engine-portfolio.lCwUre.tar.gz` | `5afd84a7525ca474441a0b716e2c0c005e3df5fc13f690bb5d1abd47426e6525` |
| `si-multi-structure-phase2.1nvWbp.tar.gz` | `f22b5c1820d7288c0c827aa10846bb640830bc185d53efe6d8fa6be97fd45e54` |
| `si-oncv-continue.ftF7SP.tar.gz` | `c55107d51567a837fa33e71b757c3987c21a757ed936b25032e0cabb7c404119` |
| `si-soc-elk-bcc.edZfD6.tar.gz` | `fb2de1d24b31528b3a78b764ce05866a2aae6a082de36ce2fbed34f1080f1322` |
| `si-soc-elk.H373q2.tar.gz` | `7a7815e420662de7a6effcc5812937728b3e13a8773d278e1539db9665ca2894` |

Prior evidence verification logs & checksums (`33` verified entries in [`PRIOR_EVIDENCE_SHA256SUMS`](PRIOR_EVIDENCE_SHA256SUMS)):
- `Phase R5` (`verify_phase_r5.py --all-complete`): verified `28` completed runs, `0` skipped.
- `Phase BCD` (`verify_evidence.py`): verified `41` completed runs, `0` skipped.
- `high-signal` (`PseudoForge-CPC-molecular-evidence.tar.gz`): `HIGH_SIGNAL_REPLAY_OK` (`cmp` byte-identical).
- `recommendation.qzp9JV` (`verify.py`): verified `8` QE (Si), `42` QE (oxides), `54` QE (transfer-replay).
- `final-campaign` (`PseudoForge-final-campaign-evidence.tar.gz`): `FINAL_CAMPAIGN_REPLAY_OK` (`cmp` byte-identical).

---

## 3. Baseline Test & Audit Results (`60d0dfe`)

All logs stored under [`qa/`](qa/):

| Check | Result | Pass / Fail / Skip | Log |
| --- | --- | --- | --- |
| `shellcheck -S warning ...` | PASS | 0 warnings | [`qa/fast-gates-and-audits.log`](qa/fast-gates-and-audits.log) |
| `tools/check-anchors.py` | PASS | OK | [`qa/fast-gates-and-audits.log`](qa/fast-gates-and-audits.log) |
| `tools/gen_reference.sh --check` | PASS | OK | [`qa/fast-gates-and-audits.log`](qa/fast-gates-and-audits.log) |
| `tools/audit-interfaces.sh` | PASS | 319 / 0 / 0 | [`qa/fast-gates-and-audits.log`](qa/fast-gates-and-audits.log) |
| `tools/audit.sh` | PASS | 70 / 0 / 0 warns | [`qa/AUDIT.md`](qa/AUDIT.md) |
| `mkdocs build --strict` | PASS | 0 warnings (`2.91s`) | Phase 0 baseline run |
| `serve-local.sh --check` + `node --check frontend/js/*.js` | PASS | 20 JS files OK | Phase 0 baseline run |
| `tests/test_engine_matrix.sh` | PASS | 36 / 0 / 0 | [`qa/test_engine_matrix.log`](qa/test_engine_matrix.log) |
| `tests/test_engines.sh` | PASS | 20 / 0 / 0 | [`qa/test_engines.log`](qa/test_engines.log) |
| `tests/run_tests.sh --all` | **FAIL (exit 1)** | **918 / 2 / 12** | [`qa/run_tests_all.log`](qa/run_tests_all.log) |
| Standalone Python suites | 8 PASS, 1 FAIL | Only `test_search_policy.py` failed (`7 / 1 / 0`) | [`qa/test_python_suites.log`](qa/test_python_suites.log) |

The two failing checks in `./tests/run_tests.sh --all` are logged as `DEF-001` (`test_search_policy.py`: `test_overall_material_recommendation_respects_selection_and_audit_lock`) and `DEF-002` (`test_install_smoke.sh`: `doctor --check` exited 0 despite missing `unzip`).

---

## 4. Machine-Readable Compatibility, Capability & Evidence Matrix

Built by [`build_matrix.py`](build_matrix.py) into [`compatibility_evidence_matrix.json`](compatibility_evidence_matrix.json):
- **Elements**: `118` total (`103` declared in `data/elements/table.tsv`, `15` superheavy `Rf..Og` marked `declared_in_table: false`).
- **Engines / XCs / Store**: `9` engines, `33` XC rows, `28,527` indexed native store files (`~/pf-native/index.tsv` verified intact in `run_tests_all.log`).
- **Bundled Recipes & Vendor Sources**:
  - PSlibrary sets: `nc` (`92`), `paw-031` (`45`), `paw-alt` (`15`), `paw-high` (`95`), `paw-low` (`52`), `paw-tot` (`22`), `us-031` (`45`), `us-alt` (`14`), `us-high` (`95`), `us-low` (`52`), `us-tot` (`22`).
  - `data/params/`: `sg15` (`69`), `pseudodojo` (`ONCVPSP-PBE-FR-PDv0.4` `18`, `PBE` `63`, `PBEsol` `63`, `PW` `62`), `gbrv` (`64`), `adpack` (`29`), `cp2k-gth/generate` (`8` XCs up to `101` elements), `marburg` (`14` scalar / `14` full), `gipaw` (`17`), `sssp` (`4` JSONs).
  - `/home/mammadzi/Pseudo Maker/.src/`: `fhi98PP` (`Ham` `65`, `TM` `70` files / `69` unique symbols), `uspp-734/Work` (`45` elements), `oncvpsp-master/tests/data` (`26`), `adpack2.2/work` (`29` VPS, `29` PAO), `atompaw/example` (`4`), `opium-4.1.0/tests` (`6`), `ape/testsuite/pseudopotentials` (`19`), `gthsrc/potentials/Goedecker/cp2k_soc/pbe` (`139`).
  - `lib/patches/`: `8` tracked patch/helper files across `adpack`, `gth`, and `opium`.

---

## 5. Defect Ledger

Tracked in [`defect_tracker.json`](defect_tracker.json) (`DEF-001` through `DEF-010`).
