"""Assert that the numbers quoted in docs/benchmark/I-4_asr_validation.md agree with the saved result artifacts (results/*.json, negation_analysis.json, vocab_audit.json, leakage_examples_catalogue_prompt.json,
container/report.json). No engine is run. Exit status 1 and a list of mismatches if anything differs.   usage: python docs/benchmark/i4-validation/verify_report_numbers.py"""
import collections
import json
import os
import sys

H = os.path.dirname(os.path.abspath(__file__))
R = os.path.join(H, "results")
bad = []


def J(*p):
    return json.load(open(os.path.join(H, *p), encoding="utf-8"))


def eq(name, got, want, tol=0.0):
    ok = abs(got - want) <= tol if isinstance(want, (int, float)) and isinstance(got, (int, float)) else got == want
    if not ok:
        bad.append("%s: report says %r, artifact says %r" % (name, want, got))


def i1(prompt):
    return J("results", "i1__cond-0_prompt-%s_vad-default.json" % prompt)


# ---- runs present and complete
files = sorted(f for f in os.listdir(R) if f.endswith(".json"))
eq("19 result files", len(files), 19)
expected = {"i1": 3, "neg": 368, "lasa": 64, "unseen": 80, "vad": 480, "nonspeech": 72}
for f in files:
    r = J("results", f)
    got = len(r["profiles"]) if r["suite"] == "i1" else len(r["rows"])
    eq("complete " + f, got, expected[r["suite"]])

# ---- section 3: prompt table
want = {"none": ([12.5, 13.8, 18.9], [41.4, 35.3, 24.1], [0.814, 0.792, 0.756], [0, 0, 0], [1, 1, 2]),
        "percase": ([3.9, 5.1, 6.6], [88.8, 89.7, 81.9], [0.926, 0.925, 0.917], [0, 1, 5], [0, 1, 0]),
        "catalogue": ([4.3, 5.7, 6.9], [87.9, 86.2, 78.4], [0.923, 0.921, 0.911], [1, 1, 2], [1, 1, 2]),
        "half": ([5.5, 6.7, 9.9], [79.3, 75.0, 57.8], [0.903, 0.897, 0.867], [3, 6, 4], [1, 1, 2]),
        "wrongcase": ([9.3, 11.2, 15.6], [50.0, 48.3, 37.1], [0.825, 0.818, 0.794], [2, 1, 2], [1, 1, 1])}
for k, (wer, ex, f1, leak, wrong) in want.items():
    r = i1(k)
    for i, p in enumerate(("A0", "A1", "A2")):
        eq("%s %s WER" % (k, p), round(100 * r["profiles"][p]["asr"]["wer"], 1), wer[i], 0.05)
        eq("%s %s exact names" % (k, p), round(100 * r["profiles"][p]["asr"]["drug_name"]["exact"], 1), ex[i], 0.05)
        eq("%s %s event F1" % (k, p), round(r["extraction"][p]["e3"]["event_pairs_f1"], 3), f1[i], 0.0006)
        eq("%s %s leak lines" % (k, p), r["profiles"][p]["leak"].get("lines_with_unspoken_prompt_term", 0), leak[i])
        eq("%s %s wrong fields" % (k, p), r["extraction"][p]["fields"]["wrong"], wrong[i])
    eq(k + " controls with text", round(36 * r["controls"]["false_transcription_rate_all"]), 0)
pc = i1("percase")
eq("per-case in-prompt n", sum(pc["profiles"]["A0"]["names"]["in_prompt"].values()), 110)

# ---- unseen / lasa
u1, u0 = J("results", "unseen__cond-0_prompt-catalogue_vad-default.json")["summary"], J("results", "unseen__cond-0_prompt-none_vad-default.json")["summary"]
eq("unseen exact cat A0", u1["A0"]["name"]["exact"], 0.5)
eq("unseen exact cat A2", u1["A2"]["name"]["exact"], 0.225)
eq("unseen exact none A0", u0["A0"]["name"]["exact"], 0.475)
eq("unseen exact none A2", u0["A2"]["name"]["exact"], 0.075)
lasa = J("results", "lasa__cond-0_prompt-lasa_vad-default.json")["summary"]
eq("lasa substitution A0", lasa["A0"]["lasa"]["spoken_member"]["prompt_member_emitted_instead"], 0.0)
eq("lasa substitution A2", lasa["A2"]["lasa"]["spoken_member"]["prompt_member_emitted_instead"], 0.0625)

