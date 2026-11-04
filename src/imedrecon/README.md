# imedrecon — E1: typed event model and text-level pilot generator

Status: **pilot code, not frozen.** Synthetic text only. It contains no clinical knowledge, makes no clinical-validity or real-world claim, resolves no
owner decision (E17, TR-P2, TR-P3 and the rest stay open), and does not touch `ref_scorer.py`, the fixtures, scoring, the statistics or any result.

## What is here

| File | Role |
|---|---|
| `schema.py` | Typed model: `Source`, `Mention`, `Evidence`, `Locator`, `CorruptionRecord` (source layer); `Event`, `PairLabel`, `Encounter`, `PatientRecord`, `PilotDataset` (gold layer); `RunOutput`, `OutputEvent`, `FieldOutput`, `Conflict`, `PairOutput` (protocol section 2, validated but produced by nothing in E1). Canonical JSON codec and validators. |
| `rng.py` | `DetRng`: SHA-256 counter generator. No `random`, no clock, no hash-order dependence. |
| `pilot/catalog.py` | Placeholder catalogue and phrase banks (invented brands, not IMR-DrugLex; Hindi/Telugu unreviewed). |
| `pilot/plan.py` | Patient timelines: which medication is at which encounter, with which regimen, status and designed discrepancy. |
| `pilot/render.py` | Prescription lines, dictation clauses, history rows with per-field character spans; evidence geometry. |
| `pilot/corrupt.py` | Symbolic corruption (specification 7.4): operations, evidence-state table. |
| `pilot/build.py` | Plan -> sources, mentions (with evidence, corruption), events, history rows, HISTORY events. |
| `compare.py` | Shared value and status comparison (status phases, the approved transition table). |
| `pilot/labels.py` | Pair labels: relation, construction cause, determinability, gold scoring label, evaluation-pair flag. |
| `pilot/generate.py`, `pilot/__main__.py` | `generate_pilot(seed, n_patients)`, summary, hash, writer, command line. |

## Data flow

```
(seed, patient index) --plan_patient--> PatientPlan  (encounters x items: lineage, status, regimen, scenario, forced hard cases)
  per encounter:  render_rx / render_dictation  -> clean rendered_text + field spans          (render.py)
                  plan_corruption + corrupt()   -> observed_text + CorruptionRecords + states (corrupt.py)
                  make_own_mention              -> Mention + Evidence(locator from span, state from corruption)
                  make_event                    -> Event (stated_fields, best-of evidence state, disputed_values, previous_values, ...)
  per later encounter (run k >= 1): build_history_run -> history rows of the earlier events, HISTORY events, undated conflicting row
  per patient:    label_patient                 -> PairLabel list (relation, cause, determinable, gold, evaluation_pair)
validate_dataset  -> structural problems (empty list expected);   dataset_to_json -> canonical bytes;   sha256 -> reproducibility hash
```

The clean `rendered_text` is never modified. A corrupted mention carries a separate `observed_text`, one `CorruptionRecord` per corrupted field, and
the field's `Evidence.evidence_state`. Mention fields hold the **intended** values; labels use only those and the corruption mask, never a system.

Evidence locators are a documented text-level stand-in for media (no image, audio, OCR or speech model): prescription page boxes from
line/column (A4, 150 dpi, 14 px per character, 48 px per line), dictation spans from word index (0.4 s per word from 1.0 s), history cells by
`record_id` + column. The constants are in `render.py` and written out again independently in `tests/test_e1_evidence.py`.

## Commands (from the repository root; standard library only)

```
python -m unittest discover -s tests -v
PYTHONPATH=src python -m imedrecon.pilot --seed 0 --patients 20 --out artifacts/e1_pilot   # summary, hash, and the JSON files
```

PowerShell: `$env:PYTHONPATH="src"; python -m imedrecon.pilot ...`. The reference hash for seed 0 / 20 patients is in
`tests/golden/pilot_seed0_n20.sha256`; changing the generator changes it on purpose and the test says so.

## Policy decisions and open specification points

Nothing here amends the specification or the protocol. Rows marked **approved** are owner-approved clarifications of how E1 reads the
text; they are implementation decisions. Rows marked **provisional** are E1 choices the owner has not ruled on. Section "Amendments still
needing owner approval" lists the wording changes that would be needed in the documents themselves.

### Approved clarifications (implemented)

