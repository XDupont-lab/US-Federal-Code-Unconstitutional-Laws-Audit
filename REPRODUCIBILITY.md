# Reproducibility Guide

Pure Python 3.12 standard library only (zero third-party runtime packages). Reuses `scripts/audit_common.py` and `intermediate/ecfr_index.sqlite` from sibling repo `US-Federal-Code-CrossRef-Audit` `v1.0.0` (`10.5281/zenodo.25702980`), plus raw XML and `intermediate/usc_index_v2.sqlite` from `US-Federal-Code-CFR-Authority-Audit` `v1.0.0` (`10.5281/zenodo.25701965`).

## 1. Determinism & Controls

- Verified byte-identical across `PYTHONHASHSEED=111` and `PYTHONHASHSEED=999` across all 7 generated outputs (`results/OUTPUT_SHA256.json`).
- Approximate runtime on 7800X3D: `~27.3 s` per run.
- Built-in positive, negative, and decoy controls asserted at runtime and recorded in `results/b6_summary.json` (`verification_controls`: all `True`).

## 2. Verified Inputs & Manifests (`data/`)

- `data/MANIFEST_SHA256.json`: `50` upstream eCFR/USC files (`932,851,553` bytes; OLRC release `119-154`, generated `2026-09-09T11:00:02`; eCFR current through `2026-12-22`).
- `data/EXT_SOURCES_MANIFEST_SHA256.json`: `3` external files (`1,952,425` bytes):
  - `crs_unconstitutional_laws.csv` (`410,842` bytes, SHA-256 `df6120ce971e7cff34f56943124b0c66eae640fd845fa66e3136a1c6990677ff`)
  - `SCDB_2026_01_caseCentered_Citation.csv.zip` (`714,240` bytes, SHA-256 `4d8f34d56363f8c140917bb556c530ee120aaaed6ed564a27866c0e5155e73f7`)
  - `SCDB_2026_01_caseCentered_LegalProvision.csv.zip` (`827,343` bytes, SHA-256 `bb3186d77e5d1d23b44fbee970cee0225fe4af0251bf677162600253d0ad6c39`)
- `usc_index_v2.sqlite`: `19,873,792` bytes, SHA-256 `3f5359b5d1451fd4d8e737a3183192ad39cec81825623f959592cea46cfc7454`
- `ecfr_index.sqlite`: `939,061,248` bytes, SHA-256 `f192583aa47780952c141c0cfd16ac4059df52524288592306ef775bc039dc6d`

## 3. Execution Order

```bash
python scripts/00_verify_inputs.py
python scripts/01_audit_unconstitutional_laws.py
python scripts/02_verify_outputs_manifest.py
```

## 4. Expected Outputs (`results/`)

1. `b6_crs_federal_172_cases.csv` (`172` Federal rows with normalized U.S.C. cites and SCDB/CRS decision dates)
2. `b6_crs_operational_missing_olrc_note.csv` (`38` operational CRS rows without an OLRC constitutionality note)
3. `b6_exact_subsection_ecfr_hits.csv` (`18` exact-subsection eCFR `<AUTH>`/`<DIV8>` hits with context excerpts)
4. `b6_olrc_annotation_lag.csv` (`39` operational rows: `6` `no_olrc_note_unamended_active`, `32` `no_olrc_note_post_ruling_amended`, `1` `generic_olrc_note_no_subsec_ref`)
5. `b6_reconciled_usc_matrix.csv` (`149` unique U.S.C. sections reconciled across CRS + OLRC + U.S. Code + eCFR)
6. `b6_scdb_acts_of_congress_unconstitutional.csv` (`126` SCDB `2026_01` `declarationUncon == 2` cases)
7. `b6_summary.json` (summary rollups, skew statistics, normalization log, verification controls)
8. `OUTPUT_SHA256.json` (exact byte sizes and SHA-256 digests of items 1–7)
