"""Markdown tables for the baseline report, generated from results.json so that every number in the report is a recorded number."""
from __future__ import annotations

from . import SYNTHETIC_LABEL

FIELD_ORDER = ("identity", "strength", "dose_quantity", "frequency", "route", "formulation", "duration", "status", "food_timing")


def _p(x, d=1):
    return "-" if x is None else ("%.*f%%" % (d, 100 * x))


def _n(x, d=3):
    return "-" if x is None else ("%.*f" % (d, x))


def _prf(r):
    return "%s / %s / %s" % (_n(r["precision"], 2), _n(r["recall"], 2), _n(r["f1"], 2))


def _short(name: str) -> str:
    return name.split(" (")[0]


def tables(res: dict) -> str:
    L = ["> **%s**" % SYNTHETIC_LABEL, ""]
    c = res["corpus"]
    L += ["### Corpus `%s` %s (seed %d, %d pilot patients)" % (c["id"], c["version"], c["seed"], c["n_patients"]), "",
          "gold_hash `%s`, render_hash `%s`, manifest file sha256 `%s`, pilot dataset hash `%s`" % (c["gold_hash"][:16], c["render_hash"][:16], c.get("manifest_file_sha256", "-")[:16], c.get("pilot_dataset_hash", "-")[:16]), "",
          "| item | count |", "|---|---|", "| pilot mentions (all sources) | %d |" % c["totals"]["mentions"], "| printed-prescription gold lines rendered | %d |" % c["totals"]["rx_printed_lines"],
          "| English dictation gold lines rendered | %d |" % c["totals"]["dictation_en_lines"], "| images (sources x profiles) | %d |" % c["images"], "| audio clips (sources x profiles) | %d |" % c["audios"],
          "| handwritten-prescription lines NOT rendered | %d |" % c["not_rendered"]["rx_handwritten_lines"],
          "| non-English dictation lines NOT rendered | %d (%d sources) |" % (c["not_rendered"]["dictation_non_english_lines"], c["not_rendered"]["dictation_non_english_sources"]),
          "| history-record lines NOT rendered (text path) | %d |" % c["not_rendered"]["history_lines"], ""]
    L += ["### OCR (Windows OCR) by image profile", "",
          "| profile | images | engine failures | gold lines | CER | character accuracy | WER | line exact | digit-seq exact | drug name exact / near / miss | docs perfect | good (<=5% CER) | degraded (<=50%) | severe (>50%) | empty | failed | severe-failure rate | spurious tokens / image | tokens without confidence |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for prof, v in res["ocr"].items():
        d = v["documents"]
        L.append("| %s | %d | %d | %d | %s | %s | %s | %s | %s | %s / %s / %s | %d | %d | %d | %d | %d | %d | %s | %s | %s |" % (
            prof, v["images"], v["engine_failures"]["count"], v["gold_lines"], _p(v["cer"]), _p(v["character_accuracy"]), _p(v["wer"]), _p(v["line_exact_match"]), _p(v["digit_sequence_exact"]),
            _p(v["drug_name"]["exact"]), _p(v["drug_name"]["near_1_edit"]), _p(v["drug_name"]["miss"]), d["perfect"], d["good"], d["degraded"], d["severe"], d["empty"], d["engine_failure"],
            _p(v["severe_failure_rate"]), _n(v["spurious_tokens_per_image"], 2), _p(v["tokens_without_confidence"], 0)))
    L += ["", "### ASR (faster-whisper small) by audio profile", "",
          "| profile | clips | failures | gold lines | WER | CER | character accuracy | clips with every line exact | drug name exact / near / miss | number+unit error | median start err (s) | median end err (s) | non-speech words / clip | language=en | ECE | real-time factor |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for prof, v in res["asr"].items():
        L.append("| %s | %d | %d | %d | %s | %s | %s | %s | %s / %s / %s | %s | %s | %s | %s | %s | %s | %s |" % (
            prof, v["clips"], v["engine_failures"]["count"], v["gold_lines"], _p(v["wer"]), _p(v["cer"]), _p(v["character_accuracy"]), _p(v["clips_perfect"]),
            _p(v["drug_name"]["exact"]), _p(v["drug_name"]["near_1_edit"]), _p(v["drug_name"]["miss"]), _p(v["number_unit_error_rate"]), _n(v["median_start_error_s"], 2),
            _n(v["median_end_error_s"], 2), _n(v["gap_words_per_clip"], 2), _p(v["language_en_fraction"], 0), _n(v["ece"]), _n(v["real_time_factor"], 2)))
    nc = res.get("asr_negative_controls")
    if nc:
        L += ["", "### ASR negative controls (audio with no speech; any word is a false transcription)", "",
              "Supplementary set of %d clips (12 per kind, seeded durations 3-10 s and levels), hash `%s`; plus the 3 controls of the main manifest: %s." % (
                  nc["clips"], nc["controls_hash"][:16], "; ".join("%s %d words" % (k, v["words"]) for k, v in res.get("asr_manifest_controls", {}).items())), "",
              "| kind | clips | clips with text | false-transcription rate | words / minute | characters in total | languages reported | example output |", "|---|---|---|---|---|---|---|---|"]
        for k, v in nc["kinds"].items():
            L.append("| %s | %d | %d | %s | %s | %d | %s | %s |" % (k, v["clips"], v["clips_with_text"], _p(v["false_transcription_rate"]), _n(v["words_per_minute"], 1), v["chars_total"],
                                                                  ", ".join("%s %d" % kv for kv in sorted(v["languages"].items())) or "-", ("`%s`" % v["examples"][0][:40]) if v["examples"] else "-"))
        L.append("| **all** | %d | %d | %s | | | | |" % (nc["clips"], sum(v["clips_with_text"] for v in nc["kinds"].values()), _p(nc["false_transcription_rate_all"])))
    if "conditions" in res:
        conds = res["conditions"]
        L += ["", "### Extraction and end to end, by condition", "",
              "Engine-read sources replace the text of that source; every other source is clean (or, in the first row, observed) text. Counts are over gold fields of English lines with an aligned statement or none; "
              "code-switched (Hindi/Telugu) dictation lines are out of scope for the English parser and are counted separately, not scored.", "",
              "| condition | gold fields | correct | wrong | missed, flagged | missed, SILENT | no statement for the line | extra | spurious statements | unsupported-language fields (not scored) |", "|---|---|---|---|---|---|---|---|---|---|"]
        for name, v in conds.items():
            t, s = v["field_totals"], v["stats"]
            g = t["gold"] or 1
            L.append("| %s | %d | %s | %s | %s | %s | %s | %d | %d | %d |" % (_short(name), t["gold"], _p(t["correct"] / g), _p(t["wrong"] / g), _p(t["missed_flagged"] / g), _p(t["missed_silent"] / g),
                                                                              _p(t["no_statement"] / g), t["extra"], s.get("spurious_statements", 0), s.get("unsupported_language_gold_fields", 0)))
        pick = [k for k in conds if k.split(" (")[0] in ("TXT-clean", "IMG-P0", "IMG-P3", "AUD-A0", "AUD-A2", "MM-heavy")]
        L += ["", "Attribute-level precision / recall / F1 (TP = correct; FP = wrong + extra; FN = wrong + missed + no statement; identity: positives are resolved gold identities):", "",
              "| attribute | " + " | ".join(_short(k) for k in pick) + " |", "|---|" + "---|" * len(pick)]
        for f in FIELD_ORDER:
            row = []
            for k in pick:
                v = conds[k]
                row.append(_prf(v["identity_prf"] if f == "identity" else v["field_prf"][f]))
            L.append("| %s | %s |" % (f, " | ".join(row)))
        row = [_prf(conds[k]["field_totals_prf"]) for k in pick]
        L.append("| **all fields (excluding identity)** | %s |" % " | ".join(row))
        L += ["", "Identity resolution (aligned mentions): correct / wrong (false merge or false resolution) / left unresolved / gold UNMAPPED correctly unmapped:", "",
              "| condition | correct | wrong | left unresolved | unmapped correct |", "|---|---|---|---|---|"]
        for name, v in conds.items():
            i = v["identity"]
            L.append("| %s | %d | %d | %d | %d |" % (_short(name), i.get("resolved_correct", 0), i.get("wrong", 0), i.get("left_unresolved", 0), i.get("unmapped_correct", 0)))
        L += ["", "End-to-end (E3 timeline evaluation of the full patient records, unchanged E3):", "",
              "| condition | event-pair F1 | lineage-pair F1 | relationship F1 | provenance valid | invented status | schema problems |", "|---|---|---|---|---|---|---|"]
        for name, v in conds.items():
            e = v["e3"]
            L.append("| %s | %s | %s | %s | %s | %s | %d |" % (_short(name), _n(e["event_pairs_f1"]), _n(e["lineage_pairs_f1"]), _n(e["relationships_f1"]), _n(e["provenance_valid_rate"]),
                                                              _n(e["invented_status_rate"]), v["stats"].get("validation_problems", 0)))
    if res.get("propagation"):
        L += ["", "### Propagation of engine errors into structured extraction", "",
              "Gold fields of engine-read lines that the clean-text parser got right, and what became of each under the engine's output:", "",
              "| condition | fields | preserved | misread (wrong value) | dropped, flagged | dropped, silently | whole line without statement |", "|---|---|---|---|---|---|---|"]
        for name, v in res["propagation"].items():
            o = v["rates"]
            L.append("| %s | %d | %s | %s | %s | %s | %s |" % (_short(name), v["base_correct_fields"], _p(o["preserved"]), _p(o["misread (wrong value stated)"]), _p(o["dropped but flagged unresolved"]),
                                                              _p(o["dropped silently"]), _p(o["whole line produced no statement"])))
    a = res.get("audit")
    if a:
        d = a["denominator"]
        L += ["", "### Extraction audit corpus `%s` %s (authored probes)" % (a["audit_id"], a["audit_version"]), "",
              "Denominator: %d attributes in %d probes (%s). **Silent drops: %d = %d silent_drop + %d correct_partial_drop, %.2f%% of %d.** Wrong values: %d (%.2f%%). Spurious statements: %d. Missing statements: %d. "
              "Probes with at least one silent drop: %d of %d." % (
                  d["attributes"], d["probes"], ", ".join("%s %d" % kv for kv in sorted(d["by_kind"].items())), a["silent_drops"], a["silent_drop_breakdown"]["silent_drop"],
                  a["silent_drop_breakdown"]["correct_partial_drop"], 100 * a["silent_drop_rate"], d["attributes"], a["outcomes"].get("wrong_value", 0), 100 * a["wrong_value_rate"],
                  a["statements"]["spurious"], a["statements"]["missing"], a["probes_with_a_silent_drop"], d["probes"]), "",
              "| attribute | attributes | expected values | correct | wrong value (on a value) | wrong value (on a flag/absent expectation) | flagged | resolved (allowed) | silent drops | precision of stated values | recall of expected values |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for f, v in a["by_field"].items():
            L.append("| %s | %d | %d | %d | %d | %d | %d | %d | %d | %s | %s |" % (f, v["attributes"], v["value_attributes"], v["correct"], v["wrong_value_on_value"], v["wrong_value_on_flag_or_absent"],
                                                                                    v["flagged"], v["resolved"], v["silent_drops"], _p(v["precision_of_stated_values"]), _p(v["recall_of_value_attributes"])))
        ng, tp = a["negation"], a["temporality"]
        L += ["", "Negation (probes where the text says the medication is NOT prescribed: %d): correctly produced no prescribed statement in %d (recall %s). Temporality (%s): %d attributes, %s; wrong-value rate %s." % (
            ng["probes_expecting_no_prescribed_statement"], ng["correctly_produced_none"], _p(ng["recall"]), ", ".join(tp["categories"]), tp["attributes"],
            ", ".join("%s %d" % kv for kv in sorted(tp["outcomes"].items())), _p(tp["wrong_value_rate"])), "",
              "| category | attributes | correct | silent drop (incl. partial) | wrong value | flagged / resolved |", "|---|---|---|---|---|---|"]
        for cat, dd in a["by_category"].items():
            n = sum(dd.values())
            L.append("| %s | %d | %d | %d | %d | %d |" % (cat, n, dd.get("correct", 0), dd.get("silent_drop", 0) + dd.get("correct_partial_drop", 0), dd.get("wrong_value", 0), dd.get("flagged", 0) + dd.get("resolved", 0)))
    return "\n".join(L)