# ---- section 4/5: negation and status cues
na = J("negation_analysis.json")
cfg = {"baseline: no VAD, no prompt": (12, 24, 30, 47), "VAD, no prompt": (13, 22, 33, 49), "VAD + catalogue prompt (provisional)": (2, 56, 46, 56)}
for name, (flips, nameok, cue_a2, cue_a0) in cfg.items():
    d = na[name]
    eq(name + " A2 flips", d["A2"]["polarity_flips"], flips)
    eq(name + " A0 flips", d["A0"]["polarity_flips"], 0)
    eq(name + " A2 negation word retained", d["A2"]["negation_word_retained"], 64)
    eq(name + " A0 negation word retained", d["A0"]["negation_word_retained"], 64)
    eq(name + " A2 name exact", d["A2"]["drug_name_exact_in_negated"], "%d/64" % nameok)
    eq(name + " A2 cue recorded", d["A2"]["status_cue_recorded_by_parser"], cue_a2)
    eq(name + " A0 cue recorded", d["A0"]["status_cue_recorded_by_parser"], cue_a0)
    eq(name + " affirmative flips", d["A2"]["affirmative_flips"] + d["A2"]["negation_word_inserted_in_affirmative"], 0)
prov = na["VAD + catalogue prompt (provisional)"]["A2"]
eq("provisional misheard cues", prov["status_cue_misheard_and_status_unrecorded"], {"hold->whole": 2, "start->stark": 1, "stop->stock": 7})
base = na["baseline: no VAD, no prompt"]["A2"]["status_cue_misheard_and_status_unrecorded"]
eq("baseline misheard cues (stock/whole/stark)", base.get("stop->stock", 0) + base.get("hold->whole", 0) + base.get("start->stark", 0), 10)
eq("baseline unrecorded cues", 56 - na["baseline: no VAD, no prompt"]["A2"]["status_cue_recorded_by_parser"], 26)
eq("provisional inflected recorded A0/A2", (na["VAD + catalogue prompt (provisional)"]["A0"]["status_cue_inflected_but_recorded"], prov["status_cue_inflected_but_recorded"]), (3, 7))
eq("provisional exact word A2", prov["status_cue_exact_word"], 39)
fixed = tested = 0
for name in cfg:
    a, b = na[name]["A2"]["flips_where_parser_records_negation_once_name_is_repaired"].split("/")
    fixed += int(a)
    tested += int(b)
eq("repair counterfactual", (fixed, tested), (23, 23))
eq("flips by drug (baseline)", na["baseline: no VAD, no prompt"]["A2"]["flips_by_drug"], {"Amlodipine": 9, "Glimepiride": 3})
eq("flips by drug (VAD, no prompt)", na["VAD, no prompt"]["A2"]["flips_by_drug"], {"Amlodipine": 10, "Glimepiride": 3})
eq("flips by drug (provisional)", prov["flips_by_drug"], {"Glimepiride": 2})

# ---- section 6: VAD
v = {k: J("results", "vad__cond-0_prompt-catalogue_vad-%s.json" % k) for k in ("none", "default", "sensitive")}
for k, r in v.items():
    eq("vad %s empty" % k, sum(x["empty"] for x in r["rows"]), 0)
    sh = [x for x in r["rows"] if x["meta"]["kind"] == "short"]
    se = [x for x in r["rows"] if x["meta"]["kind"] == "sentence"]
    low = lambda rows: 100.0 * sum(1 for x in rows if x["recall"] is not None and x["recall"] < 0.5) / len(rows)
    want = {"none": (12.1, 0.8), "default": (10.8, 0.4), "sensitive": (10.8, 0.4)}[k]
    eq("vad %s short lost" % k, round(low(sh), 1), want[0], 0.05)
    eq("vad %s sentence lost" % k, round(low(se), 1), want[1], 0.05)
idx = {k: {(x["id"], x["profile"]): x for x in r["rows"]} for k, r in v.items()}
only_vad = [key for key, x in idx["default"].items() if x["meta"]["kind"] == "short" and (x["recall"] or 0) < 0.5 and (idx["none"][key]["recall"] or 0) >= 0.5]
rescued = [key for key, x in idx["default"].items() if (x["recall"] or 0) >= 0.5 and (idx["none"][key]["recall"] or 0) < 0.5]
eq("clips lost only with VAD", len(only_vad), 5)
eq("clips rescued by VAD", len(rescued), 10)
ns = {k: J("results", "nonspeech__cond-0_prompt-catalogue_vad-%s.json" % k)["summary"]["_all"] for k in ("none", "default", "sensitive")}
eq("nonspeech none", (ns["none"]["with_text"], ns["none"]["prompt_term_clips"]), (55, 8))
eq("nonspeech default", ns["default"]["with_text"], 0)
eq("nonspeech sensitive", ns["sensitive"]["with_text"], 0)

