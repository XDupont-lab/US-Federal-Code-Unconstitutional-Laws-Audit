# US Federal Judicial Holdings & Statutory Cross-Reference Audit (Batch 6)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.25703781.svg)](https://doi.org/10.5281/zenodo.25703781)

*Repository slug:* `US-Federal-Code-Unconstitutional-Laws-Audit`

> Deterministic, `PYTHONHASHSEED`-invariant three-source reconciliation of Supreme Court constitutional holdings, statutory scope/codification, and editorial annotations across the Library of Congress / CRS *Table of Laws Held Unconstitutional* (`1798–2026`), OLRC USLM `<note topic="constitutionality">` elements (release `119-154`, generated `2026-09-09T11:00:02`), and Washington University Law SCDB `2026_01`, mapped onto active U.S. Code and all 49 active eCFR titles (`227,294` sections, current through `2026-12-22`).

*Release status:* `v1.0.0` published on GitHub and archived on Zenodo ([`10.5281/zenodo.25703781`](https://doi.org/10.5281/zenodo.25703781); concept DOI `10.5281/zenodo.25703780`). Reuses `scripts/audit_common.py` and `intermediate/ecfr_index.sqlite` from `US-Federal-Code-CrossRef-Audit` `v1.0.0` (`10.5281/zenodo.25702980`) and SHA-256-verified raw USLM/eCFR snapshots plus `intermediate/usc_index_v2.sqlite` from `US-Federal-Code-CFR-Authority-Audit` `v1.0.0` (`10.5281/zenodo.25701965`).

## What This Audit Actually Finds

The headline reading ("active regulations resting on dead statutes") is *not* what the data supports. Three sharper empirical findings survive strict severability triage and a 4-engine adversarial review:

1. **Discretionary OLRC editorial-note gaps and elapsed days in the official U.S. Code:** OLRC `<note topic="constitutionality">` elements are discretionary pointers to `constitution.congress.gov` (they rarely list case names). Measured neutrally against release `119-154` (`2026-09-09`, audit date `2026-12-28`):
   - `28 U.S.C. § 1930(a)(6)(B)` (*Siegel v. Fitzgerald*, `2022-06-06`): `0` OLRC constitutionality notes after **`1,556` days** to release `119-154` (**`1,666` days** to `2026-12-28`), even though Congress amended `(a)(6)(B)` in `Pub. L. 119-76, § 4(a)` (`2026-02-06`).
   - `15 U.S.C. § 41` (*Trump v. Slaughter*, No. 25-332, `2026-06-29`): `0` OLRC constitutionality notes (`72` days to `119-154`, `182` days to `2026-12-28`).
   - `52 U.S.C. § 30116(d)` (*NRSC v. FEC*, No. 24-621, `2026-06-30`; also `(j)` *FEC v. Ted Cruz for Senate*): generic pre-recodification OLRC note referencing `"formerly classified to section 441a of Title 2"` with no subsection breakdown (`71` days to `119-154`, `181` days to `2026-12-28`).
   - `42 U.S.C. §§ 12115–12117` (*Garrett*, `2001-02-21`, `9,331` / `9,441` days) and `29 U.S.C. § 630(b)` (*Kimel*, `2000-01-11`, `9,738` / `9,848` days): `0` OLRC constitutionality notes on operational companion sections.
   - By contrast, 2020–2021 rulings *do* carry subsection-specific OLRC notes (`12:4512`, `12:5491`, `17:511`, `35:6`, `47:227`).
2. **Authoritative sources do not cover each other — and CRS contains citational defects:** Reconciling CRS (`128` unique U.S.C. sections after `17` deterministic normalization/list-expansion fixes) with OLRC (`61` unique sections) yields **`149`** unique sections: **`88` CRS-only**, **`40` both**, **`21` OLRC-only**. SQLite verification caught CRS typo `35:271h` (normalized to `35:271(h)`), abbreviated ranges (`31:462-63`, `42:12112-17`, `45:201-214`, `49:2451-61`), `12` `§§` comma-list continuations, and **two CRS attribution anomalies** isolated in `crs_suspect_attribution`:
   - `8 U.S.C. § 1101` (*Schneider v. Rusk*, 377 U.S. 163, 1964): CRS CSV verbatim cites `(codified at 8 U.S.C. §§ 1101, 1484)`. `§ 1101` is the omnibus INA *Definitions* section (`61` eCFR `<AUTH>` Parts, `119` body sections, `488` internal U.S.C. refs); INA § 352(a)(1) denationalization was codified at `8 U.S.C. § 1484` (`repealed` by `Pub. L. 95-432, § 2, Oct. 10, 1978`).
   - `45 U.S.C. § 701` (*Railway Labor Executives' Ass'n v. Gibbons*, 455 U.S. 457, 1982): CRS CSV cites `45 U.S.C. § 701` for `"bankruptcy of a single named debtor"`, but `§ 701` is the Regional Rail Reorganization Act policy declaration (`Pub. L. 93-236`), not the Rock Island Act (`45 U.S.C. §§ 1001–1010`; `§ 1008` repealed Jan. 14, 1983).
3. **Whole-section strikes leave near-zero active eCFR surface; severable holdings dominate raw counts:** Across the `98` operational sections:
   - **`whole_section` (`7` sections, incl. `18:48` rewritten post-*Stevens* and `7:616` `low`-confidence AAA obsolete note):** **`0` eCFR `<AUTH>` Parts, `0` eCFR `<DIV8>` body sections, `5` internal U.S.C. refs** (`6` unamended: `auth=0, body=0, usc=5`).
   - **`severable_holding` (`89` sections):** `60` eCFR `<AUTH>` Parts, `308` body sections, `1,082` internal U.S.C. refs.
   - **`crs_suspect_attribution` (`2` sections: `8:1101`, `45:701`):** `61` `<AUTH>` Parts, `121` body sections, `497` internal U.S.C. refs — excluded from both rollups above.
   - **Distribution skew (all `98` operational sections):** medians are **`0.0`** (`<AUTH>`), **`1.0`** (body), and **`2.5`** (U.S.C. refs); top 5 sections account for **`76.0%`** (`<AUTH>`), **`52.9%`** (body), and **`58.1%`** (U.S.C. refs). Excluding the 2 CRS-suspect sections drops `<AUTH>` total from `121` to `60` and U.S.C. refs from `1,584` to `1,087`.

## Narrow Exact-Subsection eCFR Subset (`results/b6_exact_subsection_ecfr_hits.csv`)

Only **`18`** active eCFR hits match a CRS-cited invalidated subsection directly — and reading context matters:

- **`52 U.S.C. § 30116(d)` (*NRSC v. FEC*, `2026-06-30`):** **`6`** live FEC regulations (`11 CFR 100.87, 100.89, 100.147, 100.149, 104.3, 110.11`) directly incorporating `"the limitations of 52 U.S.C. 30116(d)"`.
- **`42 U.S.C. § 1973b(b)` (`transferred` -> `52:10303`, *Shelby County*, 2013):** `28 CFR 51.1` still references `"section 4(b) of the Act, 42 U.S.C. 1973b(b)"`.
- **`22 U.S.C. § 7631(f)` (*AOSI I* 2013; narrowed *AOSI II* 2020):** `45 CFR Part 89` `<AUTH>` cites `22 U.S.C. 7631(f)` (valid as applied to foreign affiliates).
- **Non-struck / contextual hits:** `25 CFR 291.1, 293.2` (`25:2710(d)(7)` — post-*Seminole Tribe* procedures), `5 CFR 1201.175`, `12 CFR 268.407`, `29 CFR 1614.408` (`29:216(b)` — federal employees), `20 CFR 618.110`, `29 CFR 825.108` (`29:203(x)`), `28 CFR 64.1` (`18:1201(a)(5)` — not the severed death-penalty clause), `47 CFR 1.80, 64.201` (`47:223(b)` — penalty table / obscene-vs-indecent defenses).

## Quick Start

```bash
python scripts/00_verify_inputs.py
python scripts/01_audit_unconstitutional_laws.py
python scripts/02_verify_outputs_manifest.py
```

## Licensing

- **Scripts (`scripts/`):** MIT License.
- **Documentation & outputs (`README.md`, `REPRODUCIBILITY.md`, `methods/`, `docs/`, `results/`):** CC BY 4.0.
- **Upstream sources:** U.S. Code / eCFR / CRS table are U.S. Government public domain (`17 U.S.C. 105`); SCDB `2026_01` is distributed by Washington University Law (`scdb.wustl.edu`). Raw external data files are not redistributed in this archive.
