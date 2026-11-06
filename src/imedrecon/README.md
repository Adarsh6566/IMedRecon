# imedrecon — E1: typed event model and pilot generator; E2: longitudinal timeline builder; E3: timeline evaluator; ingestion layer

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
| `timeline/model.py` | E2: typed timeline (`PatientTimeline`, `TimelinePoint`, `TimelineEntry`, `FieldView`, `LineageTrack`, `Transition`, `SubstitutionLink`, `TimelineIssue`). |
| `timeline/build.py` | E2: `build_timeline(patient)`, JSON and hash helpers, `standing_at`. |
| `evaluation/model.py` | E3: result types (`PatientEvaluation`, `DatasetEvaluation`, `PRF`, `BCubed`, `MentionRegistry`). |
| `evaluation/evaluate.py` | E3: `evaluate_patient`, `evaluate_dataset`, `registry_from_patient`, JSON and hash helpers. |
| `ingest/contract.py` | Ingestion: the shared extraction contract (`RecognizedSource`, `TextUnit`, `Token`, reader protocols, locator helpers). |
| `ingest/adapters/` | Ingestion: replaceable readers: `windows_ocr` (images), `ghostscript_pdf` (PDF text layer + rasterise-then-OCR), `whisper_asr` (speech), `static` (tests, replay), `dispatch`. |
| `ingest/parse.py`, `numbers.py` | Ingestion: rule-based English medication statement extraction (no lexicon), spoken numbers. |
| `ingest/history.py` | Ingestion: structured history records (CSV / JSON), conservative date and status reading. |
| `ingest/to_schema.py`, `assemble.py`, `pipeline.py` | Ingestion: statements -> E1 `Mention` + `Evidence`; mentions -> E1 `Event`; `IngestPipeline`, `IngestResult`, `IngestReport`. |
| `ingest/demo.py`, `pilot_bridge.py`, `__main__.py` | Ingestion: synthetic end-to-end demo, E3 harness on the E1 pilot, command line. |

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

## Timeline (E2)

`imedrecon.timeline` re-organises the typed E1 data of **one patient** into a chronological medication timeline that keeps status, event identity, source
references and evidence provenance, and that never resolves a conflict or fills a gap. Standard library only; no OCR, ASR, entity resolution,
cross-modal verification, clinical advice or FHIR.

```python
from imedrecon.timeline import build_timeline, build_timelines, timeline_to_json, timeline_from_json, timeline_hash, standing_at
tl = build_timeline(patient)            # PatientRecord -> PatientTimeline (patient is not modified)
tls = build_timelines(dataset)          # one per patient of a PilotDataset
text = timeline_to_json(tl)             # canonical JSON: sorted keys, fixed separators; lossless with timeline_from_json
standing_at(tl, lineage_id, encounter_id)   # what that encounter's sources record about the lineage, or None (no carry-forward)
```

**Input.** The encounters, sources, mentions and events of a `PatientRecord`. The pair labels are not read, so the E1 gold-label semantics are untouched;
the tests only use them as an independent oracle.

**Structure.**

