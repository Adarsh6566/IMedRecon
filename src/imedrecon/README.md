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

The specification (5.1, 5.2, 6 rules 7 and 8, 2 rule 5) and the protocol (3.6, 5.3) now state the behaviour below for A5, A6, A7, A10 and A14; this
table says where the code implements each. Nothing is frozen and version numbers are unchanged. Rows marked **approved** are owner-approved
decisions; rows marked **provisional** are E1 choices the owner has not ruled on.

### Approved clarifications (implemented)

| # | Point | What E1 does | Where |
|---|---|---|---|
| A5 | Within-class switch (2 rule 5; 5.1 "tagged as a substitution") | Only an explicitly designed switch (`Event.substitution_of`, written when the scenario is built) makes a substitution pair: `temporal_change`, `substitution = true`, cause `seeded_temporal_change`. Three forms, all evaluation pairs: S0 stopped event vs started event in the same encounter; S1 the stopped drug's history row vs the new drug's mention in that run; S2 the same history row (now a history-only event) vs the new drug's mention in later runs. No therapeutic class is inferred: `catalog.SUBSTITUTES` only picks designed partners for the generator and `labels.py` never reads it (tested). Needed field for determinability: identity | `labels` family S |
| A6 | Status transitions (5.1, 6 rules 3, 5, 7 and 8) | `active -> stopped`, `active -> held`, `held -> active` are `temporal_change` even when strength and frequency are unchanged ("active" = started, active or changed). Silent omission has no cue and is outside the rule (its history-only event is in no pair). Status is compared across time by phase (`compare.agree`, `cross_time`), so `started`/`active`/`changed` agree with each other. Pairs: history row vs own mention in the run (evaluation pairs, family H) and earlier-event mention vs later-event mention across runs (family T, not evaluation pairs, protocol 6.1). The later status needs evidence (A13). Needed fields: identity, status and the jointly stated values | `compare.py`, `labels` H and T |
| A10 | `injected_corruption` attribution | Only if a corruption record touches **identity or a field that both mentions state and the pair compares** (status included where it is compared). An unrelated record (a field the other mention does not state) leaves the cause `none`; the record stays in the mask. A semantic cause (contradiction, temporal change, duplicate, ambiguity) outranks corruption (5.2 rule 3) | `labels.consistent_cause` |

### Other points (A7, A12, A13 and A14 approved; the rest provisional)

