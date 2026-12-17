# Complete Nine-Engine Physical Transfer Mapping & Verification (Step 2d)

- **Versioned registry**: `data/transfer-mappings.json`
- **Directed arm pairs `(engine, family)`**: `96 / 110` physically eligible across 11 arms (all 9 engines).
- **Directed engine pairs `(9 x 8)`**: `64 / 72` eligible; live execution verified **64 / 64** engine pairs (`96 / 96` real arm-pair transfers passed native generation + input mutation + SHA-256 verification).

## Engine-to-Engine Mapping Matrix

| Donor | Recipient | Eligible | Eligible `(eng, fam)` routes | Mapped roles | Constraints / Impossibility reason |
| --- | --- | :---: | --- | --- | --- |
| `adpack` | `ape` | YES | adpack/nc->ape/nc | native:scheme <- native:vps.type, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `adpack` | `atompaw` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `adpack` | `fhi98pp` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `adpack` | `gth` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `adpack` | `ld1` | YES | adpack/nc->ld1/nc, adpack/nc->ld1/paw, adpack/nc->ld1/us | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps, cross_formulation_radius_core_only |
| `adpack` | `oncvpsp` | YES | adpack/nc->oncvpsp/nc | nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `adpack` | `opium` | YES | adpack/nc->opium/nc | native:method <- native:vps.type, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `adpack` | `uspp` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `ape` | `adpack` | YES | ape/nc->adpack/nc | native:vps.type <- native:scheme, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `ape` | `atompaw` | YES | ape/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ape` | `fhi98pp` | YES | ape/nc->fhi98pp/nc | native:scheme <- native:scheme, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `ape` | `gth` | YES | ape/nc->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | requires_gth_refit_with_fit_radius_free_0 |
| `ape` | `ld1` | YES | ape/nc->ld1/nc, ape/nc->ld1/paw, ape/nc->ld1/us | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ape` | `oncvpsp` | YES | ape/nc->oncvpsp/nc | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `ape` | `opium` | YES | ape/nc->opium/nc | lloc <- lloc, native:method <- native:scheme, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `ape` | `uspp` | YES | ape/nc->uspp/us | radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `atompaw` | `adpack` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `atompaw` | `ape` | YES | atompaw/paw->ape/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `atompaw` | `fhi98pp` | YES | atompaw/paw->fhi98pp/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `atompaw` | `gth` | YES | atompaw/paw->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, requires_gth_refit_with_fit_radius_free_0 |
| `atompaw` | `ld1` | YES | atompaw/paw->ld1/nc, atompaw/paw->ld1/paw, atompaw/paw->ld1/us | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `atompaw` | `oncvpsp` | YES | atompaw/paw->oncvpsp/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `atompaw` | `opium` | YES | atompaw/paw->opium/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `atompaw` | `uspp` | YES | atompaw/paw->uspp/us | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `fhi98pp` | `adpack` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `fhi98pp` | `ape` | YES | fhi98pp/nc->ape/nc | native:scheme <- native:scheme, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `atompaw` | YES | fhi98pp/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `gth` | YES | fhi98pp/nc->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | requires_gth_refit_with_fit_radius_free_0, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `ld1` | YES | fhi98pp/nc->ld1/nc, fhi98pp/nc->ld1/paw, fhi98pp/nc->ld1/us | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `oncvpsp` | YES | fhi98pp/nc->oncvpsp/nc | nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `opium` | YES | fhi98pp/nc->opium/nc | native:method <- native:scheme, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `uspp` | YES | fhi98pp/nc->uspp/us | radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `gth` | `adpack` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `gth` | `ape` | YES | gth/nc->ape/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `gth` | `atompaw` | YES | gth/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `gth` | `fhi98pp` | YES | gth/nc->fhi98pp/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `gth` | `ld1` | YES | gth/nc->ld1/nc, gth/nc->ld1/paw, gth/nc->ld1/us | radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `gth` | `oncvpsp` | YES | gth/nc->oncvpsp/nc | radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale |  |
| `gth` | `opium` | YES | gth/nc->opium/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `gth` | `uspp` | YES | gth/nc->uspp/us | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ld1` | `adpack` | YES | ld1/nc->adpack/nc, ld1/paw->adpack/nc, ld1/us->adpack/nc | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps, cross_formulation_radius_core_only |
| `ld1` | `ape` | YES | ld1/nc->ape/nc, ld1/paw->ape/nc, ld1/us->ape/nc | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ld1` | `atompaw` | YES | ld1/nc->atompaw/paw, ld1/paw->atompaw/paw, ld1/us->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ld1` | `fhi98pp` | YES | ld1/nc->fhi98pp/nc, ld1/paw->fhi98pp/nc, ld1/us->fhi98pp/nc | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `ld1` | `gth` | YES | ld1/nc->gth/nc, ld1/paw->gth/nc, ld1/us->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, requires_gth_refit_with_fit_radius_free_0 |
| `ld1` | `oncvpsp` | YES | ld1/nc->oncvpsp/nc, ld1/paw->oncvpsp/nc, ld1/us->oncvpsp/nc | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ld1` | `opium` | YES | ld1/nc->opium/nc, ld1/paw->opium/nc, ld1/us->opium/nc | lloc <- lloc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ld1` | `uspp` | YES | ld1/nc->uspp/us, ld1/paw->uspp/us, ld1/us->uspp/us | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `oncvpsp` | `adpack` | YES | oncvpsp/nc->adpack/nc | nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `oncvpsp` | `ape` | YES | oncvpsp/nc->ape/nc | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `oncvpsp` | `atompaw` | YES | oncvpsp/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `oncvpsp` | `fhi98pp` | YES | oncvpsp/nc->fhi98pp/nc | nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `oncvpsp` | `gth` | YES | oncvpsp/nc->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | requires_gth_refit_with_fit_radius_free_0 |
| `oncvpsp` | `ld1` | YES | oncvpsp/nc->ld1/nc, oncvpsp/nc->ld1/paw, oncvpsp/nc->ld1/us | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `oncvpsp` | `opium` | YES | oncvpsp/nc->opium/nc | lloc <- lloc, native:opt.qcut.p <- native:qcut.p, native:opt.qcut.s <- native:qcut.s, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `oncvpsp` | `uspp` | YES | oncvpsp/nc->uspp/us | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `opium` | `adpack` | YES | opium/nc->adpack/nc | native:vps.type <- native:method, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `opium` | `ape` | YES | opium/nc->ape/nc | lloc <- lloc, native:scheme <- native:method, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `opium` | `atompaw` | YES | opium/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `opium` | `fhi98pp` | YES | opium/nc->fhi98pp/nc | native:scheme <- native:method, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `opium` | `gth` | YES | opium/nc->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | requires_gth_refit_with_fit_radius_free_0 |
| `opium` | `ld1` | YES | opium/nc->ld1/nc, opium/nc->ld1/paw, opium/nc->ld1/us | lloc <- lloc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `opium` | `oncvpsp` | YES | opium/nc->oncvpsp/nc | lloc <- lloc, native:qcut.p <- native:opt.qcut.p, native:qcut.s <- native:opt.qcut.s, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `opium` | `uspp` | YES | opium/nc->uspp/us | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `adpack` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `uspp` | `ape` | YES | uspp/us->ape/nc | radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `atompaw` | YES | uspp/us->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `fhi98pp` | YES | uspp/us->fhi98pp/nc | radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `uspp` | `gth` | YES | uspp/us->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, requires_gth_refit_with_fit_radius_free_0 |
| `uspp` | `ld1` | YES | uspp/us->ld1/nc, uspp/us->ld1/paw, uspp/us->ld1/us | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `oncvpsp` | YES | uspp/us->oncvpsp/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `opium` | YES | uspp/us->opium/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |

## Real Mapped Transfer Receipts (Executed with Native Binaries)

| Pair | Context | Donor ctrl (`stock -> pert`) | Recipient ctrl (`stock -> mapped`) | Recipient SHA256 (stock -> mapped) | Status |
| --- | --- | --- | --- | --- | :---: |
| `adpack/nc -> ape/nc` | `Ne pbe/full` | `radius:p` (`1.3 -> 1.222`) | `radius:p` (`2.64 -> 2.4816`) | `c743ef5ce9 -> 62b076f687` | `executed_verified` |
| `adpack/nc -> ld1/nc` | `Ne pbe/full` | `radius:p` (`1.3 -> 1.222`) | `radius:p` (`1.55 -> 1.457`) | `4abfb5f609 -> 7680344f04` | `executed_verified` |
| `adpack/nc -> ld1/paw` | `Ne pbe/full` | `radius:p` (`1.3 -> 1.222`) | `radius:p` (`1.0 -> 0.94`) | `020cc490e5 -> 5fdfd2f06f` | `executed_verified` |
| `adpack/nc -> ld1/us` | `Ne pbe/full` | `radius:p` (`1.3 -> 1.222`) | `radius:p` (`1.0 -> 0.94`) | `7dacbcf1e8 -> 417ac8e439` | `executed_verified` |
| `adpack/nc -> oncvpsp/nc` | `Ne pbe/full` | `radius:p` (`1.3 -> 1.222`) | `radius:p` (`2.63783 -> 2.4795602`) | `2585a5f371 -> 7ae80757e9` | `executed_verified` |
| `adpack/nc -> opium/nc` | `Ne pbe/full` | `radius:p` (`1.3 -> 1.222`) | `radius:p` (`1.1 -> 1.034`) | `20be1c7b1d -> 4bf9c27318` | `executed_verified` |
| `ape/nc -> adpack/nc` | `Ne pbe/full` | `radius:p` (`2.64 -> 2.4816`) | `radius:p` (`1.3 -> 1.222`) | `2d33ea552c -> 475d2ec710` | `executed_verified` |
| `ape/nc -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`1.78 -> 1.6732`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `ape/nc -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`1.9 -> 1.786`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `ape/nc -> gth/nc` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `ape/nc -> ld1/nc` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`1.6 -> 1.504`) | `16791fbc24 -> 96aa9f70ee` | `executed_verified` |
| `ape/nc -> ld1/paw` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`1.6 -> 1.504`) | `73be6a566c -> 0c37f5aed4` | `executed_verified` |
| `ape/nc -> ld1/us` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`1.6 -> 1.504`) | `16a2e29451 -> a338b8f0ca` | `executed_verified` |
| `ape/nc -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `ape/nc -> opium/nc` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`1.89 -> 1.7766`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `ape/nc -> uspp/us` | `Si pbe/scalar` | `radius:p` (`3.56 -> 3.3464`) | `radius:p` (`1.6 -> 1.504`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `atompaw/paw -> ape/nc` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`3.56 -> 3.3464`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `atompaw/paw -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`1.9 -> 1.786`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `atompaw/paw -> gth/nc` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `atompaw/paw -> ld1/nc` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`1.6 -> 1.504`) | `16791fbc24 -> 96aa9f70ee` | `executed_verified` |
| `atompaw/paw -> ld1/paw` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`1.6 -> 1.504`) | `73be6a566c -> 0c37f5aed4` | `executed_verified` |
| `atompaw/paw -> ld1/us` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`1.6 -> 1.504`) | `16a2e29451 -> a338b8f0ca` | `executed_verified` |
| `atompaw/paw -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `atompaw/paw -> opium/nc` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`1.89 -> 1.7766`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `atompaw/paw -> uspp/us` | `Si pbe/scalar` | `radius:p` (`1.78 -> 1.6732`) | `radius:p` (`1.6 -> 1.504`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `fhi98pp/nc -> ape/nc` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`3.56 -> 3.3464`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `fhi98pp/nc -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`1.78 -> 1.6732`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `fhi98pp/nc -> gth/nc` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `fhi98pp/nc -> ld1/nc` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`1.6 -> 1.504`) | `16791fbc24 -> 96aa9f70ee` | `executed_verified` |
| `fhi98pp/nc -> ld1/paw` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`1.6 -> 1.504`) | `73be6a566c -> 0c37f5aed4` | `executed_verified` |
| `fhi98pp/nc -> ld1/us` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`1.6 -> 1.504`) | `16a2e29451 -> a338b8f0ca` | `executed_verified` |
| `fhi98pp/nc -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `fhi98pp/nc -> opium/nc` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`1.89 -> 1.7766`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `fhi98pp/nc -> uspp/us` | `Si pbe/scalar` | `radius:p` (`1.9 -> 1.786`) | `radius:p` (`1.6 -> 1.504`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `gth/nc -> ape/nc` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`3.56 -> 3.3464025`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `gth/nc -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`1.78 -> 1.6732013`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `gth/nc -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`1.9 -> 1.7860013`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `gth/nc -> ld1/nc` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`1.6 -> 1.5040011`) | `16791fbc24 -> d762d28ff5` | `executed_verified` |
| `gth/nc -> ld1/paw` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`1.6 -> 1.5040011`) | `73be6a566c -> 7e3fa00126` | `executed_verified` |
| `gth/nc -> ld1/us` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`1.6 -> 1.5040011`) | `16a2e29451 -> 3afff5777d` | `executed_verified` |
| `gth/nc -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`3.56481 -> 3.3509239`) | `bac43cde1b -> 16dc2e3d3c` | `executed_verified` |
| `gth/nc -> opium/nc` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`1.89 -> 1.7766013`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `gth/nc -> uspp/us` | `Si pbe/scalar` | `radius:p` (`0.4979421789 -> 0.468066`) | `radius:p` (`1.6 -> 1.5040011`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `ld1/nc -> adpack/nc` | `Ne pbe/full` | `radius:p` (`1.55 -> 1.457`) | `radius:p` (`1.3 -> 1.222`) | `2d33ea552c -> 475d2ec710` | `executed_verified` |
| `ld1/nc -> ape/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56 -> 3.3464`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `ld1/nc -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.78 -> 1.6732`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `ld1/nc -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.9 -> 1.786`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `ld1/nc -> gth/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `ld1/nc -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `ld1/nc -> opium/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.89 -> 1.7766`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `ld1/nc -> uspp/us` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.6 -> 1.504`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `ld1/paw -> adpack/nc` | `Ne pbe/full` | `radius:p` (`1.0 -> 0.94`) | `radius:p` (`1.3 -> 1.222`) | `2d33ea552c -> 475d2ec710` | `executed_verified` |
| `ld1/paw -> ape/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56 -> 3.3464`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `ld1/paw -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.78 -> 1.6732`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `ld1/paw -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.9 -> 1.786`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `ld1/paw -> gth/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `ld1/paw -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `ld1/paw -> opium/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.89 -> 1.7766`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `ld1/paw -> uspp/us` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.6 -> 1.504`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `ld1/us -> adpack/nc` | `Ne pbe/full` | `radius:p` (`1.0 -> 0.94`) | `radius:p` (`1.3 -> 1.222`) | `2d33ea552c -> 475d2ec710` | `executed_verified` |
| `ld1/us -> ape/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56 -> 3.3464`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `ld1/us -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.78 -> 1.6732`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `ld1/us -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.9 -> 1.786`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `ld1/us -> gth/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `ld1/us -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `ld1/us -> opium/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.89 -> 1.7766`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `ld1/us -> uspp/us` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.6 -> 1.504`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `oncvpsp/nc -> adpack/nc` | `Ne pbe/full` | `radius:p` (`2.63783 -> 2.47956`) | `radius:p` (`1.3 -> 1.2219999`) | `2d33ea552c -> 475d2ec710` | `executed_verified` |
| `oncvpsp/nc -> ape/nc` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`3.56 -> 3.3463996`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `oncvpsp/nc -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.78 -> 1.6731998`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `oncvpsp/nc -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.9 -> 1.7859998`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `oncvpsp/nc -> gth/nc` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `oncvpsp/nc -> ld1/nc` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.6 -> 1.5039998`) | `16791fbc24 -> 9d3d1102b5` | `executed_verified` |
| `oncvpsp/nc -> ld1/paw` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.6 -> 1.5039998`) | `73be6a566c -> cdbc91ba4c` | `executed_verified` |
| `oncvpsp/nc -> ld1/us` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.6 -> 1.5039998`) | `16a2e29451 -> 19f592963b` | `executed_verified` |
| `oncvpsp/nc -> opium/nc` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.89 -> 1.7765998`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
| `oncvpsp/nc -> uspp/us` | `Si pbe/scalar` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.6 -> 1.5039998`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `opium/nc -> adpack/nc` | `Ne pbe/full` | `radius:p` (`1.1 -> 1.034`) | `radius:p` (`1.3 -> 1.222`) | `2d33ea552c -> 475d2ec710` | `executed_verified` |
| `opium/nc -> ape/nc` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`3.56 -> 3.3464`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `opium/nc -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`1.78 -> 1.6732`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `opium/nc -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`1.9 -> 1.786`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `opium/nc -> gth/nc` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `opium/nc -> ld1/nc` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`1.6 -> 1.504`) | `16791fbc24 -> 96aa9f70ee` | `executed_verified` |
| `opium/nc -> ld1/paw` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`1.6 -> 1.504`) | `73be6a566c -> 0c37f5aed4` | `executed_verified` |
| `opium/nc -> ld1/us` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`1.6 -> 1.504`) | `16a2e29451 -> a338b8f0ca` | `executed_verified` |
| `opium/nc -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `opium/nc -> uspp/us` | `Si pbe/scalar` | `radius:p` (`1.89 -> 1.7766`) | `radius:p` (`1.6 -> 1.504`) | `31262986a8 -> 81434ac241` | `executed_verified` |
| `uspp/us -> ape/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56 -> 3.3464`) | `9a2306db96 -> f3abdaff98` | `executed_verified` |
| `uspp/us -> atompaw/paw` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.78 -> 1.6732`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `uspp/us -> fhi98pp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.9 -> 1.786`) | `0d05a8f83b -> 177c4d14f5` | `executed_verified` |
| `uspp/us -> gth/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`0.4979421789 -> 0.4680656`) | `ba5e873855 -> 26c1400da6` | `executed_verified` |
| `uspp/us -> ld1/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.6 -> 1.504`) | `16791fbc24 -> 96aa9f70ee` | `executed_verified` |
| `uspp/us -> ld1/paw` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.6 -> 1.504`) | `73be6a566c -> 0c37f5aed4` | `executed_verified` |
| `uspp/us -> ld1/us` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.6 -> 1.504`) | `16a2e29451 -> a338b8f0ca` | `executed_verified` |
| `uspp/us -> oncvpsp/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`3.56481 -> 3.3509214`) | `bac43cde1b -> 072fdcd037` | `executed_verified` |
| `uspp/us -> opium/nc` | `Si pbe/scalar` | `radius:p` (`1.6 -> 1.504`) | `radius:p` (`1.89 -> 1.7766`) | `e8a338a8ee -> 1a83b98336` | `executed_verified` |
