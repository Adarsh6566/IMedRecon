"""Post-hoc analysis of the stored recognition dumps of each configuration: substitutions by another valid lexicon name, hallucinated lexicon terms on non-speech, extraction impact."""
import collections, json, os, re, sys
H = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [r"C:\Users\DELL\Projects\ClinixMR\src", r"C:\Users\DELL\Projects\ClinixMR"]
from imrbench import evaluate as E
man = json.load(open(H + "/audio-corpus/manifest.json", encoding="utf-8"))
plan = man["plan"]
lex = json.load(open(r"C:\Users\DELL\Projects\ClinixMR\src\imedrecon\ingest\data\imr_druglex_v1.json", encoding="utf-8"))
terms = {g["id"].lower() for g in lex["generics"]} | {b["text"].lower() for b in lex["brands"]}
gens = {b["text"].lower(): [g.lower() for g in b["generics"]] for b in lex["brands"]}
def ident(t):                       # canonical generic set of a term
    t = t.lower()
    return frozenset(gens.get(t, [t]))
def words(s): return re.findall(r"[a-z]+(?:-[a-z]+)?", s.lower())
def dump_dir(n): return os.path.join(H, "asr-runs", n, "recognized")
gold_lines = {}
for it in plan["audios"]:
    for ln in it["lines"]:
        gold_lines[(it["id"], ln["line_index"])] = ln
out = {}
for cfg in ["small-rerun", "small-vad", "small-hw", "small-vad-hw", "small-vad-prompt", "base-vad"]:
    d = dump_dir(cfg)
    stat = collections.defaultdict(collections.Counter)
    ex = []
    for it in plan["audios"]:
        rs = E.load_recognized(json.load(open(os.path.join(d, it["id"] + ".json"), encoding="utf-8")))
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
            nm = ln.get("name_surface")
            if not nm:
                continue
            hyp = " ".join(w for _, w in sorted(per[i]))
            hw = words(hyp)
            present = {w for w in hw if w in terms}
            gold_id = ident(nm)
            others = {w for w in present if ident(w) != gold_id}
            has_gold = any(ident(w) == gold_id for w in present)
            kind = "in_lexicon" if nm.lower() in terms else "held_out"
            key = it["profile"] + ":" + kind
            if has_gold and not others:
                stat[key]["correct_valid_name"] += 1
            elif others:
                stat[key]["another_valid_lexicon_name_present"] += 1
                if len(ex) < 6 and it["profile"] == "A0":
                    ex.append((nm, hyp[:90]))
            else:
                stat[key]["no_valid_name"] += 1
    out[cfg] = {"names": {k: dict(v) for k, v in sorted(stat.items())}, "examples": ex}
# non-speech controls, hotword hallucination samples
ctl = json.load(open(H + "/asr-runs/small-hw.json"))["controls"]
out["hw_controls_examples"] = {k: v["examples"] for k, v in ctl["kinds"].items()}
print(json.dumps(out, indent=1)[:6500])
# extraction impact
print()
for cfg in ["i1-stored", "small-rerun", "small-vad", "small-hw", "small-vad-hw", "small-vad-prompt", "base-vad"]:
    r = json.load(open(H + "/asr-runs/%s.json" % cfg))
    for c, cd in r["conditions"].items():
        oc = collections.Counter()
        for k, v in cd["outcomes"].items():
            oc[v] += 1
        st = cd["stats"]
        print(cfg, c, "stats", {k: v for k, v in list(st.items())[:14]})
        break
    break
