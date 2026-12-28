#!/usr/bin/env python3
"""
01_audit_unconstitutional_laws.py — Batch 6: Triple-Source Constitutional Invalidation Audit.

Reconciles three official primary datasets against active U.S. Code (release 119-154, generated
2026-09-09T11:00:02) and active eCFR (49 titles, current through 2026-12-22):
1. Library of Congress / CRS CSV: Table of Laws Held Unconstitutional (1798–2026; 172 Federal rows).
2. OLRC USLM XML (58 files, release 119-154): all <note topic="constitutionality"> elements.
3. Washington University Law SCDB 2026_01 (1946–2025 Terms; 126 declarationUncon == 2 cases).

Core hardened columns & outputs in v1.0.0:
- Complete CRS citation normalization: expands abbreviated numeric ranges ('31:462-63',
  '42:12112-17', '45:201-214', '49:2451-61'), fixes missing-paren typo ('35:271h' -> '35:271(h)'),
  and parses comma-separated '§§' lists (e.g., '37 U.S.C. §§ 401, 403; 10 U.S.C. §§ 1072, 1076',
  '18 U.S.C. §§ 3553(b)(1), 3742(e)', '29 U.S.C. §§ 216(b), 630(b)').
- SCDB exact decision-date join ('ruling_date_source': scdb_exact | crs_case_date | crs_term_year_fallback).
- First-class OLRC annotation lag tracking ('b6_olrc_annotation_lag.csv') with exact
  'days_ruling_to_olrc_release' (to 2026-09-09) and 'days_ruling_to_audit' (to 2026-12-28).
- Orthogonal 'holding_scope' ('whole_section' vs 'severable_holding') + 'holding_scope_basis',
  'post_ruling_amended' (via <sourceCredit>), and 'crs_attribution_flag' (exposing CRS over-citations
  such as 8 U.S.C. 1101 in Schneider v. Rusk and 45 U.S.C. 701 in Railway Labor Executives' Ass'n v. Gibbons).
- Exact subsection eCFR hit table ('b6_exact_subsection_ecfr_hits.csv') with verbatim context excerpts.
- Skew-aware distribution statistics (total, nonzero, median, p90, max, top-5 share, and
  sensitivity excluding CRS-suspect rows) in 'b6_summary.json'.

Deterministic across PYTHONHASHSEED (no timing in JSON, explicit sort keys).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import re
import sqlite3
import sys
import time
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
CROSSREF_ROOT = REPO_ROOT.parent / "US-Federal-Code-CrossRef-Audit"
AUTH_ROOT = REPO_ROOT.parent / "US-Federal-Code-CFR-Authority-Audit"
sys.path.insert(0, str(CROSSREF_ROOT / "scripts"))

from audit_common import USC_SKIP_TAGS, find_usc_row, load_usc_index, norm_dash, norm_text, sorted_counter_items  # noqa: E402

NS = "{http://xml.house.gov/schemas/uslm/1.0}"
OLRC_RELEASE_DATE = dt.date(2026, 9, 9)
AUDIT_DATE = dt.date(2026, 12, 28)

SRC_ID_RE = re.compile(r"^/us/usc/t([0-9]+[a-zA-Z]?)/s([^/\s]+)$")
HREF_RE = re.compile(r"^/us/usc/t([0-9]+[a-zA-Z]?)/s([^/\s]+)(/.*)?$")
CRS_USC_LEAD_RE = re.compile(
    r"\b(\d{1,2})\s+U\.?\s*S\.?\s*(?:C\.?|Code)(?:\s+App\.?)?\s*(§+\s*|sec\.?\s*)?(\d+[a-zA-Z0-9-]*)((?:\([a-zA-Z0-9]+\))*)",
    re.I,
)
# Matches continuation items in "§§ 401, 403", "§§ 216(b), 630(b)", "§§ 608(a), (c), and (e)(1)"
CRS_CONT_SEC_RE = re.compile(
    r"^\s*(?:,\s*(?:and\s+)?|\s+and\s+)(\d+[a-zA-Z0-9-]*)((?:\([a-zA-Z0-9]+\))*)(?!\s*(?:Stat\.?|U\.?\s*S\.?\s*C|ed\.|Supp\.?))",
    re.I,
)
CRS_CONT_SUB_RE = re.compile(
    r"^\s*(?:,\s*(?:and\s+)?|\s+and\s+)((?:\([a-zA-Z0-9]+\))+)",
    re.I,
)
BODY_USC_RE = re.compile(
    r"\b(\d{1,2})\s+U\.?\s*S\.?\s*C\.?\s+(?:§+\s*|sec\.?\s+)?(\d+[a-zA-Z0-9-]*)((?:\([a-zA-Z0-9]+\))*)",
    re.I,
)
SUBSEC_IN_NOTE_RE = re.compile(
    r"\b(?:subsection|subsec\.?|par(?:agraph|\.)?)\s*(\([a-zA-Z0-9]+\)(?:\([a-zA-Z0-9]+\))*)",
    re.I,
)
FORMERLY_RE = re.compile(r"formerly\s+classified\s+to\s+section\s+([0-9a-zA-Z-]+)\s+of\s+Title\s+(\d+)", re.I)

MONTH_MAP = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}
FULL_DATE_RE = re.compile(
    r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t\.?|tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2}),?\s+(1[7-9]\d{2}|20\d{2})\b",
    re.I,
)
MDY_SLASH_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
YEAR_ONLY_RE = re.compile(r"\b(1[7-9]\d{2}|20\d{2})\b")
US_CITE_RE = re.compile(r"\b(\d+)\s+U\.S\.\s+(\d+)\b")

PARTIAL_HOLDING_RE = re.compile(
    r"\b(?:"
    r"a\s+provision\s+of|provisions?\s+of|certain\s+provisions?|"
    r"portion\s+of|part\s+of|clause\b|sentence\b|subsection\b|"
    r"paragraph\b|subparagraph\b|as\s+applied|in\s+part\b|"
    r"insofar\s+as|only\s+for|expatriat\w*|denationaliz\w*|naturalized\s+citizen|"
    r"death\s+penalty\s+provision|legislative\s+veto|one-house|"
    r"indecent|for-cause|removal\s+only|may\s+be\s+removed\s+only|"
    r"limiting\s+to|prohibiting\s+persons|requirement\s+that|"
    r"exception\b|exemption\b|second\s+sentence|last\s+sentence|"
    r"subdivision\b|item\b|amendment\b|amending\b|sovereign\s+immunity|"
    r"subjecting\s+states|non-consenting\s+states|take-title"
    r")\b",
    re.I,
)

# Explicit, narrow, documented CRS attribution flags (verified verbatim in raw CRS CSV + USLM XML).
CRS_ATTRIBUTION_SUSPECT: dict[tuple[str, str], str] = {
    ("8", "1101"): (
        "crs_overbroad_definitions_section: CRS Schneider v. Rusk row cites 'codified at 8 U.S.C. §§ 1101, 1484'; "
        "8 U.S.C. 1101 is the omnibus INA Definitions section, while INA § 352(a)(1) denationalization was "
        "codified at 8 U.S.C. 1484 (repealed by Pub. L. 95-432, § 2, Oct. 10, 1978, 92 Stat. 1046)."
    ),
    ("45", "701"): (
        "crs_mismatched_statute_citation: CRS Railway Labor Executives' Ass'n v. Gibbons row cites "
        "'45 U.S.C. § 701: Statutes governing bankruptcy of a single named debtor'; 45 U.S.C. 701 is "
        "the Regional Rail Reorganization Act declaration of policy (Pub. L. 93-236, 1974), whereas the "
        "Rock Island Act employee-protection statute is 45 U.S.C. 1001-1010 (sec. 1008 repealed Jan. 14, 1983)."
    ),
}

# Explicit, auditable holding-scope overrides with case citations (triaged after 4-engine multi-LLM audit).
# Format: (title, sec) -> (holding_scope, holding_subtype, scope_confidence, holding_scope_basis)
HOLDING_SCOPE_OVERRIDES: dict[tuple[str, str], tuple[str, str, str, str]] = {
    ("2", "901"): ("severable_holding", "subsection_or_clause", "high", "adjudicated:Bowsher_v_Synar_478_US_714_1986_struck_Comptroller_General_trigger_in_sec_251_fallback_operated"),
    ("8", "1101"): ("crs_suspect_attribution", "crs_attribution_suspect", "low", "crs_suspect:Schneider_v_Rusk_377_US_163_1964_struck_INA_352a1_codified_at_8_USC_1484_not_1101_definitions"),
    ("10", "1072"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:Frontiero_v_Richardson_411_US_677_1973_struck_only_asymmetric_dependency_proof_rule"),
    ("10", "1076"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:Frontiero_v_Richardson_411_US_677_1973_struck_only_asymmetric_dependency_proof_rule"),
    ("18", "48"): ("whole_section", "facial_section_strike", "high", "adjudicated:US_v_Stevens_559_US_460_2010_facial_overbreadth_no_severability_pre_rewrite_text"),
    ("18", "700"): ("whole_section", "facial_section_strike", "high", "adjudicated:US_v_Eichman_496_US_310_1990_Flag_Protection_Act_struck_in_toto"),
    ("18", "704"): ("severable_holding", "subsection_or_clause", "high", "adjudicated:US_v_Alvarez_567_US_709_2012_struck_false_claim_subsec_b_not_physical_medals_subsec_a"),
    ("21", "353a"): ("severable_holding", "subsection_or_clause", "medium", "adjudicated:Thompson_v_Western_States_535_US_357_2002_struck_advertising_clauses_SCOTUS_silent_on_severability"),
    ("22", "7631"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:AOSI_I_570_US_205_2013_invalid_as_applied_to_US_orgs_upheld_for_foreign_affiliates_AOSI_II_2020"),
    ("25", "2206"): ("severable_holding", "subsection_or_clause", "high", "adjudicated:Babbitt_v_Youpee_519_US_234_1997_struck_escheat_rule_former_ILCA_207_later_rewritten"),
    ("26", "7302"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:US_v_US_Coin_and_Currency_401_US_715_1971_as_applied_5th_Amend_defense_to_gambling_forfeiture"),
    ("34", "12361"): ("whole_section", "facial_section_strike", "medium", "adjudicated:US_v_Morrison_529_US_598_2000_VAWA_civil_remedy_struck_facially_OLRC_generic_note"),
    ("37", "401"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:Frontiero_v_Richardson_411_US_677_1973_struck_only_asymmetric_dependency_proof_rule"),
    ("37", "403"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:Frontiero_v_Richardson_411_US_677_1973_struck_only_asymmetric_dependency_proof_rule"),
    ("42", "12111"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:OLRC_cross_ref_to_12112_Garrett_531_US_356_2001_state_damages_immunity_only"),
    ("42", "1396c"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:NFIB_v_Sebelius_567_US_519_2012_remedial_limit_on_withdrawing_existing_Medicaid_funds_only"),
    ("42", "2021e"): ("severable_holding", "subsection_or_clause", "high", "adjudicated:OLRC_cross_ref_to_2021b_NY_v_US_505_US_144_1992_take_title_provision_only"),
    ("45", "701"): ("crs_suspect_attribution", "crs_attribution_suspect", "low", "crs_suspect:RLEA_v_Gibbons_455_US_457_1982_struck_Rock_Island_Act_not_45_USC_701_RRRA_policy_section"),
    ("47", "561"): ("whole_section", "facial_section_strike", "high", "adjudicated:US_v_Playboy_529_US_803_2000_Telecom_Act_sec_505_signal_bleed_struck_facially"),
    ("52", "30117"): ("whole_section", "facial_section_strike", "medium", "adjudicated:Davis_v_FEC_554_US_724_2008_BCRA_315A_Millionaires_Amendment_struck_OLRC_generic_note"),
    ("52", "30118"): ("severable_holding", "as_applied_or_remedial_limit", "high", "adjudicated:Citizens_United_558_US_310_2010_struck_corporate_independent_expenditures_not_direct_contributions"),
    ("52", "30126"): ("whole_section", "facial_section_strike", "medium", "adjudicated:McConnell_v_FEC_540_US_93_2003_BCRA_318_minor_contribution_ban_struck_OLRC_generic_note"),
}

PRECEDENT_OR_REWRITE_STATUS: dict[tuple[str, str], str] = {
    ("1", "7"): "post_ruling_rewritten_Pub_L_117_228_2022_12_13",
    ("18", "48"): "post_ruling_rewritten_Pub_L_111_294_2010_and_116_72_2019",
    ("18", "704"): "post_ruling_rewritten_Pub_L_113_12_2013_06_03",
    ("21", "353a"): "SCOTUS_silent_on_severability_9th_Cir_non_severable_below_DQSA_2013",
    ("22", "7631"): "narrowed_upheld_for_foreign_affiliates_AOSI_II_591_US_430_2020",
    ("28", "1930"): "subsec_a6B_amended_Pub_L_119_76_sec_4a_2026_02_06",
    ("29", "203"): "National_League_of_Cities_1976_overruled_by_Garcia_v_SAMTA_469_US_528_1985",
}


def parse_max_date(text: str, fallback_year: int | None = None) -> tuple[str, str]:
    """Return (latest ISO date 'YYYY-MM-DD' or 'YYYY', source_tag)."""
    best: tuple[int, int, int] | None = None
    for m in FULL_DATE_RE.finditer(text):
        mon = MONTH_MAP[m.group(1).lower().rstrip(".")]
        day = int(m.group(2))
        yr = int(m.group(3))
        if 1789 <= yr <= 2026 and 1 <= day <= 31:
            cand = (yr, mon, day)
            if best is None or cand > best:
                best = cand
    if best is not None:
        return f"{best[0]:04d}-{best[1]:02d}-{best[2]:02d}", "crs_case_date"
    yrs = [int(y) for y in YEAR_ONLY_RE.findall(text) if 1789 <= int(y) <= 2026]
    if yrs:
        return f"{max(yrs):04d}", "crs_case_year"
    if fallback_year and 1789 <= fallback_year <= 2026:
        return f"{fallback_year:04d}", "crs_term_year_fallback"
    return "", ""


def parse_iso_date_strict(s: str) -> dt.date | None:
    if len(s) == 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return dt.date.fromisoformat(s)
    return None


def date_tuple(iso_str: str, is_lower_bound: bool = True) -> tuple[int, int, int] | None:
    if not iso_str:
        return None
    parts = iso_str.split("-")
    yr = int(parts[0])
    if len(parts) == 3:
        return (yr, int(parts[1]), int(parts[2]))
    return (yr, 1, 1) if is_lower_bound else (yr, 12, 31)


def norm_case_tokens(name: str) -> set[str]:
    stop = {"v", "the", "of", "and", "in", "for", "et", "al", "inc", "co", "corp", "petitioner", "respondent", "secretary", "united", "states", "federal", "commission"}
    toks = re.findall(r"[a-z0-9]+", name.lower())
    return {t for t in toks if len(t) >= 3 and t not in stop}


def normalize_crs_cite(t_str: str, raw_s: str, sub: str) -> list[tuple[str, str, str]]:
    """Expand CRS abbreviated numeric ranges and fix known missing-paren typos."""
    s = norm_dash(raw_s).lower().rstrip(".,;:")
    if (t_str, s) == ("35", "271h"):
        return [(t_str, "271", "(h)")]
    mr = re.fullmatch(r"(\d+)-(\d+)", s)
    if mr and (t_str, s) in {("31", "462-63"), ("42", "12112-17"), ("45", "201-214"), ("49", "2451-61")}:
        a_str, b_str = mr.group(1), mr.group(2)
        lo = int(a_str)
        if len(b_str) < len(a_str):
            hi = int(a_str[:len(a_str) - len(b_str)] + b_str)
        else:
            hi = int(b_str)
        if 0 <= hi - lo <= 20:
            return [(t_str, str(n), sub) for n in range(lo, hi + 1)]
    return [(t_str, s, sub)]


def extract_crs_citations_from_desc(desc: str) -> tuple[list[tuple[str, str, list[str]]], list[str], bool]:
    """
    Parse U.S.C. citations from a CRS description, including '§§' comma-separated section lists
    and same-section subsection lists such as '18 U.S.C. §§ 608(a), (c), and (e)(1)'.
    Returns (list of (title, sec, [subs]), list of expansion/fix audit notes, is_app_flag).
    """
    is_app = bool(re.search(r"U\.?\s*S\.?\s*(?:C\.?|Code)\s+App", desc, re.I))
    results: list[tuple[str, str, list[str]]] = []
    fixes: list[str] = []

    for m in CRS_USC_LEAD_RE.finditer(desc):
        local = m.group(0)
        if re.search(r"\bApp\.?\b", local, re.I):
            continue
        t_str = m.group(1).lstrip("0") or "0"
        if int(t_str) < 1 or int(t_str) > 54:
            continue
        marker = m.group(2) or ""
        raw_s = m.group(3)
        sub0 = (m.group(4) or "").lower()
        normed = normalize_crs_cite(t_str, raw_s, sub0)
        if len(normed) > 1 or normed[0][1] != norm_dash(raw_s).lower().rstrip(".,;:"):
            fixes.append(f"{t_str}:{raw_s}{sub0} -> {[f'{a}:{b}{c}' for a, b, c in normed]}")
        for a, b, c in normed:
            results.append((a, b, [c] if c else []))

        # Only follow comma/and continuation lists when preceded by §§ (plural)
        if "§§" in marker and len(normed) == 1:
            pos = m.end()
            last_sec = normed[0][1]
            cont_items: list[str] = []
            while pos < len(desc):
                tail = desc[pos:]
                if tail.lstrip().startswith((";", ":", "—", "–")):
                    break
                if re.match(r"^\s*et\s+seq\b", tail, re.I):
                    break
                ms = CRS_CONT_SUB_RE.match(tail)
                if ms:
                    nxt_sub = ms.group(1).lower()
                    results.append((t_str, last_sec, [nxt_sub]))
                    cont_items.append(f"{t_str}:{last_sec}{nxt_sub}")
                    pos += ms.end()
                    continue
                mc = CRS_CONT_SEC_RE.match(tail)
                if mc:
                    raw_c = mc.group(1)
                    # Reject standalone 4-digit years only if not plausible section; here guard >0 and not "(19" parenthetical
                    if re.fullmatch(r"\d+", raw_c) and 1789 <= int(raw_c) <= 2030 and re.match(r"^\s*(?:ed\.|Stat\.?)", tail[mc.end():], re.I):
                        break
                    sub_c = (mc.group(2) or "").lower()
                    norm_c = normalize_crs_cite(t_str, raw_c, sub_c)
                    for a, b, c in norm_c:
                        results.append((a, b, [c] if c else []))
                        last_sec = b
                        cont_items.append(f"{a}:{b}{c}")
                    pos += mc.end()
                    continue
                break
            if cont_items:
                fixes.append(f"list_cont {t_str}:{normed[0][1]} += {cont_items}")
    return results, fixes, is_app


def classify_olrc_note_scope(note_text: str) -> tuple[str, str]:
    low = note_text.lower()
    m_sub = SUBSEC_IN_NOTE_RE.search(note_text)
    if m_sub:
        return "subsection_or_par_specific", m_sub.group(1)
    if "see note" in low and "set out under" in low:
        return "see_other_section_note", ""
    if "may be obsolete" in low:
        return "obsolete_note", ""
    if "certain provisions" in low or "as enacted by" in low or "amending this section" in low:
        return "certain_provisions_or_amendment", ""
    return "whole_section_or_act", ""


def extract_olrc_metadata(usc_dir: Path):
    """Extract ALL <note topic='constitutionality'> notes (no overwrite!) and latest <sourceCredit> dates."""
    notes_by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    notes_list = []
    credits_by_key: dict[tuple[str, str], str] = {}
    formerly_map: dict[tuple[str, str], list[str]] = defaultdict(list)

    for xf in sorted(usc_dir.glob("*.xml")):
        root = ET.parse(xf).getroot()

        def walk(el: ET.Element, enc_id: str = "", enc_st: str = ""):
            tag = el.tag.replace(NS, "")
            if tag == "section":
                cur_id = norm_dash((el.attrib.get("identifier") or enc_id).strip())
                cur_st = (el.attrib.get("status") or "operational").strip()
                first_id = cur_id.split()[0] if cur_id else ""
                ms = SRC_ID_RE.match(first_id)
                if ms:
                    key = (ms.group(1).lower(), ms.group(2).lower())
                    sc = el.find(f"{NS}sourceCredit")
                    if sc is not None:
                        sctxt = norm_text("".join(sc.itertext()))
                        dt_s, _ = parse_max_date(sctxt)
                        if dt_s and (key not in credits_by_key or dt_s > credits_by_key[key]):
                            credits_by_key[key] = dt_s
            else:
                cur_id, cur_st = enc_id, enc_st

            if tag == "note" and el.attrib.get("topic", "").lower() == "constitutionality":
                ntxt = norm_text("".join(el.itertext()))
                if ntxt.lower().startswith("constitutionality"):
                    ntxt = ntxt[len("Constitutionality"):].lstrip(" :.-")
                first_id = cur_id.split()[0] if cur_id else ""
                ms = SRC_ID_RE.match(first_id)
                t_str, s_str = (ms.group(1).lower(), ms.group(2).lower()) if ms else ("", "")
                scope, sub_ref = classify_olrc_note_scope(ntxt)
                rec = {
                    "source_file": xf.name,
                    "identifier": cur_id,
                    "usc_title": t_str,
                    "usc_sec": s_str,
                    "status": cur_st,
                    "note_scope": scope,
                    "sub_ref": sub_ref,
                    "note_text": ntxt[:600],
                }
                notes_list.append(rec)
                if t_str and s_str:
                    notes_by_key[(t_str, s_str)].append(rec)
                    mf = FORMERLY_RE.search(ntxt)
                    if mf:
                        old_key = (mf.group(2).lstrip("0") or "0", mf.group(1).lower())
                        dest = f"{t_str}:{s_str}"
                        if dest not in formerly_map[old_key]:
                            formerly_map[old_key].append(dest)
            for ch in el:
                walk(ch, cur_id, cur_st)

        walk(root)
        root.clear()

    notes_list.sort(key=lambda r: (r["usc_title"], r["usc_sec"], r["identifier"]))
    # Build deterministic merged dict preserving ALL notes per key
    merged_by_key: dict[tuple[str, str], dict] = {}
    for k, recs in notes_by_key.items():
        merged_by_key[k] = {
            "source_file": recs[0]["source_file"],
            "identifier": recs[0]["identifier"],
            "usc_title": k[0],
            "usc_sec": k[1],
            "status": recs[0]["status"],
            "note_count": len(recs),
            "note_scope": recs[0]["note_scope"] if len(recs) == 1 else ";".join(sorted({r["note_scope"] for r in recs})),
            "sub_ref": "; ".join(sorted({r["sub_ref"] for r in recs if r["sub_ref"]})),
            "note_text": " | ".join(r["note_text"] for r in recs)[:800],
        }
    return notes_list, merged_by_key, credits_by_key, formerly_map


def extract_scdb_unconstitutional(ext_dir: Path):
    with zipfile.ZipFile(ext_dir / "SCDB_2026_01_caseCentered_Citation.csv.zip") as zf:
        with zf.open(zf.namelist()[0]) as fh:
            crows = list(csv.DictReader(io.TextIOWrapper(fh, encoding="latin-1")))
    fed_cases = [r for r in crows if r.get("declarationUncon") == "2"]
    fed_cases.sort(key=lambda r: (r["term"], r["docket"], r["caseId"]))

    lp_by_case = defaultdict(list)
    with zipfile.ZipFile(ext_dir / "SCDB_2026_01_caseCentered_LegalProvision.csv.zip") as zf:
        with zf.open(zf.namelist()[0]) as fh:
            for r in csv.DictReader(io.TextIOWrapper(fh, encoding="latin-1")):
                if r.get("declarationUncon") == "2":
                    lp_by_case[r["caseId"]].append(f"lawType={r['lawType']}|lawSupp={r['lawSupp']}|auth={r['authorityDecision1']}")

    by_us_cite: dict[str, str] = {}
    by_term_list: dict[str, list[dict]] = defaultdict(list)
    out = []
    for r in fed_cases:
        provs = "; ".join(sorted(set(lp_by_case.get(r["caseId"], []))))
        iso_dt = ""
        mm = MDY_SLASH_RE.match(r["dateDecision"].strip())
        if mm:
            iso_dt = f"{int(mm.group(3)):04d}-{int(mm.group(1)):02d}-{int(mm.group(2)):02d}"
        if r["usCite"].strip() and iso_dt:
            mc = US_CITE_RE.search(r["usCite"])
            if mc:
                by_us_cite[f"{mc.group(1)} U.S. {mc.group(2)}"] = iso_dt
        if iso_dt:
            by_term_list[r["term"].strip()].append({
                "iso_date": iso_dt,
                "docket": r["docket"].strip(),
                "tokens": norm_case_tokens(r["caseName"]),
                "caseName": r["caseName"],
            })
        out.append([
            r["caseId"], r["term"], r["dateDecision"], iso_dt, r["usCite"], r["sctCite"], r["docket"],
            r["caseName"], r["majVotes"], r["minVotes"], r["issueArea"], r["decisionDirection"], provs,
        ])
    return out, len(crows), by_us_cite, by_term_list


def lookup_scdb_date(term_str: str, case_str: str, scdb_by_cite: dict[str, str], scdb_by_term: dict[str, list[dict]]) -> str:
    mc = US_CITE_RE.search(case_str)
    if mc:
        hit = scdb_by_cite.get(f"{mc.group(1)} U.S. {mc.group(2)}")
        if hit:
            return hit
    cands = scdb_by_term.get(term_str.strip(), [])
    if not cands:
        return ""
    md = re.search(r"\bNo\.\s*([0-9]+-[0-9]+)\b", case_str, re.I)
    if md:
        for c in cands:
            if c["docket"] == md.group(1):
                return c["iso_date"]
    crs_toks = norm_case_tokens(re.sub(r",.*$", "", case_str))
    if not crs_toks:
        return ""
    best = None
    for c in cands:
        if not c["tokens"]:
            continue
        inter = len(crs_toks & c["tokens"])
        score = inter / max(1, min(len(crs_toks), len(c["tokens"])))
        if inter >= 2 and score >= 0.75:
            if best is None or (score, inter) > (best[0], best[1]):
                best = (score, inter, c["iso_date"])
    return best[2] if best else ""


def parse_crs_federal(crs_csv: Path, scdb_by_cite: dict[str, str], scdb_by_term: dict[str, list[dict]]):
    with crs_csv.open(encoding="utf-8-sig", newline="") as f:
        all_rows = list(csv.DictReader(f))
    fed_col = next(c for c in all_rows[0].keys() if "Federal" in c)
    term_col = next(c for c in all_rows[0].keys() if "Term" in c)
    auth_col = next(c for c in all_rows[0].keys() if "Author" in c)
    subj_col = next(c for c in all_rows[0].keys() if "Subject" in c)
    desc_col = next(c for c in all_rows[0].keys() if "Description" in c)
    prov_col = next(c for c in all_rows[0].keys() if "Constitutional Provision" in c)
    clause_col = next(c for c in all_rows[0].keys() if "Constitutional Clause" in c)

    fed_rows = [r for r in all_rows if "federal" in r[fed_col].lower()]
    fed_rows.sort(key=lambda r: (r[term_col], r["Case"], r[desc_col][:40]))

    crs_case_rows = []
    crs_usc_pairs = []
    expanded_fixes = []
    date_src_counts = Counter()

    for r in fed_rows:
        term_str = r[term_col].strip()
        case_str = r["Case"].strip()
        desc = norm_text(r[desc_col])

        scdb_dt = lookup_scdb_date(term_str, case_str, scdb_by_cite, scdb_by_term)
        if scdb_dt:
            ruling_date, ruling_dt_src = scdb_dt, "scdb_exact"
        else:
            ruling_fb_year = int(term_str) + 1 if term_str.isdigit() else None
            ruling_date, ruling_dt_src = parse_max_date(case_str, fallback_year=ruling_fb_year)
        date_src_counts[ruling_dt_src] += 1

        raw_cites, row_fixes, is_app = extract_crs_citations_from_desc(desc)
        expanded_fixes.extend(row_fixes)

        dedup: dict[tuple[str, str], set[str]] = defaultdict(set)
        for t_str, s_str, subs in raw_cites:
            dedup[(t_str, s_str)].update(sub for sub in subs if sub)

        cite_str = "; ".join(
            f"{t}:{s}{''.join(sorted(subs)) if len(subs) <= 1 else '[' + ','.join(sorted(subs)) + ']'}"
            for (t, s), subs in sorted(dedup.items())
        )
        crs_case_rows.append([
            term_str, case_str, r[fed_col].strip(), r[auth_col].strip(), r[subj_col].strip(),
            r[prov_col].strip(), r[clause_col].strip(), ruling_date, ruling_dt_src,
            len(dedup), cite_str, int(is_app and not dedup), desc[:500],
        ])
        for (t_str, s_str), subs in sorted(dedup.items()):
            crs_usc_pairs.append({
                "term": term_str,
                "case": case_str,
                "ruling_date": ruling_date,
                "ruling_date_source": ruling_dt_src,
                "usc_title": t_str,
                "usc_sec": s_str,
                "crs_subsecs": sorted(subs),
                "desc": desc[:400],
            })
    return len(all_rows), len(fed_rows), crs_case_rows, crs_usc_pairs, sorted(set(expanded_fixes)), date_src_counts


def classify_holding_scope(key: tuple[str, str], crs_list: list[dict], olrc_rec: dict | None, usc_status: str) -> tuple[str, str, str, str]:
    if key in HOLDING_SCOPE_OVERRIDES:
        return HOLDING_SCOPE_OVERRIDES[key]
    if usc_status != "operational":
        if any(p["crs_subsecs"] for p in crs_list):
            return "severable_holding", "subsection_or_clause", "medium", "crs_subsection_cited"
        return "unspecified_non_operational", "unspecified_non_operational", "low", "non_operational_status_in_usc"
    if any(p["crs_subsecs"] for p in crs_list):
        return "severable_holding", "subsection_or_clause", "medium", "crs_subsection_cited"
    if olrc_rec is not None:
        scopes = set(olrc_rec["note_scope"].split(";"))
        if "subsection_or_par_specific" in scopes:
            return "severable_holding", "subsection_or_clause", "medium", "olrc_subsection_or_par_specific"
        if scopes & {"certain_provisions_or_amendment", "see_other_section_note"}:
            return "severable_holding", "subsection_or_clause", "medium", f"olrc_{sorted(scopes)[0]}"
    if crs_list:
        joined = " ".join(p["desc"] for p in crs_list)
        if PARTIAL_HOLDING_RE.search(joined):
            return "severable_holding", "subsection_or_clause", "medium", "crs_partial_holding_language"
        return "whole_section", "facial_section_strike", "low", "default_no_partial_cue_unadjudicated"
    if olrc_rec is not None:
        return "whole_section", "facial_section_strike", "low", f"olrc_{olrc_rec['note_scope']}_unadjudicated"
    return "whole_section", "facial_section_strike", "low", "default_unadjudicated"


def count_usc_internal_refs(usc_dir: Path, targets: set[tuple[str, str]]):
    counts = Counter()
    examples: dict[tuple[str, str], list[str]] = defaultdict(list)
    for xf in sorted(usc_dir.glob("*.xml")):
        root = ET.parse(xf).getroot()
        for sec in root.iter(f"{NS}section"):
            if sec.attrib.get("status"):
                continue
            ident = norm_dash((sec.attrib.get("identifier") or "").strip()).split()[0] if sec.attrib.get("identifier") else ""
            ms = SRC_ID_RE.match(ident)
            if not ms:
                continue
            src_label = f"{ms.group(1)}:{ms.group(2)}"

            def walk(el: ET.Element):
                tag = el.tag.replace(NS, "")
                if tag in USC_SKIP_TAGS:
                    return
                if tag == "ref":
                    href = norm_dash(el.attrib.get("href", ""))
                    mh = HREF_RE.match(href)
                    if mh:
                        key = (mh.group(1).lower(), mh.group(2).lower())
                        if key in targets and src_label != f"{key[0]}:{key[1]}":
                            counts[key] += 1
                            if len(examples[key]) < 5 and src_label not in examples[key]:
                                examples[key].append(src_label)
                for ch in el:
                    walk(ch)

            walk(sec)
        root.clear()
    return counts, examples


def count_ecfr_refs(
    ecfr_db: Path,
    ecfr_dir: Path,
    targets: set[tuple[str, str]],
    sub_refs: dict[tuple[str, str], set[str]],
    usc_status_by_key: dict[tuple[str, str], str],
    crs_cases_by_key: dict[tuple[str, str], str],
):
    auth_counts = Counter()
    auth_sub_counts = Counter()
    auth_examples: dict[tuple[str, str], list[str]] = defaultdict(list)
    exact_hit_rows = []

    for xf in sorted(ecfr_dir.glob("ECFR-title*.xml"), key=lambda p: int(re.search(r"title(\d+)", p.name).group(1))):
        tnum = int(re.search(r"title(\d+)", xf.name).group(1))
        root = ET.parse(xf).getroot()
        for pt in root.iter("DIV5"):
            if pt.attrib.get("TYPE") != "PART":
                continue
            hd_el = pt.find("HEAD")
            hd = norm_text("".join(hd_el.itertext())) if hd_el is not None else ""
            if re.search(r"\[?\breserved\b\]?", hd, re.I) and len(pt.findall(".//DIV8")) == 0:
                continue
            auth_el = pt.find("AUTH")
            if auth_el is None:
                continue
            atxt = norm_text("".join(auth_el.itertext()))
            pn = pt.attrib.get("N", "")
            seen_in_pt = set()
            seen_sub_in_pt = set()
            for m in BODY_USC_RE.finditer(atxt):
                key = (m.group(1).lstrip("0") or "0", m.group(2).lower().rstrip(".,;:"))
                if key not in targets:
                    continue
                sub = (m.group(3) or "").lower()
                if key not in seen_in_pt:
                    seen_in_pt.add(key)
                    auth_counts[key] += 1
                    lbl = f"{tnum} CFR {pn}"
                    if len(auth_examples[key]) < 5 and lbl not in auth_examples[key]:
                        auth_examples[key].append(lbl)
                wants = sub_refs.get(key)
                if wants and key not in seen_sub_in_pt:
                    matched = sorted(w for w in wants if w and sub.startswith(w))
                    if matched:
                        seen_sub_in_pt.add(key)
                        auth_sub_counts[key] += 1
                        exact_hit_rows.append([
                            key[0], key[1], matched[0], usc_status_by_key.get(key, ""),
                            "div5_auth", f"{tnum} CFR Part {pn}", m.group(0),
                            atxt[max(0, m.start() - 60):m.end() + 120],
                            crs_cases_by_key.get(key, "")[:200],
                        ])
        root.clear()

    body_counts = Counter()
    body_sub_counts = Counter()
    body_examples: dict[tuple[str, str], list[str]] = defaultdict(list)
    con = sqlite3.connect(ecfr_db)
    for tnum, xml_n, body in con.execute(
        "SELECT title, xml_n, body_text FROM sections WHERE is_reserved = 0 AND body_text != '' ORDER BY title, ord"
    ):
        if "U.S.C" not in body and "USC" not in body and "u.s.c" not in body:
            continue
        seen_in_sec = set()
        seen_sub_in_sec = set()
        for m in BODY_USC_RE.finditer(body):
            key = (m.group(1).lstrip("0") or "0", m.group(2).lower().rstrip(".,;:"))
            if key not in targets:
                continue
            if re.match(r"^\s*,?\s*(?:notes?|nt\.?)\b", body[m.end():m.end() + 15], re.I):
                continue
            sub = (m.group(3) or "").lower()
            if key not in seen_in_sec:
                seen_in_sec.add(key)
                body_counts[key] += 1
                lbl = f"{tnum} CFR {xml_n}"
                if len(body_examples[key]) < 5 and lbl not in body_examples[key]:
                    body_examples[key].append(lbl)
            wants = sub_refs.get(key)
            if wants and key not in seen_sub_in_sec:
                matched = sorted(w for w in wants if w and sub.startswith(w))
                if matched:
                    seen_sub_in_sec.add(key)
                    body_sub_counts[key] += 1
                    excerpt = norm_text(body[max(0, m.start() - 70):m.end() + 110])
                    exact_hit_rows.append([
                        key[0], key[1], matched[0], usc_status_by_key.get(key, ""),
                        "div8_body", f"{tnum} CFR {xml_n}", m.group(0), excerpt,
                        crs_cases_by_key.get(key, "")[:200],
                    ])
    con.close()
    exact_hit_rows.sort(key=lambda r: (int(r[0]), r[1], r[4], r[5]))
    return auth_counts, auth_sub_counts, auth_examples, body_counts, body_sub_counts, body_examples, exact_hit_rows


def dist_stats(rows: list[dict], col: str) -> dict:
    vals = sorted(r[col] for r in rows)
    n = len(vals)
    if n == 0:
        return {"n": 0, "total": 0, "nonzero": 0, "median": 0, "p90": 0, "max": 0, "top5_sum": 0, "top5_share_pct": 0.0, "top5": []}
    med = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    tot = sum(vals)
    top5 = sorted(rows, key=lambda r: (-r[col], int(r["usc_title"]), r["usc_sec"]))[:5]
    t5_sum = sum(r[col] for r in top5)
    return {
        "n": n,
        "total": tot,
        "nonzero": sum(1 for v in vals if v > 0),
        "median": med,
        "p90": vals[min(n - 1, int(0.9 * n))],
        "max": vals[-1],
        "top5_sum": t5_sum,
        "top5_share_pct": round(100.0 * t5_sum / tot, 1) if tot else 0.0,
        "top5": [[f"{r['usc_title']}:{r['usc_sec']}", r[col]] for r in top5],
    }


def write_csv(path: Path, headers: list[str], rows: list[list]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(headers)
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=None)
    args = ap.parse_args()

    t0 = time.time()
    ext_dir = REPO_ROOT / "data" / "ext_raw"
    out_dir = Path(args.out_dir) if args.out_dir else (REPO_ROOT / "results")
    out_dir.mkdir(parents=True, exist_ok=True)
    usc_dir = AUTH_ROOT / "data" / "raw" / "usc_xml"
    ecfr_dir = AUTH_ROOT / "data" / "raw" / "ecfr_xml"
    usc_db = AUTH_ROOT / "intermediate" / "usc_index_v2.sqlite"
    ecfr_db = CROSSREF_ROOT / "intermediate" / "ecfr_index.sqlite"

    by_key, spans = load_usc_index(usc_db)
    olrc_notes, olrc_by_key, credits_by_key, formerly_map = extract_olrc_metadata(usc_dir)
    scdb_rows, scdb_total_cases, scdb_by_cite, scdb_by_term = extract_scdb_unconstitutional(ext_dir)
    crs_total, crs_fed_total, crs_case_rows, crs_usc_pairs, expanded_fixes, date_src_counts = parse_crs_federal(
        ext_dir / "crs_unconstitutional_laws.csv", scdb_by_cite, scdb_by_term
    )

    crs_by_key: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for p in crs_usc_pairs:
        crs_by_key[(p["usc_title"], p["usc_sec"])].append(p)

    all_keys = sorted(
        set(olrc_by_key.keys()) | set(crs_by_key.keys()),
        key=lambda k: (int(re.match(r"\d+", k[0]).group(0)), k[0], k[1]),
    )
    targets = set(all_keys)
    sub_refs: dict[tuple[str, str], set[str]] = defaultdict(set)
    usc_status_by_key: dict[tuple[str, str], str] = {}
    crs_cases_by_key: dict[tuple[str, str], str] = {}

    for k in all_keys:
        olrc_rec = olrc_by_key.get(k)
        if olrc_rec is not None:
            usc_status_by_key[k] = olrc_rec["status"]
            if olrc_rec["sub_ref"]:
                for sr in olrc_rec["sub_ref"].split(";"):
                    if sr.strip():
                        sub_refs[k].add(sr.strip().lower())
        else:
            hit = find_usc_row(k[0], k[1], by_key, spans)
            usc_status_by_key[k] = hit["status"] if hit else "missing"
        crs_list = crs_by_key.get(k, [])
        crs_cases_by_key[k] = "; ".join(sorted({f"{p['term']} {p['case']}" for p in crs_list}))
        for p in crs_list:
            for s in p["crs_subsecs"]:
                sub_refs[k].add(s.lower())

    usc_cnt, usc_ex = count_usc_internal_refs(usc_dir, targets)
    auth_cnt, auth_sub_cnt, auth_ex, body_cnt, body_sub_cnt, body_ex, exact_hit_rows = count_ecfr_refs(
        ecfr_db, ecfr_dir, targets, sub_refs, usc_status_by_key, crs_cases_by_key
    )

    union_rows = []
    gap_rows = []
    lag_rows = []
    op_stat_rows: list[dict] = []
    source_flag_counts = Counter()
    op_status_counts = Counter()
    holding_scope_counts = Counter()
    post_amended_counts = Counter()
    lag_class_counts = Counter()
    cascade_by_scope = defaultdict(lambda: {"sections": 0, "auth": 0, "body": 0, "usc": 0})
    cascade_unamended_op = {"sections": 0, "auth": 0, "body": 0, "usc": 0}
    cascade_unamended_whole = {"sections": 0, "auth": 0, "body": 0, "usc": 0}
    cascade_unamended_whole_clean = {"sections": 0, "auth": 0, "body": 0, "usc": 0}

    for k in all_keys:
        t_str, s_str = k
        olrc_rec = olrc_by_key.get(k)
        crs_list = crs_by_key.get(k, [])
        in_olrc = int(olrc_rec is not None)
        in_crs = int(len(crs_list) > 0)
        src_flag = "both_crs_and_olrc" if (in_olrc and in_crs) else ("crs_only_no_olrc_note" if in_crs else "olrc_note_only")
        source_flag_counts[src_flag] += 1

        usc_status = usc_status_by_key[k]
        op_status_counts[(src_flag, usc_status)] += 1

        holding_scope, holding_subtype, scope_conf, scope_basis = classify_holding_scope(k, crs_list, olrc_rec, usc_status)
        holding_scope_counts[(usc_status, holding_scope)] += 1
        prec_status = PRECEDENT_OR_REWRITE_STATUS.get(k, "")

        attr_note = CRS_ATTRIBUTION_SUSPECT.get(k, "")
        attr_flag = "suspect_overbroad_or_mismatched" if attr_note else "ok"
        dest_hint = "; ".join(sorted(formerly_map.get(k, [])))

        credit_dt = credits_by_key.get(k, "")
        latest_ruling_dt = ""
        latest_ruling_src = ""
        if crs_list:
            best_p = max(crs_list, key=lambda p: (date_tuple(p["ruling_date"], False) or (0, 0, 0), p["case"]))
            latest_ruling_dt = best_p["ruling_date"]
            latest_ruling_src = best_p["ruling_date_source"]

        exact_dt = parse_iso_date_strict(latest_ruling_dt)
        days_to_olrc = (OLRC_RELEASE_DATE - exact_dt).days if exact_dt else ""
        days_to_audit = (AUDIT_DATE - exact_dt).days if exact_dt else ""
        approx_yrs = round(OLRC_RELEASE_DATE.year - int(latest_ruling_dt[:4]), 1) if (not exact_dt and latest_ruling_dt) else ""

        post_amended = 0
        if credit_dt and latest_ruling_dt:
            ct = date_tuple(credit_dt, is_lower_bound=True)
            rt = date_tuple(latest_ruling_dt, is_lower_bound=False)
            if ct and rt and ct > rt:
                post_amended = 1
        post_amended_counts[(usc_status, post_amended)] += 1

        # Neutral OLRC editorial-note presence taxonomy (notes are discretionary pointers to constitution.congress.gov)
        if usc_status != "operational":
            lag_class = "not_operational"
        elif in_crs and not in_olrc:
            lag_class = "no_olrc_note_post_ruling_amended" if post_amended else "no_olrc_note_unamended_active"
        elif in_crs and in_olrc and latest_ruling_dt >= "2022" and olrc_rec["note_scope"] == "certain_provisions_or_amendment" and not olrc_rec["sub_ref"]:
            lag_class = "generic_olrc_note_no_subsec_ref"
        elif in_olrc:
            lag_class = "olrc_note_present"
        else:
            lag_class = "other"
        lag_class_counts[lag_class] += 1

        ac = auth_cnt.get(k, 0)
        asc = auth_sub_cnt.get(k, 0)
        bc = body_cnt.get(k, 0)
        bsc = body_sub_cnt.get(k, 0)
        uc = usc_cnt.get(k, 0)

        if usc_status == "operational":
            op_stat_rows.append({
                "usc_title": t_str,
                "usc_sec": s_str,
                "attr_flag": attr_flag,
                "ecfr_div5_auth_parts": ac,
                "ecfr_div8_body_secs": bc,
                "usc_internal_op_refs": uc,
            })
            cascade_by_scope[holding_scope]["sections"] += 1
            cascade_by_scope[holding_scope]["auth"] += ac
            cascade_by_scope[holding_scope]["body"] += bc
            cascade_by_scope[holding_scope]["usc"] += uc
            if post_amended == 0:
                cascade_unamended_op["sections"] += 1
                cascade_unamended_op["auth"] += ac
                cascade_unamended_op["body"] += bc
                cascade_unamended_op["usc"] += uc
                if holding_scope == "whole_section":
                    cascade_unamended_whole["sections"] += 1
                    cascade_unamended_whole["auth"] += ac
                    cascade_unamended_whole["body"] += bc
                    cascade_unamended_whole["usc"] += uc
                    if attr_flag == "ok":
                        cascade_unamended_whole_clean["sections"] += 1
                        cascade_unamended_whole_clean["auth"] += ac
                        cascade_unamended_whole_clean["body"] += bc
                        cascade_unamended_whole_clean["usc"] += uc

        crs_cases = crs_cases_by_key[k]
        crs_subs = "; ".join(sorted({s for p in crs_list for s in p["crs_subsecs"]}))
        olrc_scope = olrc_rec["note_scope"] if olrc_rec else ""
        olrc_sub = olrc_rec["sub_ref"] if olrc_rec else ""
        olrc_cnt = olrc_rec["note_count"] if olrc_rec else 0
        olrc_txt = olrc_rec["note_text"] if olrc_rec else ""

        row = [
            t_str, s_str, usc_status, src_flag, in_crs, in_olrc, olrc_cnt,
            holding_scope, holding_subtype, scope_conf, scope_basis, prec_status,
            attr_flag, attr_note, dest_hint,
            post_amended, latest_ruling_dt, latest_ruling_src,
            days_to_olrc, days_to_audit, approx_yrs, lag_class,
            credit_dt, olrc_scope, olrc_sub, crs_subs,
            ac, asc, "; ".join(auth_ex.get(k, [])),
            bc, bsc, "; ".join(body_ex.get(k, [])),
            uc, "; ".join(usc_ex.get(k, [])),
            crs_cases[:400], olrc_txt[:400],
        ]
        union_rows.append(row)
        if src_flag == "crs_only_no_olrc_note" and usc_status == "operational":
            gap_rows.append(row)
        if lag_class in ("no_olrc_note_unamended_active", "no_olrc_note_post_ruling_amended", "generic_olrc_note_no_subsec_ref"):
            lag_rows.append([
                t_str, s_str, lag_class, holding_scope, holding_subtype, scope_conf, prec_status,
                attr_flag, post_amended,
                latest_ruling_dt, latest_ruling_src, days_to_olrc, days_to_audit, approx_yrs,
                credit_dt, crs_subs, olrc_scope, ac, asc, bc, bsc, uc, crs_cases[:300],
            ])

    # Sort lag rows by class priority then exact days desc
    class_rank = {"no_olrc_note_unamended_active": 0, "no_olrc_note_post_ruling_amended": 1, "generic_olrc_note_no_subsec_ref": 2}
    lag_rows.sort(key=lambda r: (class_rank[r[2]], -(r[11] if isinstance(r[11], int) else -1), int(r[0]), r[1]))

    scdb_by_decade = Counter((int(r[1]) // 10) * 10 for r in scdb_rows)

    headers_union = [
        "usc_title", "usc_sec", "usc_status", "source_coverage", "in_crs", "in_olrc_note", "olrc_note_count",
        "holding_scope", "holding_subtype", "scope_confidence", "holding_scope_basis", "precedent_or_rewrite_status",
        "crs_attribution_flag", "crs_attribution_note", "transferred_successor_hint",
        "post_ruling_amended", "latest_crs_ruling_date", "ruling_date_source",
        "days_ruling_to_olrc_release_2026_09_09", "days_ruling_to_audit_2026_12_28", "approx_years_to_olrc_release",
        "olrc_annotation_lag_class", "latest_source_credit_date",
        "olrc_note_scope", "olrc_noted_subsec", "crs_noted_subsecs",
        "ecfr_div5_auth_parts", "ecfr_div5_auth_exact_subsec", "ecfr_auth_examples",
        "ecfr_div8_body_secs", "ecfr_div8_body_exact_subsec", "ecfr_body_examples",
        "usc_internal_op_refs", "usc_ref_examples", "crs_cases", "olrc_note_text",
    ]
    write_csv(out_dir / "b6_reconciled_usc_matrix.csv", headers_union, union_rows)
    write_csv(out_dir / "b6_crs_operational_missing_olrc_note.csv", headers_union, gap_rows)
    write_csv(
        out_dir / "b6_olrc_annotation_lag.csv",
        [
            "usc_title", "usc_sec", "olrc_annotation_lag_class", "holding_scope", "holding_subtype", "scope_confidence", "precedent_or_rewrite_status",
            "crs_attribution_flag", "post_ruling_amended", "latest_ruling_date", "ruling_date_source",
            "days_ruling_to_olrc_release_2026_09_09", "days_ruling_to_audit_2026_12_28", "approx_years_to_olrc_release",
            "latest_source_credit_date", "crs_noted_subsecs", "olrc_note_scope",
            "ecfr_div5_auth_parts", "ecfr_div5_auth_exact_subsec", "ecfr_div8_body_secs", "ecfr_div8_body_exact_subsec",
            "usc_internal_op_refs", "crs_cases",
        ],
        lag_rows,
    )
    write_csv(
        out_dir / "b6_exact_subsection_ecfr_hits.csv",
        ["usc_title", "usc_sec", "matched_subsec", "usc_status", "ecfr_location", "ecfr_cite", "matched_text", "context_excerpt", "crs_cases"],
        exact_hit_rows,
    )
    write_csv(
        out_dir / "b6_crs_federal_172_cases.csv",
        ["term", "case", "fed_scope", "author", "subject", "const_provision", "const_clause", "ruling_date", "ruling_date_source", "usc_cite_count", "usc_cites", "usc_app_only", "description"],
        crs_case_rows,
    )
    write_csv(
        out_dir / "b6_scdb_acts_of_congress_unconstitutional.csv",
        ["caseId", "term", "dateDecision", "isoDateDecision", "usCite", "sctCite", "docket", "caseName", "majVotes", "minVotes", "issueArea", "decisionDirection", "legal_provisions"],
        scdb_rows,
    )

    # Deterministic positive, negative, and decoy verification controls
    row_by_key = {(r[0], r[1]): dict(zip(headers_union, r)) for r in union_rows}
    neg_controls = [("5", "301"), ("5", "552"), ("5", "706"), ("18", "1001"), ("26", "1"), ("42", "1983"), ("42", "7401"), ("44", "3512"), ("49", "101"), ("50", "1701")]
    controls = {
        "positive_whole_section": all(row_by_key[k]["holding_scope"] == "whole_section" for k in [("18", "700"), ("47", "561")]),
        "positive_severable": all(row_by_key[k]["holding_scope"] == "severable_holding" for k in [("15", "41"), ("47", "223"), ("18", "1201"), ("22", "7631"), ("52", "30116")]),
        "negative_unrelated_absent": all(k not in row_by_key for k in neg_controls),
        "decoy_crs_typo_35_271h_normalized": "(h)" in row_by_key[("35", "271")]["crs_noted_subsecs"],
        "decoy_crs_suspect_isolated": all(row_by_key[k]["holding_scope"] == "crs_suspect_attribution" for k in [("8", "1101"), ("45", "701")]),
        "decoy_post_ruling_amended_caught": all(row_by_key[k]["post_ruling_amended"] == 1 for k in [("1", "7"), ("18", "48"), ("18", "704"), ("28", "1930")]),
        "decoy_overruled_garcia_noted": "Garcia" in row_by_key[("29", "203")]["precedent_or_rewrite_status"],
    }
    assert all(controls.values()), f"Verification control failed: {controls}"

    clean_op_stat_rows = [r for r in op_stat_rows if r["attr_flag"] == "ok"]
    summary = {
        "olrc_release_point": "119-154",
        "olrc_release_generated_at": "2026-09-09T11:00:02",
        "olrc_release_date": OLRC_RELEASE_DATE.isoformat(),
        "audit_date": AUDIT_DATE.isoformat(),
        "olrc_note_disclaimer": (
            "OLRC <note topic='constitutionality'> elements are discretionary editorial pointers to constitution.congress.gov "
            "and rarely name individual cases. Absence of a note is measured neutrally and is not a claim of invalidity or editorial error."
        ),
        "amended_semantics": (
            "post_ruling_amended=1 means the section's latest <sourceCredit> date postdates the latest CRS ruling date; "
            "it does NOT by itself prove the invalidated clause was repealed or cured (except where verified in precedent_or_rewrite_status)."
        ),
        "crs_total_rows": crs_total,
        "crs_federal_rows": crs_fed_total,
        "crs_ruling_date_sources": sorted_counter_items(date_src_counts),
        "crs_normalization_fixes": expanded_fixes,
        "crs_unique_usc_sections": len(crs_by_key),
        "olrc_constitutionality_notes_total": len(olrc_notes),
        "olrc_unique_usc_sections": len(olrc_by_key),
        "union_unique_usc_sections": len(all_keys),
        "source_coverage_counts": sorted_counter_items(source_flag_counts),
        "coverage_by_usc_status": [[k[0], k[1], v] for k, v in sorted(op_status_counts.items(), key=lambda kv: (-kv[1], kv[0]))],
        "crs_operational_missing_olrc_note_count": len(gap_rows),
        "olrc_annotation_lag_class_counts": sorted_counter_items(lag_class_counts),
        "olrc_annotation_lag_table_rows": len(lag_rows),
        "crs_attribution_suspect_sections": sorted(f"{t}:{s}" for t, s in CRS_ATTRIBUTION_SUSPECT),
        "holding_scope_by_status": [[k[0], k[1], v] for k, v in sorted(holding_scope_counts.items(), key=lambda kv: (-kv[1], kv[0]))],
        "holding_scope_overrides_applied": sorted(f"{t}:{s}" for t, s in HOLDING_SCOPE_OVERRIDES),
        "precedent_or_rewrite_notes_applied": sorted(f"{t}:{s}" for t, s in PRECEDENT_OR_REWRITE_STATUS),
        "post_ruling_amended_by_status": [[k[0], k[1], v] for k, v in sorted(post_amended_counts.items(), key=lambda kv: (-kv[1], kv[0]))],
        "exact_subsection_ecfr_hit_rows": len(exact_hit_rows),
        "verification_controls": controls,
        "operational_cascade_by_holding_scope": {k: cascade_by_scope[k] for k in sorted(cascade_by_scope)},
        "operational_cascade_unamended_only": cascade_unamended_op,
        "operational_cascade_unamended_whole_section_only": cascade_unamended_whole,
        "operational_cascade_unamended_whole_section_clean": cascade_unamended_whole_clean,
        "operational_distribution_all": {
            "ecfr_div5_auth_parts": dist_stats(op_stat_rows, "ecfr_div5_auth_parts"),
            "ecfr_div8_body_secs": dist_stats(op_stat_rows, "ecfr_div8_body_secs"),
            "usc_internal_op_refs": dist_stats(op_stat_rows, "usc_internal_op_refs"),
        },
        "operational_distribution_excl_crs_suspect": {
            "ecfr_div5_auth_parts": dist_stats(clean_op_stat_rows, "ecfr_div5_auth_parts"),
            "ecfr_div8_body_secs": dist_stats(clean_op_stat_rows, "ecfr_div8_body_secs"),
            "usc_internal_op_refs": dist_stats(clean_op_stat_rows, "usc_internal_op_refs"),
        },
        "scdb_version": "2026_01",
        "scdb_total_cases": scdb_total_cases,
        "scdb_acts_of_congress_unconstitutional": len(scdb_rows),
        "scdb_by_decade": [[k, v] for k, v in sorted(scdb_by_decade.items())],
    }
    (out_dir / "b6_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    print(
        f"BATCH 6 DONE in {time.time() - t0:.2f}s | union={len(all_keys)} | crs_secs={len(crs_by_key)} | olrc={len(olrc_by_key)} | gap_op={len(gap_rows)} | lag_rows={len(lag_rows)} | exact_sub_hits={len(exact_hit_rows)}",
        file=sys.stderr,
    )
    print("  DATE_SOURCES:", sorted_counter_items(date_src_counts))
    print("  FIXES_COUNT:", len(expanded_fixes))
    print("  COVERAGE:", sorted_counter_items(source_flag_counts))
    print("  LAG_CLASSES:", sorted_counter_items(lag_class_counts))
    print("  BY_SCOPE:", summary["operational_cascade_by_holding_scope"])
    print("  UNAMENDED_WHOLE_CLEAN:", cascade_unamended_whole_clean)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
