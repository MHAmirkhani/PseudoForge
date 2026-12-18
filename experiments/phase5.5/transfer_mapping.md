# Complete Nine-Engine Physical Transfer Mapping & Verification (Phase 5.5 Step 2d)

- **Status**: `verified_phase5_5`
- **Versioned catalog**: `data/transfer-mappings.json` & `experiments/phase5.5/transfer_mapping.json`
- **Directed `(engine, family)` arm pairs**: `96 / 96` eligible verified live (out of `110` total).
- **Directed `9 x 8` engine pairs**: `64 / 64` eligible verified live (`8` impossible pairs documented).
- **Multi-role domain checks**: `12 / 12` verified live (channel radius, spin/j, local region/qcut/scheme, NLCC/rcore incl. OPIUM, unit-converted Ha<->Ry<->eV reference energy, projector multiplicity, valence partition).

## Multi-Role Domain Execution Receipts

| Role Domain | Pair / Check | Donor (`stock -> pert`) | Recipient (`stock -> mapped`) | Recipient SHA256 (`stock -> mapped`) | Status |
| --- | --- | --- | --- | --- | :---: |
| `channel_radius` | `oncvpsp/nc -> atompaw/paw` | `radius:p` (`3.56481 -> 3.350921`) | `radius:p` (`1.78 -> 1.6731998`) | `773f03df43 -> 2a74e50aa9` | `executed_verified` |
| `spin_j_quantum_number` | `adpack/nc -> oncvpsp/nc` | `radius:p` (`1.3 -> 1.365`) | `radius:p` (`2.63783 -> 2.7697215`) | `2585a5f371 -> e466f5882f` | `executed_verified` |
| `local_region_construction:qcut` | `oncvpsp/nc -> opium/nc` | `native:qcut.p` (`3.50314 -> 3.152826`) | `native:opt.qcut.p` (`7.07 -> 6.363`) | `e8a338a8ee -> ff37229cae` | `executed_verified` |
| `local_region_construction:scheme` | `ape/nc -> fhi98pp/nc` | `native:scheme` (`tm -> ham`) | `native:scheme` (`tm -> ham`) | `7a48f2c560 -> c69d638319` | `executed_verified` |
| `core_correction:nlcc_opium` | `oncvpsp/nc -> opium/nc` | `nlcc` (`off -> on`) | `nlcc` (`off -> on`) | `e8a338a8ee -> 41e53f8283` | `executed_verified` |
| `core_correction:rcore_opium` | `ape/nc -> opium/nc` | `rcore` (`0.5 -> 0.9`) | `rcore` (`0.5 -> 0.714706`) | `41e53f8283 -> 2c68e3d8a6` | `executed_verified` |
| `reference_energy:Ha_to_Ry` | `oncvpsp/nc -> ld1/nc` | `native:ref.energy.p` (`0.276606 -> 0.296606`) | `native:projector.shift.p` (`0.0 -> 0.04`) | `dd2972a109 -> 862f9a3110` | `executed_verified` |
| `reference_energy:Ha_to_eV` | `oncvpsp/nc -> fhi98pp/nc` | `native:ref.energy.p` (`0.276606 -> 0.296606`) | `native:ref.energy.p` (`0.0 -> 0.5442277`) | `60215c1c81 -> 899cae9558` | `executed_verified` |
| `reference_energy:eV_to_Ry` | `fhi98pp/nc -> ld1/nc` | `native:ref.energy.d` (`0.0 -> 2.721139`) | `native:projector.shift.d` (`0.0 -> 0.2`) | `16791fbc24 -> 7606544350` | `executed_verified` |
| `projector_count` | `adpack/nc -> oncvpsp/nc` | `native:Blochl.projector.num` (`4.0 -> 3`) | `native:nproj.p` (`2.0 -> 1`) | `2585a5f371 -> 7420357f97` | `executed_verified` |
| `valence_partition` | `cross-engine z_val invariance + mismatch refusal` | valence_mismatch | zval=4.0 | - | `executed_verified` |
| `impossible_relativity_domain_gate` | `adpack/full -> {uspp,fhi98pp,gth,atompaw}/scalar (blocked)` | blocked=8 | zval=- | - | `executed_verified` |

## Full `64 / 72` Engine-Pair Mapping Summary

