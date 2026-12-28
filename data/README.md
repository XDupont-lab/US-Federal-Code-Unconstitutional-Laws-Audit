# Source Data Provenance & Integrity

Raw source files (`data/raw/*`, `data/ext_raw/*`, SQLite indexes) are excluded from this archive and verified by SHA-256 manifests:

1. **U.S. Code (USLM XML) & eCFR Bulk XML (`data/MANIFEST_SHA256.json`):** Reused from `US-Federal-Code-CFR-Authority-Audit` `v1.0.0` (`10.5281/zenodo.25701965`; OLRC release `119-154`, generated `2026-09-09T11:00:02`; 49 active eCFR titles current through `2026-12-22`).
2. **External Primary Constitutional Datasets (`data/EXT_SOURCES_MANIFEST_SHA256.json`, `1,952,425` bytes):**
   - `crs_unconstitutional_laws.csv` (`410,842` bytes): Library of Congress / Congressional Research Service *Table of Laws Held Unconstitutional in Whole or in Part by the Supreme Court*, downloaded via the official `Download this Table` control at `constitution.congress.gov/resources/unconstitutional-laws/` (`986` total rows `1798–2026`; `170` `Federal` + `2` `Federal; State & Local` = `172` Federal rows).
   - `SCDB_2026_01_caseCentered_Citation.csv.zip` (`714,240` bytes) and `SCDB_2026_01_caseCentered_LegalProvision.csv.zip` (`827,343` bytes): Washington University Law Supreme Court Database release `2026_01` (`9,409` cases, Terms `1946–2025`; `126` `declarationUncon == 2` Acts of Congress cases).

Note: `00_verify_inputs.py` verifies all `50` upstream files, all `3` external files, `usc_index_v2.sqlite`, and `ecfr_index.sqlite`.