| Object | Content |
|---|---|
| `PatientTimeline` | `order_basis` (`date` or `index`), `points`, `lineages`, `substitutions`, `issues`, `unplaced` |
| `TimelinePoint` | one encounter in chronological order; its `entries`; the entry ids by `Standing` (`current`, `held`, `stopped`, `historical`, `unknown`) |
| `TimelineEntry` | one E1 event: ids, `status`, `standing`, `origin` (`own_sources`, or `history_only` for a medication known only through the run's history record), per-field `FieldView`s, `mention_ids`, `history_rows`, `previous_event_id`, `previous_values`, `substitution_of` / `substituted_by`, flags |
| `FieldView` | `resolution` `agreed` (one `value`), `disputed` (mentions disagree, `value = None`) or `withheld` (evidence destroyed or not stated, `value = None`); all `candidates` with their mention ids; best `evidence_state`; one `EvidenceRef` (mention id + the E1 `Evidence` with locator and span) per stating mention |
| `LineageTrack` | the entries of one lineage in order, their `transitions`, `silent_encounters`, undated rows that may concern it, substitution links |
| `Transition` | `kind`, `supported`, earlier and later event and status, `via` (`previous_event_id` or `history_row`), `previous_values`, fields disputed in either entry |

**Rules.**

1. *Ordering.* Encounters are ordered by date (specification 6 rule 1), ties by declared index. If any date is missing or invalid the order falls back to the declared
   index for every encounter, so a date is never guessed and dated and undated encounters are never interleaved. Inside an encounter: own-source entries, then
   history-only entries, each by the E1 `canonical_order` and the event id. The result does not depend on the order of the input lists.
2. *Standing is what the encounter's sources record* (started, active, changed -> `current`; held; stopped; historical; unknown). Nothing is carried forward: a medication with
   no evidence at an encounter is simply absent there, and a lineage still current or held that has no entry at a later encounter is listed in `silent_encounters`
   (with a `history_record_missing` issue when the history record itself is absent).
3. *No value is chosen.* Mentions of one entry that disagree (a coarser frequency agrees with a finer one) make the field `disputed`; destroyed evidence makes it
   `withheld`; a destroyed field in one mention is covered by a readable one (best-of rule, specification 4.1). History rows are compared with the current mentions
   (`HistoryComparison`): a difference carried by a later prescription line or a `changed` cue is `evidenced_change`, otherwise `unevidenced` (specification 6 rule 8,
   same predicate as the E1 labeller).
4. *Links are explicit.* Chains use `previous_event_id`; history-only entries use the history row's `represents_event_id`; substitutions use `substitution_of`. Nothing is matched
   by drug name, ingredient or class. A dangling or backwards reference is an issue and produces no transition.
5. *Transitions* (`TransitionKind`): `status_transition` (a listed transition with a status cue or an own prescription line, specification 6 rule 7), `value_change`
   (status `changed`, `previous_values` kept), `continuation`; `omission` (on the list, not restated: status unknown, **never** read as a stop); `history_restatement`
   (stopped, restated as historical); `unevidenced_transition`, `unsupported` (for example `held -> stopped`), `undetermined`: preserved with `supported = false` and an issue,
   not interpreted. The transition set is the E1 one (`compare.TRANSITIONS`).
6. *Substitution.* One `SubstitutionLink` per `substitution_of`; `supported` only if a stopped event and a started event belong to one encounter (specification 2 rule 5).
7. *Undated, conflicting history rows* stay separate entries (`underdetermined`) and are attached to the lineage named by the E1 lineage naming convention (`<lineage>-X`), else flagged `orphan_undated_row`.

**Issue codes** (all sorted, none abort the build): `missing_date`, `invalid_date`, `date_index_disagree`, `tied_dates`, `duplicate_encounter_id`, `duplicate_event_id`,
`duplicate_mention_id`, `missing_mention`, `unknown_encounter`, `broken_chain`, `missing_previous_event`, `changed_without_previous_values`, `unsupported_transition`,
`unevidenced_transition`, `undetermined_transition`, `history_row_without_event`, `unresolved_substitution_reference`, `unsupported_substitution`, `orphan_undated_row`,
`history_record_missing`. Clean E1 data produces none.

**Determinism.** Same input, same canonical JSON; no randomness, clock or hash-order dependence (tested under two `PYTHONHASHSEED` values). The reference hash of the
seed-0, 20-patient timelines is in `tests/golden/timeline_seed0_n20.sha256`. To regenerate it after an intended change:

```
python -c "import sys,hashlib; sys.path[:0]=['src','tests']; import e1_common as C; from imedrecon.timeline import build_timelines, timeline_to_json; print(hashlib.sha256(''.join(timeline_to_json(t) for t in build_timelines(C.dataset())).encode()).hexdigest())"
```

Tests: `python -m unittest discover -s tests -p "test_e2_*.py" -v` (structure, provenance, conflicts, transitions, determinism; and mutated copies for dates, chains, unsupported and
unevidenced transitions, missing history, malformed input).

**Limitations.**

- It is built from the E1 **gold** events and uses the gold `lineage_id` and `previous_event_id`. It does not group or link by itself: a system whose events are fragmented or merged
  would produce a fragmented or merged timeline. Matching across ids (entity resolution) and building from system output are later steps.
- Only encounter dates order the timeline. History-row start and stop dates are reported verbatim, not validated against encounter dates, and not used for ordering. No intra-day order, no time zones.
- Only the approved transition set is recognised, only between consecutive own events of a lineage or from a history row to the event it renders; anything else is `unsupported` or `undetermined`.
- A history-only event is rebuilt by E1 at every later run, so a silently omitted medication appears once per later encounter (each as `unknown`), not once.
- `silent_encounters` is computed only for lineages whose latest recorded standing is current or held; stopped, historical and unknown lineages are not reported as silent.
- `standing` is what an encounter's sources record, not a claim that the patient takes or does not take a medication. The timeline gives no clinical interpretation or recommendation.
- The undated-row attachment depends on the E1 `-X` lineage naming convention (an explicit E1 convention, not drug-name matching); a different producer would need an explicit link field.
- Evidence references copy the E1 `Evidence`, whose locators are the text-level stand-ins of `pilot/render.py`; there is no media.
- Whole-patient in-memory construction only; no streaming or incremental update.

## Evaluation (E3)

`imedrecon.evaluation` scores a **system-produced timeline** against the **E1 reference timeline** (both are E2 `PatientTimeline` objects). It is an evaluator
only: it never builds, repairs or completes a system timeline. Standard library only; no OCR, ASR, entity resolution or model. It does not use or change
`ref_scorer.py` or any statistical method, and it reports no confidence intervals.

```python
from imedrecon.timeline import build_timelines
from imedrecon.evaluation import (evaluate_patient, evaluate_dataset, registry_from_patient, registries_from_dataset, evaluation_to_json, evaluation_hash)
refs = build_timelines(dataset)                                   # reference timelines (E2, from the gold events)
regs = registries_from_dataset(dataset)                           # the input mentions: source, evidence, status cue; no event, lineage or pair
result = evaluate_dataset(refs, systems, regs)                    # systems: {patient_id: PatientTimeline} (or a list)
one = evaluate_patient(refs[0], systems[refs[0].patient_id], regs[refs[0].patient_id], min_jaccard=0.5)
evaluation_to_json(result)                                        # canonical JSON; evaluation_hash(result) for reproducibility checks
```

A system timeline is a `PatientTimeline` whose entries cite input mention ids. A system can produce one by building a `PatientRecord` of its own predicted events and
calling `build_timeline`. Its event and lineage ids are its own.

**How the two sides are related.** Only through the input mentions both cite. Ids are never compared across sides: renaming every system id, or swapping the ids of two
lineages, changes no score, and reusing a gold lineage id for a wrong grouping earns nothing (tested). Static tests check that the evaluator package does not
reference `previous_event_id` or `substitution_of`, the generator, the labeller or `build_timeline`. A system entry *corresponds* to a reference entry when each is the
other's strictly best match by shared mentions (ties: no match) and the Jaccard overlap of their mention sets is at least `min_jaccard` (default 0.5).
Relationships, links, field views and standings are scored only between corresponding entries; a system relationship with an end point that corresponds to
nothing is *unanchored*.

**Metrics** (per patient; `evaluate_dataset` adds micro = counts pooled over patients, and macro = mean over the patients for which the value is defined).
P/R/F1 are tp/(tp+fp), tp/(tp+fn) and 2tp/(2tp+fp+fn); a ratio with an empty denominator is `None`, never 1.

| Area | Keys / counts | Definition |
|---|---|---|
| Event linking (protocol 4.7, spec 10.1) | `prf["event_pairs"]`, `["event_exact"]`, `bcubed["event"]`, `event_fragmented_ref`, `event_fragment_excess`, `event_merged_sys`, `event_merge_excess` | mentions grouped by entry; pairwise P/R/F1 and B-cubed over mentions (an unassigned mention counts as a singleton on that side); exact-group P/R/F1; a reference event spread over k system events is *fragmented* (excess k-1), a system event holding mentions of k reference events is an *incorrect merge* (excess k-1) |
| Lineage assignment | same with the `lineage_` prefix | mentions grouped by lineage; includes history rows; an undated conflicting row is its own reference lineage, so merging it into a lineage counts as a merge |
| Relationships | `prf["relationships"]` and `prf["relationship:<kind>"]` for `status_transition`, `value_change`, `continuation`, `history_restatement`, `omission`; `confusion["relationship_kind"]` | a system transition is a true positive if its end points correspond to the end points of an unmatched reference transition of the same kind **and** its provenance is valid; otherwise `rel_false_transition`, `rel_unanchored`, `rel_kind_confusion`, `rel_duplicate` or `rel_invalid_evidence` (false positive); an unmatched reference transition is a false negative (`rel_missing` if the system said nothing between the two events) |
| Substitution links | `prf["substitution_links"]`, `link_false`, `link_unanchored`, `link_duplicate`, `link_invalid_evidence`, `links_supported_agree` | a link is a true positive if both ends correspond to the ends of an unmatched reference link and its end points have valid evidence |
| Status (spec 10.1) | `rates["standing_agreement"]`, `status_macro_f1`, `confusion["status"]` | over corresponding entries; macro-F1 over the reference statuses present |
| Provenance | `prov_relationships`, `prov_valid`, `prov_invalid:<reason>`, `prov_refs`, `prov_refs_invalid`, rates `provenance_valid_rate`, `evidence_ref_valid_rate` | every predicted transition and link is checked against the input mentions (see below) |
| Conservatism | `unsupported_ref/abstained/overreach/unanchored/agreed/spurious`, `over_deferral`, `comparisons_*`, `fields_ambiguous_*`, `fields_agreed_over_withheld`, `invented_status`, `undated_*`; rates `unsupported_overreach_rate`, `over_deferral_rate`, `unevidenced_overreach_rate`, `evidenced_over_cautious_rate`, `value_choice_rate`, `over_withheld_rate`, `invented_status_rate`, `undated_preserved_rate` | see below |

**Provenance.** The registry holds, for each input mention, its source id, source type, status cue and stated fields with their evidence. A predicted relationship is
valid only if both end points exist and each end point (i) cites mentions that exist, (ii) has every evidence reference pointing at a mention of that entry that states the
field with exactly the registered evidence (source, locator, span, state), and (iii) has valid identity evidence; plus per kind: `status_transition` needs a prescription mention or
a status cue in the later entry (specification 6 rule 7); `value_change` needs `previous_values`, a prescription mention or a `changed` cue, and valid evidence for each
changed field the entry states; `history_restatement` and `omission` need a later entry made of history rows. An invalid relationship is never a true positive, even when its
structure is right. Reasons are counted as `prov_invalid:<reason>`.

**Conservative handling.** (a) *Unsupported or unresolved reference relationships* (`unsupported`, `unevidenced_transition`, `undetermined` in the reference): the system
*abstains* (no supported-kind transition between the corresponding entries) or *overreaches*. (b) *Over-deferral*: the system labels a supported reference relationship with
one of the unsupported kinds (a false negative that is not a false positive). (c) *Ambiguous history comparisons* (`HistoryComparison`, keyed by the two mention ids): a reference
`unevidenced` difference that the system reports as `evidenced_change` is overreach; the reverse is over-caution. (d) *Ambiguous fields*: for reference fields that are `disputed` or
`withheld`, a system `value` is a chosen value (`value_choice_rate`); withholding a reference-agreed field is `over_withheld`. (e) *Invented status*: a corresponding reference entry with
standing `unknown` that the system gives a status. (f) *Undated conflicting rows* are preserved if the system keeps them `underdetermined` and out of the lineage they may concern.

**Design decisions to confirm** (none is a specification statement; each is one parameter or rule in `evaluate.py`): the correspondence rule and `min_jaccard` = 0.5; strict provenance
gating of true positives; unassigned mentions as singletons in B-cubed; a mention cited by several system entries is assigned to the first by event id and counted in `mentions_multi_assigned`;
relationships between non-corresponding entries are unanchored false positives; supported/unsupported flags of a system transition are not scored on their own (kinds are).

**Determinism.** Same inputs, same canonical JSON (tested under two `PYTHONHASHSEED` values, patient order and input order irrelevant). `tests/golden/evaluation_seed0_n20.sha256` is the hash
of the seed-0 evaluation of a fixed defect set (`perturb` in `tests/test_e3_evaluation.py`); regenerate it after an intended change with
`python -c "import sys; sys.path[:0]=['src','tests']; import test_e3_evaluation as T; print(T.evaluation_hash(T.perturbed_evaluation(0)))"`.
Tests: `python -m unittest discover -s tests -p "test_e3_*.py" -v`; `tests/e3_mutate.py` builds synthetic system timelines (incorrect merges, fragmented lineages, missing, false and
duplicated relationships, forged evidence references, changed kinds, chosen values, invented statuses).

**Limitations.**

- Scores are on the text-level pilot with the E1 gold reference; there is no real system, so no number here says anything about a system's quality. The pilot never contains an unsupported or unevidenced
  reference relationship, so the conservative-handling rates for those are `None` on generated data and are exercised only by mutated references.
- The system side is trusted only for what it cites; a system that cites no mention of an event is simply missing that event. A system that refuses to link anything scores recall 0, not an error.
- Relationships are scored per transition between corresponding entries; there is no partial credit for a right kind between wrongly merged or fragmented events, and the Jaccard threshold is a single global
  choice. Fragmented events whose parts tie are unmatched.
- Provenance checks establish that cited evidence exists and says what is claimed. They do not check that the evidence is *sufficient* beyond the per-kind rules above.
- The reference can contain a `value_change` whose changed field no mention states (E1 changes the strength of an unmapped drug): it is accepted with the prescription line or `changed` cue as evidence. Whether such
  a change should be a reference relationship at all is an open E1 data decision.
- Patient-level aggregation reports micro and macro values only; there are no intervals, no weighting by patient size and no hypothesis test (statistical methods are out of scope).
- Only text-level mentions; no media, no signal-level evidence.

## Ingestion (prescription images and PDFs, dictations, history records)

`imedrecon.ingest` turns real input files into the typed E1 schema, so that E2 builds the timeline and E3 can score it. It is a first, rule-based layer: **not clinically
validated, not production ready, English only.** It reads files; it never trains or downloads a model.

```
file ──adapter──▶ RecognizedSource (TextUnits with per-word locator + confidence) ──parse──▶ Statements ──▶ Mention + Evidence ──assemble──▶ Event ──▶ PatientRecord
 .png/.jpg   WindowsOcrReader                                                            fields, unresolved,        (E1 schema)      ──▶ E2 timeline ──▶ E3
 .pdf        GhostscriptPdfReader (text layer, else rasterise → image reader)             negated, hedged
 .wav/.mp3…  WhisperTranscriber (faster-whisper)
 .csv/.json  read_history (structured rows)
```

**Run it.**

```
python -m imedrecon.ingest demo --out artifacts/ingest_demo        # synthetic files -> real OCR / ASR / Ghostscript -> record, report, timeline (about 20 s)
python -m imedrecon.ingest run manifest.json --out DIR [--lexicon lexicon.json] [--whisper-model small]
python -m imedrecon.ingest pilot --seed 0 --patients 20            # ingest the E1 pilot's recognised text, score with E3 (no OCR / ASR, under a second)
```

(PowerShell: `$env:PYTHONPATH="src"` first.) A manifest is `{"patient_id": "...", "encounters": [{"encounter_id": "E1", "date": "2025-01-06", "documents": ["rx.png"], "dictations": ["d.wav"],
"history": ["h.csv"]}], "history_columns": [...optional...]}`; encounters are read in the order given. A lexicon is `{"written name": ["generic id", ...]}`; without one every identity is
`UNMAPPED` with the written name as the brand, and a brand and a generic written differently are different identities (no entity resolution is attempted).

**Python.**

```python
from imedrecon.ingest import IngestPipeline, EncounterInput
result = IngestPipeline().ingest("P1", [EncounterInput("E1", "2025-01-06", documents=["rx.png"], dictations=["d.wav"]), EncounterInput("E2", "2025-04-07", documents=["rx2.pdf"], history=["h.csv"])])
result.record        # PatientRecord (E1 types); result.report  # IngestReport; result.timeline()  # E2 PatientTimeline
# already recognised text (replay, tests, another engine): IngestPipeline().ingest_recognized("P1", [RecognizedEncounter("E1", "2025-01-06", [recognized_source, ...])])
```

**Engines and their requirements.** Each is a small adapter; anything that returns a `RecognizedSource` can replace it (`DocumentReader.read(path, source_id)`, `SpeechTranscriber.transcribe(path, source_id)`).

| Input | Engine (pretrained) | Requires | Notes |
|---|---|---|---|
| image | Windows built-in OCR (`Windows.Media.Ocr`) through `winocr.ps1` | Windows, Windows PowerShell 5.1, an installed OCR language (en-US here) | printed text only; no handwriting; reports **no confidence** (tokens carry `None`, which becomes *degraded* evidence); word boxes in pixels |
| PDF with text | Ghostscript `txtwrite` | Ghostscript on PATH, `CLINIXMR_GS`, or `Program Files\gs` (AGPL, not bundled) | exact digital text with character-accurate boxes in points; correctness of the text layer is the producer's |
| scanned PDF | Ghostscript rasterise (200 dpi) + the image reader | as above | page number is kept; boxes in pixels at that dpi (`page_units`) |
| speech | `faster-whisper` (CTranslate2 Whisper), model `small`, CPU int8 | `faster-whisper` (installed here, with `ctranslate2`, `av`, `onnxruntime`, `tokenizers`, `huggingface_hub`) and the model **already in the local Hugging Face cache** | never downloads (`local_files_only`); word timestamps and word probabilities kept; language detected, non-English units are ignored with a reason |
| history | CSV / JSON | none | cells are the evidence (`record_id`, `column`) |
| demo only | Pillow, Windows speech synthesis | Pillow, `System.Speech` | to create the synthetic inputs |

Optional third-party engines are imported by name at call time (`importlib`), so the package imports with the standard library alone (the E1 tests scan all of `src/imedrecon` for that).

**What is extracted.** Medication name (no lexicon: the written name), formulation, strength (single, `a/b` combinations, `mg/ml` and `mg/5ml`), dose quantity, frequency (OD, BD, TDS, QID, HS,
`1-0-1` style with slots, "once/twice/three times a day", every N hours, PRN, STAT), duration, food timing, route, and status cues (start, continue, change/increase/decrease, stop, hold,
"was taking"). Spoken numbers (`five hundred`, `two point five`) are read; colloquial `two fifty` is read as 250 and flagged. Every stated field has an `Evidence`: locator of the recognised
words (page box / time span / record cell), character span in `rendered_text`, and the system's evidence state. `report.mentions` keeps the raw text, the confidence and the flags of each field.

**What is never invented.** No default dose, frequency, route or status; no value when the text conflicts or cannot be read.

| Situation | Result |
|---|---|
| a field is mentioned but unreadable or two readings conflict (`500 mg or 850 mg`, `BD, TDS`) | the field is **not stated**; an `UnresolvedItem` with reason, raw text, candidates and locator |
| ambiguous abbreviation (`OD` for eye drops: once daily or right eye) | unresolved (`ambiguous_abbreviation`) |
| unsupported frequency / duration (`weekly`, taper, `till follow up`) | unresolved |
| negation, prohibition, allergy (`do not take`, `not on`, `no longer taking`, `allergic to`) | **no mention is created**; an `ExcludedItem` (flags `possible_discontinuation`, `prohibition_or_stop_ambiguous`) |
| "do not stop X" | status unresolved (`negated_cue`), medication kept |
| hedged text (`maybe`, `approximately`, `?`) | evidence degraded; the event lists the fields as unresolved |
| low recognition confidence (< 0.6) | field flagged `low_confidence`, evidence degraded, listed in the event's `unresolved_fields` |
| any word the parser does not understand inside a statement (for example an untranslated cue such as `band karo`) | `unparsed_residual` flag; the event gets **no implied status** |
| unit with no medication anchor, wrong language, or unreadable | `IgnoredUnit` with reason |
| conflicting values across sources of one event | the event field is empty, `disputed_values` lists every candidate; E2 shows it as `disputed` |
| conflicting status cues across sources; "continue" next to a different regimen | status `unknown`, `disputed_values["status"]` lists both |

**Event assembly rules** (system side only; no gold link is read). One event per (encounter, identity key); the same key in a later encounter is the same lineage. Status: an explicit cue; else, only for a drug
on a prescription (not a dictation alone), implied from the previous list as in specification 2 rules 1-4 - absent before: started; present and equal: active; a regimen field differs: changed (previous values
recorded); previously held: active; previously stopped: `unknown`; **no earlier record at all: `unknown`** (a "new" drug cannot be claimed without a previous list). History rows: dated rows join the event of
their encounter; undated rows that disagree and rows with no event in their encounter become history-only events (`historical` if stopped before the encounter, otherwise `unknown`, never "stopped").
Numeric ambiguous dates (`06/01/2025`) stay empty and are reported.

**Evidence state of ingested evidence** is the system's own assessment (exact digital text: clear; confidence >= 0.85: clear; unknown or lower confidence, or hedged: degraded; never destroyed). E1's validator ties
that field to a corruption mask, so one check ("evidence_state ... differs from the corruption mask") does not apply to recognised evidence; the pipeline counts it in `report.config` instead of reporting it
as a defect. Every other validator finding is reported in `report.validation_problems` (none on any run so far).

**Replaceability.** Reconciliation sees only `RecognizedSource` / `TextUnit` / `Token`. To add an engine (a handwriting model, another ASR), implement `read` or `transcribe` and pass it to `IngestPipeline`;
`StaticDocumentReader` and `StaticTranscriber` replay recorded output without any engine.

**Evaluation on the pilot.** `python -m imedrecon.ingest pilot` feeds each E1 source line's `observed_text` (the corrupted reference stream) to the pipeline and scores the result with E3. It reads mention texts, source ids, line
indexes and encounter dates only (tested: deleting the gold events and pairs changes nothing; static checks forbid event, lineage and pair attributes in the input builders). The only evaluation-side link is the re-keying of a system
mention to the gold mention at the same (source id, line index), so that E3 can relate the two timelines. Seed 0, 20 patients: with no lexicon, relationship F1 0.26 and event-pair F1 0.50; with the pilot catalogue as a
user lexicon (held-out brands unmapped), relationship F1 0.52 and event-pair F1 0.71. Strength is read correctly for 319 of 349 gold-stated strengths (the misses are mostly the injected corruptions it is meant to read as written), frequency
for 300 of 353 (the code-switched dictations are mostly unreadable to an English parser, and are reported as unresolved). These describe a rule-based parser on synthetic text, not a system's clinical accuracy.

**Limitations.**

- English only. Hindi and Telugu dictation is not parsed (and E1's phrase banks are unreviewed); such text is reported as unparsed residual or ignored, never guessed.
- Printed prescriptions only: the Windows engine cannot read handwriting, and nothing detects handwriting (every document is typed `rx_printed`). Handwriting needs another engine (an owner decision, below).
- Lexicon-free identity: a medication is recognised only if it has a form word ("Tab"), a status cue ("Stop") or a strength next to it ("Metformin 500 mg"), or follows "not taking"; a bare "metformin twice a day" is not detected.
  The written name is the identity: brand vs generic spellings, abbreviations and ASR misspellings (`amlodobene`) create separate events; nothing is fuzzy matched and no entity resolution is done.
- The parser is a set of regular expressions: no sentence parsing, no coreference ("the same dose"), no relative dates, no tapering schedules, no PRN indications, no multi-drug shared instructions.
- A speech segment is split into statements by anchors; a medication named in one sentence and instructed in the next is not joined.
- No reading-order or table analysis of scanned documents; each OCR line is a unit. Headers, signatures and other text are ignored (reported as `no_medication_anchor`).
- The timeline inherits the E2 limits (gold-free but identity by written name; first-encounter statuses are `unknown`, whereas the E1 generator calls them `started`).
- The demo audio is synthetic speech and the demo documents are rendered text: recognition on real handwriting, real clinic audio or noisy scans is untested.

**Decisions that need the owner:** (1) accept Windows OCR and Whisper `small` as the default engines, or choose others (handwriting needs a new pretrained model, which means installing packages and downloading weights - not done);
(2) a drug lexicon (IMR-DrugLex, D7) - without it identities are written names; (3) first encounter with no earlier record and no cue: `unknown` (implemented) or `started` (E1's generator convention);
(4) unknown recognition confidence treated as degraded (implemented) rather than clear; (5) whether the E1 validator's evidence-state/corruption-mask check should be relaxed for system-produced records (currently counted, not reported).

### IMR-DrugLex and medication entity resolution

`ingest/druglex.py` + `ingest/data/imr_druglex_v1.json` (version `IMR-DrugLex 1.0.0`) resolve a written medication NAME to canonical generic ids. It covers the synthetic pilot catalogue (whose brands are invented placeholders; the pilot's held-out brands are deliberately absent) and the ingestion demo. It is not clinical knowledge and not a complete vocabulary.

* Matching is exact on a normalised string against curated alias kinds: `generic_exact`, `synonym`, `spelling_variant`, `brand_exact`, `asr_error_alias` (speech sources only), `ocr_error_alias` (documents only), `combination_components` (plain generics only). Trailing salt words are removed (`+salt_removed`). No fuzzy matching.
* Strength, dose, frequency and formulation are never part of the name. Release type (SR, XR, extended release ...) is recorded in the resolution and as a mention flag `release_type:<type>`; it is not merged into the identity.
* Every mention keeps the original text (`rendered_text`, the report's `original_text`), the matched alias, the method and the lexicon version (`ingest_report.json` -> `mentions[].resolution`). The written brand stays in `Mention.brand`.
* `ambiguous` (listed stems, an alias with two identities, a name whose strength has more components than the name has ingredients) and `unknown` names stay `UNMAPPED`, never merge into another event, and appear in the report as `identity_resolution` unresolved items with candidates. A multi-component strength for a combination matched from separate names is not assigned by position.
* Use: `IngestPipeline(lexicon=DrugLex.load())`; the CLI uses it by default (`--no-lexicon` / `--lexicon none` to switch off, `--lexicon FILE.json` for a plain user table). The pipeline default is unchanged (no lexicon).
* Limits: resolution reads what is WRITTEN. A look-alike brand swap that is itself the text (Glimera written for Glumera) resolves to the written product; the benchmark pilot contains such injected swaps (about 10 of 6.4k resolved pilot mentions on seeds 0-19). Misspellings not in the table stay unresolved.

## Reconciliation (cross-modal)

`reconcile/` (`engine.py`, `model.py`, `pilot.py`, `__main__.py`) compares what the independently extracted sources of one medication say. Input: a system `PatientRecord` (ingestion + IMR-DrugLex) and its E2 timeline; it reads no gold data and changes neither.

* Matching: the ingestion layer's events (resolved generic ids, or the same written name for UNMAPPED). Unresolved identities are never matched to another medication; each raises an `identity_unresolved` case.
* Per field (strength, dose, frequency, duration, formulation, route, food timing, status; `compare.agree` semantics) the outcome is `agreement` (two or more sources; `weak` if all evidence is degraded), `single_source`, `contradiction` (current sources differ; every value kept, none chosen), `missing`, `temporal_change`, `unevidenced_difference` or `insufficient_evidence`. A source that covers the medication but lacks a field another source states raises a `missing` case.
* History rows are an earlier time point: a difference is a `temporal_change` only if the current encounter evidences it (a prescription line or a `changed` cue states the new value, E2's `evidenced_change`; for status a listed transition plus a cue or prescription); otherwise `unevidenced_difference`, which stays unresolved.
* Across encounters (E2 transitions, `LineageStep`): a value difference is a `temporal_change` only if the later event is `changed` and states it with a prescription line / cue; a difference under an unchanged status is an `unevidenced_difference`; disputed values are `undetermined`; an omission is never a stop.
* Every compared value (`ValueRef`) keeps mention id, source id and type, the recognised text of the evidence span, its character span, the locator (box / time span / record cell) and the evidence state.
* `PairFinding`s give consistent / duplicate / contradiction / temporal_change / unresolved for same-encounter mention pairs, on the axis of the E1 pair labels. `reconcile/pilot.py` scores them against the gold pair labels after the fact (alignment by source id and line index), next to the unchanged E3 evaluation of the same records.
* Commands: `python -m imedrecon.reconcile demo [--out DIR]` (real OCR / ASR on synthetic files), `python -m imedrecon.reconcile pilot [--seed N] [--patients N]`.
* `possible_recognition_error`: an advisory warning on a contradiction / unevidenced difference whose numbers (strength, dose, duration) differ by one character or a decimal point, or whose dash notations differ by one character, when at least one value's evidence is degraded. The outcome, both values and the pair relation are unchanged; nothing is chosen.
* Routine omissions (a source lacks formulation, route, food timing, dose or duration that another states) are flagged `routine` and kept in `reconciliation.json`; the default text summary hides them (`--detail` shows them). A missing strength, frequency or status stays in the summary.
* Duplicates: identical lines, or adjacent lines of ONE source for the same medication where the shorter restates at least strength plus one more field of the other with no disagreement. Different sources never count.
* `possible_identity_link`: an unresolved written name one character (swap / substitution / insertion, at least 5 letters) from another name of the same encounter is reported as a case and as `unresolved` `identity_link` pairs. The two stay different medications; two resolved events are never linked.
* Limits: values that differ because of a recognition error still look like contradictions (the flag is only advice); misspelled names stay unresolved; no drug-class reasoning.

## Review application (local, human review)

`app/` is a small local web application over the existing pipeline: standard library only (`http.server` plus one static HTML page), no new dependency, bound to 127.0.0.1. There was no frontend before.

```
PYTHONPATH=src python -m imedrecon.app                     # http://127.0.0.1:8765, demonstration preloaded
PYTHONPATH=src python -m imedrecon.app --no-demo           # empty case: upload your own files
PYTHONPATH=src python -m imedrecon.app --demo-mode replay  # demonstration without OCR / ASR engines
```

Workflow: upload images / PDFs, audio and history CSV/JSON per encounter -> run (the existing ingestion + IMR-DrugLex + reconciliation) -> *Extracted events* (original recognized text per source) -> *Timeline* -> *Findings & review* (Agreements, Contradictions, Possible recognition errors, Temporal changes, Unresolved findings, Missing information; routine omissions behind a checkbox) -> click a finding for its evidence (source file, page box / audio span / history cell, recognized text with the evidence highlighted, evidence quality, confidence, audio player or image box when the original file exists) -> confirm, correct or reject.

Safeguards (enforced in `app/service.py`): the machine result is regenerated from the analysis and never edited; a review is a separate record. `confirm` on a contradiction confirms only that the finding is accurate; resolving needs an explicit corrected value and a reason, and the machine contradiction stays shown with both values. Omissions and silent encounters are never turned into a stop; a reviewer may enter a status (one of the defined statuses) only through a noted correction. Every action is appended to `audit.jsonl` (hash-chained: reviewer, UTC timestamp, previous value, corrected value, note, snapshot of the machine result). Machine-generated and human-reviewed findings carry different badges. The application has no function that suggests or prescribes treatment.

**Finding identity and review binding.** A finding's `id` is its *semantic key* (`review/keys.py`): a hash of which question it answers (patient, family `field` / `step` / `missing` / case type, medication, encounter, field, earlier encounter for a step), never of what the machine answered (no value, outcome, evidence, source name or machine-generated event id). Matching is exact, with no similarity matching: another medication name, encounter or field is a different finding and never inherits a review. Two findings of one analysis with identical parts are told apart by their event (then kind) and marked `key_ambiguous`. The machine result is captured separately by the *fingerprint* (`review/fingerprint.py`, SHA-256 of the canonical claim). A review stores `(key, fingerprint)`; it is effective only while the finding with that key still has that fingerprint. If the same key now has another fingerprint, the review is `superseded`: shown as an earlier review beside the new machine result, the finding is back in the queue, and a `superseded` event is appended to the hash-chained audit trail once per (decision, new fingerprint) after each analysis. If no finding has the key any more, an `orphaned` event is appended and the decision is listed under `orphaned_reviews`; it is never attached to another finding. Decisions are never edited or removed. Internal event or mention ids are part of the claim, so a renumbering supersedes (conservative: re-review rather than carry over).

The demonstration (`app/demo.py`) reuses the ingestion demo inputs plus an extra E2 clinic note and dictation: metformin 500 -> 1000 mg, amlodipine stopped, aspirin 150 mg vs 75 mg (genuine contradiction, two sources), omeprazole 40 mg vs 20 mg (possible recognition error), unresolved omeprazole status and metformin omission. Real mode needs Windows OCR, Ghostscript, faster-whisper and Pillow; otherwise it replays the recognised text. Limits: one case at a time, in memory plus files under `--workdir`; no accounts or authentication (localhost research use); reviewer names are typed, not verified.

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
