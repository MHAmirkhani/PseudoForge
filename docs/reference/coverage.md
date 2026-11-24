# Coverage

Which profiles cover which elements, with what families, functionals and
formats. Two readers: a user who knows the element and wants the files, and
a user who knows the library and wants to see its range.

The tables below are generated from the profile registry and the element
table, so they describe what the shipped profiles *declare* they can
produce. What is *actually* in the pre-built store today is a separate
question, answered live:

- on the site, [download](https://pseudo.amirkhani.me/download/) lets you filter by element, family,
  functional and relativity;
- from the CLI, `pseudoforge native list` prints the index;
- over HTTP, `GET /api/native` returns the same in JSON.

## Reading the tables

*`Families`* is what the library itself publishes, not what every engine
can make. GBRV, for instance, publishes both ultrasoft and PAW sets; PseudoForge
drives it through the ultrasoft engine, so only `US` is generated from it and
the PAW tables are linked, not built.

*`Elements`* is a per-family count. `PAW:95 US:95 NC:92` on
psl-high means PSlibrary's high-accuracy set has recipes for 95 elements in
the PAW family, 95 in ultrasoft, and 92 in norm-conserving.
The counts use the checkout's inputs and the first listed XC and relativity
for each profile. `library-only` denotes a family published by the library.
`engine-source` denotes coverage determined by an unpacked engine's inputs.

*A profile in the element table* is one whose inputs cover that element for
at least one of its families. The same element usually has several entries
because PseudoForge is deliberately not a single library: a user with a
Siesta code and a user with a CP2K code need different files for the same
element.

<!-- generated:begin -->
<!-- Do not edit between these markers: tools/gen_reference.sh writes them. -->

### Profiles and what they cover

| Profile | Engine | Families | Functionals | Elements |
|---|---|---|---|---|
| ADPACK / OpenMX (Ozaki) | adpack | NC | pz pbe | NC:29 |
| AtomPAW (Holzwarth) | atompaw | PAW | pbe pbesol pw r2scan | PAW:103 |
| GTH (Goedecker-Teter-Hutter, CP2K) | gth | NC | pz pbe pbesol blyp bp olyp hcth120 hcth407 | NC:101 |
| Dacapo / CAMPOS | uspp | US | pz pbe | US:0 |
| FHI (fhi98PP) | fhi98pp | NC | pw | NC:engine-source |
| GBRV (Garrity-Bennett-Rabe-Vanderbilt) | uspp | US PAW | pbe | US:64 PAW:library-only |
| GIPAW pseudopotentials (Ceresoli) | ld1 | US NC | pbe | US:15 NC:1 |
| HGH (Hartwigsen-Goedecker-Hutter) | gth | NC | pz pbe pbesol blyp bp olyp hcth120 hcth407 | NC:101 |
| Marburg actinide PAW | ld1 | PAW | pbe | PAW:14 |
| NNIN/C Pseudopotential Virtual Vault (Cornell) | ld1 | NC US PAW | varies | NC:0 US:0 PAW:0 |
| OPIUM (Rappe group) | opium | NC | pbe pz | NC:103 |
| PseudoDojo | oncvpsp | NC PAW | pbe pbesol pw | NC:63 PAW:library-only |
| PseudoForge auto | ld1 | PAW US NC | pz pw vwn pbe pbesol pw91 bp blyp revpbe wc | PAW:103 US:96 NC:95 |
| PSlibrary 0.3.1 (legacy collection) | ld1 | PAW US | pz pw vwn pbe pbesol pw91 bp blyp revpbe wc | PAW:45 US:45 |
| PSlibrary 1.0.0 (alternative valence) | ld1 | PAW US | pz pw vwn pbe pbesol pw91 bp blyp revpbe wc | PAW:15 US:14 |
| PSlibrary 1.0.0 (high accuracy) | ld1 | PAW US NC | pz pw vwn pbe pbesol pw91 bp blyp revpbe wc | PAW:95 US:95 NC:92 |
| PSlibrary 1.0.0 (low cutoff) | ld1 | PAW US | pz pw vwn pbe pbesol pw91 bp blyp revpbe wc | PAW:52 US:52 |
| PSlibrary 1.0.0 (untested extras) | ld1 | PAW US | pz pw vwn pbe pbesol pw91 bp blyp revpbe wc | PAW:22 US:22 |
| Original Quantum ESPRESSO PP table | ld1 | NC US PAW | pz pbe | NC:0 US:0 PAW:0 |
| SCAN norm-conserving (Yao and Kanai) | oncvpsp | NC | scan | NC:0 |
| SG15 ONCV (Schlipf-Gygi) | oncvpsp | NC | pbe | NC:69 |
| SSSP (Standard Solid-State Pseudopotentials) | ld1 | PAW US NC | pbe pbesol | PAW:0 US:0 NC:0 |
| Vanderbilt ultrasoft (classic) | uspp | US | pw91 | US:engine-source |
| VLab rare-earth PAW (Columbia) | ld1 | PAW | pbe | PAW:0 |
| Wentzcovitch / VLab | uspp | US PAW | pbe | US:0 PAW:library-only |

### Formats and the engines that write them

| Format | Engines |
|---|---|
| `upf` (UPF (Quantum ESPRESSO v2)) | ld1 oncvpsp uspp opium atompaw ape |
| `psp8` (psp8 (ABINIT)) | oncvpsp |
| `fhi` (FHI / abinit) | opium |
| `recpot` (CASTEP recpot) | opium |
| `siesta` (SIESTA psf) | opium |
| `cpmd` (CPMD) | opium |
| `casino` (CASINO) | opium |
| `champ` (CHAMP) | opium |
| `teter` (Teter) | opium |
| `qso` (QSO / Qbox XML) | opium |
| `ncpp` (NCPP) | opium |
| `xml` (UPF XML schema) | ld1 oncvpsp uspp fhi98pp opium |
| `cpi` (cpi (FHI/abinit)) | fhi98pp |
| `uspp` (Vanderbilt .uspp) | uspp |
| `van` (Vanderbilt .van (ASCII)) | uspp |
| `gth` (GTH coefficients (CP2K)) | gth |
| `gth-cpmd` (GTH coefficients (CPMD)) | gth |
| `gth-abinit` (GTH coefficients (ABINIT)) | gth |
| `paw-abinit` (PAW dataset (ABINIT)) | atompaw |
| `paw-xml` (PAW-XML schema) | atompaw |
| `openmx` (OpenMX .vps) | adpack |
| `openmx-pao` (OpenMX pseudo-atomic orbitals) | adpack |

### Elements and the profiles that cover them

| Element | Profiles |
|---|---|
| H (Hydrogen) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| He (Helium) | `adpack` `atompaw` `cp2k-gth` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `sg15` |
| Li (Lithium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Be (Beryllium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudoforge-auto` `psl-alt` `psl-high` `psl-low` `sg15` |
| B (Boron) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| C (Carbon) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| N (Nitrogen) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| O (Oxygen) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| F (Fluorine) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Ne (Neon) | `adpack` `atompaw` `cp2k-gth` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Na (Sodium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Mg (Magnesium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-alt` `psl-high` `psl-low` `psl-tot` `sg15` |
| Al (Aluminium) | `atompaw` `cp2k-gth` `gbrv` `gipaw` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Si (Silicon) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| P (Phosphorus) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| S (Sulfur) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Cl (Chlorine) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Ar (Argon) | `adpack` `atompaw` `cp2k-gth` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| K (Potassium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Ca (Calcium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Sc (Scandium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Ti (Titanium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| V (Vanadium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-low` `psl-tot` `sg15` |
| Cr (Chromium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Mn (Manganese) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Fe (Iron) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Co (Cobalt) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-alt` `psl-high` `psl-low` `psl-tot` `sg15` |
| Ni (Nickel) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Cu (Copper) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Zn (Zinc) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Ga (Gallium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Ge (Germanium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| As (Arsenic) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Se (Selenium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Br (Bromine) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Kr (Krypton) | `adpack` `atompaw` `cp2k-gth` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Rb (Rubidium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Sr (Strontium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Y (Yttrium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Zr (Zirconium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Nb (Niobium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Mo (Molybdenum) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Tc (Technetium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Ru (Ruthenium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Rh (Rhodium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Pd (Palladium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Ag (Silver) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Cd (Cadmium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| In (Indium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Sn (Tin) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Sb (Antimony) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-alt` `psl-high` `psl-low` `psl-tot` `sg15` |
| Te (Tellurium) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| I (Iodine) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-low` `sg15` |
| Xe (Xenon) | `atompaw` `cp2k-gth` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| Cs (Caesium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-low` `psl-tot` `sg15` |
| Ba (Barium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` `sg15` |
| La (Lanthanum) | `atompaw` `cp2k-gth` `gbrv` `gipaw` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `sg15` |
| Ce (Cerium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Pr (Praseodymium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Nd (Neodymium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Pm (Promethium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Sm (Samarium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Eu (Europium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Gd (Gadolinium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Tb (Terbium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Dy (Dysprosium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Ho (Holmium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Er (Erbium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Tm (Thulium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Yb (Ytterbium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Lu (Lutetium) | `atompaw` `cp2k-gth` `gipaw` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-low` |
| Hf (Hafnium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-low` `sg15` |
| Ta (Tantalum) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| W (Tungsten) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-low` `psl-tot` `sg15` |
| Re (Rhenium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-low` `psl-tot` `sg15` |
| Os (Osmium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-low` `psl-tot` `sg15` |
| Ir (Iridium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Pt (Platinum) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Au (Gold) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-alt` `psl-high` `psl-low` `sg15` |
| Hg (Mercury) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-031` `psl-high` `psl-low` `sg15` |
| Tl (Thallium) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Pb (Lead) | `adpack` `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Bi (Bismuth) | `atompaw` `cp2k-gth` `gbrv` `hgh` `opium` `pseudoforge-auto` `psl-031` `psl-high` `sg15` |
| Po (Polonium) | `atompaw` `cp2k-gth` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-tot` |
| At (Astatine) | `atompaw` `cp2k-gth` `hgh` `opium` `pseudoforge-auto` `psl-high` `psl-tot` |
| Rn (Radon) | `atompaw` `cp2k-gth` `hgh` `opium` `pseudodojo` `pseudoforge-auto` `psl-high` `psl-tot` |
| Fr (Francium) | `atompaw` `opium` `pseudoforge-auto` `psl-high` |
| Ra (Radium) | `atompaw` `opium` `pseudoforge-auto` `psl-high` |
| Ac (Actinium) | `atompaw` `cp2k-gth` `hgh` `opium` `pseudoforge-auto` `psl-high` |
| Th (Thorium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` `psl-high` |
| Pa (Protactinium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` `psl-high` |
| U (Uranium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` `psl-high` |
| Np (Neptunium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` `psl-high` |
| Pu (Plutonium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` `psl-high` |
| Am (Americium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` `psl-high` |
| Cm (Curium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |
| Bk (Berkelium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |
| Cf (Californium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |
| Es (Einsteinium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |
| Fm (Fermium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |
| Md (Mendelevium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |
| No (Nobelium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |
| Lr (Lawrencium) | `atompaw` `cp2k-gth` `hgh` `marburg` `opium` `pseudoforge-auto` |

<!-- generated:end -->

## Families the engines cannot make

Some libraries publish a family their engine cannot generate, because the
library's own datasets come from a different code. GBRV publishes PAW sets
produced elsewhere; PseudoDojo publishes PAW sets as well as its own NC
tables. Those are marked `import only` in the `profiles` table and the
site links to the authors' own copy rather than rehosting it.

## On the API

The coverage data behind these tables, as JSON:

```bash
curl -s https://pseudo.amirkhani.me/api/profiles | jq .
pseudoforge api GET /api/profiles
```

For what is in the store right now, `GET /api/native` is the endpoint — the
same data the site's download page filters.