| Donor | Recipient | Eligible | Eligible routes | Mapped roles | Constraints / Impossibility reason |
| --- | --- | :---: | --- | --- | --- |
| `adpack` | `ape` | YES | adpack/nc->ape/nc | native:scheme <- native:vps.type, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `adpack` | `atompaw` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `adpack` | `fhi98pp` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `adpack` | `gth` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `adpack` | `ld1` | YES | adpack/nc->ld1/nc, adpack/nc->ld1/paw, adpack/nc->ld1/us | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps, cross_formulation_radius_core_only |
| `adpack` | `oncvpsp` | YES | adpack/nc->oncvpsp/nc | native:nproj.p <- native:Blochl.projector.num, native:nproj.s <- native:Blochl.projector.num, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `adpack` | `opium` | YES | adpack/nc->opium/nc | native:method <- native:vps.type, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `adpack` | `uspp` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `ape` | `adpack` | YES | ape/nc->adpack/nc | native:vps.type <- native:scheme, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `ape` | `atompaw` | YES | ape/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ape` | `fhi98pp` | YES | ape/nc->fhi98pp/nc | native:scheme <- native:scheme, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `ape` | `gth` | YES | ape/nc->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | requires_gth_refit_with_fit_radius_free_0 |
| `ape` | `ld1` | YES | ape/nc->ld1/nc, ape/nc->ld1/paw, ape/nc->ld1/us | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ape` | `oncvpsp` | YES | ape/nc->oncvpsp/nc | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `ape` | `opium` | YES | ape/nc->opium/nc | lloc <- lloc, native:method <- native:scheme, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale |  |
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
| `fhi98pp` | `ld1` | YES | fhi98pp/nc->ld1/nc, fhi98pp/nc->ld1/paw, fhi98pp/nc->ld1/us | native:projector.shift.d <- native:ref.energy.d, nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `oncvpsp` | YES | fhi98pp/nc->oncvpsp/nc | nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `fhi98pp` | `opium` | YES | fhi98pp/nc->opium/nc | native:method <- native:scheme, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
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
| `ld1` | `fhi98pp` | YES | ld1/nc->fhi98pp/nc, ld1/paw->fhi98pp/nc, ld1/us->fhi98pp/nc | native:ref.energy.d <- native:projector.shift.d, nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `ld1` | `gth` | YES | ld1/nc->gth/nc, ld1/paw->gth/nc, ld1/us->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, requires_gth_refit_with_fit_radius_free_0 |
| `ld1` | `oncvpsp` | YES | ld1/nc->oncvpsp/nc, ld1/paw->oncvpsp/nc, ld1/us->oncvpsp/nc | lloc <- lloc, native:ref.energy.p <- native:projector.shift.p, native:ref.energy.s <- native:projector.shift.s, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ld1` | `opium` | YES | ld1/nc->opium/nc, ld1/paw->opium/nc, ld1/us->opium/nc | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `ld1` | `uspp` | YES | ld1/nc->uspp/us, ld1/paw->uspp/us, ld1/us->uspp/us | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `oncvpsp` | `adpack` | YES | oncvpsp/nc->adpack/nc | native:Blochl.projector.num <- native:nproj.p, native:Blochl.projector.num <- native:nproj.s, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `oncvpsp` | `ape` | YES | oncvpsp/nc->ape/nc | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `oncvpsp` | `atompaw` | YES | oncvpsp/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `oncvpsp` | `fhi98pp` | YES | oncvpsp/nc->fhi98pp/nc | nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `oncvpsp` | `gth` | YES | oncvpsp/nc->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | requires_gth_refit_with_fit_radius_free_0 |
| `oncvpsp` | `ld1` | YES | oncvpsp/nc->ld1/nc, oncvpsp/nc->ld1/paw, oncvpsp/nc->ld1/us | lloc <- lloc, native:projector.shift.p <- native:ref.energy.p, native:projector.shift.s <- native:ref.energy.s, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `oncvpsp` | `opium` | YES | oncvpsp/nc->opium/nc | lloc <- lloc, native:opt.qcut.p <- native:qcut.p, native:opt.qcut.s <- native:qcut.s, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `oncvpsp` | `uspp` | YES | oncvpsp/nc->uspp/us | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `opium` | `adpack` | YES | opium/nc->adpack/nc | native:vps.type <- native:method, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | adpack_requires_matching_eq_type_relativity_and_openmx_vps |
| `opium` | `ape` | YES | opium/nc->ape/nc | lloc <- lloc, native:scheme <- native:method, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale |  |
| `opium` | `atompaw` | YES | opium/nc->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `opium` | `fhi98pp` | YES | opium/nc->fhi98pp/nc | native:scheme <- native:method, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | virtual_rcut_scale_translated_to_explicit_channel_radii |
| `opium` | `gth` | YES | opium/nc->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | requires_gth_refit_with_fit_radius_free_0 |
| `opium` | `ld1` | YES | opium/nc->ld1/nc, opium/nc->ld1/paw, opium/nc->ld1/us | lloc <- lloc, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `opium` | `oncvpsp` | YES | opium/nc->oncvpsp/nc | lloc <- lloc, native:qcut.p <- native:opt.qcut.p, native:qcut.s <- native:opt.qcut.s, nlcc <- nlcc, radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale |  |
| `opium` | `uspp` | YES | opium/nc->uspp/us | radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `adpack` | NO | - | - | Disjoint relativity domains: adpack shipped *_VPS.inp requires full (Dirac; switching dirac->sdirac triggers ADPACK 'Format error for log.deri.R'), whereas uspp, fhi98pp, gth, and atompaw have no validated spin-orbit (-r full) output. |
| `uspp` | `ape` | YES | uspp/us->ape/nc | radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `atompaw` | YES | uspp/us->atompaw/paw | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `fhi98pp` | YES | uspp/us->fhi98pp/nc | radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, virtual_rcut_scale_translated_to_explicit_channel_radii |
| `uspp` | `gth` | YES | uspp/us->gth/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only, requires_gth_refit_with_fit_radius_free_0 |
| `uspp` | `ld1` | YES | uspp/us->ld1/nc, uspp/us->ld1/paw, uspp/us->ld1/us | nlcc <- nlcc, radius:d <- radius:d, radius:p <- radius:p, radius:s <- radius:s, rcloc <- rcloc, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `oncvpsp` | YES | uspp/us->oncvpsp/nc | radius:p <- radius:p, radius:s <- radius:s, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
| `uspp` | `opium` | YES | uspp/us->opium/nc | radius:p <- radius:p, radius:s <- radius:s, rcore <- rcore, rcut_scale <- rcut_scale | cross_formulation_radius_core_only |
