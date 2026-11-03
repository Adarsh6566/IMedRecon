"""Builds the v0.3.5 audit documents in docs/stage0/audit-v0.3.5/ from the findings registers below.

The registers (SCORER_FINDINGS, STAT_FINDINGS) are the single source for the finding counts quoted in the reports, so the counts cannot
drift from the lists. Evidence files: analysis/scorer_fixtures/audit_probes_v035.json, trace_coverage_v035.json,
analysis/stats_audit/results/audit_01d_claims_v035.json.
Run from the repository root: python analysis/build_audit_v035.py
"""
import json
import os
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
OUT = "docs/stage0/audit-v0.3.5/"
os.makedirs(OUT, exist_ok=True)
CLASS = {"D": "Documentation ambiguity", "I": "Implementation mismatch", "T": "Missing test coverage", "P": "Benchmark-owner policy decision"}

# id, class, severity (H = could change a reported number or a reviewer's conclusion; M = needs a decision or correction before handoff; L = minor),
# location, finding, evidence, proposed correction (NOT applied)
SCORER_FINDINGS = [
    ("TR-01", "D", "H", "protocol 4.3, 4.4; S§1.3; 02d §2.1, §7.1(3)",
     "The anchor-overlap rule is stated per locator type (IoU ≥ 0.5 for boxes; ≥ 0.5 s overlap *or containment* for audio; equality of record_id and column for history) but 'greatest overlap' is then used to rank candidates for all types without defining a common measure. The fixtures and the reference scorer use one-dimensional interval IoU for everything.",
     "Probe P1: a locator [0, 4] against a gold [0, 10] is unanchored in the reference (IoU 0.4); under the audio rule it is anchored (4 s overlap, containment). Fixtures F22a/F22b therefore encode an image-like rule and would flip under an audio rule. No fixture uses boxes, audio spans or history anchors (`trace_coverage_v035.json`: locator_shape = 1-D only).",
     "State one overlap measure per locator type and a ranking measure; add bbox, audio and history fixtures; label F22 as image-like."),
    ("TR-02", "D", "M", "protocol 4.3 rule 2 vs 4.4; 02d §7.1(2)",
     "Rule 2 measures overlap 'over the fields the two share'; pass 2 uses 'the identity locator'. A system's locators are per field (protocol §2), the reference and fixtures have one event-level locator, and the treatment of fields without gold locators or with several system locators is undefined.",
     "ref_scorer.py `iou(pred['loc'], gold['loc'])`; fixtures have a single `identity_locator` per event.",
     "Define the anchoring locator (identity field only, or any shared field with a combination rule) and say what happens when absent."),
    ("TR-03", "D", "M", "protocol 4.3 rule 2 ('generator's canonical order'); 02d §7.1(5)",
     "'Canonical order' is used to break exact ties but is defined nowhere; the reference scorer uses the position of the gold event in the input list, so the result depends on input order.",
     "Probe P10: the same system output matches GA or GB depending only on the order in which the two gold events are listed.",
     "Define a canonical order attribute in the gold schema (and who sets it) or replace the tie-break with a rule that does not depend on list order."),
    ("TR-04", "D", "H", "protocol 4.3 (claim order tie-break); 02d §4 step 4, §7.1(1)",
     "The tie-break between events of equal rank score is 'the SHA-256 of the canonical serialisation', but the serialisation is not specified byte for byte. Contract §7.1(1) says only exact ties between events of different content depend on it and treats this as minor; the probe shows it changes counts.",
     "Probe P11: two variants with equal rank (one correct, one wrong strength) and one gold event: three reasonable serialisations give two different matching orders; the reference matches the wrong variant (I = 5, A = 8); the other order gives I = 4. B2 gives every field the score 1.0 and B1's agreement fraction takes five values, so exact rank ties are expected, not exotic.",
     "Specify the serialisation exactly, or choose a different deterministic tie-break (a design decision, see TR-P2)."),
    ("TR-05", "D", "M", "02d §4 step 4 against 02d §7.1(4)",
     "The contract states as part of the algorithm that an event with no non-null field has rank score 0, and lists the same point later as one where the protocol is silent. The contract therefore presents a reference-scorer choice as normative.",
     "02d step 4 '(0 if it has none)'; §7.1 item 4.", "Remove the value from step 4 or move it to the list of open points."),
    ("TR-06", "D", "H", "protocol 4.3 ('Unmapped brand') vs 5.3 and 4.4; 02d §4 step 7",
     "Protocol 4.3 says that for an UNMAPPED gold event a predicted composition is incompatible and 'its identity is `unsupported` if matched in pass 2'. Protocol 5.3 makes an UNMAPPED identity (and every field of the event) a disputed field with outcomes `accepted_disputed` / `routed_disputed`. The two cannot both give the label.",
     "Probe P2: matched in pass 2 by anchor, the reference gives `accepted_disputed` for identity and frequency and `unsupported` for a strength the gold never states. No fixture matches an UNMAPPED event in pass 2 (F11c has no locator).",
     "Decide which text governs and add a fixture. The count effect is the same (all incorrect if accepted); the labels differ."),
    ("TR-07", "T", "M", "protocol 4.3, 4.4, 4.5",
     "Matching coverage gaps: no gold class with three or more events; no exact anchor-overlap tie; no pass-2 case with several eligible candidates (assignment order and greatest-overlap rule); no `merged_combination` case; no case with two patients or two encounters in one run; no duplicate of an event whose class has a gold counterpart other than F07.",
     "`trace_coverage_v035.json`: n_gold = 1 in 56 of 67 cases and 2 in the other 11; one patient; encounter_ref E1 except F19 (HISTORY).", "Add fixtures."),
    ("TR-08", "T", "M", "protocol 4.8, 5.1, 5.2, 5.3",
     "Field and state coverage: besides identity and strength, only `frequency` and `dose_quantity` are ever stated by a gold event; `formulation`, `route`, `food_timing` (stated), `duration` and `status` are never stated, so enum equality and duration normalisation are untested. Evidence state `degraded` is never used. The gold markers `unresolved_fields` and `unobservable` are never used (the reference supports both). Units IU, %, mg/ml and mg/5ml never appear; decimals normalisation is never exercised.",
     "`trace_coverage_v035.json`: gold_fields = {dose_quantity, frequency} in 64 cases, {frequency} in 3; evidence_state clear/absent/destroyed only; gold_flag only disputed_values and unmapped; unit in {mg, g, mcg}.", "Add fixtures for each field type, `degraded`, `unresolved`, `unobservable` and the other units."),
    ("TR-09", "T", "L", "protocol 5.2, 4.6",
     "The outcome `missed_extraction` is never asserted by any fixture; fixtures F13/F14 assert only the counts it produces. A scorer that labelled missed fields differently but counted them correctly would pass.",
     "`trace_coverage_v035.json`: outcome_asserted has correct, misrecognised, unsupported, correct_abstention, accepted_disputed, routed_disputed; no missed_extraction.", "Assert the outcome in F13, F14, F19."),
    ("TR-10", "I", "L", "protocol 2 (rules), 4.6, 5.2",
     "The protocol scores a non-null value on a field the gold does not state, and every field of a surplus event, as `unsupported` whether or not it is auto-accepted. The reference records an outcome only when the field is accepted. Counts are unaffected; calibration targets and any per-field outcome table would be.",
     "Probe P5: a below-τ value on an unstated field produces no outcome record.", "Record the outcome for every output field with a score."),
    ("TR-11", "D", "M", "protocol 4.6 vs 5.3; 02d §4 step 10",
     "The protocol gives outcomes of a disputed field only for fields with a system output. For a disputed field on a gold event that is never matched, and for the fields of an unobservable event that a system abstains on, it is silent about the label (`routed_disputed` or `missed_extraction`/`correct_abstention`) and about which counter takes the routing (`R_dispute` or `R_unavoidable`). The contract states the reference's choice as if it were the rule.",
     "Probes P6 and P3b: the reference labels the disputed field `routed_disputed` (R_dispute = 1) on a missed event and counts abstention on an unobservable event in `R_dispute`, not in `R_unavoidable`.", "State the rule; it is also a reporting-policy choice (TR-P3)."),
    ("TR-12", "D", "M", "protocol 5.4 (`R_unnecessary`, `R_unavoidable`); 02d §7.1(6)",
     "`R_unnecessary` is defined as routed opportunities 'for which a correct value would have been accepted'. That is a counterfactual about a score the system did not give; it cannot be computed from the output. `R_unavoidable` and `R_dispute` overlap for unobservable events. The reference does not implement either, nor severity-weighted counts.",
     "ref_scorer.py has N_opp, A, I, A_opp, R, R_dispute only.", "Define each count operationally (for example: routed, recoverable, not disputed, and the system's own value correct)."),
    ("TR-13", "D", "L", "protocol 5.3 (row 'unresolved') vs 5.1/5.2",
     "The `unresolved` row lists as disputed 'the fields whose evidence is `destroyed` or `absent`'. A field with evidence `absent` is by 5.1/5.2 not an opportunity and not scored.",
     "Protocol text only.", "Restrict the row to opportunities, or say how an absent field that decides an unresolved pair is reported."),
    ("TR-14", "I", "L", "protocol 5.3 (third row)",
     "`reported_disputed_value` (`in_set` / `outside_set`) is not implemented and has no fixture.", "ref_scorer.py; fixtures.", "Implement and add a fixture, or drop the diagnostic."),
    ("TR-15", "I", "M", "protocol 4.8 (frequency); S§1.2; 02d §7.1(7)",
     "The directional rule is written for counts, slots, `interval_hours`, `prn`, `stat` and `days_of_week`. The reference knows only OD, BD, BID, TDS, TID, QID and numeric slot patterns; every other notation is compared as a raw string.",
     "Probe P9: TDS vs q8h and q8h vs TDS → mismatch (the protocol arguably gives equal count with a finer detail); OD vs HS → mismatch (HS is a night slot, so OD→HS should be 'finer' = `unsupported`, not `misrecognised`); BD vs SOS → mismatch.", "Implement the S§1.2 table or restrict the rule to the notations that are fixtured; add fixtures."),
    ("TR-16", "I", "M", "protocol 4.8 (decimals, duration, dose_quantity)",
     "Numeric strings are to be compared as decimals and `duration` converted week↔day. The reference compares `dose_quantity` and `duration` as raw strings.",
     "Probes P13 (`1.0 tab` vs `1 tab` → `misrecognised`) and P14 (`7 day` vs `1 week` → `misrecognised`). Strength is compared numerically.", "Implement and fixture; until then the fixtures cannot detect an independent scorer that implements the rule correctly (it would disagree with the reference, not with the protocol)."),
    ("TR-17", "I", "L", "protocol 2.2 (strict variant, located/supported share)",
     "The strict variant is per field in the protocol (a field without a supported locator is `unsupported`); the reference tests one event-level locator. The 'share located' and 'share supported' measures are not implemented.",
     "Probe P8; ref_scorer.py.", "Per-field locators in the schema, or state the event-level simplification."),
    ("TR-18", "D", "M", "protocol 2 (acceptance rule, conflict object); 02d §7.1(10)",
     "Undefined: `conflict.present = false` with fields listed; `abstain = true` together with a non-null value (the reference treats the field as an abstention); `score` outside [0, 1] or missing (reject or treat as 0). Score exactly equal to τ is accepted in the contract and the reference, but no fixture asserts it.",
     "Probe P4 confirms the equality behaviour; the export loses the distinction between `present = false` with fields and an empty list.", "Specify; add fixtures for equality at τ and the invalid inputs."),
    ("TR-19", "D", "M", "protocol §2 vs 02d §2.2 and `fixtures_export.json`",
     "The protocol's output schema carries `identity` and `strength` as field entries with value, score, abstain, flag_review and evidence. The export (and the reference) carry `ingredients` plus one `identity_score` and one `strength_score` and list-valued abstain/flag fields. The contract mentions 'a simplified model' but does not give the mapping, so an implementer cannot tell how a per-ingredient strength score, or an abstained strength, is represented.",
     "`fixtures_export.json` event keys: ingredients, identity_score, strength_score, fields, abstain_fields, flag_review_fields, conflict, identity_locator.", "Document the export schema field by field and its mapping to the protocol schema."),
    ("TR-20", "D", "L", "protocol 4.3 (diagnostics), 4.5; 02d §4 step 12",
     "`duplicate_unmerged` is defined for duplicates of an event that has a gold counterpart; the contract defines it as predicted events beyond the number of gold events in a group and the reference returns 0 when the group has no gold event. `split_combination` is defined for 'two predicted singles'; a single predicted component of a gold combination is not mentioned.",
     "Probe P7: two identical outputs for a medication absent from gold give `duplicate_unmerged` = 0.", "State the definitions."),
    ("TR-21", "T", "M", "protocol 4.9; 02d §6",
     "The nine gaming requirements G1–G9 exist only as code in `run_fixtures.py`; they are not in `fixtures_export.json`. The contract tells the implementer to check them but supplies no data, so each implementer would construct different baselines. The 'not better' criterion (Pareto dominance on comparable cases) is defined only in `fuzz_gaming.py`.",
     "fixtures_export.json has `cases`, `b1_agreement_fraction`, `b1_event_presence` only.", "Export the metamorphic baselines and transformations and state the criterion in the protocol."),
    ("TR-22", "D", "M", "protocol 4.9 (paragraph after the table)",
     "The protocol says an information-free addition 'must never lower both' IAR and review rate, and in the same paragraph reports 168 hedging cases in which it did, 'by chance'. 'Never' and 'in expectation' are both used.",
     "Protocol 4.9 text; `fuzz_report.json`.", "Reword the requirement as a property of expectation, or of constructed cases only."),
    ("TR-23", "D", "M", "02d §6 ('Optional extra')",
     "The contract suggests the implementer compare with the reference on 'the random cases of `fuzz_gaming.py`'. The script prints pooled totals only, uses Python's Mersenne Twister, and exports no cases; another language cannot reproduce them.",
     "fuzz_gaming.py; fuzz_results.txt.", "Export the random cases or delete the suggestion."),
    ("TR-24", "P", "H", "protocol 2.2 (last bullet) vs 4.3/4.4 and E17",
     "Protocol 2.2 says the oracles O1 and O2 'are not given gold locators'. Under anchor-only matching a system with no locators cannot be matched in an ambiguous class, so an oracle that supplies none is penalised exactly where a bound should be flawless; the oracle conditions would then not be upper bounds. Whether O1/O2 emit their own locators, receive the gold ones, or are exempt is undecided.",
     "Protocol text; `e17_impact.json` shows the effect for a flawless system without locators.", "Owner decision, linked to E17."),
    ("TR-25", "D", "L", "protocol 7.2 vs 4.4 and 02d §3",
     "The calibration target is 'correct versus not, including fields of an event whose identity is not correct'. The per-field outcome label stays `correct` for such a field while it is counted in `I`, and the contract's output list has no calibration-target column.",
     "Probe P15 (and fixture F06): strength, dose and frequency are labelled `correct` and counted incorrect.", "Add a `calibration_target` output."),
    ("TR-26", "T", "L", "protocol 3.4 rules 2, 6, 7",
     "B1 agreement fraction: alignment of several same-ingredient events by strength order (rule 2), the (agreement, token-probability) pair (rule 6) and the hosted fallback (rule 7) have no cases; the rank score of an event whose scores are pairs is not defined (the claim order uses a minimum of scalar scores).",
     "fixtures_export.json b1_agreement_fraction (9) and b1_event_presence (3): single-field cases only.", "Add cases; define the rank score for pair-valued scores."),
    ("TR-27", "D", "M", "02d §1, §7.3; protocol 4.7, §6–§9",
     "Large parts of the protocol are outside the contract, the reference and the fixtures: lineage (4.7), relationship scoring and cause attribution (§6), calibration and risk–coverage (7.2, 7.4), per-stratum tables (§8), reporting (§9), B0/B2/oracle pipelines (§3). The contract says so, but a reader of the handoff could believe 'independent scorer validated' covers the whole protocol.",
     "02d §7.3.", "State the validated scope explicitly in the handoff (done in the checklist)."),
    ("TR-P1", "P", "H", "protocol 4.3, 4.10; E17; 02c; 02e",
     "E17: evidence locators mandatory for every system, or optional with a changed matching. Undecided. Every finding marked E17-dependent in 02d §8 waits on it.", "02c-e17-decision-note.md, e17_impact.json.", "Owner decision (not made here)."),
    ("TR-P2", "P", "M", "protocol 4.3 (tie-break); TR-03, TR-04",
     "The deterministic tie-break for exact rank ties (content hash) and the canonical gold order are design choices of the benchmark, not statistical ones. A different rule (for example a content-independent order, or a rule that never lets tied variants differ in outcome) is possible.",
     "Probes P10, P11.", "Owner/designer decision."),
    ("TR-P3", "P", "L", "protocol 4.3/4.4 vs 5.3 (TR-06); 4.6 vs 5.3 (TR-11)",
     "Which label an UNMAPPED event matched in pass 2 receives, and whether routed disputed fields on missed or unobservable events count as `R_dispute` or `R_unavoidable`, change reported tables, not counts of I and A.", "Probes P2, P3b, P6.", "Owner decision on reporting."),
    ("TR-P4", "P", "M", "protocol 4.8 (E4)",
     "Directional frequency makes a coarser prediction (`BD` for `1-0-1`) fully `correct`. That is a clinical-information policy (a dropped slot pattern is not an error), already marked CONFIRM E4, but it is not in the owner decision register (02e).",
     "02e lists E17, C13, C2, R1, R2 and the later items; E1–E16 of the protocol are absent.", "Add the protocol's CONFIRM items that change reported numbers (at least E1, E4, E14, E15) to the register."),
]

