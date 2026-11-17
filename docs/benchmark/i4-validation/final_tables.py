"""Print the negation / status-cue and VAD-stress tables of the Day 7b validation from the result JSONs (no engine is run).
usage: python docs/benchmark/i4-validation/final_tables.py docs/benchmark/i4-validation/results"""
import collections
import json
import os
import sys

R = sys.argv[1]


def load(name):
    p = os.path.join(R, name)
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else None


def pct(x):
    return "n/a" if x is None else "%.1f" % (100 * x)


print("== NEGATION AND STATUS CUES (64 negated + 64 affirmative sentences + 56 cue sentences per profile)")
cfgs = [("neg__cond-1_prompt-none_vad-none.json", "baseline (no VAD, no prompt, default conditioning)"), ("neg__cond-0_prompt-none_vad-default.json", "VAD, no prompt"),
        ("neg__cond-0_prompt-catalogue_vad-default.json", "VAD + catalogue prompt (provisional)")]
for f, label in cfgs:
    r = load(f)
    if r is None:
        print(label, ": NOT AVAILABLE")
        continue
    print(label)
    for prof, d in r["summary"].items():
        n, a = d["negated_lines"], d["affirmative_lines"]
        print("  %s WER %.1f | negated: polarity flip %s%% (n=%d), 'not/never/no longer' lost %s%%, no statement %s%% | affirmative: flip %s%%, negation word inserted %s%%, no statement %s%% | status cue matches parser %s%% | cue sentences exact %s%% | prompt-term lines %s%%" % (
            prof, 100 * d["wer"], pct(n["polarity_flip"]), n["n"], pct(n["negation_word_lost"]), pct(n["no_statement"]), pct(a["polarity_flip"]), pct(a["negation_word_inserted"]), pct(a["no_statement"]),
            pct(d["status_cue_match_all"]), pct(d["cue_exact"]), pct(d["foreign_terms_lines"])))
        lost = {c: sum(v.get("none", 0) for v in [d["cue_triple_confusion"][c]]) for c in d["cue_triple_confusion"]}
        wrong = {c: sum(n_ for k, n_ in d["cue_triple_confusion"][c].items() if k not in (c, "none")) for c in d["cue_triple_confusion"]}
        print("       cue word lost (per cue, of 8): %s | replaced by another cue: %s" % ({k: v for k, v in lost.items() if v}, {k: v for k, v in wrong.items() if v}))
    flips = [x for x in r["rows"] if x.get("polarity_flip")]
    for x in flips[:6]:
        print("       FLIP %s [%s]: %r -> %r" % (x["profile"], "negated" if x["meta"].get("negated") else "affirmative", x["gold"][:60], x["hyp"][:70]))
    byframe = collections.Counter((x["profile"], x["meta"].get("cue")) for x in flips if x["id"].startswith("NEG"))
    print("       flips by (profile, cue word):", dict(byframe))

print()
print("== VAD STRESS (24 short utterances 0.5-1.5 s and 24 sentences, each under 10 conditions; false rejection = no text at all; 'lost' = fewer than half of the spoken words recovered)")
v = {k: load("vad__cond-0_prompt-catalogue_vad-%s.json" % k) for k in ("none", "default", "sensitive")}
conds = ["clean", "q20", "q30", "q40", "clip4", "clip10", "n10", "n5", "n0", "quiet_in_noise"]
for kind in ("short", "sentence"):
    print(kind)
    print("  condition        | " + " | ".join("%-27s" % ("VAD " + k) for k in v))
    for c in conds:
        cells = []
        for k, r in v.items():
            d = (r or {}).get("summary", {}).get("%s/%s" % (c, kind))
            cells.append("%-27s" % ("n/a" if not d else "empty %s%% lost %s%% rec %.2f kept %.2f" % (pct(d["empty"]), pct(d["lost_over_half"]), d["mean_recall"], d["speech_kept_by_vad"])))
        print("  %-16s | %s" % (c, " | ".join(cells)))
