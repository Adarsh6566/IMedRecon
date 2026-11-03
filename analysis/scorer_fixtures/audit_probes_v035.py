"""v0.3.5 traceability audit: read-only probes of the reference scorer.

Each probe feeds the UNMODIFIED reference scorer an input chosen to expose a possible disagreement with the protocol and prints
what the reference actually does. Nothing here changes scoring behaviour, and the probes are not fixtures: they record
observations that the audit report (docs/stage0/audit-v0.3.5/) compares with the protocol text.

Usage: python audit_probes_v035.py   (writes audit_probes_v035.json)
"""
import hashlib
import json

from cases import FREQ_OD, G, L1, L2, MET1000, MET500, P
import ref_scorer as rs

TAU = 0.5
out = {}


def run(name, gold, pred, **kw):
    r = rs.score(gold, pred, TAU, **kw)
    out[name] = dict(N_opp=r["N_opp"], A=r["A"], I=r["I"], A_opp=r["A_opp"], R=r["R"], R_dispute=r["R_dispute"], surplus=r["surplus"],
                     unanchored=r["unanchored"], matches=r["matches"], IAR=r["IAR"],
                     outcomes={f"{k[0]}|{k[1]}": v for k, v in r["outcomes"].items()}, diag=r["diag"])
    return r


# P1. Audio-like containment: a system locator [0, 4] against a gold locator [0, 10] (a 4 s overlap, containment).
#     Protocol 4.3 / S§1.3: for audio, >= 0.5 s overlap or containment anchors. The reference applies IoU >= 0.5 to every locator.
run("P1_audio_containment", [G("G1", MET500, loc=[0, 10]), G("G2", MET1000, fields=FREQ_OD, loc=L2)], [P("P1", MET500, loc=[0, 4])])

# P2. Gold identity UNMAPPED; the system names a composition and its locator anchors a pass-2 match.
#     Protocol 4.3 says "its identity is unsupported if matched in pass 2"; 5.3 says an UNMAPPED identity is a disputed field.
run("P2_unmapped_pass2_composition", [G("G1", [("UNMAPPED", None, None)], fields={"frequency": "BD"}, unmapped=True, loc=L1)],
    [P("P1", [("paracetamol", 500, "mg")], fields={"frequency": "BD"}, loc=L1)])

# P3. An entirely unobservable gold event (every defining field destroyed); there is no fixture for it.
run("P3_unobservable_event_accepted",
    [G("G1", MET500, state={"identity": "destroyed", "strength": "destroyed", "frequency": "destroyed", "dose_quantity": "destroyed"}, unobservable=True)],
    [P("P1", MET500)])
run("P3b_unobservable_event_abstained",
    [G("G1", MET500, state={"identity": "destroyed", "strength": "destroyed", "frequency": "destroyed", "dose_quantity": "destroyed"}, unobservable=True)],
    [P("P1", MET500, abstain=["identity", "strength", "frequency", "dose_quantity"])])

# P4. Score exactly tau (protocol: accepted iff score >= tau).
run("P4_score_equals_tau", [G("G1", MET500)], [P("P1", MET500, score=0.5)])
run("P4b_score_just_below_tau", [G("G1", MET500)], [P("P1", MET500, score=0.4999)])

# P5. An output value on a field the gold never states, NOT auto-accepted (protocol 2 / 5.2: outcome unsupported regardless).
run("P5_absent_field_value_below_tau", [G("G1", MET500)],
    [P("P1", MET500, fields={"frequency": "BD", "dose_quantity": "1 tab", "food_timing": ("after_food", 0.2)})])

# P6. A disputed field on a gold event that is never matched (missed). Protocol 4.6 says missed fields are missed_extraction or
#     correct_abstention; 5.3 gives outcomes only for fields with a system output.
run("P6_disputed_field_on_missed_event", [G("G1", MET500, disputed={"frequency": ["BD", "TDS"]})], [])

# P7. Duplicate output of an event that has no gold counterpart (diagnostic duplicate_unmerged).
run("P7_duplicate_without_gold", [G("G1", MET500)],
    [P("P1", [("atorvastatin", 10, "mg")], fields={"frequency": "OD"}), P("P2", [("atorvastatin", 10, "mg")], fields={"frequency": "OD"})])

