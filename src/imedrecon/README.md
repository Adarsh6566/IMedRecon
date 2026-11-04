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

## Specification points the pilot had to interpret (none is resolved; each is a single change point)

| # | Point | What E1 does | Where |
|---|---|---|---|
| A1 | 4.1 defines `degraded` as recoverable, but a dropped digit is not recoverable from that mention; 5.2/5.4 need `injected_corruption` pairs to stay determinable | substitution operations -> `degraded`, `mask` -> `destroyed` | `corrupt.OP_EVIDENCE_STATE` |
| A2 | 5.1 population is every same-patient pair sharing an ingredient; that is too many to label by construction | five pair families W, H, U, T, S (see `labels.py`), a subset of 5.1 | `labels.py` |
| A3 | 5.1 `duplicate` wording | only the repeated prescription line in a different surface form (same source type); its pairs with the dictation are `consistent` | `labels.label_patient` |
| A4 | Rules 2 and 3 say nothing about a change of duration or food timing only | planner never changes them for a continuing medication | `plan.py` |
| A5 | Relation of a within-class switch (rule 5) is not given | stopped event vs started event: `temporal_change`, `substitution = true`, cause `seeded_temporal_change` | `labels` S family |
| A6 | A pure stop or hold has no differing field | pair is `consistent`; only a differing strength/frequency with status `changed` is `temporal_change` | `labels` H and T families |
| A7 | History row vs a dictation that contradicts the current prescription | `contradiction` / `seeded_contradiction` (same designed cause, different time point) | `labels` H family |
| A8 | 5.2 rule 4 "field needed to decide" | identity plus every jointly stated compared field; `destroyed` in either mention makes the pair undeterminable | `labels.is_determinable` |
| A9 | History records are cumulative | a stopped lineage is `historical` and an omitted one `unknown` in every later run; history status cells are not compared across time | `build.build_history_run` |
| A10 | Which consistent pairs are `injected_corruption` | any pair where either mention has a corruption record (including incidental `char_noise`) | `labels.consistent_cause` |
| A11 | Frequency granularity (protocol 4.8) | event keeps the finest stated notation; `None` when frequency is disputed; disputed strength leaves event strengths empty | `build.make_event` |

Not produced: `volunteer_deviation`, signal-level corruption, image/audio media, the 7.5 scenario distribution and 7.6 sizes (the pilot realises each
hard case by construction in at least one patient and makes no distributional claim), verified Hindi/Telugu phrases.
