"""Evaluation-side harness: ingest the E1 pilot's recognised text, reconcile the SYSTEM record, and score two things.

  * the E3 timeline evaluation of the same system record (unchanged E3, via ingest.pilot_bridge), and
  * the reconciliation's pair relations against the gold pair labels of the same-encounter pairs (consistent / duplicate / contradiction / temporal_change /
    unresolved), where both mentions can be aligned to a gold mention by (source id, line index).

Gold pairs and labels are read here, after the fact, only to score; the reconciliation itself receives the system record alone (tested: deleting the gold events
and pairs changes nothing).
"""
from __future__ import annotations

from ..evaluation.evaluate import prf
from ..ingest import pilot_bridge as B
from ..ingest.druglex import DrugLex
from ..ingest.pipeline import IngestPipeline
from ..pilot.generate import generate_pilot
from .engine import reconcile

RELATIONS = ("consistent", "duplicate", "contradiction", "temporal_change", "unresolved")


def score_pairs(gold_patients, systems) -> dict:
    """systems: patient_id -> (system record, Reconciliation, mapping system mention id -> gold mention id)."""
    conf = {g: {s: 0 for s in RELATIONS + ("identity_link", "no_system_pair")} for g in RELATIONS}
    n_gold = n_matched = sys_unaligned = sys_no_gold = 0
    warned = {g: [0, 0] for g in RELATIONS}       # gold relation -> [system contradictions, of which carry possible_recognition_error]
    for p in gold_patients:
        _, rec, mapping = systems[p.patient_id]
        sysmap, warnmap = {}, {}
        for pf in rec.pairs:
            a, b = mapping.get(pf.mention_a), mapping.get(pf.mention_b)
            if a is None or b is None:
                sys_unaligned += 1
                continue
            key = frozenset((a, b))
            if pf.kind == "identity_link":
                sysmap.setdefault(key, "identity_link")      # names near-identical but identity not established: not a relation prediction
            else:
                sysmap[key] = pf.relation
                warnmap[key] = bool(pf.warnings)
        gold_keys = set()
        for pr in p.pairs:
            if not pr.evaluation_pair:
                continue
            n_gold += 1
            key = frozenset((pr.mention_a, pr.mention_b))
            gold_keys.add(key)
            got = sysmap.get(key)
            if got is None:
                conf[pr.relation.value]["no_system_pair"] += 1
            else:
                n_matched += 1
                conf[pr.relation.value][got] += 1
                if got == "contradiction":
                    warned[pr.relation.value][0] += 1
                    warned[pr.relation.value][1] += warnmap.get(key, False)
        sys_no_gold += sum(1 for k in sysmap if k not in gold_keys)
    per = {}
    for r in RELATIONS:
        tp = conf[r][r]
        fn = sum(conf[r].values()) - tp
        fp = sum(conf[g][r] for g in RELATIONS if g != r)
        per[r] = prf(tp, fp, fn)
    return {"gold_eval_pairs": n_gold, "matched": n_matched, "system_pairs_unaligned": sys_unaligned, "system_pairs_without_gold_pair": sys_no_gold,
            "confusion": conf, "per_relation": per, "contradiction_warnings": warned}


def run(dataset, lexicon=None):
    pipe = IngestPipeline(lexicon=lexicon)
    systems = {}
    for p in dataset.patients:
        res = pipe.ingest_recognized(p.patient_id, B.pilot_inputs(p))
        systems[p.patient_id] = (res.record, reconcile(res.record, res.timeline()), B.align_mentions(res.record, p))
    return score_pairs(dataset.patients, systems), systems


def report(seed: int = 0, n_patients: int = 20) -> str:
    ds = generate_pilot(seed, n_patients)
    f = lambda x: "-" if x is None else "%.3f" % x
    lines = ["Reconciliation of the E1 pilot's recognised text with IMR-DrugLex (seed %d, %d patients). Synthetic text, rule-based parser: numbers describe this system on "
             "this data only, not clinical accuracy." % (seed, n_patients)]
    sc, systems = run(ds, DrugLex.load())
    link = sum(sc["confusion"][g]["identity_link"] for g in RELATIONS)
    lines.append("  gold same-encounter pairs %d: matched to a system relation %d (%.0f%%), only flagged as a possible identity link %d, no system pair %d; system pairs unaligned %d, without a gold pair %d" % (
        sc["gold_eval_pairs"], sc["matched"] - link, 100.0 * (sc["matched"] - link) / max(1, sc["gold_eval_pairs"]), link, sc["gold_eval_pairs"] - sc["matched"],
        sc["system_pairs_unaligned"], sc["system_pairs_without_gold_pair"]))
    lines.append("  pair relation (gold row -> system column; 'none' = no system pair):")
    cols = RELATIONS + ("identity_link", "no_system_pair")
    lines.append("    %-16s" % "" + "".join("%12s" % c[:11] for c in cols))
    for g in RELATIONS:
        lines.append("    %-16s" % g + "".join("%12d" % sc["confusion"][g][c] for c in cols))
    for r in RELATIONS:
        a = sc["per_relation"][r]
        lines.append("    %-16s P=%s R=%s F1=%s (tp %d fp %d fn %d)" % (r, f(a.precision), f(a.recall), f(a.f1), a.tp, a.fp, a.fn))
    w = sc["contradiction_warnings"]
    lines.append("  system contradictions by gold relation (total / flagged possible_recognition_error): " + ", ".join("%s %d/%d" % (g, w[g][0], w[g][1]) for g in RELATIONS if w[g][0]))
    tot = {}
    for _, rec, _ in systems.values():
        for k, v in rec.summary["case_kinds"].items():
            tot[k] = tot.get(k, 0) + v
    lines.append("  cases raised (system side): " + ", ".join("%s %d" % kv for kv in sorted(tot.items())))
    ev, st = B.run_pilot(ds, IngestPipeline(lexicon=DrugLex.load()))
    a = ev.prf["relationships"].micro
    lines.append("  E3 timeline evaluation of the same system records (unchanged E3): relationships F1=%s, event pairs F1=%s, provenance valid=%s, invented status=%s" % (
        f(a.f1), f(ev.prf["event_pairs"].micro.f1), f(ev.rates["provenance_valid_rate"]), f(ev.rates["invented_status_rate"])))
    return chr(10).join(lines)