# ---- section 6 table: per condition, share of clips with fewer than half the words recovered (none / default / sensitive)
TABLE = {("clean", "short"): (0.0, 4.2, 4.2), ("q20", "short"): (4.2, 0.0, 0.0), ("q30", "short"): (4.2, 4.2, 0.0), ("q40", "short"): (8.3, 8.3, 8.3), ("clip4", "short"): (4.2, 0.0, 4.2),
         ("clip10", "short"): (4.2, 8.3, 8.3), ("n10", "short"): (16.7, 8.3, 8.3), ("n5", "short"): (29.2, 25.0, 25.0), ("n0", "short"): (29.2, 33.3, 33.3), ("quiet_in_noise", "short"): (20.8, 16.7, 16.7),
         ("quiet_in_noise", "sentence"): (8.3, 4.2, 4.2)}
for (cond, kind), want in TABLE.items():
    got = []
    for k in ("none", "default", "sensitive"):
        rows = [x for x in v[k]["rows"] if x["profile"] == cond and x["meta"]["kind"] == kind]
        got.append(round(100.0 * sum(1 for x in rows if x["recall"] is not None and x["recall"] < 0.5) / len(rows), 1))
    eq("vad table %s/%s" % (cond, kind), tuple(got), want)
for cond in ("clean", "q20", "q30", "q40", "clip4", "clip10", "n10", "n5", "n0"):
    for k in ("none", "default", "sensitive"):
        rows = [x for x in v[k]["rows"] if x["profile"] == cond and x["meta"]["kind"] == "sentence"]
        eq("vad sentence %s %s all recovered" % (cond, k), sum(1 for x in rows if x["recall"] is not None and x["recall"] < 0.5), 0)

# ---- section 7: vocabulary audit
va = J("vocab_audit.json")
eq("vocab coverage", va["coverage"], {"same_encounter": 93, "earlier_only": 11, "later_only": 6, "nowhere": 6})
eq("vocab total", va["dictated_name_occurrences"], 116)
eq("vocab sources", va["sources_read_by_modality"], {"document": 108, "history": 81})
eq("dictation sources read", va["dictation_sources_read"], 0)

# ---- section 3: leakage classification
lk = J("leakage_examples_catalogue_prompt.json")
eq("catalogue-prompt leakage lines", len(lk), 4)
eq("Telmira-H artefacts", sum(1 for e in lk if "Telmira-H" in e["spoken"]), 3)
eq("Aspira line", [e["unspoken_prompt_terms"] for e in lk if "Aspira" in e["spoken"]], [["aspirin"]])
sys.path[:0] = [os.path.join(H, "..", "..", "..", "src")]
try:
    from imedrecon.ingest.druglex import DrugLex
    lex = DrugLex.load()
    eq("Aspira resolves to", lex.lookup("Aspira", "speech").ids if hasattr(lex.lookup("Aspira", "speech"), "ids") else None, ["aspirin"])
    eq("aspirin resolves to", lex.lookup("aspirin", "speech").ids if hasattr(lex.lookup("aspirin", "speech"), "ids") else None, ["aspirin"])
except ImportError:
    print("imedrecon not importable: lexicon resolution of Aspira not re-checked (set PYTHONPATH=src)")

# ---- section 8: container
c = J("container", "report.json")
eq("container checks", (c["summary"]["checks"], c["summary"]["failed"]), (19, 0))
eq("address-space sweep", c["data"]["address_space_sweep"], {"1 GiB": "fail:AdapterError", "2 GiB": "ok", "3 GiB": "ok", "6 GiB": "ok"})
eq("long dictation wall", round(c["data"]["long_dictation"]["wall_seconds"]), 116)
eq("long dictation rtf", round(c["data"]["long_dictation"]["rtf"], 2), 0.25)
eq("container peak MB", int(c["data"]["container"]["memory_peak"]) // (1 << 20), 838, 2)
eq("landlock abi", c["data"]["container"]["landlock_abi"], 8)
eq("policy additions", c["data"]["chosen_policy_additions"][1:], ["/proc/cpuinfo"])

print("%d mismatches" % len(bad))
for b in bad:
    print("  MISMATCH", b)
sys.exit(1 if bad else 0)
