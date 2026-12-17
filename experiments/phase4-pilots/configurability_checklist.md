# Nine-Engine Configurability Checklist (Step 2e)

Overall verified across all 9 engines: **`True`**

| Engine | Parameter coverage (2c) | Safe bounds enforced | Lock semantics | Identity preserved | Exact locked replay | Status |
| --- | :---: | :---: | :---: | :---: | :---: | :---: |
| `ld1` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `oncvpsp` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `uspp` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `fhi98pp` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `opium` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `gth` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `atompaw` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `ape` | PASS | PASS | PASS | PASS | PASS | **PASS** |
| `adpack` | PASS | PASS | PASS | PASS | PASS | **PASS** |

## Per-Engine Verification Receipts

- **`ld1`**: counts=`{'searchable': 22, 'lockable': 5, 'invariant': 5, 'unsupported': 0, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`nlcc` (held=True), parsed_valence=`4.0`, replay_files=`['Si.pbe-nc_psl-high.in']`
- **`oncvpsp`**: counts=`{'searchable': 32, 'lockable': 4, 'invariant': 1, 'unsupported': 17, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`native:qcut.s` (held=True), parsed_valence=`4.0`, replay_files=`['Si.dat']`
- **`uspp`**: counts=`{'searchable': 10, 'lockable': 2, 'invariant': 1, 'unsupported': 18, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`native:maxit` (held=True), parsed_valence=`4.0`, replay_files=`['Si.ae.adat', 'Si.ps.adat']`
- **`fhi98pp`**: counts=`{'searchable': 9, 'lockable': 2, 'invariant': 1, 'unsupported': 18, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`native:scheme` (held=True), parsed_valence=`4.0`, replay_files=`['Si.fort20', 'Si.ini']`
- **`opium`**: counts=`{'searchable': 14, 'lockable': 3, 'invariant': 1, 'unsupported': 19, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`native:method` (held=True), parsed_valence=`4.0`, replay_files=`['si.param']`
- **`gth`**: counts=`{'searchable': 13, 'lockable': 3, 'invariant': 1, 'unsupported': 19, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`native:fit.radius_free` (held=True), parsed_valence=`4`, replay_files=`['Si.gth-inputs/atom/atom.dat', 'Si.gth-inputs/psp_pbe/FITPAR', 'Si.gth-inputs/psp_pbe/psp.par', 'Si.gth-inputs/psp_pbe/weights.par']`
- **`atompaw`**: counts=`{'searchable': 10, 'lockable': 5, 'invariant': 1, 'unsupported': 20, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`native:paw.shape` (held=True), parsed_valence=`4.0`, replay_files=`['Si.atompaw.input']`
- **`ape`**: counts=`{'searchable': 15, 'lockable': 3, 'invariant': 1, 'unsupported': 17, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`lloc` (held=True), parsed_valence=`4.0`, replay_files=`['Si.inp.ape']`
- **`adpack`**: counts=`{'searchable': 21, 'lockable': 3, 'invariant': 1, 'unsupported': 17, 'hardcoded': 1}`, bad_opt_rc=`1`, locked_key=`native:Blochl.projector.num` (held=True), parsed_valence=`2.0`, replay_files=`['Be.adpack.inp']`
