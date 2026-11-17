"""Negation and status cues in the Day 7b validation: separate the ASR failure (did the negation word / status cue survive transcription?) from the downstream parser interaction (does the unchanged
parser still record the negation when the rest of the sentence, usually the drug name, was garbled?). Reads the saved result JSONs; runs no speech engine. The parser and scorer are not modified:
the only extra parser call is the counterfactual "same transcript, drug name repaired to the spoken one" (text built here, parsed by the unchanged `extract_statements`).

usage: PYTHONPATH="src;." python docs/benchmark/i4-validation/negation_analysis.py docs/benchmark/i4-validation/results [--json OUT]
"""
import collections
import json
import os
import re
import sys

sys.path[:0] = ["src", "."]
from imrbench import asr_validate as V      # noqa: E402

R = sys.argv[1]
OUT = sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None
CONFIGS = [("neg__cond-1_prompt-none_vad-none.json", "baseline: no VAD, no prompt"), ("neg__cond-0_prompt-none_vad-default.json", "VAD, no prompt"),
           ("neg__cond-0_prompt-catalogue_vad-default.json", "VAD + catalogue prompt (provisional)")]
LEVEL = {"A0": "clean (A0)", "A2": "noisy room (A2: echo + 10 dB noise + clipping)"}


def repaired(gold_text, hyp_text, name):
    """The transcript with the garbled drug-name span replaced by the spoken name: the span between the word 'tablet(s)' and the first digit. None if the span cannot be located."""
    m = re.search(r"(?i)(tablets?,?\s+)(.+?)(\s+\d)", hyp_text)
    if not m:
        return None
    return hyp_text[:m.start(2)] + name + hyp_text[m.end(2):]


def negated(text):
    return V.signature(V.gold_units(text))["negated"]


report = {}
for fname, label in CONFIGS:
    p = os.path.join(R, fname)
    if not os.path.exists(p):
        print(label, ": NOT AVAILABLE")
        continue
    r = json.load(open(p, encoding="utf-8"))
    rows = [x for x in r["rows"] if x["id"].startswith("NEG")]
    cues = [x for x in r["rows"] if x["id"].startswith("CUE")]
    rep = {}
    for prof in ("A0", "A2"):
        neg = [x for x in rows if x["profile"] == prof and x["meta"]["negated"]]
        aff = [x for x in rows if x["profile"] == prof and not x["meta"]["negated"]]
        cs = [x for x in cues if x["profile"] == prof]
        flips = [x for x in neg if x["polarity_flip"]]
        neg_word_kept = [x for x in neg if x["neg_word_hyp"]]
        name_ok = [x for x in neg if x["name_outcome"] == "exact"]
        d = {"negated_sentences": len(neg), "polarity_flips": len(flips), "polarity_flip_rate": round(len(flips) / len(neg), 4),
             "negation_word_retained": len(neg_word_kept), "negation_word_retention_rate": round(len(neg_word_kept) / len(neg), 4),
             "affirmative_sentences": len(aff), "affirmative_flips": sum(1 for x in aff if x["polarity_flip"]), "negation_word_inserted_in_affirmative": sum(1 for x in aff if x["neg_word_hyp"] and not x["neg_word_gold"]),
             "no_statement_negated": sum(1 for x in neg if x["no_statement"]), "no_statement_affirmative": sum(1 for x in aff if x["no_statement"]),
             "drug_name_exact_in_negated": "%d/%d" % (len(name_ok), len(neg)),
             "flips_with_garbled_name": sum(1 for x in flips if x["name_outcome"] != "exact"), "flips_with_correct_name": sum(1 for x in flips if x["name_outcome"] == "exact"),
             "negated_without_flip_but_garbled_name": sum(1 for x in neg if not x["polarity_flip"] and x["name_outcome"] != "exact"),
             "status_cue_sentences": len(cs), "status_cue_exact_word": sum(1 for x in cs if x["cue_words_hyp"] == [x["meta"]["cue"]]),
             "status_cue_recorded_by_parser": sum(1 for x in cs if x["status_match"]),
             "status_cue_inflected_but_recorded": sum(1 for x in cs if x["status_match"] and x["cue_words_hyp"] != [x["meta"]["cue"]]),
             "status_cue_misheard_and_status_unrecorded": collections.Counter("%s->%s" % (x["meta"]["cue"], x["hyp"].split()[0].lower().strip(",.")) for x in cs if not x["status_match"])}
        d["status_cue_misheard_and_status_unrecorded"] = dict(d["status_cue_misheard_and_status_unrecorded"])
        d["flips_by_drug"] = dict(collections.Counter(x["gold"].split("tablet ")[1].split()[0] for x in flips if "tablet " in x["gold"]))
        d["flips_by_negation_wording"] = dict(collections.Counter(x["meta"]["cue"] for x in flips))
        # counterfactual with the unchanged parser: is the negation recorded once the drug name in the SAME transcript is repaired?
        fixed, tested = 0, 0
        ex = []
        for x in flips:
            t = repaired(x["gold"], x["hyp"], x["gold"].split("tablet ")[1].split()[0])
            if t is not None:
                tested += 1
                ok = negated(t)
                fixed += 1 if ok else 0
            if len(ex) < 8:
                ex.append({"spoken": x["gold"], "transcript": x["hyp"], "name_outcome": x["name_outcome"], "negation_word_in_transcript": x["neg_word_hyp"], "negation_recorded_when_name_repaired": (negated(t) if t is not None else None)})
        d["flips_where_parser_records_negation_once_name_is_repaired"] = "%d/%d" % (fixed, tested)
        d["flip_examples"] = ex
        rep[prof] = d
    report[label] = rep
    print("==", label)
    for prof, d in rep.items():
        print("  %s: polarity flips %d/%d (%.1f%%) | negation word retained %d/%d (%.1f%%) | affirmative flips %d, negation word inserted %d | name exact in negated %s | flips with garbled name %d, correct name %d; negated lines with garbled name but NO flip %d" % (
            LEVEL[prof], d["polarity_flips"], d["negated_sentences"], 100 * d["polarity_flip_rate"], d["negation_word_retained"], d["negated_sentences"], 100 * d["negation_word_retention_rate"],
            d["affirmative_flips"], d["negation_word_inserted_in_affirmative"], d["drug_name_exact_in_negated"], d["flips_with_garbled_name"], d["flips_with_correct_name"], d["negated_without_flip_but_garbled_name"]))
        print("     status cues: parser records the cue in %d/%d (exact word %d, inflected form still recorded %d); misheard and NOT recorded: %s | flips by drug %s | by wording %s | repaired-name counterfactual: negation recorded in %s" % (
            d["status_cue_recorded_by_parser"], d["status_cue_sentences"], d["status_cue_exact_word"], d["status_cue_inflected_but_recorded"], d["status_cue_misheard_and_status_unrecorded"], d["flips_by_drug"], d["flips_by_negation_wording"], d["flips_where_parser_records_negation_once_name_is_repaired"]))
if OUT:
    json.dump(report, open(OUT, "w", encoding="utf-8", newline="\n"), indent=1, sort_keys=True)
