# Methodology

## 1. Triple-Source Reconciliation (`01_audit_unconstitutional_laws.py`)

1. **OLRC USLM XML (`58` files, release `119-154`):**
   - Extracts every `<note topic="constitutionality">` element (preserving multiple notes per section without overwrite, avoiding `topic="separability"` / `topic="priorProvisions"` boilerplate).
   - Extracts the latest `<sourceCredit>` date per section for `post_ruling_amended` comparison.
   - Extracts `"formerly classified to section X of Title Y"` links to populate `transferred_successor_hint` (e.g., `42:1973b -> 52:10303`).
2. **CRS Table (`172` Federal rows, `1798–2026`):**
   - Normalizes hyphen typo `35:271h` -> `35:271(h)`.
   - Expands abbreviated ranges `31:462-63`, `42:12112-17`, `45:201-214`, and `49:2451-61`.
   - Parses comma/and-separated `§§` continuations (capturing `10:1076`, `15:7217(d)(3)`, `18:3742(e)`, `18:608(c)/(e)(1)`, `26:4744/4751/4753`, `29:203(x)`, `29:630(b)`, `35:296(a)`, `37:403`, `47:532(k)`, `8:1484`).
   - Joins each Federal row to SCDB `2026_01` exact `dateDecision` (`99` `scdb_exact` matches via U.S. Reports cite, docket, or high-overlap title match within Term; `73` pre-1946 `crs_case_year` fallbacks).
3. **SCDB `2026_01` Cross-Check:**
   - Filters `declarationUncon == "2"` (`126` cases across Terms `1946–2025`, incl. *Trump v. Slaughter* `2026-06-29` and *NRSC v. FEC* `2026-06-30`) and merges `LegalProvision` codings (`lawType`, `lawSupp`, `authorityDecision1`).

## 2. Orthogonal Classifications

- **`holding_scope`:** `whole_section` (`7` operational: `6` adjudicated facial strikes + `1` `low`-confidence OLRC obsolete note `7:616`), `severable_holding` (`89` operational: subsection/clause/as-applied/remedial/sovereign-immunity limits), `crs_suspect_attribution` (`2` operational: `8:1101`, `45:701`, isolated from both rollups), or `unspecified_non_operational`.
- **`holding_subtype`:** `facial_section_strike`, `subsection_or_clause`, `as_applied_or_remedial_limit`, `crs_attribution_suspect`, or `unspecified_non_operational`.
- **`scope_confidence`:** `high` (direct holding-scope adjudication), `medium` (generic OLRC note pointer or rule-based partial cue / SCOTUS severability silence), or `low` (suspect CRS attribution or unadjudicated obsolete note).
- **`precedent_or_rewrite_status`:** Flags key subsequent developments (`Garcia v. SAMTA` overruling `National League of Cities`, `AOSI II` foreign-affiliate narrowing, `Pub. L. 111-294`/`116-72`, `113-12`, `117-228`, `119-76`, and *Western States* severability posture).
- **`olrc_annotation_lag_class`:** Neutral editorial-note presence taxonomy (`no_olrc_note_unamended_active`, `no_olrc_note_post_ruling_amended`, `generic_olrc_note_no_subsec_ref`, `olrc_note_present`, `not_operational`) paired with exact elapsed days to `2026-09-09` (OLRC `119-154`) and `2026-12-28` (audit date).
- **`post_ruling_amended`:** `1` strictly when the section's latest `<sourceCredit>` date is later than the latest CRS ruling date. Does *not* prove the struck clause itself was repealed or cured unless noted in `precedent_or_rewrite_status`.

## 3. Downstream Mapping & Controls

- Scans active U.S. Code operative `<ref href="...">` tags (excluding `USC_SKIP_TAGS`), active eCFR `DIV5` `<AUTH>` blocks, and active eCFR `DIV8` body text via `ecfr_index.sqlite`.
- Records exact subsection matches in `b6_exact_subsection_ecfr_hits.csv` with verbatim context excerpts.
- Computes full (`n=98`) and CRS-suspect-excluded (`n=96`) distribution statistics (`total`, `nonzero`, `median`, `p90`, `max`, `top5_sum`, `top5_share_pct`).
- Asserts 7 built-in positive, negative, and decoy controls at runtime (`verification_controls`).