STAT_FINDINGS = [
    ("S-1", "D", "H", "01d §2 (Evidence, first bullet); also 01b §7.4 and 02e C13",
     "The power figures quoted (83% / 98% at a true IAR of 0.5%; 34% / 62% at 1%; 87% at ρ = 0.02) come from `sim_sizing.py`, whose bound uses the design effect built from the TRUE ρ with no DEFF_hat term. That is an oracle floor-only bound, not M6. The package says 'known ρ, neutral cluster sizes' but not that the bound differs from M6.",
     "Recomputed from sizing.csv: reproduced exactly. For M6 as specified (maximum with DEFF_hat, ρ_max = 0.10) the fixed-threshold results give 78.8% (ρ = 0.10, 0.5%), 32.6% (ρ = 0.10, 1%), 86.4% (ρ = 0.05, 0.5%) and 24.9% (ρ = 0.05, 1%): ρ_max = ρ costs 1–4 points, and declaring ρ_max = 0.10 when ρ = 0.05 costs 11–37 points.",
     "State that the quoted figures are for the oracle bound and add the M6 figures; the register's C13 evidence needs the same qualification."),
    ("S-2", "D", "H", "01d §5 (Evidence, second bullet)",
     "'The floor alone behaves conservatively when ρ_max is right and sizes are uninformative' is not supported by any simulation. Every simulated M6 variant is the maximum of DEFF_hat and the floor; the one floor-only bound (sim_sizing) was run only for the power study and is not evidence about false certification. The evidence is for M6 at γ ≥ 0 (at most 1.7%).",
     "audit_01d_claims_v035.json S13b.", "Reword to what was simulated."),
    ("S-3", "D", "M", "01d Appendix A (T3 bullet)",
     "'Opportunities per patient Poisson(Gamma(4, mean 12))' is wrong: the code is `rng.gamma(4.0, 12.0)` (shape 4, scale 12), mean 48.",
     "sim_t3.py gen(); audit item A-T3.", "Correct the appendix."),
    ("S-4", "D", "M", "01d §1 (third bullet); results/t1_voice_effects.csv column `estimand`",
     "The random-voice target was calibrated on 200 voice multipliers drawn once, while the simulation draws new multipliers each run. The realised population mean is 1.972% (ρ_param 0.02) and 1.979% (0.05), not 2.00%, and the CSV `estimand` column reports the fitted value (0.01999, 0.02), not the realised one. A target below 2% makes certification more likely, so the reported 12.4–16.4% are slightly higher than they would be at exactly 2.00%; the direction is conservative for the statement that the random-voice claim fails, the size is not known without a rerun.",
     "audit_01d_claims_v035.json T1h2, T1h5 (a deterministic estimand calculation, SE 0.002 points).", "Say so in 01d and label the CSV column; a rerun is optional and was not done."),
    ("S-5", "D", "M", "01d §4 and Appendix A (T2); 01c T2",
     "The 'neutral' T2 scenario (γ = 0) has constant expected cluster size (λ = 40), m_eff = 41, whereas the baseline generator and the planned design have gamma-distributed expected sizes (m_eff ≈ 51). The M6 result 'at most 1.7% for γ ≥ 0' therefore holds for a milder size distribution than the baseline; its transfer to m_eff ≈ 51 is untested in v0.3.3.",
     "t2_informative_counts.csv m_eff = 41.0 for γ = 0; analytic baseline m_eff = (40²·1.25 + 40)/40 = 51.", "State the difference where the neutral result is quoted."),
    ("S-6", "D", "L", "01d §1 (first bullet)",
     "'Above the 2.5% limit in several' understates: with ρ_max at the base correlation, 19 of 24 non-neutral cells exceed 2.5% and 18 exceed it by more than two Monte-Carlo SE.", "audit item T1a2.", "Reword."),
    ("S-7", "D", "M", "01d §1 (second bullet)",
     "'ρ_max set to those pooled correlations' uses ρ_cond and ρ_total computed from the generator (oracle values). They are not what a pilot would have, which is S2. The sentence 'conservative in the strong-effect scenarios' is true, and the maximum cell (2.1%) is within two SE of 2.5%.",
     "audit items T1c, T1c2.", "Mark them as oracle values and the 2.1% as 'not contradicted'."),
    ("S-8", "D", "L", "01d §2 (first bullet of Evidence)",
     "'A bound with the right ρ_max is valid in the neutral scenarios' uses 'valid', which the package's own §0 forbids, and relies on v0.3 simulations that were not rerun and that predate the NaN rules.", "01d §0 vs §2.", "Reword to 'was not contradicted'."),
    ("S-9", "D", "L", "01d §3; 01c T3",
     "The stated Monte-Carlo SE ('about 0.7 points per row') is the value for 95% coverage with 1,000 runs; the maximum over the table is 0.94 points. Eight superpopulation cells lie more than 2 SE below 95%, of which one is Wald-t (93.4%, SE 0.8, at the 2 SE boundary) and the rest percentile-bootstrap; one bootstrap-t cell lies at the 2 SE boundary above (96.2%, SE 0.6). With 16 cells per method, about one cell outside ±2 SE is expected by chance.",
     "audit items T3se, T3low.", "Quote the maximum SE and the count of outliers."),
    ("S-10", "D", "L", "01d §5 (zero errors); zero_error.py",
     "The zero-error bounds (1.2%, 0.7%) come from one deterministic draw of cluster sizes (seed 7), and the accepted-field totals differ between the two sizes (1,603 and 2,778). They are an illustration, not a distribution.", "zero_error.txt.", "Say 'single illustrative draw'."),
    ("S-11", "T", "L", "run record; sim_t2.py, sim_sizing.py",
     "Informational: `sim_t2.py` and the v0.3 `sim_sizing.py` build seeds as SeedSequence([20261104, idx]) with the same form, so streams for idx < 30 are identical across two different simulations. This does not affect either result, but the package's phrase 'fixed seeds' should not be read as 'independent streams across all simulations'.", "audit item A-seed.", "None needed; note in the run record."),
    ("S-12", "D", "L", "01c-statistical-addendum.md heading of T2",
     "The heading renders as `### T2.False-certification…` (missing space), produced by the table splitter.", "01c line 147.", "Fix the builder."),
    ("S-13", "D", "L", "01d §0, §1–§5 ('no coverage guarantee')",
     "The package consistently separates simulation from guarantee, which is correct. Residual wording that could be read as a guarantee: 'valid' in 01d §2 (S-8), the phrase 'conservative' for results of single runs (S-7), and the section headings of 01c that say 'holds'. The audit found no statement claiming a proof.", "Whole-document reading.", "Wording only."),
]