| # | Point | What E1 does | Where |
|---|---|---|---|
| A1 | `degraded` is defined as recoverable (4.1) but a dropped digit is not recoverable from that mention; 5.2/5.4 need `injected_corruption` pairs to stay determinable | **Unchanged:** substitution operations -> `degraded`, `mask` -> `destroyed`. A separate corruption-effect attribute and any redefinition of `destroyed` remain open (they touch 4.1, 5.2 rule 4, protocol 4.2/5.2 and 3.7 O1) | `corrupt.OP_EVIDENCE_STATE` |
| A2 | 5.1 population is every same-patient pair sharing an ingredient | Five pair families W, H, U, T, S, a subset of 5.1 | `labels.py` |
| A3 | 5.1 `duplicate` wording | Only the repeated prescription line in a different surface form (same source type); its pairs with the dictation are `consistent` | `labels.label_patient` |
| A4 | Rules 2 and 3 are silent on a change of duration or food timing only | Planner never changes them for a continuing medication | `plan.py` |
| A7 | Differing value across encounters (history row vs a current mention) | Approved conservative rule: same-encounter conflict -> `contradiction` (family W only); across encounters a differing value with evidence of change (a prescription mention, or a mention with status `changed`, that states every differing field with the compared mention's value) -> `temporal_change`; without such evidence -> `unresolved` (cause `seeded_ambiguity`, the only cause the specification maps to `unresolved`). A cross-encounter pair is never `contradiction`. Example: the dictation says 20 mg while the prescription and the history row say 10 mg and no cue says the dose changed -> `unresolved` for the dictation-history pair | `labels.change_evidence` |
| A8 | 5.2 rule 4 "field needed to decide" | Identity plus every jointly stated compared field (plus status for a transition); `destroyed` in either mention makes the pair undeterminable | `labels.is_determinable` |
| A9 | History records are cumulative | A stopped lineage is `historical` and an omitted one `unknown` in every later run | `build.build_history_run` |
| A11 | Frequency granularity (protocol 4.8) | Event keeps the finest stated notation; `None` when frequency is disputed; a disputed strength leaves event strengths empty | `build.make_event` |
| A12 | Pair that qualifies for several outcomes (decision D1) | Cross-encounter precedence, first match wins: unlisted status pair -> `unresolved`; transition without evidence -> `unresolved`; value difference without evidence -> `unresolved`; transition or evidenced difference -> `temporal_change`; else `consistent`. Supersedes the order used in commit `3f1c64f` (declared dispute, then transition, then changed value) | `labels` module docstring |
| A13 | Evidence for a status transition, in particular `held -> active` (decision D2) | The later status needs a status cue in a mention of the later encounter or presence on that encounter's own prescription (a new prescription line); presence in dictation or history alone is not evidence and gives `unresolved`. The generator always supplies a prescription mention for a resumed drug (346 of 346 events over seeds 0-59) and a generic "continue" cue in about half; it has no resume-specific wording and no resume condition | `labels.status_evidence` |
| A14 | Transitions outside the approved set (decision D3) | The set is unchanged. `compare.is_unsupported_transition`: two statuses with different phases that match no listed transition (`held -> stopped`, anything after `stopped`). The generator checks that none is built (`generate.check_status_transitions`, `GeneratorInvariantError`); the labeller marks any that appears `unresolved` in both families H and T, with or without a cue, instead of raising, skipping or labelling it `consistent`. Same-phase pairs (`held -> held`) are neither transitions nor unsupported. `unknown` and `historical` have no phase | `compare.py`, `labels` H and T |
| A15 | Substitution scenario reliability | Planner now stops a lineage for the forced switch only if it has a designed partner (previously a stop without a partner could use up the scenario, so most seeds had none). This changes generated data and the golden hash beyond the label policy | `plan.py` |

### Where the documents state it

| Decision | Specification | Protocol |
|---|---|---|
| A5 substitution | 2 rule 5 (explicit `substitution_of`, pair forms (a)-(c), no class inference), 5.1 `temporal_change` row | 6.1 (evaluation pairs: a history row and a current mention) |
| A6 status transitions, D2 evidence, A14 unsupported pairs | 6 rule 7, 5.1 (`temporal_change`, `unresolved` rows, status across encounters) | 3.6 (B2 reads status by phase; merge unchanged) |
| A7 cross-encounter differences, D1 precedence | 6 rule 8, 5.1 (`contradiction` is one encounter only), 5.2 `seeded_ambiguity` row | 5.3 (`unresolved` fields) |
| A10 corruption relevance | 5.2 `injected_corruption` row and rule 3 | none |

`seeded_ambiguity` is the construction cause of every `unresolved` pair, including a cross-encounter difference that is deliberately underdetermined
(no evidence of change) and the defensive unsupported-transition pairs; the generator never builds the latter. No baseline is implemented; B2 would
import `compare.py` to read status the same way. See the unversioned amendment note after the specification changelog.

### Decisions still open

1. "Class" for human-authored substitution cases depends on the lexicon (D7); E1 uses the explicit link only.
2. A1 (`degraded` vs `destroyed` for substitution; effect-versus-state split) is unresolved and unchanged.
3. Substitution coverage (13 of 60 seeds had none before the A15 planner change; 47 of 60 have one now), and the section 7.5 target shares and 7.6 sizes against
   the pilot's natural pair mix (about 0.16 contradiction pairs per patient).
4. Whether the cross-encounter `unresolved` pairs should carry a construction cause of their own instead of `seeded_ambiguity` (a later amendment if wanted).

Not produced: `volunteer_deviation`, signal-level corruption, image/audio media, the 7.5 scenario distribution and 7.6 sizes (the pilot realises each
hard case by construction in at least one patient and makes no distributional claim), verified Hindi/Telugu phrases.