| # | Point | What E1 does | Where |
|---|---|---|---|
| A5 | Within-class switch (2 rule 5; 5.1 "tagged as a substitution") | Only an explicitly designed switch (`Event.substitution_of`, written when the scenario is built) makes a substitution pair: `temporal_change`, `substitution = true`, cause `seeded_temporal_change`. Three forms, all evaluation pairs: S0 stopped event vs started event in the same encounter; S1 the stopped drug's history row vs the new drug's mention in that run; S2 the same history row (now a history-only event) vs the new drug's mention in later runs. No therapeutic class is inferred: `catalog.SUBSTITUTES` only picks designed partners for the generator and `labels.py` never reads it (tested). Needed field for determinability: identity | `labels` family S |
| A6 | Status transitions (5.1, 6 rules 3 and 5) | `active -> stopped`, `active -> held`, `held -> active` are `temporal_change` even when strength and frequency are unchanged ("active" = started, active or changed). Silent omission has no cue and is outside the rule (its history-only event is in no pair). Status is compared across time by phase (`compare.agree`, `cross_time`), so `started`/`active`/`changed` agree with each other. Pairs: history row vs own mention in the run (evaluation pairs, family H) and earlier-event mention vs later-event mention across runs (family T, not evaluation pairs, protocol 6.1). Needed fields: identity, status and the jointly stated values | `compare.py`, `labels` H and T |
| A10 | `injected_corruption` attribution | Only if a corruption record touches **identity or a field that both mentions state and the pair compares** (status included where it is compared). An unrelated record (a field the other mention does not state) leaves the cause `none`; the record stays in the mask. A semantic cause (contradiction, temporal change, duplicate, ambiguity) outranks corruption (5.2 rule 3) | `labels.consistent_cause` |

### Unchanged and provisional

| # | Point | What E1 does | Where |
|---|---|---|---|
| A1 | `degraded` is defined as recoverable (4.1) but a dropped digit is not recoverable from that mention; 5.2/5.4 need `injected_corruption` pairs to stay determinable | **Unchanged:** substitution operations -> `degraded`, `mask` -> `destroyed`. A separate corruption-effect attribute and any redefinition of `destroyed` remain open (they touch 4.1, 5.2 rule 4, protocol 4.2/5.2 and 3.7 O1) | `corrupt.OP_EVIDENCE_STATE` |
| A2 | 5.1 population is every same-patient pair sharing an ingredient | Five pair families W, H, U, T, S, a subset of 5.1 | `labels.py` |
| A3 | 5.1 `duplicate` wording | Only the repeated prescription line in a different surface form (same source type); its pairs with the dictation are `consistent` | `labels.label_patient` |
| A4 | Rules 2 and 3 are silent on a change of duration or food timing only | Planner never changes them for a continuing medication | `plan.py` |
| A7 | History row vs a dictation that contradicts the current prescription | `contradiction` / `seeded_contradiction` (same designed cause, different time point) | `labels` H |
| A8 | 5.2 rule 4 "field needed to decide" | Identity plus every jointly stated compared field (plus status for a transition); `destroyed` in either mention makes the pair undeterminable | `labels.is_determinable` |
| A9 | History records are cumulative | A stopped lineage is `historical` and an omitted one `unknown` in every later run | `build.build_history_run` |
| A11 | Frequency granularity (protocol 4.8) | Event keeps the finest stated notation; `None` when frequency is disputed; a disputed strength leaves event strengths empty | `build.make_event` |
| A12 | Pair that qualifies for two semantic causes (a dictation that contradicts the record in a run that also resumes a held drug) | Precedence: declared dispute, then status transition, then changed value. Keeps the 5.2 "one cause per pair" rule | `labels` H |
| A13 | A resumed drug often has no status cue in the new prescription | The transition is read from the two events' statuses; the repeated prescription line is the cue (6 rule 3 "or a new prescription line") | `labels` H |
| A14 | Transitions not in the approved list (`held -> stopped`, `held -> held`, `stopped -> active`) | Not temporal changes in E1; the planner never generates them | `compare.TRANSITIONS` |
| A15 | Substitution scenario reliability | Planner now stops a lineage for the forced switch only if it has a designed partner (previously a stop without a partner could use up the scenario, so most seeds had none). This changes generated data and the golden hash beyond the label policy | `plan.py` |

### Amendments still needing owner approval (documents not changed)

1. Specification 5.1 / 6: state that an explicit status transition (the three above) is a `temporal_change` relation, and whether `held -> stopped` counts.
2. Specification 2 rule 5 / 5.1: define the substitution pair (same-encounter pair and history-row forms) and how "class" is defined without IMR-DrugLex (decision D7 open).
3. Specification 5.2: add the relevance sentence of A10 to the `injected_corruption` row.
4. Protocol 3.6 (B2): "differing value" does not say whether status counts. E1 exports `imedrecon/compare.py` (phase comparison, transition table) so a B2 can treat status exactly as the labels do, but implements no baseline and does not edit the protocol.
5. A1 (above), unresolved.

Not produced: `volunteer_deviation`, signal-level corruption, image/audio media, the 7.5 scenario distribution and 7.6 sizes (the pilot realises each
hard case by construction in at least one patient and makes no distributional claim), verified Hindi/Telugu phrases.