def counts(findings):
    c = Counter(f[1] for f in findings)
    h = Counter((f[1], f[2]) for f in findings)
    return c, h


sc, sh = counts(SCORER_FINDINGS)
tc, th = counts(STAT_FINDINGS)


def fmt_findings(findings, heading_proposal="Proposed correction (not applied)"):
    lines = [f"| ID | Class | Sev. | Where | Finding | Evidence | {heading_proposal} |", "|---|---|---|---|---|---|---|"]
    for fid, cl, sev, where, text, ev, fix in findings:
        lines.append(f"| {fid} | {CLASS[cl]} | {sev} | {where} | {text} | {ev} | {fix} |")
    return "\n".join(lines)


# ----------------------------------------------------------------- traceability matrix rows
# id, protocol section, requirement, contract (02d), reference scorer, fixtures, findings
M = [
    ("T01", "1.1", "Inputs limited to the manifest; a run listing other inputs is rejected", "§4 step 1", "Not implemented (no manifest check)", "None (process check, not fixturable)", "TR-27"),
    ("T02", "2", "Output schema: identity and strength are field entries with value, score, abstain, flag_review, evidence", "§2.2 (same as protocol)", "`ingredients` + one `id_score`/`st_score` + abstain/flag lists", "Export uses the simplified model", "TR-19"),
    ("T03", "2, 5.2", "Non-null value on a field the gold does not state is `unsupported`", "§4 step 7", "Implemented for accepted values only", "F10 (food_timing)", "TR-10"),
    ("T04", "2", "`score` in [0, 1]; invalid or missing score", "§7.1(10) (silent)", "No check", "None", "TR-18"),
    ("T05", "2", "Auto-accepted iff value ≠ null, not abstained, not flagged, not in conflict fields, score ≥ τ", "§4 step 3", "Implemented; τ equality accepted (probe P4)", "F08b, F08c, F08d, F12b, F17; equality at τ: none", "TR-18"),
    ("T06", "2.1", "Common `conflict` object; scorer never infers conflicts", "§4 step 3", "List of field names only", "F08d", "TR-18"),
    ("T07", "2.2", "Locators never change `correct` in the primary endpoint", "§4 step 7", "Implemented", "F09a", "none"),
    ("T08", "2.2", "Share located / share supported; `provides_evidence`", "§3 (diagnostic named)", "Not implemented", "None", "TR-17"),
    ("T09", "2.2, 9.3", "Strict variant: unlocated or unsupported field is `unsupported`, per field", "§4 step 7", "Event-level locator only", "F09b, F09c", "TR-17"),
    ("T10", "2.2", "O1 and O2 are not given gold locators", "silent", "n/a", "None", "TR-24"),
    ("T11", "3.4", "B1 agreement fraction rules 1–7", "§6 (adapter-level; 9 + 3 cases)", "`agreement_fraction` implements rules 1, 4, 5 only", "A1–A9, P1–P3 (rule 2 alignment, 6, 7 untested)", "TR-26"),
    ("T12", "4.3, 4.9 G8", "Rank score = minimum non-null score; invariant under one monotone recalibration", "§4 step 4", "Minimum; empty event → 0", "G8 (code only); F03, F04c order", "TR-05, TR-21, TR-26"),
    ("T13", "4.2", "Match only within the same patient and `encounter_ref`", "§4 step 5", "`encounter_ref` yes; patient not modelled", "F19 (HISTORY vs E1); one patient only", "TR-07"),
    ("T14", "4.3", "Compatible iff ingredient sets equal", "§4 step 5", "Implemented", "F01 … F05", "none"),
    ("T15", "4.3", "Combination ≠ component; `split_combination`, `merged_combination`", "§4 steps 5, 12", "Both diagnostics implemented", "F05 (split only)", "TR-07, TR-20"),
    ("T16", "4.3", "Brand never parsed for matching", "silent", "n/a", "None", "none (trivial)"),
    ("T17", "4.3", "UNMAPPED matches only UNMAPPED; a composition guess is incompatible", "§4 step 5", "Implemented", "F11a, F11b, F11c", "TR-06"),
    ("T18", "4.3", "Claim order: rank score, then SHA-256 of canonical serialisation; `event_id` never used", "§4 step 4, §7.1(1)", "Implemented with a specific JSON layout", "G1, G1b (identical twins only)", "TR-04, TR-P2"),
    ("T19", "4.3 rule 1", "|G| = 1: first claimer takes it, others surplus, no anchor needed", "§4 step 5", "Implemented", "F01, F04a, F04b, F07, F13, F18", "none"),
    ("T20", "4.3 rule 2", "|G| > 1: anchor overlap ≥ threshold, ties by canonical order, else unmatched", "§4 step 5", "1-D IoU; tie = list position", "F02, F02b, F03, F04c, F14, F14b, F21, F22a, F22b", "TR-01, TR-02, TR-03, TR-07"),
    ("T21", "4.4", "Pass 2: identity locator overlap only; claim order; greatest overlap", "§4 step 6", "Event-level locator, IoU", "F06, F06b, F06c", "TR-01, TR-07"),
    ("T22", "4.4", "Nested ingredient sets never eligible", "§4 step 6", "Implemented", "F05", "TR-07 (merged side)"),
    ("T23", "4.4, 4.3", "Pass-2 identity label: `misrecognised`, or `unsupported` for UNMAPPED", "§4 step 8 (disputed)", "UNMAPPED → `accepted_disputed` (probe P2)", "None", "TR-06, TR-P3"),
    ("T24", "4.4 (E15)", "Identity dominance: accepted fields of a wrong-identity event are incorrect", "§4 step 8", "Implemented; labels unchanged (probe P15)", "F06", "TR-25"),
    ("T25", "4.5", "Duplicates: one copy matches, others surplus; `duplicate_unmerged`", "§4 steps 9, 12", "Implemented; 0 when no gold counterpart (probe P7)", "F07, F04a, F04b", "TR-20"),
    ("T26", "4.6", "Surplus: every field `unsupported`; accepted ones in A and I, no opportunity", "§4 step 9", "Accepted fields only", "F18, F02b, F05", "TR-10"),
    ("T27", "4.6", "Missed gold: `missed_extraction` / `correct_abstention`, routed", "§4 step 10", "Implemented", "F14, F19 (counts only)", "TR-09, TR-11"),
    ("T28", "4.7", "Lineage linking metrics", "§1, §7.3 (not covered)", "None", "None", "TR-27"),
    ("T29", "4.8", "Strength: exact mass arithmetic; IU, %, mg/ml compared within unit only", "§4 step 2", "Mass units exact; others as written, no concentration logic", "F15a (g), F15b (mcg)", "TR-08"),
    ("T30", "4.8", "Enums equal (`formulation`, `route`, `food_timing`, `status`)", "§4 step 2", "String equality", "None stated", "TR-08"),
    ("T31", "4.8", "`dose_quantity` numeric value and unit; decimals compared as decimals", "§4 step 2", "Raw string equality (probe P13)", "`1 tab` only", "TR-16"),
    ("T32", "4.8", "`duration`: week↔day by arithmetic; month only with month", "§4 step 2", "Raw string equality (probe P14)", "None", "TR-16, TR-08"),
    ("T33", "4.8", "Frequency directional: exact / coarser (correct) / finer (unsupported) / mismatch", "§4 step 7", "Count + slots; table of 6 notations", "FQ_* (25), F16a–c", "TR-15, TR-P4"),
    ("T34", "4.8", "Reconciled gold frequency is the finest consistent value", "silent (gold side)", "Gold taken as given", "None", "TR-15"),
    ("T35", "4.9", "G1 … G9 gaming requirements", "§6", "Code in `run_fixtures.py`", "Not in the export", "TR-21, TR-22"),
    ("T36", "4.10", "Value-assisted sensitivity variant", "§8", "`match_va`", "F02c, F06d, F14c", "none"),
    ("T37", "5.1", "Opportunity = (gold event, field) with evidence state ≠ absent", "§2.1, §4 step 7", "Implemented; `degraded` untested", "all", "TR-08"),
    ("T38", "5.2", "Outcomes: correct, misrecognised, unsupported (frequency finer; destroyed), missed_extraction, correct_abstention", "§4 step 7", "Implemented", "all asserted except missed_extraction", "TR-09"),
    ("T39", "5.3", "Disputed fields (contradiction): only the differing fields", "§4 step 7", "Implemented", "F08a–F08d, F10", "none"),
    ("T40", "5.3", "Unresolved fields; unobservable events; absent fields inside unresolved rows", "§4 step 7", "Implemented; contradictory text for `absent`", "None", "TR-08, TR-13"),
    ("T41", "5.3", "Disputed outcomes: accepted_disputed / routed_disputed; `reported_disputed_value`", "§4 step 7", "Two outcomes yes; diagnostic no", "F08a–F08d", "TR-14, TR-11"),
    ("T42", "5.4", "Counts N_opp, A, I, A_opp, R", "§4 step 11", "Implemented", "all", "none"),
    ("T43", "5.4", "R_unavoidable, R_unnecessary, R_dispute, severity-weighted counts", "§3, §7.1(6)", "R_dispute only", "R_dispute asserted in F08b, F08c, F08d, F11b, F11c", "TR-12"),
    ("T44", "7.2", "Calibration target (correct vs not, identity dominance) on every scored field", "not in §3", "No target column", "None", "TR-25"),
    ("T45", "7.3", "Abstention definition and rates", "§4 step 7", "Outcome only", "F12b", "none"),
    ("T46", "6, 7.4, 8, 9", "Relationship scoring, risk–coverage, strata, reporting tables", "§1, §7.3 (not covered)", "None", "None", "TR-27"),
]


