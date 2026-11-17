"""List the lines in which the catalogue prompt put a term into the transcript that the speaker did not say, from the SAVED recognition dumps of the Day 7 probe `small-vad-prompt` (identical decoding to
the Day 7b `i1` run with prompt=catalogue: VAD, condition_on_previous_text=False, the same 40-term initial_prompt; the aggregate numbers of the two runs are identical). No engine is run.
The other prompt variants (half, per-case, wrong-case) were not saved line by line, so they cannot be classified from artifacts.

usage: PYTHONPATH="src;." python docs/benchmark/i4-validation/leakage_examples.py DUMP_DIR MANIFEST_JSON
"""
import json
import os
import re
import sys

sys.path[:0] = ["src", "."]
from imrbench import evaluate as E        # noqa: E402

LEX = os.path.join("src", "imedrecon", "ingest", "data", "imr_druglex_v1.json")


def words(s):
    return re.findall(r"[a-z]+(?:-[a-z]+)?", s.lower())


def main(dump_dir, manifest_path):
    man = json.load(open(manifest_path, encoding="utf-8"))
    lex = json.load(open(LEX, encoding="utf-8"))
    terms = {g["id"].lower() for g in lex["generics"]} | {b["text"].lower() for b in lex["brands"]}
    out = []
    for it in man["plan"]["audios"]:
        rs = E.load_recognized(json.load(open(os.path.join(dump_dir, it["id"] + ".json"), encoding="utf-8")))
        spans = man["renders"][it["id"]]["spans"]
        per = [[] for _ in spans]
        for u in rs.units:
            for t in u.tokens:
                mid = (t.locator.t_start + t.locator.t_end) / 2
                for i, (a, b) in enumerate(spans):
                    if a - 0.35 <= mid <= b + 0.35:
                        per[i].append((t.locator.t_start, u.text[t.start:t.end]))
                        break
        for i, ln in enumerate(it["lines"]):
            hyp = " ".join(w for _, w in sorted(per[i]))
            gw = set(words(ln["text"]))
            extra = sorted({w for w in words(hyp) if w in terms and w not in gw})
            if extra:
                out.append({"clip": it["id"], "profile": it["profile"], "spoken": ln["text"], "transcript": hyp, "unspoken_prompt_terms": extra, "gold_name": ln.get("name_surface")})
    json.dump(out, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "leakage_examples_catalogue_prompt.json"), "w", encoding="utf-8", newline="\n"), indent=1)
    for o in out:
        print(o["profile"], "|", o["gold_name"], "|", o["spoken"], "\n    ->", o["transcript"], "\n    unspoken prompt terms:", o["unspoken_prompt_terms"])
    print(len(out), "lines")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
