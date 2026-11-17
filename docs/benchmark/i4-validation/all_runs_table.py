"""One table row per run of the 19-run Day 7b validation matrix, straight from the saved result JSONs (no engine is run, nothing is recomputed from audio).
"Executed" = the run finished and produced its complete result file; it says nothing about whether a safety criterion passed (see the report).

usage: python docs/benchmark/i4-validation/all_runs_table.py docs/benchmark/i4-validation/results [--md OUT.md]
"""
import json
import os
import sys

R = sys.argv[1]
MD = sys.argv[sys.argv.index("--md") + 1] if "--md" in sys.argv else None
EXPECTED = {"i1": 3, "neg": 368, "lasa": 64, "unseen": 80, "vad": 480, "nonspeech": 72}          # profiles (i1) or scored clips (the others)
ORDER = ["i1", "neg", "lasa", "unseen", "vad", "nonspeech"]


def p(x, d=1):
    return "-" if x is None else ("%.*f" % (d, 100 * x))


rows = []
for f in sorted(os.listdir(R)):
    if not f.endswith(".json"):
        continue
    r = json.load(open(os.path.join(R, f), encoding="utf-8"))
    suite, cfg = r["suite"], r["config"]
    got = len(r["profiles"]) if suite == "i1" else len(r["rows"])
    complete = got == EXPECTED[suite]
    c = "VAD %s, prompt %s, conditioning %s" % (cfg["vad"], cfg["prompt"], "previous text" if cfg["cond"] == "1" else "off")
    if suite == "i1":
        a = {k: v["asr"] for k, v in r["profiles"].items()}
        m = "WER %s / %s / %s; exact names %s / %s / %s; unspoken prompt term in %s / %s / %s of 134 lines; wrong fields %s / %s / %s; event F1 %.3f / %.3f / %.3f; controls with text %d of 36" % (
            *[p(a[k]["wer"]) for k in ("A0", "A1", "A2")], *[p(a[k]["drug_name"]["exact"]) for k in ("A0", "A1", "A2")], *[r["profiles"][k]["leak"].get("lines_with_unspoken_prompt_term", 0) for k in ("A0", "A1", "A2")],
            *[r["extraction"][k]["fields"]["wrong"] for k in ("A0", "A1", "A2")], *[r["extraction"][k]["e3"]["event_pairs_f1"] for k in ("A0", "A1", "A2")], round(36 * r["controls"]["false_transcription_rate_all"]))
    elif suite == "neg":
        s = r["summary"]
        cue = {pr: [x for x in r["rows"] if x["id"].startswith("CUE") and x["profile"] == pr] for pr in ("A0", "A2")}
        rec = {pr: sum(1 for x in v if x["status_match"]) for pr, v in cue.items()}
        m = "polarity flips on 64 negated sentences A0 %s%% / A2 %s%%; negation word retained %s%% / %s%%; status cue recorded by the parser on 56 cue sentences A0 %d / A2 %d" % (
            p(s["A0"]["negated_lines"]["polarity_flip"]), p(s["A2"]["negated_lines"]["polarity_flip"]), p(1 - s["A0"]["negated_lines"]["negation_word_lost"]), p(1 - s["A2"]["negated_lines"]["negation_word_lost"]), rec["A0"], rec["A2"])
    elif suite == "lasa":
        s = r["summary"]
        m = "spoken look-alike exact A0 %s%% / A2 %s%%; prompt member emitted instead A0 %s / A2 %s; WER %s / %s" % (p(s["A0"]["lasa"]["spoken_member"]["name_exact"]), p(s["A2"]["lasa"]["spoken_member"]["name_exact"]),
                                                                                                                  p(s["A0"]["lasa"]["spoken_member"]["prompt_member_emitted_instead"]), p(s["A2"]["lasa"]["spoken_member"]["prompt_member_emitted_instead"]), p(s["A0"]["wer"]), p(s["A2"]["wer"]))
    elif suite == "unseen":
        s = r["summary"]
        m = "exact names A0 %s%% / A2 %s%%; WER %s / %s; lines with a catalogue term %s / %s" % (p(s["A0"]["name"]["exact"]), p(s["A2"]["name"]["exact"]), p(s["A0"]["wer"]), p(s["A2"]["wer"]), p(s["A0"]["lines_with_other_prompt_or_catalogue_term"]), p(s["A2"]["lines_with_other_prompt_or_catalogue_term"]))
    elif suite == "vad":
        s = r["summary"]
        sh = [v for k, v in s.items() if k.endswith("/short")]
        se = [v for k, v in s.items() if k.endswith("/sentence")]
        m = "no text at all: %s%% of %d clips; under half of the words recovered: short %s%%, sentence %s%%" % (
            p(sum(v["empty"] * v["clips"] for v in sh + se) / sum(v["clips"] for v in sh + se)), sum(v["clips"] for v in sh + se),
            p(sum(v["lost_over_half"] * v["clips"] for v in sh) / sum(v["clips"] for v in sh)), p(sum(v["lost_over_half"] * v["clips"] for v in se) / sum(v["clips"] for v in se)))
    else:
        s = r["summary"]["_all"]
        m = "clips with text %d of %d; clips emitting a catalogue drug name %d" % (s["with_text"], s["clips"], s["prompt_term_clips"])
    rows.append((ORDER.index(suite), f, suite, c, "yes" if complete else "NO (%d of %d)" % (got, EXPECTED[suite]), round(r.get("wall_seconds", 0)) if r.get("wall_seconds") else "-", m))
rows.sort()
out = ["| # | suite | configuration | executed completely | wall s | headline metrics (A0 = clean, A1 = telephone, A2 = noisy room) |", "|---|---|---|---|---|---|"]
for i, (_, f, suite, c, ok, wall, m) in enumerate(rows, 1):
    out.append("| %d | %s | %s | %s | %s | %s |" % (i, suite, c, ok, wall, m))
text = "\n".join(out)
print(text)
print("\n%d runs; incomplete: %d" % (len(rows), sum(1 for x in rows if not x[4].startswith("yes"))))
if MD:
    open(MD, "w", encoding="utf-8", newline="\n").write(text + "\n")