def matrix_md():
    lines = ["| Row | Protocol § | Requirement | Contract (02d) | Reference scorer | Fixtures | Findings |", "|---|---|---|---|---|---|---|"]
    for r in M:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


silent = [
    ("1", "Byte format of the canonical serialisation (hash tie-break)", "TR-04", "Documentation ambiguity; material (probe P11)"),
    ("2", "Locator overlap for multi-locator events", "TR-02", "Documentation ambiguity"),
    ("3", "Audio and history overlap", "TR-01", "Documentation ambiguity + implementation mismatch + missing coverage"),
    ("4", "Rank score of an event with no non-null field", "TR-05", "Documentation ambiguity (contract inconsistent with itself)"),
    ("5", "`canonical_order`", "TR-03, TR-P2", "Documentation ambiguity + implementation (list position) + owner/designer decision"),
    ("6", "`R_unavoidable` / `R_unnecessary` for unmatched and disputed fields", "TR-12, TR-11", "Documentation ambiguity; not implemented"),
    ("7", "Frequency details beyond slots", "TR-15", "Implementation mismatch (probe P9) + missing coverage"),
    ("8", "Duration (and other non-strength) normalisation", "TR-16, TR-08", "Implementation mismatch (probe P14) + missing coverage"),
    ("9", "Strengths with a missing value on some ingredients; brand-only events", "TR-07", "Documentation ambiguity; no fixture (the reference treats an all-null strength as 'not stated', partial nulls are untested)"),
    ("10", "Missing or out-of-range `score`", "TR-18", "Documentation ambiguity"),
]
silent_md = "| # | Silent point (02d §7.1) | Finding | Classification |\n|---|---|---|---|\n" + "\n".join("| " + " | ".join(r) + " |" for r in silent)