# P8. Strict evidence is field-level in the protocol; the reference reads one event-level locator.
run("P8_strict_event_level_only", [G("G1", MET500, loc=L1)], [P("P1", MET500, loc=L1)], strict_evidence=True)

# P9. Frequency notations beyond BD/TDS/slots (S§1.2 lists OD, BID, TID, QID, HS, q8h, SOS, STAT, days of week).
fr = {}
for g, p in (("TDS", "q8h"), ("q8h", "TDS"), ("BD", "BID"), ("OD", "HS"), ("BD", "SOS"), ("OD", "once daily")):
    try:
        fr[f"gold={g} pred={p}"] = rs.freq_relation(g, p)
    except Exception as e:  # noqa: BLE001
        fr[f"gold={g} pred={p}"] = f"EXCEPTION {type(e).__name__}: {e}"
out["P9_frequency_notations"] = fr

# P10. Exact tie of anchor overlap between two gold events: the reference uses the position in the list as "canonical order".
gold_ab = [G("GA", MET500, loc=[0, 10]), G("GB", MET1000, fields=FREQ_OD, loc=[0, 10])]
r1 = rs.score(gold_ab, [P("P1", MET500, loc=[0, 10])], TAU)
r2 = rs.score(gold_ab[::-1], [P("P1", MET500, loc=[0, 10])], TAU)
out["P10_canonical_order_is_list_position"] = dict(matches_listed_ab=r1["matches"], matches_listed_ba=r2["matches"])

# P11. Hash tie-break: two predicted variants with EQUAL rank score and different content, one gold event (|G| = 1). Which
#      matches is decided by a hash of the serialisation. A different (still reasonable) serialisation can pick the other one.
gold = [G("G1", MET500)]
a, b = P("A", MET500, score=0.9), P("B", [("metformin", 250, "mg")], score=0.9)


def order_with(serialiser, events):
    return [e["id"] for e in sorted(events, key=lambda e: (-rs.rank_score(e), hashlib.sha256(serialiser(e).encode()).hexdigest()))]


def ser_ref(e):
    return json.dumps({k: v for k, v in e.items() if k not in ("id", "mention_ids")}, sort_keys=True, default=str)


def ser_compact(e):
    return json.dumps({k: v for k, v in e.items() if k not in ("id", "mention_ids")}, sort_keys=True, default=str, separators=(",", ":"))


def ser_ing_first(e):
    return json.dumps(e["ing"], default=str) + json.dumps(e["fields"], sort_keys=True, default=str)


out["P11_hash_tie_break"] = dict(order_reference=order_with(ser_ref, [a, b]), order_compact_json=order_with(ser_compact, [a, b]),
                                 order_other_layout=order_with(ser_ing_first, [a, b]))
for nm, ev in (("A_first", [a, b]), ("B_first", [b, a])):
    pass
r_ref = rs.score(gold, [a, b], TAU)
out["P11_reference_result"] = dict(matches=r_ref["matches"], I=r_ref["I"], A=r_ref["A"])

# P12. Conflict semantics: the reference models conflict as a list of fields; "present = false" with fields listed is not representable.
out["P12_conflict_model"] = "reference accepts only a list of field names; protocol allows {present, fields}; combination present=false with non-empty fields is undefined"

# P13/P14. Numeric normalisation of dose and duration (protocol 4.8: decimals compared as decimals; week <-> day by arithmetic).
run("P13_dose_decimal_equivalence", [G("G1", MET500, fields={"frequency": "BD", "dose_quantity": "1 tab"})],
    [P("P1", MET500, fields={"frequency": "BD", "dose_quantity": "1.0 tab"})])
run("P14_duration_week_vs_day", [G("G1", MET500, fields={"frequency": "BD", "dose_quantity": "1 tab", "duration": "7 day"})],
    [P("P1", MET500, fields={"frequency": "BD", "dose_quantity": "1 tab", "duration": "1 week"})])
# P15. The per-field outcome label of a field on a wrong-identity event (identity dominance counts it as incorrect; the label stays 'correct').
run("P15_label_vs_identity_dominance", [G("G1", [("amlodipine", 5, "mg")], loc=L1)], [P("P1", [("amiloride", 5, "mg")], loc=L1)])

json.dump(out, open("audit_probes_v035.json", "w", encoding="utf-8"), indent=1, default=str)
for k, v in out.items():
    print(k, "->", json.dumps(v, default=str)[:420])