tm = f"""# Protocol-to-Scorer Traceability Matrix (v0.3.5 audit)

**Status:** audit record, written against the committed v0.3.4 state (`de900e3`). Nothing in v0.3.4 was changed; the proposed
corrections below are proposals only. Nothing is frozen.
**Date:** 2026-11-05

## 1. Method and evidence

Inspected: `02-evaluation-protocol.md` (every normative scoring requirement of §1–§5 and the scoring-relevant parts of §6–§9), `02d-scorer-contract.md`,
`analysis/scorer_fixtures/ref_scorer.py` (read in full), `cases.py`, `fixtures_export.json` (67 cases, 9 + 3 B1 cases), `run_fixtures.py`.
Three kinds of evidence were produced without changing any scoring behaviour:
1. **Coverage scan** of the exported fixtures (`trace_coverage_v035.py` → `trace_coverage_v035.json`): which outcomes, evidence states, gold markers, units, locator shapes and options the fixtures actually exercise.
2. **Read-only probes** of the unmodified reference scorer (`audit_probes_v035.py` → `audit_probes_v035.json`): 15 numbered probes (18 recorded outputs) chosen to expose a possible disagreement with the protocol; each records what the reference does.
3. **Reading the contract against the protocol** line by line.

Classes: **D** documentation ambiguity; **I** implementation mismatch (reference differs from the protocol text, or omits a protocol rule); **T** missing test coverage; **P** benchmark-owner policy decision.
Severity: **H** could change a reported number or a reviewer's conclusion; **M** needs a correction or an explicit decision before handoff; **L** minor.

## 2. Matrix

{matrix_md()}

Reading the columns: "Reference scorer" states what `ref_scorer.py` does, not what it should do. "Fixtures" lists the cases that exercise the requirement;
"none" means no fixture exercises it. A row with findings is not necessarily wrong: it is a place where the three artefacts disagree, omit or leave a choice open.

## 3. The ten silent points of `02d` §7.1

{silent_md}

Two of the ten (1 and 4) are more consequential than the contract suggests: point 1 changes counts (TR-04); point 4 is stated as a rule in the contract itself (TR-05).

## 4. Findings register

Totals: {sum(sc.values())} findings. By class: documentation ambiguity {sc['D']}, implementation mismatch {sc['I']}, missing test coverage {sc['T']}, owner policy {sc['P']}.
By severity: H {sum(v for (c, s), v in sh.items() if s == 'H')}, M {sum(v for (c, s), v in sh.items() if s == 'M')}, L {sum(v for (c, s), v in sh.items() if s == 'L')}.
Findings TR-24 and TR-P1 to TR-P4 are policy choices that the audit identified; none of them was decided.

{fmt_findings(SCORER_FINDINGS)}

## 5. What the audit did not do

It did not run an independent implementation (none exists), did not change `ref_scorer.py`, the fixtures or the protocol, and did not decide E17. Where a probe shows a
reference behaviour, that shows what the reference does, not that it is wrong: in every row of §4 the question is which artefact should change.
"""
open(OUT + "01-traceability-matrix.md", "w", encoding="utf-8").write(tm)

# ----------------------------------------------------------------- statistical audit
claims = json.load(open("analysis/stats_audit/results/audit_01d_claims_v035.json", encoding="utf-8"))
cc = Counter(c["status"] for c in claims)
ledger = ["| Item | 01d § | Claim checked | Re-derived | Status |", "|---|---|---|---|---|"]
for c in claims:
    ledger.append(f"| {c['id']} | {c['section']} | {c['claim']} | {str(c['recomputed']).replace('|', '/')}{(' — ' + c['note']) if c['note'] else ''} | {c['status']} |")

sa = f"""# Statistical Review Package Audit (v0.3.5)

**Status:** audit record on `01d-statistical-review-package.md` as committed in v0.3.4 (`de900e3`). The package was not edited. Nothing is frozen.
**Date:** 2026-11-05

## 1. What was checked and how

Every number in `01d` was re-derived by `analysis/stats_audit/audit_01d_claims_v035.py`, which re-reads the v0.3.3 CSV files with its own code (it does not import the
builder that wrote the package) and the run record. Denominators (runs per cell), scenario labels (γ sign, voice profiles, estimand names), Monte-Carlo standard
errors and the generator descriptions of Appendix A were checked against the simulation code. **No simulation of any studied method was rerun**; two deterministic
calculations of an estimand (marked CALC) and the comparison of existing power figures with existing fixed-threshold results were the only fresh numerical work.

Result: **{cc['OK']} items reproduced exactly, {cc['DIFF']} differ from the data or the code, {cc['NOTE']} are reproduced but need a qualification, {cc['CALC']} are calculations.**
The conclusions of the package (M6 fails when error-prone patients contribute more accepted fields; ρ_max must cover the pooled voice-induced correlation; no
alternative held in every cell; the paired Wald-t and bootstrap-t intervals are consistent with nominal within sampling error) are supported by the CSV files.
The findings below concern wording, missing qualifications and two statements that the evidence does not support.

## 2. Findings

Totals: {sum(tc.values())} findings (documentation/wording {tc['D']}, missing test or note {tc['T']}). Severity H {sum(v for (c, s), v in th.items() if s == 'H')}, M {sum(v for (c, s), v in th.items() if s == 'M')}, L {sum(v for (c, s), v in th.items() if s == 'L')}.
None changes a simulated result. S-1 and S-2 could mislead a reviewer on S2/S13 and on the cohort-size decision.

{fmt_findings(STAT_FINDINGS)}

## 3. Statements checked for overstatement

| Statement in `01d` | Verdict |
|---|---|
| '§0: no method has a coverage theorem; "held" means not contradicted' | Appropriate. Retain. |
| '§1: conservative in the strong-effect scenarios' | True of the simulated cells; the ρ values are oracle values (S-7). |
| '§2: a bound with the right ρ_max is valid in the neutral scenarios' | Overstated ('valid'; v0.3 simulations not rerun) (S-8). |
| '§2: power examples' | True of the oracle bound only (S-1). |
| '§4: M6 at most 1.7% for γ ≥ 0' | Reproduced; holds for m_eff = 41 neutral sizes, not shown for m_eff ≈ 51 (S-5). |
| '§4: none held in every cell' | Reproduced; the studentised bootstrap has 1,000 runs per cell, so its 3.9% / 7.5% are less precise (SE up to 0.83 points). |
| '§5: the floor alone behaves conservatively' | Not supported (S-2). |
| '§3: Wald-t, bootstrap-t consistent with nominal' | Supported within sampling error: 1 of 16 cells per method lies just outside ±2 SE (S-9). |

## 4. Ledger of re-derived items

Status: OK reproduced; DIFF differs; NOTE reproduced with a qualification; CALC fresh calculation of an estimand.

{chr(10).join(ledger)}
"""
open(OUT + "02-statistical-package-audit.md", "w", encoding="utf-8").write(sa)
print("scorer findings", dict(sc), "stat findings", dict(tc), "claims", dict(cc))
print("severity scorer", dict(Counter(f[2] for f in SCORER_FINDINGS)), "stat", dict(Counter(f[2] for f in STAT_FINDINGS)))
